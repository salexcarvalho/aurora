"""Classificador semântico compacto usado somente quando o roteamento local falha."""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass

from app.config import get_settings
from app.models import Agent
from app.services import llm

_settings = get_settings()


@dataclass(frozen=True)
class SemanticRoute:
    agent_id: str
    confidence: float
    intent: str
    entities: dict[str, str]
    requires_confirmation: bool


def _json_object(value: str) -> dict | None:
    match = re.search(r"\{.*\}", value, re.DOTALL)
    if not match:
        return None
    try:
        parsed = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


async def classify(command: str, agents: list[Agent], *, timeout: float = 5.0) -> SemanticRoute | None:
    """Retorna um especialista permitido, sem prompts, memória ou painéis completos."""
    allowed = {agent.id: agent.role[:80] for agent in agents if agent.enabled and agent.order > 0}
    if not command.strip() or not allowed or not llm.llm_enabled():
        return None
    catalog = "; ".join(f"{agent_id}={role}" for agent_id, role in allowed.items())
    system = (
        "Classifique a intenção em um único especialista permitido. "
        "Não responda ao pedido e não invente ids. JSON estrito: "
        '{"intent":"short_id","agent_id":"id|null","confidence":0.0,'
        '"entities":{},"requires_confirmation":false}'
    )
    user = f"Especialistas: {catalog}\nPedido: {command[:500]}"
    try:
        async with asyncio.timeout(timeout):
            raw = await llm.complete(
                system=system,
                user=user,
                model=_settings.semantic_router_model or _settings.active_agent_model,
                max_tokens=60,
                timeout=timeout,
                retries=0,
                model_role="agent",
                strategy="low-latency",
            )
    except (TimeoutError, llm.LLMUnavailable):
        return None
    payload = _json_object(raw)
    if not payload:
        return None
    agent_id = str(payload.get("agent_id") or "")
    try:
        confidence = float(payload.get("confidence") or 0)
    except (TypeError, ValueError):
        return None
    if agent_id not in allowed or not 0.65 <= confidence <= 1:
        return None
    raw_entities = payload.get("entities")
    entities = (
        {
            str(key)[:40]: str(value)[:120]
            for key, value in raw_entities.items()
            if isinstance(key, str) and isinstance(value, (str, int, float, bool))
        }
        if isinstance(raw_entities, dict)
        else {}
    )
    return SemanticRoute(
        agent_id=agent_id,
        confidence=confidence,
        intent=str(payload.get("intent") or "semantic_route")[:80],
        entities=entities,
        requires_confirmation=bool(payload.get("requires_confirmation", False)),
    )
