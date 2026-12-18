"""Métricas leves de performance para LLM, agentes e ferramentas."""

from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from math import ceil
from statistics import mean
from typing import Iterable

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BriefingMessage, PerformanceMetric

MAX_EVENTS = 1000


@dataclass
class LLMEvent:
    ts: str
    model: str
    operation: str
    duration_ms: int
    input_tokens_est: int
    output_tokens_est: int
    context_chars: int
    cache_hit: bool
    success: bool
    provider: str | None = None
    input_tokens_actual: int | None = None
    output_tokens_actual: int | None = None
    cost_usd: float | None = None
    error_kind: str | None = None
    first_token_ms: int | None = None
    attempts: int | None = None
    fallbacks: tuple[str, ...] = ()
    status_code: int | None = None
    strategy: str | None = None


@dataclass
class ToolEvent:
    ts: str
    tool_id: str
    duration_ms: int
    status: str


_llm_events: deque[LLMEvent] = deque(maxlen=MAX_EVENTS)
_tool_events: deque[ToolEvent] = deque(maxlen=MAX_EVENTS)
_pending_llm_events: deque[LLMEvent] = deque(maxlen=MAX_EVENTS)
_pending_tool_events: deque[ToolEvent] = deque(maxlen=MAX_EVENTS)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def estimate_tokens(*parts: str) -> int:
    text = "\n".join(part or "" for part in parts)
    return max(1, len(text) // 4)


def record_llm(
    *,
    model: str,
    operation: str,
    duration_ms: int,
    input_tokens_est: int,
    output_tokens_est: int,
    context_chars: int,
    cache_hit: bool,
    success: bool,
    provider: str | None = None,
    input_tokens_actual: int | None = None,
    output_tokens_actual: int | None = None,
    cost_usd: float | None = None,
    error_kind: str | None = None,
    first_token_ms: int | None = None,
    attempts: int | None = None,
    fallbacks: tuple[str, ...] = (),
    status_code: int | None = None,
    strategy: str | None = None,
) -> None:
    event = LLMEvent(
        ts=now_iso(),
        model=model,
        operation=operation,
        duration_ms=max(0, duration_ms),
        input_tokens_est=input_tokens_est,
        output_tokens_est=output_tokens_est,
        context_chars=context_chars,
        cache_hit=cache_hit,
        success=success,
        provider=provider,
        input_tokens_actual=input_tokens_actual,
        output_tokens_actual=output_tokens_actual,
        cost_usd=cost_usd,
        error_kind=error_kind,
        first_token_ms=first_token_ms,
        attempts=attempts,
        fallbacks=fallbacks,
        status_code=status_code,
        strategy=strategy,
    )
    _llm_events.append(event)
    _pending_llm_events.append(event)


def record_tool(*, tool_id: str, duration_ms: int, status: str) -> None:
    event = ToolEvent(
        ts=now_iso(),
        tool_id=tool_id,
        duration_ms=max(0, duration_ms),
        status=status,
    )
    _tool_events.append(event)
    _pending_tool_events.append(event)


def reset() -> None:
    _llm_events.clear()
    _tool_events.clear()
    _pending_llm_events.clear()
    _pending_tool_events.clear()


def _percentile(values: list[int], percentile: int) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, ceil((percentile / 100) * len(ordered)) - 1))
    return ordered[index]


def _aggregate(events: Iterable, key: str, *, output_key: str | None = None) -> list[dict]:
    buckets: dict[str, list] = {}
    for event in events:
        buckets.setdefault(getattr(event, key), []).append(event)
    rows = []
    for bucket, items in sorted(buckets.items()):
        durations = [item.duration_ms for item in items]
        successes = sum(
            1 for item in items if getattr(item, "success", None) is True or getattr(item, "status", "") == "ok"
        )
        rows.append(
            {
                output_key or key: bucket,
                "count": len(items),
                "avg_ms": round(mean(durations), 2) if durations else 0,
                "p50_ms": _percentile(durations, 50),
                "p95_ms": _percentile(durations, 95),
                "p99_ms": _percentile(durations, 99),
                "max_ms": max(durations) if durations else 0,
                "success_rate": round(successes / len(items), 3),
            }
        )
    return rows


def llm_summary() -> dict:
    events = list(_llm_events)
    total = len(events)
    return {
        "events": [asdict(event) for event in events[-50:]],
        "by_model": _aggregate(events, "model"),
        "cache": {
            "hits": sum(1 for event in events if event.cache_hit),
            "misses": sum(1 for event in events if not event.cache_hit),
            "hit_rate": round(sum(1 for event in events if event.cache_hit) / total, 3) if total else 0,
        },
        "tokens": {
            "input_est": sum(event.input_tokens_est for event in events),
            "output_est": sum(event.output_tokens_est for event in events),
            "avg_context_chars": round(mean([event.context_chars for event in events]), 2) if events else 0,
            "input_actual": sum(event.input_tokens_actual or 0 for event in events),
            "output_actual": sum(event.output_tokens_actual or 0 for event in events),
        },
        "cost_usd": round(sum(event.cost_usd or 0 for event in events), 8),
    }


def provider_latency_score(provider: str) -> float | None:
    """Média recente bem-sucedida; nunca contém prompt ou resposta."""
    values = [
        event.duration_ms
        for event in _llm_events
        if event.provider == provider and event.success and not event.cache_hit
    ][-30:]
    return mean(values) if values else None


def tool_summary() -> dict:
    events = list(_tool_events)
    return {
        "events": [asdict(event) for event in events[-50:]],
        "by_tool": _aggregate(events, "tool_id"),
    }


async def flush_to_db(session: AsyncSession) -> dict:
    """Persiste eventos pendentes sem gravar prompts, textos digitados ou imagens."""
    llm_events = list(_pending_llm_events)
    tool_events = list(_pending_tool_events)
    _pending_llm_events.clear()
    _pending_tool_events.clear()
    for event in llm_events:
        session.add(
            PerformanceMetric(
                metric_type="llm",
                name=event.model,
                operation=event.operation,
                duration_ms=event.duration_ms,
                status="ok" if event.success else "error",
                input_tokens_est=event.input_tokens_est,
                output_tokens_est=event.output_tokens_est,
                context_chars=event.context_chars,
                cache_hit=event.cache_hit,
                metadata_json={
                    "provider": event.provider,
                    "input_tokens_actual": event.input_tokens_actual,
                    "output_tokens_actual": event.output_tokens_actual,
                    "cost_usd": event.cost_usd,
                    "error_kind": event.error_kind,
                    "first_token_ms": event.first_token_ms,
                    "attempts": event.attempts,
                    "fallbacks": list(event.fallbacks),
                    "status_code": event.status_code,
                    "strategy": event.strategy,
                },
                created_at=datetime.fromisoformat(event.ts),
            )
        )
    for event in tool_events:
        session.add(
            PerformanceMetric(
                metric_type="tool",
                name=event.tool_id,
                operation=None,
                duration_ms=event.duration_ms,
                status=event.status,
                metadata_json={},
                created_at=datetime.fromisoformat(event.ts),
            )
        )
    if llm_events or tool_events:
        await session.flush()
    return {"llm": len(llm_events), "tools": len(tool_events)}


async def reset_persisted(session: AsyncSession) -> None:
    await session.execute(delete(PerformanceMetric))
    await session.flush()


async def persisted_summary(session: AsyncSession, limit: int = 1000) -> dict:
    rows = (
        (await session.execute(select(PerformanceMetric).order_by(PerformanceMetric.created_at.desc()).limit(limit)))
        .scalars()
        .all()
    )
    llm_rows = [row for row in rows if row.metric_type == "llm"]
    tool_rows = [row for row in rows if row.metric_type == "tool"]
    llm_total = len(llm_rows)
    return {
        "events": [
            {
                "metric_type": row.metric_type,
                "name": row.name,
                "operation": row.operation,
                "duration_ms": row.duration_ms,
                "status": row.status,
                "cache_hit": row.cache_hit,
                "created_at": row.created_at.isoformat(),
            }
            for row in rows[:50]
        ],
        "llm": {
            "by_model": _aggregate(llm_rows, "name", output_key="model"),
            "cache": {
                "hits": sum(1 for row in llm_rows if row.cache_hit),
                "misses": sum(1 for row in llm_rows if not row.cache_hit),
                "hit_rate": round(sum(1 for row in llm_rows if row.cache_hit) / llm_total, 3) if llm_total else 0,
            },
            "tokens": {
                "input_est": sum(row.input_tokens_est for row in llm_rows),
                "output_est": sum(row.output_tokens_est for row in llm_rows),
                "avg_context_chars": round(mean([row.context_chars for row in llm_rows]), 2) if llm_rows else 0,
            },
        },
        "tools": {
            "by_tool": _aggregate(tool_rows, "name", output_key="tool_id"),
        },
    }


async def agent_summary(session: AsyncSession, limit: int = 200) -> list[dict]:
    rows = (
        (
            await session.execute(
                select(BriefingMessage)
                .where(BriefingMessage.duration_ms.is_not(None))
                .order_by(BriefingMessage.created_at.desc())
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    buckets: dict[str, list[int]] = {}
    for row in rows:
        buckets.setdefault(row.agent_id, []).append(row.duration_ms or 0)
    return [
        {
            "agent_id": agent_id,
            "count": len(values),
            "avg_ms": round(mean(values), 2),
            "p50_ms": _percentile(values, 50),
            "p95_ms": _percentile(values, 95),
            "p99_ms": _percentile(values, 99),
            "max_ms": max(values),
        }
        for agent_id, values in sorted(buckets.items())
    ]


async def report(session: AsyncSession) -> dict:
    flushed = await flush_to_db(session)
    return {
        "before": {
            "llm_cache": "ausente",
            "llm_model_metrics": "ausente",
            "tool_metrics": "parcial_por_auditoria",
            "prompt_budget": "sem limite central",
            "streaming": "SSE por agente",
            "agent_routing": "Chief Agent seleciona agentes antes dos turnos",
        },
        "after": {
            "llm_cache": "cache exato com TTL e LRU",
            "llm_model_metrics": "tempo, tokens estimados, contexto e cache_hit por chamada",
            "tool_metrics": "tempo/status por ferramenta operacional",
            "prompt_budget": "limites configuráveis por projetos/tarefas/metas/memórias",
            "streaming": "mantido: eventos SSE por agente conforme cada turno termina",
            "agent_routing": "mantido: Chief Agent evita agentes sem tarefa quando há dono claro",
        },
        "current": {
            "agents": await agent_summary(session),
            "llm": llm_summary(),
            "tools": tool_summary(),
            "persisted": await persisted_summary(session),
            "flushed": flushed,
        },
        "quality_guardrails": [
            "cache só para prompt idêntico",
            "contexto ordenado por prioridade antes de cortar",
            "regras/persona do agente preservadas",
            "sem troca automática para modelo menor em respostas críticas",
        ],
    }
