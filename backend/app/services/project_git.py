"""Status git dos projetos do catálogo.

Caminho local existente no processo -> `project_catalog.git_status` direto.
Caso contrário (backend em container) -> host agent `POST /host/projects/git-status`
(corpo `{"paths": [...]}`, retorno `{"items": {path: status}}`). Falhas viram
erro por projeto; nunca propagam exceção.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
from pathlib import Path

import httpx

from app.services import project_catalog

logger = logging.getLogger(__name__)

HOST_AGENT_PATH = "/host/projects/git-status"
HOST_AGENT_TIMEOUT = 20.0
LOCAL_UNAVAILABLE = "Caminho não existe neste processo e o host agent não está configurado."


def _is_local(path: str) -> bool:
    return shutil.which("git") is not None and Path(path).is_dir()


async def _via_host_agent(paths: list[str]) -> tuple[dict[str, dict], str | None]:
    base = os.environ.get("DESKTOP_HOST_AGENT_URL", "").strip()
    if not base:
        return {}, LOCAL_UNAVAILABLE
    headers = {"X-Host-Agent-Token": os.environ.get("DESKTOP_HOST_AGENT_TOKEN", "").strip()}
    try:
        async with httpx.AsyncClient(timeout=HOST_AGENT_TIMEOUT) as client:
            response = await client.post(base.rstrip("/") + HOST_AGENT_PATH, json={"paths": paths}, headers=headers)
        if response.status_code != 200:
            return {}, f"Host agent respondeu HTTP {response.status_code}."
        items = response.json().get("items")
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("Host agent indisponível para git-status: %s", exc.__class__.__name__)
        return {}, f"Host agent inacessível ({exc.__class__.__name__})."
    return (items if isinstance(items, dict) else {}), None


def _split_item(item: object) -> tuple[dict | None, str | None]:
    if not isinstance(item, dict):
        return None, "Host agent não retornou status para o caminho."
    if item.get("error"):
        return None, str(item["error"])
    return item, None


async def collect_git_status(paths: list[str]) -> dict[str, tuple[dict | None, str | None]]:
    """Mapeia cada caminho para (status, erro). Exatamente um dos dois é None."""
    unique = list(dict.fromkeys(paths))
    result: dict[str, tuple[dict | None, str | None]] = {}
    remote: list[str] = []
    for path in unique:
        if _is_local(path):
            result[path] = (await asyncio.to_thread(project_catalog.git_status, Path(path)), None)
        else:
            remote.append(path)
    if remote:
        items, error = await _via_host_agent(remote)
        for path in remote:
            result[path] = (None, error) if error else _split_item(items.get(path))
    return result
