from __future__ import annotations

import asyncio

from app.models import Agent
from app.services import semantic_router


def _agents():
    return [
        Agent(id="aurora", name="Aurora", role="Orquestração", order=0, enabled=True),
        Agent(id="pilar", name="Pilar", role="Arquitetura", order=1, enabled=True),
        Agent(id="eco", name="Eco", role="Redes sociais", order=2, enabled=True),
    ]


async def test_semantic_router_uses_compact_validated_json(monkeypatch):
    monkeypatch.setattr(semantic_router.llm, "llm_enabled", lambda: True)
    captured = {}

    async def fake_complete(**kwargs):
        captured.update(kwargs)
        return (
            '{"intent":"review_code","agent_id":"pilar","confidence":0.91,'
            '"entities":{"project":"Aurora"},"requires_confirmation":false}'
        )

    monkeypatch.setattr(semantic_router.llm, "complete", fake_complete)
    route = await semantic_router.classify("Dá uma olhada no código", _agents())
    assert route is not None
    assert route.agent_id == "pilar"
    assert route.intent == "review_code"
    assert route.entities == {"project": "Aurora"}
    assert captured["max_tokens"] == 60
    assert captured["retries"] == 0
    assert captured["strategy"] == "low-latency"
    assert "memórias" not in captured["user"].lower()


async def test_semantic_router_rejects_unknown_agent_and_invalid_json(monkeypatch):
    monkeypatch.setattr(semantic_router.llm, "llm_enabled", lambda: True)

    async def unknown(**_kwargs):
        return '{"agent_id":"inventado","confidence":0.99}'

    monkeypatch.setattr(semantic_router.llm, "complete", unknown)
    assert await semantic_router.classify("pedido ambíguo", _agents()) is None

    async def malformed(**_kwargs):
        return "não é json"

    monkeypatch.setattr(semantic_router.llm, "complete", malformed)
    assert await semantic_router.classify("pedido ambíguo", _agents()) is None


async def test_semantic_router_returns_after_timeout(monkeypatch):
    monkeypatch.setattr(semantic_router.llm, "llm_enabled", lambda: True)

    async def slow(**_kwargs):
        await asyncio.sleep(0.05)
        return "{}"

    monkeypatch.setattr(semantic_router.llm, "complete", slow)
    assert await semantic_router.classify("pedido ambíguo", _agents(), timeout=0.005) is None
