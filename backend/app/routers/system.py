"""System stats endpoint — proxied from host agent when available, fallback to container."""

from __future__ import annotations

import os
import time

import httpx
import psutil
from fastapi import APIRouter, Depends

from app.services.auth import require_permission

router = APIRouter(tags=["system"])

_PERM = Depends(require_permission("agents.*"))


def _local_stats() -> dict:
    cpu = psutil.cpu_percent(interval=0.2)
    mem = psutil.virtual_memory()
    disk = psutil.disk_usage("/")
    return {
        "source": "container",
        "cpu_percent": round(cpu, 1),
        "ram_used_gb": round(mem.used / 1024**3, 1),
        "ram_total_gb": round(mem.total / 1024**3, 1),
        "ram_percent": round(mem.percent, 1),
        "disk_used_gb": round(disk.used / 1024**3, 0),
        "disk_total_gb": round(disk.total / 1024**3, 0),
        "disk_percent": round(disk.percent, 1),
        "uptime_seconds": int(time.time() - psutil.boot_time()),
    }


@router.get("/system/stats")
async def system_stats(_: None = _PERM) -> dict:
    agent_url = os.environ.get("DESKTOP_HOST_AGENT_URL", "").strip()
    agent_token = os.environ.get("DESKTOP_HOST_AGENT_TOKEN", "").strip()

    if agent_url and agent_token:
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                r = await client.get(
                    f"{agent_url}/host/system-stats",
                    headers={"X-Host-Agent-Token": agent_token},
                )
            if r.status_code == 200:
                data = r.json()
                data["source"] = "host"
                return data
        except Exception:  # noqa: BLE001
            pass

    return _local_stats()
