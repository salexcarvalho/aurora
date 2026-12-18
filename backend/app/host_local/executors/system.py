"""Agente Sistema: abrir aplicativo permitido e abrir a pasta de um projeto do catálogo."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import PureWindowsPath
from typing import Any

from app.host_local import models
from app.host_local.executors import launch
from app.host_local.manifest import AgentSpec
from app.services import desktop_host, injection_guard, project_catalog

_EXPLORER = "explorer.exe"
_POWERSHELL = "powershell.exe"
_SCREEN_TEXT_MAX_CHARS = 2000
_CLOSE_WAIT_MS = 3000
# Saídas do script de fechamento (uma palavra por desfecho).
_CLOSED, _NOT_RUNNING, _MANY_WINDOWS, _STILL_OPEN = "closed", "not_running", "many_windows", "still_open"


def resolve_project(project_id: str) -> tuple[project_catalog.LocalProject, Any]:
    """Resolve o ID do catálogo no host (cai fora se o projeto está fora de DESKTOP_ALLOWED_ROOTS)."""
    try:
        return project_catalog.resolve_project(project_id)
    except project_catalog.ProjectCatalogError as exc:
        raise models.LocalActionError(models.INVALID_PARAMS, str(exc)) from exc


async def app_open(spec: AgentSpec, params: dict) -> models.Outcome:
    name = params["app"]
    executable = spec.launch_targets.get(name)
    if not executable:
        raise models.LocalActionError(models.INVALID_PARAMS, "Aplicativo fora da lista permitida.")
    pid = await launch.start_process(executable)
    return models.Outcome({"app": name, "pid": pid}, f"Abri {name}.")


async def folder_open(_spec: AgentSpec, params: dict) -> models.Outcome:
    project, path = await asyncio.to_thread(resolve_project, params["project_id"])
    windows_path = desktop_host.windows_path_for(path)
    if not windows_path:
        raise models.LocalActionError(
            models.HOST_UNAVAILABLE,
            "Abrir pasta exige o host agent no WSL2 com o Explorer do Windows.",
            status="unavailable",
        )
    pid = await launch.start_process(_EXPLORER, [f'"{windows_path}"'])
    return models.Outcome({"folder": project.name, "pid": pid}, f"Abri a pasta {project.name}.")


def _close_script(process_name: str) -> str:
    """Fecha com `CloseMainWindow` (nunca `Stop-Process`/`taskkill`) só se há exatamente uma janela do app."""
    name = desktop_host._ps_quote(process_name)
    return (
        f"$p=@(Get-Process -Name '{name}' -ErrorAction SilentlyContinue"
        " | Where-Object { $_.MainWindowHandle -ne 0 });"
        f"if($p.Count -eq 0){{'{_NOT_RUNNING}'}}"
        f"elseif($p.Count -gt 1){{'{_MANY_WINDOWS}'}}"
        f"elseif(-not $p[0].CloseMainWindow()){{'{_STILL_OPEN}'}}"
        f"elseif($p[0].WaitForExit({_CLOSE_WAIT_MS})){{'{_CLOSED}'}}"
        f"else{{'{_STILL_OPEN}'}}"
    )


# desfecho do script -> (código, mensagem, status) do `LocalActionError`
_CLOSE_FAILURES: dict[str, tuple[str, str, models.Status]] = {
    _NOT_RUNNING: (models.APP_NOT_FOUND, "Esse aplicativo não está aberto.", "error"),
    _MANY_WINDOWS: (
        models.INVALID_PARAMS,
        "Há mais de uma janela desse aplicativo aberta; feche você mesmo para não perder dados.",
        "error",
    ),
    _STILL_OPEN: (
        models.UNVERIFIED,
        "Pedi para fechar, mas o aplicativo continua aberto (talvez esteja perguntando se salva).",
        "unverified",
    ),
}


async def app_close(spec: AgentSpec, params: dict) -> models.Outcome:
    name = params["app"]
    executable = spec.launch_targets.get(name)
    if not executable:
        raise models.LocalActionError(models.INVALID_PARAMS, "Aplicativo fora da lista permitida.")
    launch.ensure_powershell()
    script = _close_script(PureWindowsPath(executable).stem)
    try:
        code, out, _err = await desktop_host._run_host_command(
            _POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", script
        )
    except desktop_host.DesktopHostError as exc:
        raise models.LocalActionError(models.TIMEOUT, "O Windows não respondeu a tempo.", status="timeout") from exc
    outcome = out.strip()
    if code != 0 or outcome not in {_CLOSED, *_CLOSE_FAILURES}:
        raise models.LocalActionError(models.INTERNAL, "Não consegui fechar o aplicativo.")
    if outcome in _CLOSE_FAILURES:
        failure_code, message, failure_status = _CLOSE_FAILURES[outcome]
        raise models.LocalActionError(failure_code, message, status=failure_status)
    return models.Outcome({"app": name, "closed": True}, f"Fechei {name}.")


async def screen_read(_spec: AgentSpec, _params: dict) -> models.Outcome:
    """Captura + OCR locais (já existentes). O texto volta como evidência não confiável, nunca em log."""
    try:
        data = await desktop_host.read_screen_text()
    except desktop_host.DesktopHostError as exc:
        raise models.LocalActionError(models.HOST_UNAVAILABLE, str(exc), status="unavailable") from exc
    text = injection_guard.redact_secrets(str(data.get("extracted_text") or ""))
    return models.Outcome(
        {"chars": len(text), "text": text[:_SCREEN_TEXT_MAX_CHARS]}, f"Li a tela: {len(text)} caracteres de texto."
    )


HANDLERS: dict[str, Callable[[AgentSpec, dict], Awaitable[models.Outcome]]] = {
    "app.open": app_open,
    "folder.open": folder_open,
    "app.close": app_close,
    "screen.read": screen_read,
}
