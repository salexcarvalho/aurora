"""Flags e disponibilidade dos agentes locais (RF-03, RF-23)."""

from __future__ import annotations

import os
import shutil
import time
from dataclasses import dataclass

from app.host_local.manifest import AgentSpec, AvailabilityCheck, LoadedManifest
from app.services import orca_host

MASTER_FLAG = "LOCAL_AGENTS_ENABLED"
AVAILABILITY_TTL_SECONDS = 30.0
_POWERSHELL = "powershell.exe"

_cache: dict[str, tuple[float, Availability]] = {}


@dataclass(frozen=True)
class Availability:
    status: str  # available | unavailable
    reason: str | None = None


def _flag(name: str) -> bool:
    return os.environ.get(name, "false").strip().lower() == "true"


def master_enabled() -> bool:
    return _flag(MASTER_FLAG)


def agent_enabled(spec: AgentSpec) -> bool:
    return master_enabled() and _flag(spec.enabled_flag)


def disabled_reason_master() -> str:
    return f"Agentes locais desligados. Defina {MASTER_FLAG}=true no .env e reinicie o host agent."


def disabled_reason(spec: AgentSpec) -> str | None:
    """Motivo acionável quando o agente está desligado (vira o detail do 503)."""
    if not master_enabled():
        return disabled_reason_master()
    if not _flag(spec.enabled_flag):
        return f"Agente '{spec.id}' desligado. Defina {spec.enabled_flag}=true no .env e reinicie o host agent."
    return None


def _check_orca_cli() -> str | None:
    health = orca_host.cli_health()
    return health[orca_host.K_REASON] if health[orca_host.K_STATUS] == orca_host.HEALTH_BROKEN else None


def _check(check: AvailabilityCheck) -> str | None:
    if check.type == "orca_cli":
        return _check_orca_cli()
    binary = _POWERSHELL if check.type == "powershell" else check.name
    if binary and shutil.which(binary):
        return None
    return f"'{binary}' não encontrado no host agent"


def compute_availability(spec: AgentSpec) -> Availability:
    for check in spec.availability:
        problem = _check(check)
        if problem:
            return Availability("unavailable", problem)
    return Availability("available")


def availability(spec: AgentSpec) -> Availability:
    """Resultado em cache de 30 s por agente."""
    now = time.monotonic()
    cached = _cache.get(spec.id)
    if cached and now - cached[0] < AVAILABILITY_TTL_SECONDS:
        return cached[1]
    value = compute_availability(spec)
    _cache[spec.id] = (now, value)
    return value


def reset_cache() -> None:
    _cache.clear()


def describe(manifest: LoadedManifest) -> dict:
    """Resumo para `GET /host/local/agents`: sem caminhos, sem parâmetros do usuário."""
    agents = []
    for spec in manifest.agents.values():
        state = availability(spec)
        agents.append(
            {
                "id": spec.id,
                "name": spec.name,
                "aliases": spec.aliases,
                "enabled": agent_enabled(spec),
                "availability": state.status,
                "reason": state.reason or disabled_reason(spec),
                "capabilities": [
                    {"verb": cap.verb, "risk": cap.risk, "approval": cap.approval, "summary": cap.summary}
                    for cap in spec.capabilities
                ],
            }
        )
    return {"enabled": master_enabled(), "agents": agents, "errors": manifest.errors}
