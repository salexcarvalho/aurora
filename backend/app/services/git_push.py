"""Push de branch aprovado (V5), lado host: roda o `git push` e só ele.

Só roda no host agent, atrás de `require_approval("git-push")` (token estático + aprovação
assinada: ação, TTL de 5 min, nonce de uso único e hash amarrado a worktree, branch e SHA).
Mesmo assim as regras duras são reverificadas aqui, no executor, porque a aprovação só diz "o
Usuário quis isto"; quem garante que isto é seguro é o código:

- flag `AURORA_GIT_PUSH_ENABLED` ligada;
- branch `aurora/*` (nunca main/master/padrão), sem refspec, sem force/delete/mirror/tags;
- remote fixo `origin`;
- projeto do catálogo, não restrito, e caminho = projeto cadastrado ou worktree do Orca dele;
- a branch existe local e `HEAD` == SHA aprovado (commit novo depois da aprovação = recusa);
- a URL de push de `origin` (`git remote get-url --push`) é GitHub limpo, sem credencial embutida, sem
  `url.*.insteadOf`/`pushInsteadOf` e igual ao remote do catálogo; o push vai para essa URL, não para o nome;
- o que sobe é o commit aprovado, não a ponta da branch: `<sha>:refs/heads/<branch>` (sem janela TOCTOU);
- ambiente do git blindado contra config do repositório (hooks, sshCommand, followTags, protocolos ext/file);
- argv em lista, sem shell: `git -C <path> push --no-verify <url> <sha>:refs/heads/<branch>`.

`credential.helper` NÃO é sobrescrito: o push por HTTPS depende do helper global do dono. O config de escopo
local/worktree (inclusive arquivos incluídos) só pode ter chaves da allowlist de `git_push_rules`; qualquer outra
(credential.*, core.askPass, http.*, include*, fsmonitor, remote.<outro>.*...) recusa o push.

A saída do git é dado não confiável: sai sem caracteres de controle, sem credenciais em URL,
com segredos conhecidos redigidos e truncada.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Iterable
from typing import Any

from app.services import git_push_rules as rules
from app.services import orca_exec, orca_host, project_aliases

logger = logging.getLogger(__name__)

GIT_TIMEOUT = 15.0
PUSH_TIMEOUT = 90.0
STATUS_NOT_FOUND = 404
STATUS_CONFLICT = 409
STATUS_BAD_GATEWAY = 502
STATUS_UNAVAILABLE = 503

# Config forçada por ambiente (vence a do repositório e a do usuário). `credential.helper` fica de fora de propósito.
_FORCED_CONFIG: tuple[tuple[str, str], ...] = (
    ("core.hooksPath", "/dev/null"),
    ("push.followTags", "false"),
    ("core.sshCommand", "ssh"),
    ("protocol.ext.allow", "never"),
    ("protocol.file.allow", "never"),
    ("core.askPass", ""),  # sem programa de senha vindo do repo
    ("http.proxy", ""),  # vazio = sem proxy
    ("http.sslVerify", "true"),
    ("http.extraHeader", ""),  # vazio zera a lista de cabeçalhos extras de escopos anteriores
    ("core.fsmonitor", "false"),
)

# Variáveis que desviariam o `-C` para outro repositório; o git herda o resto do ambiente do host.
_GIT_REDIRECT_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_NAMESPACE")


def push_argv(worktree_path: str, branch: str, sha: str, url: str) -> list[str]:
    """argv fixo do push: o commit exato para a URL validada. Sem force, sem tags, sem shell."""
    return ["git", "-C", worktree_path, "push", "--no-verify", url, f"{sha}:refs/heads/{branch}"]


def git_env() -> dict[str, str]:
    """Ambiente do git: sem prompt, sem redirecionamento de repositório e sem config de repo não confiável."""
    env = {key: value for key, value in os.environ.items() if key not in _GIT_REDIRECT_VARS}
    env.update({"GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_COUNT": str(len(_FORCED_CONFIG))})
    for index, (key, value) in enumerate(_FORCED_CONFIG):
        env[f"GIT_CONFIG_KEY_{index}"] = key
        env[f"GIT_CONFIG_VALUE_{index}"] = value
    return env


async def _exec(argv: list[str], *, timeout: float, env: dict[str, str]) -> tuple[int, str, str]:
    proc = None
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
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
        raise rules.PushRuleError(STATUS_BAD_GATEWAY, f"git excedeu {int(timeout)}s.") from None
    except OSError as exc:
        raise rules.PushRuleError(STATUS_UNAVAILABLE, f"Falha ao executar git ({type(exc).__name__}).") from exc
    return proc.returncode or 0, stdout.decode("utf-8", errors="replace"), stderr.decode("utf-8", errors="replace")


async def _commit_of(worktree_path: str, ref: str) -> str | None:
    """SHA do commit de `ref` (somente leitura) ou None se não existe."""
    argv = ["git", "-C", worktree_path, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"]
    code, out, _ = await _exec(argv, timeout=GIT_TIMEOUT, env=git_env())
    value = out.strip()
    return value if code == 0 and rules.is_sha(value) else None


async def _commits_ahead(worktree_path: str, sha: str, default_branch: str | None) -> int | None:
    if not default_branch:
        return None
    argv = ["git", "-C", worktree_path, "rev-list", "--count", f"origin/{default_branch}..{sha}"]
    code, out, _ = await _exec(argv, timeout=GIT_TIMEOUT, env=git_env())
    text = out.strip()
    return int(text) if code == 0 and text.isdigit() else None


def _load_catalog(projects: Iterable[Any] | None) -> list[Any]:
    if projects is not None:
        return list(projects)
    try:
        return list(project_aliases.load_catalog())
    except (OSError, project_aliases.ProjectCatalogFileError) as exc:
        message = f"Catálogo de projetos indisponível ({type(exc).__name__})."
        raise rules.PushRuleError(STATUS_UNAVAILABLE, message) from exc


async def _resolve_project(worktree_path: str, catalog: list[Any]) -> Any | None:
    """Projeto dono do caminho: o próprio projeto cadastrado ou a worktree do Orca que aponta para ele."""
    project = orca_exec.find_project(worktree_path, catalog)
    if project is not None:
        return project
    try:
        listing = await orca_host.run_orca_json(["worktree", "ps", "--limit", orca_host.PS_LIMIT])
    except orca_host.OrcaHostError as exc:
        raise rules.PushRuleError(exc.status_code, "Orca indisponível: não foi possível confirmar a worktree.") from exc
    row = orca_exec.find_worktree(orca_exec.worktree_rows(listing), worktree_path)
    return orca_host.project_for_row(row, catalog) if row else None


async def _reject_unsafe_local_config(worktree_path: str) -> None:
    """Allowlist de config: lê todas as chaves com escopo e nega as não confiáveis fora da lista (ver rules)."""
    argv = ["git", "-C", worktree_path, "config", "--show-scope", "--list", "-z"]
    code, out, _ = await _exec(argv, timeout=GIT_TIMEOUT, env=git_env())
    if code != 0:
        raise rules.PushRuleError(STATUS_BAD_GATEWAY, "Não foi possível ler a config do git.")
    rules.check_config_entries(rules.parse_config_list(out))


async def _trusted_push_url(worktree_path: str, project: Any) -> str:
    """URL de push de `origin` já validada (GitHub limpo, igual ao catálogo, sem reescrita por config)."""
    await _reject_unsafe_local_config(worktree_path)
    argv = ["git", "-C", worktree_path, "remote", "get-url", "--push", rules.REMOTE]
    code, out, _ = await _exec(argv, timeout=GIT_TIMEOUT, env=git_env())
    if code != 0:
        raise rules.PushRuleError(STATUS_NOT_FOUND, "Remote origin sem URL de push.")
    return rules.check_push_url(out, project)


async def _inspect(worktree_path: str, branch: str, projects: Iterable[Any] | None) -> tuple[Any, str, str]:
    """Todas as regras que não dependem do SHA aprovado. Devolve (projeto, SHA atual da branch, URL de push)."""
    if not rules.push_enabled():
        raise rules.PushRuleError(rules.STATUS_FORBIDDEN, f"Push desligado ({rules.FLAG_ENV}=false).")
    project = await _resolve_project(worktree_path, _load_catalog(projects))
    rules.check_project(project, branch)
    branch_sha = await _commit_of(worktree_path, f"refs/heads/{branch}")
    if branch_sha is None:
        raise rules.PushRuleError(STATUS_NOT_FOUND, "A branch não existe localmente na worktree.")
    if await _commit_of(worktree_path, "HEAD") != branch_sha:
        raise rules.PushRuleError(STATUS_CONFLICT, "HEAD da worktree não está na ponta da branch.")
    return project, branch_sha, await _trusted_push_url(worktree_path, project)


async def preview(worktree_path: str, branch: str, projects: Iterable[Any] | None = None) -> dict:
    """Somente leitura: valida as regras e devolve o SHA que a aprovação deve cobrir."""
    rules.check_request(worktree_path, branch)
    project, sha, _ = await _inspect(worktree_path, branch, projects)
    ahead = await _commits_ahead(worktree_path, sha, getattr(project, "default_branch", None))
    return {"worktree_path": worktree_path, "branch": branch, "sha": sha, "remote": rules.REMOTE, "ahead": ahead}


async def execute(worktree_path: str, branch: str, sha: str, projects: Iterable[Any] | None = None) -> dict:
    """Roda o push aprovado. `ok=False` (HTTP 200) quando o git recusa; erro de regra levanta `PushRuleError`."""
    rules.check_request(worktree_path, branch, sha)
    _, current, url = await _inspect(worktree_path, branch, projects)
    if current != sha:
        raise rules.PushRuleError(STATUS_CONFLICT, "A branch mudou depois da aprovação (SHA diferente).")
    code, out, err = await _exec(push_argv(worktree_path, branch, sha, url), timeout=PUSH_TIMEOUT, env=git_env())
    logger.info("git_push: branch %s terminou com código %s", branch, code)
    output = rules.clean_output("\n".join(part for part in (out, err) if part.strip()))
    return {
        "ok": code == 0,
        "exit_code": code,
        "branch": branch,
        "sha": sha,
        "remote": rules.REMOTE,
        "output": output,
        "untrusted": True,
    }
