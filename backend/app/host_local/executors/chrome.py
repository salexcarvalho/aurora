"""Agente Chrome (F1): abrir o Chrome normal e abrir URL nele. Sem CDP, sem leitura de abas."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from app.host_local import models
from app.host_local.executors import launch
from app.host_local.manifest import AgentSpec

_CHROME = "chrome.exe"


async def app_open(_spec: AgentSpec, _params: dict) -> models.Outcome:
    pid = await launch.start_process(_CHROME)
    return models.Outcome({"pid": pid}, "Abri o Chrome.")


async def url_open(_spec: AgentSpec, params: dict) -> models.Outcome:
    url, host = launch.safe_url(params["url"])
    pid = await launch.start_process(_CHROME, [url])
    # Fala e evidência só com o host: path e query podem carregar dado sensível (RF-22).
    return models.Outcome({"host": host, "pid": pid}, f"Abri {host} no Chrome.")


HANDLERS: dict[str, Callable[[AgentSpec, dict], Awaitable[models.Outcome]]] = {
    "app.open": app_open,
    "url.open": url_open,
}
