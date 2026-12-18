"""Agente Teams (F1): abrir o app e abrir o link de uma reunião. Nunca clica em Entrar."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

from app.host_local import models
from app.host_local.executors import launch
from app.host_local.manifest import AgentSpec

_HANDOFF = "accepted"
_ALLOWED_HOSTS = ("teams.microsoft.com", "teams.live.com")
_ALLOWED_PATHS = ("/l/meetup-join/", "/meet/", "/l/meeting/")


def meeting_url(raw: str) -> tuple[str, str]:
    """Só https em host do Teams e caminho de reunião; devolve (url, host)."""
    url, host = launch.safe_url(raw)
    parts = urlsplit(url)
    host_ok = host in _ALLOWED_HOSTS or host.endswith(tuple(f".{item}" for item in _ALLOWED_HOSTS))
    if parts.scheme != "https" or not host_ok or not parts.path.startswith(_ALLOWED_PATHS):
        raise models.LocalActionError(models.INVALID_PARAMS, "O link não é de uma reunião do Teams.")
    return url, host


async def app_open(spec: AgentSpec, _params: dict) -> models.Outcome:
    await launch.start_process(spec.app.protocol or "msteams:")
    return models.Outcome({"handoff": _HANDOFF}, "Abri o Teams.")


async def meeting_join(_spec: AgentSpec, params: dict) -> models.Outcome:
    url, host = meeting_url(params["url"])
    await launch.start_process(url)
    return models.Outcome({"host": host, "handoff": _HANDOFF}, "Abri o link da reunião. Falta você entrar.")


HANDLERS: dict[str, Callable[[AgentSpec, dict], Awaitable[models.Outcome]]] = {
    "app.open": app_open,
    "meeting.join": meeting_join,
}
