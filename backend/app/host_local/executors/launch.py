"""Lançamento no Windows via `powershell.exe Start-Process` (argv fixo, sem shell).

Reusa os helpers de `desktop_host`: `_run_host_command` (timeout e kill), `_ps_quote` e
`_validated_work_dir`/catálogo de projetos. Nada aqui aceita binário ou flag vindos do usuário.
"""

from __future__ import annotations

import logging
import re
import shutil
from urllib.parse import urlsplit

from app.host_local import models
from app.services import browser_automation, desktop_host

logger = logging.getLogger(__name__)

_POWERSHELL = "powershell.exe"
_URL_FORBIDDEN_RE = re.compile(r"""[\s"'`<>\\^|{}]""")
_URL_MAX_CHARS = 2000


def ensure_powershell() -> None:
    if not shutil.which(_POWERSHELL):
        raise models.LocalActionError(
            models.HOST_UNAVAILABLE,
            "powershell.exe indisponível: o agente precisa do host agent rodando no WSL2.",
            status="unavailable",
        )


def safe_url(raw: str) -> tuple[str, str]:
    """Valida http/https e rejeita caracteres que quebrariam a linha de comando. Devolve (url, host)."""
    try:
        url = browser_automation.validate_web_url(raw)
    except browser_automation.BrowserAutomationError as exc:
        raise models.LocalActionError(models.INVALID_PARAMS, str(exc)) from exc
    if len(url) > _URL_MAX_CHARS or _URL_FORBIDDEN_RE.search(url):
        raise models.LocalActionError(models.INVALID_PARAMS, "URL com caracteres não permitidos.")
    host = urlsplit(url).hostname
    if not host:
        raise models.LocalActionError(models.INVALID_PARAMS, "URL sem host.")
    return url, host


async def start_process(target: str, args: list[str] | None = None) -> int | None:
    """`Start-Process '<target>' [-ArgumentList '<args>'] -PassThru`; devolve o PID (ou None)."""
    ensure_powershell()
    command = f"Start-Process '{desktop_host._ps_quote(target)}'"
    if args:
        joined = " ".join(args)
        command += f" -ArgumentList '{desktop_host._ps_quote(joined)}'"
    command += " -PassThru | ForEach-Object { $_.Id }"
    try:
        code, out, err = await desktop_host._run_host_command(
            _POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", command
        )
    except desktop_host.DesktopHostError as exc:
        raise models.LocalActionError(models.TIMEOUT, "O Windows não respondeu a tempo.", status="timeout") from exc
    if code != 0:
        logger.warning("host_local: Start-Process falhou (código %s): %s", code, err[:200])
        raise models.LocalActionError(models.APP_NOT_FOUND, "Não consegui abrir o aplicativo no Windows.")
    return int(out) if out.isdigit() else None
