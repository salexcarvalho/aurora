"""Identidade e resolução de nomes dos agentes."""

from __future__ import annotations

import re
import unicodedata

from app.models import Agent

AGENT_ALIASES: dict[str, list[str]] = {
    "aurora": ["aurora", "a u r o r a"],
    "bussola": ["bussola"],
    "atlas": ["atlas"],
    "pilar": ["pilar"],
    "crivo": ["crivo"],
    "farol": ["farol"],
    "eco": ["eco"],
    "cume": ["cume"],
    "alicerce": ["alicerce"],
    "sentinela": ["sentinela"],
    "vigia": ["vigia"],
    "acervo": ["acervo"],
    "lume": ["lume"],
    "sonda": ["sonda"],
    "orbita": ["orbita"],
    "engrenagem": ["engrenagem"],
}


def normalize_text(value: str) -> str:
    normalized = unicodedata.normalize("NFD", value.lower())
    without_accents = "".join(ch for ch in normalized if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", without_accents)).strip()


def aliases_for(agent: Agent) -> list[str]:
    name = normalize_text(agent.name)
    first_name = name.split(" ")[0] if name else ""
    aliases = [normalize_text(agent.id), name, *[normalize_text(a) for a in AGENT_ALIASES.get(agent.id, [])]]
    if first_name and len(first_name) > 3:
        aliases.append(first_name)
    return [alias for alias in dict.fromkeys(aliases) if alias]


def match_agent_ids(text: str, agents: list[Agent]) -> list[str]:
    """Resolve agentes citados explicitamente, priorizando aliases mais específicos."""
    normalized = normalize_text(text)
    candidates: list[tuple[str, str]] = []
    for agent in agents:
        for alias in aliases_for(agent):
            candidates.append((agent.id, alias))
    candidates.sort(key=lambda item: len(item[1]), reverse=True)

    matches: list[str] = []
    consumed: list[tuple[int, int]] = []
    for agent_id, alias in candidates:
        pattern = re.compile(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])")
        hit = pattern.search(normalized)
        if not hit:
            continue
        span = hit.span()
        if any(not (span[1] <= start or span[0] >= end) for start, end in consumed):
            continue
        consumed.append(span)
        if agent_id not in matches:
            matches.append(agent_id)
    return matches
