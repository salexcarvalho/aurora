from __future__ import annotations

from sqlalchemy import select

from app.models import PerformanceMetric
from app.services import agent_registry, llm, performance


async def test_llm_complete_uses_exact_prompt_cache(monkeypatch):
    calls = {"count": 0}

    async def fake_complete(**kwargs):
        calls["count"] += 1
        return '{"status":"OK","summary":"cache ok","suggested_actions":[]}'

    performance.reset()
    llm.clear_cache()
    monkeypatch.setattr(llm._settings, "llm_provider", "anthropic")
    monkeypatch.setattr(llm._settings, "anthropic_api_key", "test-key")
    monkeypatch.setattr(llm._settings, "llm_cache_enabled", True)
    monkeypatch.setattr(llm, "_complete_anthropic", fake_complete)

    first = await llm.complete(system="s", user="u", model="gpt-5-mini", max_tokens=50)
    second = await llm.complete(system="s", user="u", model="gpt-5-mini", max_tokens=50)

    assert first == second
    assert calls["count"] == 1
    summary = performance.llm_summary()
    assert summary["cache"]["hits"] == 1
    assert summary["cache"]["misses"] == 1
    assert summary["by_model"][0]["model"] == "gpt-5-mini"


def test_day_context_applies_priority_budget(monkeypatch):
    monkeypatch.setattr(agent_registry._settings, "prompt_context_task_limit", 2)
    monkeypatch.setattr(agent_registry._settings, "prompt_context_project_limit", 2)
    monkeypatch.setattr(agent_registry._settings, "prompt_context_goal_limit", 2)
    monkeypatch.setattr(agent_registry._settings, "prompt_context_memory_limit", 2)
    ctx = agent_registry.DayContext(
        today="2026-06-11",
        open_tasks=[
            {"title": "Baixa", "priority": "low", "project_name": "P"},
            {"title": "Alta", "priority": "high", "project_name": "P"},
            {"title": "Media", "priority": "medium", "project_name": "P"},
        ],
    )

    text = ctx.as_text()

    assert "Alta" in text
    assert "Media" in text
    assert "Baixa" not in text
    assert "omitidos" in text


async def test_performance_report_endpoint(client):
    r = await client.get("/api/performance/report")
    assert r.status_code == 200
    body = r.json()
    assert "before" in body
    assert "after" in body
    assert "current" in body
    assert "llm" in body["current"]
    assert "persisted" in body["current"]


async def test_performance_reset_endpoint(client):
    performance.record_tool(tool_id="browser.search", duration_ms=10, status="ok")
    assert performance.tool_summary()["events"]

    r = await client.post("/api/performance/metrics/reset")
    assert r.status_code == 200
    assert performance.tool_summary()["events"] == []


async def test_performance_flush_persists_metrics_and_percentiles(session_factory):
    performance.reset()
    performance.record_llm(
        model="openai/gpt-5-mini",
        operation="complete",
        duration_ms=10,
        input_tokens_est=100,
        output_tokens_est=20,
        context_chars=400,
        cache_hit=False,
        success=True,
    )
    performance.record_llm(
        model="openai/gpt-5-mini",
        operation="complete",
        duration_ms=30,
        input_tokens_est=120,
        output_tokens_est=30,
        context_chars=480,
        cache_hit=True,
        success=True,
    )
    performance.record_tool(tool_id="browser.search", duration_ms=50, status="ok")

    async with session_factory() as s:
        flushed = await performance.flush_to_db(s)
        await s.commit()

        assert flushed == {"llm": 2, "tools": 1}
        rows = (await s.execute(select(PerformanceMetric))).scalars().all()
        assert len(rows) == 3

        report = await performance.report(s)
        model_row = report["current"]["persisted"]["llm"]["by_model"][0]
        assert model_row["model"] == "openai/gpt-5-mini"
        assert model_row["p50_ms"] == 10
        assert model_row["p95_ms"] == 30
        assert model_row["p99_ms"] == 30
        assert report["current"]["persisted"]["llm"]["cache"]["hits"] == 1
