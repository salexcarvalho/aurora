"""Contabilidade de uso de LLM e teto mensal da API Anthropic.

Política (ADR 0019):
- cada chamada vira uma linha em `llm_usage` (API, CLI da assinatura `claude_cli` e CLI do host);
- só `provider="anthropic"` + `source="api"` soma no teto
  (`ANTHROPIC_MONTHLY_BUDGET_USD`, mês corrente em UTC);
- 50/80/100% disparam um alerta UMA vez por mês (tabela `llm_budget_alerts`);
- >= 90%: papéis chief/agent/consolidation degradam para AURORA_MODEL_FAST;
- >= 100%: a API é bloqueada e a chamada cai para o CLI `claude`.

Tudo aqui é best-effort: falha de banco vira log e a chamada de LLM segue
(sem gasto conhecido não há bloqueio — o provedor continua sendo a última
barreira de cobrança).
"""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as db
from app.config import get_settings
from app.models import LLMBudgetAlert, LLMUsageRecord
from app.services import aurora_alerts
from app.services.llm_contracts import LLMUsage

logger = logging.getLogger(__name__)

THRESHOLDS: tuple[int, ...] = (50, 80, 100)
DEGRADE_PCT = 90.0
BUDGET_PROVIDER = "anthropic"
DEGRADABLE_ROLES = frozenset({"chief", "agent", "consolidation"})
_ALERT_LEVEL = {50: "info", 80: "importante", 100: "urgente"}

# Desligado no conftest: os testes leem o .env real, cujo DATABASE_URL aponta
# para o Postgres de desenvolvimento. Testes deste módulo religam explicitamente.
_recording_enabled = True


def set_recording_enabled(enabled: bool) -> None:
    global _recording_enabled
    _recording_enabled = enabled


def recording_enabled() -> bool:
    return _recording_enabled


def month_key(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime("%Y-%m")


def month_start(now: datetime | None = None) -> datetime:
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    return current.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


@dataclass(frozen=True)
class BudgetState:
    month: str
    spent_usd: float
    budget_usd: float
    pct: float
    degraded: bool
    blocked: bool
    next_threshold: int | None
    fired_thresholds: tuple[int, ...] = field(default_factory=tuple)

    def as_dict(self) -> dict:
        data = asdict(self)
        data["fired_thresholds"] = list(self.fired_thresholds)
        return data


def evaluate(spent_usd: float, budget_usd: float, *, month: str | None = None, fired=()) -> BudgetState:
    """Regra pura do teto. Teto 0 = nenhum gasto de API permitido (bloqueado)."""
    spent = max(0.0, float(spent_usd or 0.0))
    budget = max(0.0, float(budget_usd or 0.0))
    pct = (spent / budget * 100.0) if budget > 0 else 100.0
    next_threshold = next((t for t in THRESHOLDS if pct < t), None)
    return BudgetState(
        month=month or month_key(),
        spent_usd=round(spent, 6),
        budget_usd=round(budget, 2),
        pct=round(pct, 2),
        degraded=pct >= DEGRADE_PCT,
        blocked=pct >= 100.0,
        next_threshold=next_threshold,
        fired_thresholds=tuple(sorted(fired)),
    )


def budget_message(state: BudgetState) -> str:
    return (
        f"Orçamento mensal atingido: US$ {state.spent_usd:.2f} de US$ {state.budget_usd:.2f} "
        f"na API Anthropic ({state.month})."
    )


async def _month_spend(session: AsyncSession, now: datetime | None = None) -> float:
    total = await session.scalar(
        select(func.coalesce(func.sum(LLMUsageRecord.cost_usd), 0.0)).where(
            LLMUsageRecord.provider == BUDGET_PROVIDER,
            LLMUsageRecord.source == "api",
            LLMUsageRecord.ts >= month_start(now),
        )
    )
    return float(total or 0.0)


async def _fired(session: AsyncSession, month: str) -> tuple[int, ...]:
    rows = await session.scalars(select(LLMBudgetAlert.threshold).where(LLMBudgetAlert.month == month))
    return tuple(sorted(int(value) for value in rows.all()))


async def budget_state(session: AsyncSession | None = None) -> BudgetState:
    budget = get_settings().anthropic_monthly_budget_usd
    if not _recording_enabled:
        return evaluate(0.0, budget)
    try:
        if session is not None:
            return evaluate(await _month_spend(session), budget, fired=await _fired(session, month_key()))
        async with db.SessionLocal() as own:
            return evaluate(await _month_spend(own), budget, fired=await _fired(own, month_key()))
    except Exception as exc:  # noqa: BLE001 - contabilidade nunca derruba a chamada
        logger.warning("llm_budget_unavailable", extra={"error": exc.__class__.__name__})
        return evaluate(0.0, budget)


async def month_summary(session: AsyncSession) -> dict:
    """Chamadas e custo do mês por origem (para o status do cérebro)."""
    rows = (
        await session.execute(
            select(
                LLMUsageRecord.source,
                LLMUsageRecord.provider,
                func.count(LLMUsageRecord.id),
                func.coalesce(func.sum(LLMUsageRecord.cost_usd), 0.0),
            )
            .where(LLMUsageRecord.ts >= month_start())
            .group_by(LLMUsageRecord.source, LLMUsageRecord.provider)
        )
    ).all()
    summary = {
        "api_calls": 0,
        "api_cost_usd": 0.0,
        "anthropic_api_calls": 0,
        "cli_calls": 0,
        "cli_cost_usd": 0.0,
    }
    for source, provider, count, cost in rows:
        if source == "cli":
            summary["cli_calls"] += int(count)
            summary["cli_cost_usd"] += float(cost or 0.0)
        else:
            summary["api_calls"] += int(count)
            summary["api_cost_usd"] += float(cost or 0.0)
            if provider == BUDGET_PROVIDER:
                summary["anthropic_api_calls"] += int(count)
    summary["api_cost_usd"] = round(summary["api_cost_usd"], 6)
    summary["cli_cost_usd"] = round(summary["cli_cost_usd"], 6)
    return summary


async def month_by_provider(session: AsyncSession) -> dict[str, dict]:
    """Uso do mês por provedor (chamadas ok, tokens, custo) — cérebro por assinatura x API."""
    rows = (
        await session.execute(
            select(
                LLMUsageRecord.provider,
                func.count(LLMUsageRecord.id),
                func.coalesce(func.sum(LLMUsageRecord.input_tokens), 0),
                func.coalesce(func.sum(LLMUsageRecord.output_tokens), 0),
                func.coalesce(func.sum(LLMUsageRecord.cost_usd), 0.0),
            )
            .where(LLMUsageRecord.ts >= month_start(), LLMUsageRecord.ok.is_(True))
            .group_by(LLMUsageRecord.provider)
        )
    ).all()
    return {
        str(provider): {
            "calls": int(calls),
            "input_tokens": int(tokens_in),
            "output_tokens": int(tokens_out),
            "cost_usd": round(float(cost or 0.0), 6),
        }
        for provider, calls, tokens_in, tokens_out, cost in rows
    }


async def _check_thresholds(session: AsyncSession) -> list[int]:
    """Dispara cada limiar cruzado uma única vez por mês. Devolve os novos."""
    settings = get_settings()
    month = month_key()
    state = evaluate(await _month_spend(session), settings.anthropic_monthly_budget_usd, month=month)
    already = set(await _fired(session, month))
    fired: list[int] = []
    for threshold in THRESHOLDS:
        if state.pct < threshold or threshold in already:
            continue
        session.add(
            LLMBudgetAlert(
                month=month,
                threshold=threshold,
                spent_usd=state.spent_usd,
                budget_usd=state.budget_usd,
            )
        )
        try:
            await session.commit()
        except IntegrityError:
            # Outra chamada concorrente registrou o mesmo limiar primeiro.
            await session.rollback()
            continue
        fired.append(threshold)
        aurora_alerts.emit(
            _ALERT_LEVEL[threshold],
            f"Aurora · API Claude em {threshold}% do teto",
            _alert_body(threshold, state),
        )
    return fired


def _alert_body(threshold: int, state: BudgetState) -> str:
    base = f"Gasto do mês {state.month}: US$ {state.spent_usd:.2f} de US$ {state.budget_usd:.2f} ({state.pct:.0f}%)."
    if threshold >= 100:
        return base + " API bloqueada até o próximo mês; chamadas seguem pelo CLI da assinatura quando disponível."
    if threshold >= 80:
        return base + " A partir de 90% os papéis chief/agent passam para o modelo fast."
    return base


async def record(
    *,
    provider: str,
    model: str,
    role: str,
    usage: LLMUsage | None,
    source: str = "api",
    ok: bool = True,
    session: AsyncSession | None = None,
) -> list[int]:
    """Grava a chamada e avalia limiares. Devolve os limiares disparados agora."""
    if not _recording_enabled:
        return []
    usage = usage or LLMUsage()
    row = LLMUsageRecord(
        provider=(provider or "desconhecido")[:40],
        model=(model or "")[:120],
        role=(role or "agent")[:30],
        input_tokens=int(usage.input_tokens or 0),
        output_tokens=int(usage.output_tokens or 0),
        cache_read_tokens=int(usage.cache_read_tokens or 0),
        cache_write_tokens=int(usage.cache_write_tokens or 0),
        cost_usd=usage.cost_usd,
        source="cli" if source == "cli" else "api",
        ok=bool(ok),
    )
    counts_for_budget = row.provider == BUDGET_PROVIDER and row.source == "api" and bool(row.cost_usd)

    async def _persist(target: AsyncSession) -> list[int]:
        target.add(row)
        await target.commit()
        return await _check_thresholds(target) if counts_for_budget else []

    try:
        if session is not None:
            return await _persist(session)
        async with db.SessionLocal() as own:
            return await _persist(own)
    except Exception as exc:  # noqa: BLE001 - contabilidade nunca derruba a chamada
        logger.warning("llm_usage_record_failed", extra={"error": exc.__class__.__name__})
        return []
