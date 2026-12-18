"""Agente Git: criar uma worktree nova num projeto PESSOAL do catálogo (Estúdio de Prompt v3, ADR 0027).

`worktree.add` (R2): `git worktree add --no-track -b <branch> <repo>/.claude/worktrees/<slug> <base>`. Roda no host
agent e NÃO confia no backend: o host revalida tudo. Sem shell (argv em lista), com timeout, sem rede (nada de
fetch/push) e sem hooks do repositório (`core.hooksPath=/dev/null`).

Barreiras no host:
- o projeto precisa estar em `DESKTOP_ALLOWED_ROOTS` (`resolve_project`) e existir no catálogo `config/projects.yaml`;
- projeto restrito (`risk: restricted` ou grupo `corp`), ou dentro do caminho de um, é RECUSADO (spec: "criar
  worktree em projeto restrito" está fora de escopo); catálogo ilegível também recusa (fail-closed);
- branch só no formato `aurora/<slug>` (regex sem backtracking, sem `..`, sem `-` inicial); o caminho da worktree
  sai da branch e fica SEMPRE em `<repo>/.claude/worktrees/` (nunca vem do backend);
- a base é a branch padrão do catálogo (`origin/<base>` já buscada; sem ela, a local). Nunca há push.

Idempotente: se a worktree da mesma branch já existe nesse caminho, devolve `reused=true` sem tocar em nada.
Nada do que o git imprime vai ao log (só o tipo do erro).
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from app.host_local import models
from app.host_local.executors.system import resolve_project
from app.host_local.manifest import AgentSpec
from app.services import desktop_host, orca_runs, project_aliases

logger = logging.getLogger(__name__)

BRANCH_PREFIX = "aurora/"
BRANCH_MAX_CHARS = 80
# `aurora/` + palavras `[a-z0-9]` separadas por UM hífen: sem sobreposição entre os quantificadores (sem backtracking).
BRANCH_RE = re.compile(r"^aurora/[a-z0-9]+(?:-[a-z0-9]+)*$")
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
BASE_RE = re.compile(r"^[A-Za-z0-9]+(?:[._/-][A-Za-z0-9]+)*$")
WORKTREES_DIR = (".claude", "worktrees")
EXCLUDE_LINE = "/.claude/worktrees/"
GIT_TIMEOUT_SECONDS = 45.0
PARAM_PROJECT_ID = "project_id"
PARAM_BRANCH = "branch"
KEY_PROJECT = "project"
KEY_BRANCH = PARAM_BRANCH
KEY_WORKTREE = "worktree"
GIT_WORKTREE = "worktree"
HEADS = "refs/heads/"
_NO_HOOKS = ("-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false")
_INHERITED_ENV = ("PATH", "HOME", "LANG")  # nada de GIT_* herdado (GIT_DIR, GIT_SSH_COMMAND, GIT_CONFIG_*...)
_GIT_ENV = {"GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1", "GIT_OPTIONAL_LOCKS": "0", "LC_ALL": "C"}


def _invalid(message: str) -> models.LocalActionError:
    return models.LocalActionError(models.INVALID_PARAMS, message)


def _denied(message: str) -> models.LocalActionError:
    return models.LocalActionError(models.POLICY_DENIED, message, status="denied")


# --------------------------------------------------------------------------- validação


def check_branch(branch: str) -> str:
    """Branch `aurora/<slug>`; devolve o slug (nome da pasta da worktree)."""
    ok = len(branch) <= BRANCH_MAX_CHARS and ".." not in branch and BRANCH_RE.fullmatch(branch) is not None
    if not ok:
        raise _invalid("Nome de branch inválido: use aurora/<palavras-minusculas-com-hifen>.")
    return branch.removeprefix(BRANCH_PREFIX)


def check_slug(slug: str) -> str:
    if len(slug) > BRANCH_MAX_CHARS or SLUG_RE.fullmatch(slug) is None:
        raise _invalid("Nome de worktree inválido.")
    return slug


def _restricted(entry: project_aliases.CatalogEntry) -> bool:
    return entry.risk == "restricted" or orca_runs.is_restricted_group(entry.group)


def _resolved(raw: str | None) -> Path | None:
    return Path(raw).resolve() if raw else None


def _load_catalog() -> list[project_aliases.CatalogEntry]:
    try:
        return project_aliases.load_catalog()
    except (OSError, ValueError) as exc:  # FileNotFoundError, YAML inválido, projeto inválido: fail-closed
        raise _denied("Catálogo de projetos indisponível no host; não crio worktree sem ele.") from exc


def personal_entry(repo: Path) -> project_aliases.CatalogEntry:
    """Entrada do catálogo do projeto, se for PESSOAL. Fora do catálogo, restrito ou dentro de restrito: recusa."""
    real = repo.resolve()
    entries = _load_catalog()
    for entry in entries:
        root = _resolved(entry.path)
        if _restricted(entry) and root is not None and (real == root or real.is_relative_to(root)):
            raise _denied("Projeto restrito (R3): a Aurora não cria worktree aqui.")
    own = next((entry for entry in entries if _resolved(entry.path) == real), None)
    if own is None:
        raise _denied("Projeto fora do catálogo da Aurora; não crio worktree.")
    return own


def _base_name(entry: project_aliases.CatalogEntry) -> str:
    base = (entry.default_branch or "").strip()
    if not base or ".." in base or BASE_RE.fullmatch(base) is None:
        raise _invalid("O catálogo não define uma branch base válida para este projeto.")
    return base


def _check_checkout(repo: Path) -> None:
    dot_git = repo / ".git"
    if dot_git.is_symlink() or not dot_git.is_dir():
        raise _invalid("O projeto precisa ser um repositório git principal (não uma worktree).")


def worktrees_root(repo: Path) -> Path:
    """`<repo>/.claude/worktrees`, garantindo que nenhum pedaço do caminho escapa do repositório (symlink)."""
    real = repo.resolve()
    current = real
    for part in WORKTREES_DIR:
        current = current / part
        if current.is_symlink():
            raise _invalid("O diretório de worktrees do projeto não pode ser um symlink.")
    return current


def worktree_path(repo: Path, slug: str) -> Path:
    check_slug(slug)
    root = worktrees_root(repo)
    target = root / slug
    if target.is_symlink() or not target.resolve().is_relative_to(root.resolve()):
        raise _invalid("Caminho de worktree inválido.")
    return target


# --------------------------------------------------------------------------- git


def _git_env() -> dict[str, str]:
    """Ambiente mínimo do `git`: só PATH/HOME/LANG (se existirem) e as variáveis fixas daqui."""
    inherited = {name: os.environ[name] for name in _INHERITED_ENV if name in os.environ}
    return {**inherited, **_GIT_ENV}


async def _git(repo: Path, *args: str) -> tuple[int, str]:
    """`git -C <repo> ...` (argv, sem shell, sem prompt, com timeout; `desktop_host.run_argv` mata o processo)."""
    argv = ["git", "-C", str(repo), *args]
    try:
        return await desktop_host.run_argv(argv, env=_git_env(), timeout=GIT_TIMEOUT_SECONDS)
    except (FileNotFoundError, PermissionError) as exc:  # TimeoutError também é OSError: deve subir como está
        raise models.LocalActionError(
            models.HOST_UNAVAILABLE, "git não encontrado no host agent.", status="unavailable"
        ) from exc


async def _ref_exists(repo: Path, ref: str) -> bool:
    code, _ = await _git(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    return code == 0


async def _base_ref(repo: Path, base: str) -> str:
    """`refs/remotes/origin/<base>` (última busca) ou, sem ela, a local; nunca faz fetch."""
    for ref in (f"refs/remotes/origin/{base}", f"{HEADS}{base}"):
        if await _ref_exists(repo, ref):
            return ref
    raise _invalid("A branch base do projeto não existe neste clone (nem origin nem local).")


def _parse_worktrees(raw: str) -> dict[str, str | None]:
    """`git worktree list --porcelain` -> {caminho resolvido: branch curta (ou None se destacada)}."""
    found: dict[str, str | None] = {}
    for block in raw.split("\n\n"):
        path: str | None = None
        branch: str | None = None
        for line in block.splitlines():
            key, _, value = line.partition(" ")
            if key == GIT_WORKTREE:
                path = str(Path(value).resolve())
            elif key == "branch":
                branch = value.removeprefix(HEADS)
        if path:
            found[path] = branch
    return found


async def _registered(repo: Path) -> dict[str, str | None]:
    code, out = await _git(repo, GIT_WORKTREE, "list", "--porcelain")
    if code != 0:
        raise models.LocalActionError(models.INTERNAL, "Não consegui listar as worktrees do projeto.")
    return _parse_worktrees(out)


def _ensure_excluded(repo: Path) -> bool:
    """Acrescenta `/.claude/worktrees/` a `.git/info/exclude` (local, não versionado). Falha de E/S não bloqueia."""
    exclude = repo / ".git" / "info" / "exclude"
    try:
        exclude.parent.mkdir(parents=True, exist_ok=True)
        current = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
        if EXCLUDE_LINE in current.splitlines():
            return True
        separator = "" if not current or current.endswith("\n") else "\n"
        with exclude.open("a", encoding="utf-8") as handle:
            handle.write(f"{separator}{EXCLUDE_LINE}\n")
    except OSError as exc:
        logger.warning("host_local: não consegui atualizar o exclude do repositório (%s)", type(exc).__name__)
        return False
    return True


async def _create(repo: Path, branch: str, target: Path, base_ref: str) -> None:
    if await _ref_exists(repo, f"{HEADS}{branch}"):
        raise _invalid("Já existe uma branch com esse nome neste projeto.")
    if target.exists():
        raise _invalid("O caminho da worktree já existe e não é uma worktree desta branch.")
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.parent.resolve().is_relative_to(repo.resolve()):
        raise _invalid("Caminho de worktree inválido.")
    args = (*_NO_HOOKS, GIT_WORKTREE, "add", "--no-track", "-b", branch, str(target), base_ref)
    code, _ = await _git(repo, *args)
    if code != 0:
        raise models.LocalActionError(models.INTERNAL, "O git não conseguiu criar a worktree.")


# --------------------------------------------------------------------------- verbo


async def worktree_add(_spec: AgentSpec, params: dict[str, Any]) -> models.Outcome:
    branch = params[PARAM_BRANCH]
    slug = check_branch(branch)
    project, repo = await asyncio.to_thread(resolve_project, params[PARAM_PROJECT_ID])
    entry = await asyncio.to_thread(personal_entry, repo)
    base = _base_name(entry)
    _check_checkout(repo)
    target = worktree_path(repo, slug)
    key = str(target.resolve())
    reused = (await _registered(repo)).get(key) == branch
    if not reused:
        await _create(repo, branch, target, await _base_ref(repo, base))
        if (await _registered(repo)).get(key) != branch:
            raise models.LocalActionError(models.UNVERIFIED, "Não confirmei a worktree criada.", status="unverified")
    excluded = await asyncio.to_thread(_ensure_excluded, repo)
    evidence = {
        KEY_PROJECT: project.name,
        KEY_BRANCH: branch,
        KEY_WORKTREE: slug,
        "base": base,
        "reused": reused,
        "excluded": excluded,
    }
    speech = f"{'Reaproveitei' if reused else 'Criei'} a worktree {slug} de {project.name} (sem push)."
    return models.Outcome(evidence, speech)


HANDLERS: dict[str, Callable[[AgentSpec, dict], Awaitable[models.Outcome]]] = {
    "worktree.add": worktree_add,
}
