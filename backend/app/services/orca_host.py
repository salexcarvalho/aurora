"""Execução (subprocess) da Aurora via Orca, lado host: dispatch de worktree nova e status.

Só roda no host agent. Toda chamada usa argv em lista (sem shell) e o binário
`~/.local/bin/orca-ide` (nunca `orca` do sistema, que em Ubuntu é o leitor de tela). Se o launcher sumiu ou
quebrou, o fallback seguro é `ORCA_CLI_COMMAND` (caminho absoluto) ou o shim do próprio Orca em
`~/.config/orca/linux-orca-cli-shim/orca`; nunca o `orca` de `/usr/bin`. Falha do CLI vira `OrcaHostError`
com `reason` estável: nunca uma lista vazia.

Superfície deliberadamente pequena: `worktree create`, `worktree ps`, `terminal list`,
`terminal read` e git somente leitura. NÃO existe aqui (nem pode existir) terminal send,
worktree rm, push ou merge. O único push da Aurora é `git_push` (V5, aprovação assinada), fora do Orca.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.services import orca_exec, project_aliases
from app.services.host_launcher import orca_env

logger = logging.getLogger(__name__)

ORCA_BIN = Path.home() / ".local" / "bin" / "orca-ide"
ORCA_SHIM = Path.home() / ".config" / "orca" / "linux-orca-cli-shim" / "orca"
CLI_COMMAND_ENV = "ORCA_CLI_COMMAND"
ORCA_TIMEOUT = 60.0
GIT_TIMEOUT = 15.0
PS_LIMIT = "1000"
_STDERR_MAX = 300
# `orca` solto nestes diretórios é o leitor de tela do GNOME: nunca vira o CLI do Orca.
_SYSTEM_BIN_DIRS = frozenset(
    {"/bin", "/sbin", "/usr/bin", "/usr/sbin", "/usr/local/bin", "/usr/local/sbin", "/snap/bin"}
)
_EXIT_NOT_EXECUTABLE = 126
_EXIT_NOT_FOUND = 127

# Motivos estáveis de falha do CLI (a fala/diagnóstico traduz; nenhum carrega caminho nem stderr).
REASON_CLI_MISSING = "cli_missing"
REASON_CLI_BROKEN = "cli_broken"
REASON_TIMEOUT = "timeout"
REASON_CLI_FAILED = "cli_failed"
REASON_EXEC_FAILED = "exec_failed"
REASON_BAD_OUTPUT = "bad_output"
REASON_REFUSED = "refused"

PUBLIC_REASON: dict[str, str] = {
    REASON_CLI_MISSING: "O CLI do Orca (orca-ide) não está instalado neste host.",
    REASON_CLI_BROKEN: "O CLI do Orca (orca-ide) está quebrado: o launcher foi apagado ou não executa.",
    REASON_TIMEOUT: "O Orca não respondeu a tempo.",
    REASON_CLI_FAILED: "O CLI do Orca falhou; o Orca pode estar fechado.",
    REASON_EXEC_FAILED: "Não consegui executar o CLI do Orca.",
    REASON_BAD_OUTPUT: "O Orca devolveu uma resposta que não consegui ler.",
    REASON_REFUSED: "O Orca recusou a consulta.",
}

SOURCE_LAUNCHER = "launcher"
SOURCE_ENV = "env"
SOURCE_SHIM = "shim"
K_STATUS = "status"
K_SOURCE = "source"
K_REASON = "reason"
HEALTH_OK = "ok"
HEALTH_FALLBACK = "fallback"
HEALTH_BROKEN = "broken"


class OrcaHostError(RuntimeError):
    """Erro com status HTTP associado (mapeado pelo host agent) e `reason` estável (sem caminho nem stderr)."""

    def __init__(self, status_code: int, message: str, *, reason: str | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self._explicit_reason = reason is not None
        self.reason = reason or (REASON_CLI_MISSING if status_code == 503 else REASON_CLI_FAILED)

    @property
    def public_message(self) -> str:
        """Frase estável do motivo: nunca carrega caminho nem stderr (serve a fala e o diagnóstico)."""
        return PUBLIC_REASON.get(self.reason, PUBLIC_REASON[REASON_CLI_FAILED])

    @property
    def http_detail(self) -> str:
        """Texto das rotas do host agent: falha do CLI (com `reason`) vira a frase estável; erro de
        validação/catálogo/404, que o próprio host escreve sem caminho, mantém a mensagem original."""
        return self.public_message if self._explicit_reason else str(self)


@dataclass(frozen=True)
class CliChoice:
    path: str
    source: str


def _usable(path: Path) -> bool:
    return path.is_file() and os.access(path, os.X_OK)


def _env_cli() -> Path | None:
    """`ORCA_CLI_COMMAND`: caminho absoluto de executável que não resolve para um diretório de binários do sistema."""
    raw = os.environ.get(CLI_COMMAND_ENV, "").strip()
    if not raw:
        return None
    path = Path(raw).expanduser()
    if not path.is_absolute() or not _usable(path):
        return None
    if str(path.parent) in _SYSTEM_BIN_DIRS or str(path.resolve().parent) in _SYSTEM_BIN_DIRS:
        return None
    return path


def _launcher_problem() -> tuple[str, str]:
    if ORCA_BIN.is_symlink() and not ORCA_BIN.exists():
        return REASON_CLI_BROKEN, "orca-ide é um link quebrado (aponta para algo que não existe)."
    if not ORCA_BIN.exists():
        return REASON_CLI_MISSING, "orca-ide não encontrado no diretório de binários do usuário."
    return REASON_CLI_BROKEN, "orca-ide não é um executável utilizável."


def resolve_cli() -> CliChoice:
    """Launcher `orca-ide`; senão `ORCA_CLI_COMMAND`; senão o shim do Orca. 503 se nenhum serve."""
    if _usable(ORCA_BIN):
        return CliChoice(str(ORCA_BIN), SOURCE_LAUNCHER)
    env_cli = _env_cli()
    if env_cli is not None:
        return CliChoice(str(env_cli), SOURCE_ENV)
    if _usable(ORCA_SHIM):
        return CliChoice(str(ORCA_SHIM), SOURCE_SHIM)
    reason, message = _launcher_problem()
    raise OrcaHostError(503, f"{message} Sem {CLI_COMMAND_ENV} nem shim utilizável.", reason=reason)


def orca_binary() -> str:
    """Caminho do CLI do Orca (launcher ou fallback) ou 503 se nenhum está utilizável."""
    return resolve_cli().path


def cli_health() -> dict[str, str | None]:
    """Saúde do CLI sem subprocesso e sem caminhos (vai no `/host/health`): ok | fallback | broken."""
    try:
        choice = resolve_cli()
    except OrcaHostError as exc:
        return {K_STATUS: HEALTH_BROKEN, K_SOURCE: None, K_REASON: f"orca cli quebrado: {exc.public_message}"}
    if choice.source == SOURCE_LAUNCHER:
        return {K_STATUS: HEALTH_OK, K_SOURCE: choice.source, K_REASON: None}
    return {
        K_STATUS: HEALTH_FALLBACK,
        K_SOURCE: choice.source,
        K_REASON: f"launcher orca-ide indisponível; usando {choice.source}.",
    }


async def _exec(argv: list[str], *, timeout: float, env: dict[str, str] | None = None, cwd: str | None = None):
    proc = None
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            cwd=cwd,
            env=env,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except (TimeoutError, asyncio.TimeoutError):
        if proc is not None and proc.returncode is None:
            proc.kill()
            await proc.wait()
        raise OrcaHostError(502, f"{Path(argv[0]).name} excedeu {int(timeout)}s.", reason=REASON_TIMEOUT) from None
    except OSError as exc:
        reason = REASON_CLI_BROKEN if isinstance(exc, (FileNotFoundError, PermissionError)) else REASON_EXEC_FAILED
        raise OrcaHostError(
            503, f"Falha ao executar {Path(argv[0]).name} ({type(exc).__name__}).", reason=reason
        ) from exc
    return proc.returncode or 0, stdout.decode("utf-8", errors="replace"), stderr.decode("utf-8", errors="replace")


async def run_orca_json(args: list[str]) -> dict:
    """`orca-ide <args> --json` -> dict. 502 em saída != 0 ou JSON inválido."""
    code, out, err = await _exec([orca_binary(), *args, "--json"], timeout=ORCA_TIMEOUT, env=orca_env())
    if code != 0:
        logger.warning("orca_host: orca-ide %s falhou (código %s)", args[:2], code)
        reason = REASON_CLI_BROKEN if code in (_EXIT_NOT_EXECUTABLE, _EXIT_NOT_FOUND) else REASON_CLI_FAILED
        raise OrcaHostError(
            502, f"orca-ide {' '.join(args[:2])} falhou: {err.strip()[:_STDERR_MAX] or code}", reason=reason
        )
    try:
        payload = json.loads(out)
    except ValueError as exc:
        raise OrcaHostError(
            502, f"orca-ide {' '.join(args[:2])} devolveu JSON inválido.", reason=REASON_BAD_OUTPUT
        ) from exc
    if not isinstance(payload, dict):
        raise OrcaHostError(502, "orca-ide devolveu resposta inesperada.", reason=REASON_BAD_OUTPUT)
    if payload.get("ok") is False:
        raise OrcaHostError(502, f"orca-ide {' '.join(args[:2])} recusou a operação.", reason=REASON_REFUSED)
    return payload


async def _git(cwd: str, *args: str) -> str | None:
    """Saída de `git -C <cwd> ...` ou None em qualquer falha (somente leitura)."""
    try:
        code, out, _ = await _exec(["git", "-C", cwd, *args], timeout=GIT_TIMEOUT)
    except OrcaHostError:
        return None
    return out if code == 0 else None


def create_argv(payload: dict) -> list[str]:
    """argv do `worktree create` (sempre worktree nova; agente claude em terminal)."""
    return [
        "worktree",
        "create",
        "--repo",
        f"path:{payload['repo_path']}",
        "--name",
        payload["name"],
        "--base-branch",
        payload["base_branch"],
        "--branch",
        payload["branch"],
        "--agent",
        "claude",
        "--model",
        payload["model"],
        "--effort",
        payload["effort"],
        "--surface",
        "terminal",
        "--prompt",
        payload["prompt"],
    ]


def _catalog() -> list:
    try:
        return project_aliases.load_catalog()
    except (OSError, project_aliases.ProjectCatalogFileError) as exc:
        raise OrcaHostError(503, f"Catálogo de projetos indisponível ({type(exc).__name__}).") from exc


async def dispatch(payload: dict, projects: list | None = None) -> dict:
    """Cria worktree nova com agente claude. Valida tudo antes de tocar no Orca."""
    catalog = projects if projects is not None else _catalog()
    issues = orca_exec.validate_dispatch(payload, catalog)
    if issues:
        raise OrcaHostError(orca_exec.issues_status(issues), orca_exec.issues_message(issues))
    ps = await run_orca_json(["worktree", "ps", "--limit", PS_LIMIT])
    if orca_exec.find_duplicate(orca_exec.worktree_rows(ps), name=payload["name"], branch=payload["branch"]):
        raise OrcaHostError(409, "Já existe worktree com esse nome ou branch.")
    created = await run_orca_json(create_argv(payload))
    parsed = orca_exec.parse_create_result(created)
    logger.info("orca_host: worktree criada (branch %s)", payload["branch"])
    return {
        "ok": True,
        "worktree_path": parsed["worktree_path"],
        "branch": payload["branch"],
        "name": payload["name"],
        "terminal_handle": parsed["terminal_handle"],
    }


def _repo_folder(repo: str) -> str:
    """Nome da pasta do `repo` do Orca (que pode vir como caminho): `a/b/obraia` -> `obraia`."""
    return os.path.basename(repo.replace("\\", "/").rstrip("/")) or repo


def _by_direct_key(wanted: str, projects: list):
    for project in projects:
        keys = {project_aliases.normalize(v) for v in (project.id, project.name, project.orca_repo) if v}
        if wanted in keys:
            return project
    return None


def _by_alias(wanted: str, projects: list):
    """Projeto cujo alias casa com o nome do repo; alias que casa com mais de um projeto não resolve."""
    found = [
        project
        for project in projects
        if wanted in {project_aliases.normalize(alias) for alias in (getattr(project, "aliases", None) or [])}
    ]
    return found[0] if len(found) == 1 else None


def _by_worktree_path(row: dict, worktrees: Mapping[str, Any] | None):
    if not worktrees:
        return None
    key = row.get(orca_exec.K_PATH_KEY) or orca_exec.path_key(row.get("path"), resolve=True)
    return worktrees.get(key) if isinstance(key, str) else None


def project_for_row(row: dict, projects: list, worktrees: Mapping[str, Any] | None = None):
    """Projeto de uma linha do Orca (`worktree ps`), por três chaves, nesta ordem.

    1. `repo` contra `orca_repo`/`id`/`name`; 2. pasta do `repo` contra `aliases` (só se um único projeto casar);
    3. caminho da worktree contra `worktrees` (`orca_exec.path_key` -> projeto, vindo de `project_worktrees`).
    """
    repo = row.get("repo")
    if isinstance(repo, str) and repo:
        found = _by_direct_key(project_aliases.normalize(repo), projects)
        if found is None:
            folder = project_aliases.normalize(_repo_folder(repo))
            found = _by_direct_key(folder, projects) or _by_alias(folder, projects)
        if found is not None:
            return found
    return _by_worktree_path(row, worktrees)


async def _commits_ahead(worktree_path: str, default_branch: str | None) -> tuple[str, int | None]:
    candidates = [default_branch, f"origin/{default_branch}" if default_branch else None, "origin/HEAD"]
    for base in candidates:
        if not base:
            continue
        out = await _git(worktree_path, "rev-list", "--count", f"{base}..HEAD")
        if out and out.strip().isdigit():
            return base, int(out.strip())
    return default_branch or "origin/HEAD", None


async def _terminal_tail(worktree_path: str) -> tuple[str | None, list[str]]:
    try:
        listing = await run_orca_json(["terminal", "list", "--limit", PS_LIMIT])
        handle = orca_exec.terminal_handle_for(listing, worktree_path)
        if not handle:
            return None, []
        read = await run_orca_json(["terminal", "read", "--terminal", handle, "--limit", str(orca_exec.TAIL_LINES)])
    except OrcaHostError as exc:
        logger.warning("orca_host: leitura do terminal indisponível (%s)", exc.status_code)
        return None, []
    return handle, orca_exec.terminal_tail(read)


async def status(worktree_path: str, projects: list | None = None) -> dict:
    """Estado somente leitura de uma worktree conhecida pelo Orca (404 se ausente)."""
    ps = await run_orca_json(["worktree", "ps", "--limit", PS_LIMIT])
    row = orca_exec.find_worktree(orca_exec.worktree_rows(ps), worktree_path)
    if row is None:
        raise OrcaHostError(404, "Worktree não encontrada no Orca.")
    path = str(row.get("path") or worktree_path)
    try:
        catalog = projects if projects is not None else project_aliases.load_catalog()
    except (OSError, project_aliases.ProjectCatalogFileError):
        catalog = []
    project = project_for_row(row, catalog)
    base, ahead = await _commits_ahead(path, getattr(project, "default_branch", None))
    porcelain = await _git(path, "status", "--porcelain")
    dirty_count, dirty_files = orca_exec.parse_dirty(porcelain or "")
    handle, tail = await _terminal_tail(path)
    agent_state = orca_exec.agent_state_of(row)
    return {
        "worktree_path": path,
        "branch": orca_exec.short_branch(row.get("branch")),
        "base_branch": base,
        "ahead": ahead,
        "dirty_count": dirty_count,
        "dirty_files": dirty_files,
        "tail": tail,
        "state": orca_exec.infer_state(tail, agent_state),
        "agent_state": agent_state,
        "terminal_handle": handle,
        "pr_url": orca_exec.pr_url_of(row),
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }
