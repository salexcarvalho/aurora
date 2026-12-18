"""Agente Orca: abrir o Orca, focar um projeto do catálogo nele, listar suas worktrees e dizer o que está rodando.

Só leitura/foco (`open`, `worktree ps`, `worktree activate`, `terminal list`): tudo passa por
`orca_host.run_orca_json` (o `orca-ide` ou o fallback seguro, argv em lista, sem shell, com timeout e
`ELECTRON_DISABLE_SANDBOX`). Falha do CLI (ausente, quebrado, timeout, Orca fechado) vira erro explícito com o
motivo na fala, nunca "nenhum projeto". O alvo de `worktree activate` é o caminho que o próprio Orca devolveu em
`worktree ps`, nunca texto vindo da fala. Criar worktree e rodar agente continuam só pelo fluxo aprovado do
Chat/Sessão -> `orca_runs.dispatch_prepared` (R2 com token de uso único); não existe verbo aqui para isso.

Nada do que o Orca devolve (caminhos, saída de terminal) vai para o log.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from app.host_local import models
from app.host_local.executors.system import resolve_project
from app.host_local.manifest import AgentSpec
from app.services import orca_exec, orca_host

logger = logging.getLogger(__name__)

_UNAVAILABLE = "unavailable"
_UNVERIFIED = "unverified"
_READY = "ready"
_NAMES_SPOKEN = 5
_PS_ARGS = ["worktree", "ps", "--limit", orca_host.PS_LIMIT]
_NOT_REGISTERED = "O projeto {name} não está registrado no Orca."
_CONSULT_FAILED = "Não consegui consultar o Orca. {why}"
_BROKEN_REASONS = frozenset({orca_host.REASON_CLI_MISSING, orca_host.REASON_CLI_BROKEN})
_TERMINALS_ARGS = ["terminal", "list", "--limit", orca_host.PS_LIMIT]


def _to_action_error(exc: orca_host.OrcaHostError) -> models.LocalActionError:
    """Traduz o erro do `orca_host` em fala honesta e estável (motivo), sem repassar stderr nem caminhos."""
    message = _CONSULT_FAILED.format(why=exc.public_message)
    logger.warning("host_local orca: consulta falhou (%s)", exc.reason)
    if exc.reason in _BROKEN_REASONS:
        return models.LocalActionError(models.HOST_UNAVAILABLE, message, status=_UNAVAILABLE)
    if exc.reason == orca_host.REASON_TIMEOUT:
        return models.LocalActionError(models.TIMEOUT, message, status="timeout")
    return models.LocalActionError(models.INTERNAL, message)


async def _orca_json(args: list[str]) -> dict:
    try:
        return await orca_host.run_orca_json(args)
    except orca_host.OrcaHostError as exc:
        raise _to_action_error(exc) from exc


def _result(payload: dict) -> dict:
    result = payload.get("result")
    return result if isinstance(result, dict) else {}


def _strict_rows(ps_json: dict) -> list[dict]:
    """Linhas do `worktree ps`; formato inesperado é erro explícito, nunca "nenhuma worktree"."""
    try:
        return orca_exec.strict_worktree_rows(ps_json)
    except orca_exec.OrcaParseError as exc:
        raise _to_action_error(
            orca_host.OrcaHostError(502, "worktree ps ilegível", reason=orca_host.REASON_BAD_OUTPUT)
        ) from exc


async def app_open(_spec: AgentSpec, _params: dict) -> models.Outcome:
    """`orca-ide open` sobe o Orca e espera o runtime; só vale como aberto se o runtime responde `ready`."""
    payload = await _orca_json(["open"])
    runtime = _result(payload).get("runtime")
    state = runtime.get("state") if isinstance(runtime, dict) else None
    if state != _READY:
        raise models.LocalActionError(
            models.UNVERIFIED, "Pedi para abrir o Orca, mas ele ainda não respondeu.", status=_UNVERIFIED
        )
    return models.Outcome({"app": "orca", "runtime": state}, "O Orca está aberto.")


async def _project_rows(path: Any) -> tuple[dict, list[dict]]:
    """Linha da worktree principal do projeto e todas as linhas do mesmo repositório no Orca."""
    rows = _strict_rows(await _orca_json(_PS_ARGS))
    main = orca_exec.find_worktree(rows, str(path))
    if main is None:
        raise models.LocalActionError(models.APP_NOT_FOUND, "")
    repo_id = main.get("repoId")
    same_repo = [row for row in rows if row.get("repoId") == repo_id and not row.get("isArchived")]
    return main, same_repo


async def _rows_or_not_registered(name: str, path: Any) -> tuple[dict, list[dict]]:
    try:
        return await _project_rows(path)
    except models.LocalActionError as exc:
        if exc.code == models.APP_NOT_FOUND:
            raise models.LocalActionError(models.APP_NOT_FOUND, _NOT_REGISTERED.format(name=name)) from exc
        raise


def _display(row: dict) -> str:
    name = row.get("displayName")
    return name if isinstance(name, str) and name else "sem nome"


async def project_open(_spec: AgentSpec, params: dict) -> models.Outcome:
    project, path = await asyncio.to_thread(resolve_project, params["project_id"])
    main, _rows = await _rows_or_not_registered(project.name, path)
    target = main.get("path")
    if not isinstance(target, str) or not target:
        raise models.LocalActionError(models.UNVERIFIED, "O Orca não informou onde está o projeto.", status=_UNVERIFIED)
    activated = _result(await _orca_json(["worktree", "activate", "--worktree", f"path:{target}"])).get("activated")
    if activated is not True:
        raise models.LocalActionError(
            models.UNVERIFIED, "Pedi ao Orca para abrir, mas ele não confirmou.", status=_UNVERIFIED
        )
    return models.Outcome({"project": project.name, "worktree": _display(main)}, f"Abri {project.name} no Orca.")


def _list_speech(name: str, names: list[str]) -> str:
    if not names:
        return f"Não há worktrees de {name} no Orca."
    shown = ", ".join(names[:_NAMES_SPOKEN])
    extra = len(names) - _NAMES_SPOKEN
    tail = f" e mais {extra}" if extra > 0 else ""
    noun = "worktree" if len(names) == 1 else "worktrees"
    return f"{name} tem {len(names)} {noun} no Orca: {shown}{tail}."


async def worktree_list(_spec: AgentSpec, params: dict) -> models.Outcome:
    project, path = await asyncio.to_thread(resolve_project, params["project_id"])
    _main, rows = await _rows_or_not_registered(project.name, path)
    names = [_display(row) for row in rows]
    return models.Outcome(
        {"project": project.name, "count": len(names), "worktrees": names[: _NAMES_SPOKEN * 4]},
        _list_speech(project.name, names),
    )


_TERMINALS_TIMEOUT = 10.0


async def _terminals_or_none() -> dict | None:
    """`terminal list` só complementa o `worktree ps`: falha aqui não derruba o status, mas fica registrada."""
    try:
        async with asyncio.timeout(_TERMINALS_TIMEOUT):
            payload = await orca_host.run_orca_json(_TERMINALS_ARGS)
        orca_exec.strict_terminal_rows(payload)  # formato inesperado conta como falha, não como "sem terminais"
        return payload
    except orca_host.OrcaHostError as exc:
        logger.warning("host_local orca: terminal list indisponível (%s)", exc.reason)
    except orca_exec.OrcaParseError:
        logger.warning("host_local orca: terminal list com formato inesperado")
    except TimeoutError:
        logger.warning("host_local orca: terminal list excedeu %ss", _TERMINALS_TIMEOUT)
    return None


async def sessions_status(_spec: AgentSpec, _params: dict) -> models.Outcome:
    """Quais worktrees têm agente ou terminal ativo, por projeto, com branch e estado. Somente leitura (R0)."""
    ps_json = await _orca_json(_PS_ARGS)
    _strict_rows(ps_json)  # formato inesperado vira erro explícito antes de qualquer "0 sessões"
    terminals = await _terminals_or_none()
    sessions = orca_exec.active_sessions(ps_json, terminals)
    truncated = orca_exec.was_truncated(ps_json)
    speech = orca_exec.session_speech(sessions, terminals_ok=terminals is not None, truncated=truncated)
    evidence = {
        "count": len(sessions),
        "sessions": sessions[: orca_exec.SESSIONS_MAX],
        "terminals_checked": terminals is not None,
        "truncated": truncated,
    }
    return models.Outcome(evidence, speech)


HANDLERS: dict[str, Callable[[AgentSpec, dict], Awaitable[models.Outcome]]] = {
    "app.open": app_open,
    "project.open": project_open,
    "worktree.list": worktree_list,
    "sessions.status": sessions_status,
}
