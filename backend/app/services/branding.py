"""Perfis de apresentação sem alterar IDs internos ou contratos da API."""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.config import get_settings


@dataclass(frozen=True)
class AgentPresentation:
    name: str
    role: str


@dataclass(frozen=True)
class BrandProfile:
    key: str
    app_name: str
    short_name: str
    orchestrator_name: str
    protocol_name: str
    wake_word: str
    legacy: bool
    agents: dict[str, AgentPresentation]


def _profile_path() -> Path:
    return get_settings().reference_path / "configs" / "brand-profiles.json"


@lru_cache(maxsize=1)
def load_profiles() -> dict[str, BrandProfile]:
    path = _profile_path()
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not payload:
        raise RuntimeError(f"Perfis de marca inválidos: {path}")

    profiles: dict[str, BrandProfile] = {}
    for key, raw in payload.items():
        agents_raw = raw.get("agents", {})
        agents = {
            agent_id: AgentPresentation(name=item["name"], role=item["role"]) for agent_id, item in agents_raw.items()
        }
        required = {
            "app_name",
            "short_name",
            "orchestrator_name",
            "protocol_name",
            "wake_word",
            "legacy",
        }
        missing = required.difference(raw)
        if missing or len(agents) != 16:
            detail = f"campos ausentes: {sorted(missing)}" if missing else "agentes != 16"
            raise RuntimeError(f"Perfil de marca '{key}' inválido ({detail})")
        profiles[key] = BrandProfile(
            key=key,
            app_name=raw["app_name"],
            short_name=raw["short_name"],
            orchestrator_name=raw["orchestrator_name"],
            protocol_name=raw["protocol_name"],
            wake_word=raw["wake_word"],
            legacy=bool(raw["legacy"]),
            agents=agents,
        )
    return profiles


def active_profile() -> BrandProfile:
    key = get_settings().brand_profile.strip().lower() or "aurora"
    profiles = load_profiles()
    if key not in profiles:
        available = ", ".join(sorted(profiles))
        raise RuntimeError(f"BRAND_PROFILE desconhecido: '{key}'. Opções: {available}")
    return profiles[key]


def presentation_for(agent_id: str, fallback_name: str, fallback_role: str) -> AgentPresentation:
    return active_profile().agents.get(
        agent_id,
        AgentPresentation(name=fallback_name, role=fallback_role),
    )
