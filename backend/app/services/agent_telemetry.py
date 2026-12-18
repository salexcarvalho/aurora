"""Telemetria somente-leitura dos processos autônomos do Aurora.

Zero IA, zero rede externa: lê apenas o que já está no Postgres (contas de
integração, assuntos de notícia) e o estado em memória dos dispatchers do
próprio processo. Cada estado é calculado no servidor a partir de dados reais
— nunca inventado.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import IntegrationAccount, NewsTopic, User
from app.services import briefing_jobs, integration_sync, squad_jobs

# Um agente é considerado "stale" (atrasado) quando sua idade ultrapassa este
# múltiplo da própria cadência. 2,5x dá folga para o jitter natural do poller
# sem deixar um agente travado passar como "ok" por muito tempo. Ajustável.
STALE_FACTOR = 2.5

_ACCOUNT_ERROR_STATUSES = {"error", "reauth_required", "consent_required", "credential_vault", "internal_error"}
_SEVERITY_ORDER = {"error": 0, "stale": 1, "idle": 2, "off": 3, "ok": 4}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime) -> datetime:
    """SQLite (usado nos testes) devolve datetime naive; Postgres não. Normaliza pra UTC."""
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _cycle_fields(
    last: datetime | None, every_min: float | None, now: datetime
) -> tuple[float | None, float | None, float | None]:
    """Retorna (age_min, phase, next_in_min) a partir de dados reais."""
    if last is None:
        return None, None, None
    age_min = (now - _aware(last)).total_seconds() / 60.0
    if every_min is None or every_min <= 0:
        return round(age_min, 1), None, None
    phase = min(1.0, age_min / every_min)
    next_in_min = max(0.0, every_min - age_min)
    return round(age_min, 1), round(phase, 3), round(next_in_min, 1)


def _account_entry(account: IntegrationAccount, now: datetime) -> dict[str, Any]:
    caps = set(account.capabilities_json or [])
    if "mail" in caps and "calendar" in caps:
        icon, faz = "🔄", "Sincroniza e-mails e agenda desta conta."
    elif "mail" in caps:
        icon, faz = "📧", "Sincroniza e-mails desta conta e roda a triagem AÇÃO/INFO/RUÍDO."
    else:
        icon, faz = "🗓️", "Sincroniza os eventos de agenda desta conta."

    every_min = float(account.sync_interval_minutes or 15)
    last = account.last_sync_at
    age_min, phase, next_in_min = _cycle_fields(last, every_min, now)

    if account.status in _ACCOUNT_ERROR_STATUSES:
        state = "error"
        detail = (account.error_message or "Falha não detalhada.")[:500]
    elif account.status == "rate_limited":
        state = "stale"
        detail = (account.error_message or "Provedor limitou as chamadas; tentando de novo em breve.")[:500]
    elif last is None:
        state = "idle"
        detail = "Ainda não rodou pela primeira vez."
    elif age_min is not None and age_min > every_min * STALE_FACTOR:
        state = "stale"
        detail = f"Sem sincronizar há {age_min:.0f} min (esperado a cada {every_min:.0f} min)."
    else:
        state = "ok"
        detail = "Sincronização em dia."

    return {
        "id": f"integration:{account.id}",
        "nome": f"{account.display_name} ({account.provider})",
        "icon": icon,
        "faz": faz,
        "every_min": every_min,
        "last": _aware(last).isoformat() if last else None,
        "age_min": age_min,
        "next_in_min": next_in_min,
        "phase": phase,
        "state": state,
        "metric": None,
        "detail": detail,
        "run": {"url": f"/integrations/accounts/{account.id}/sync", "method": "POST", "body": None},
        "arquivo": "tabela integration_accounts",
    }


def _news_entry(topic: NewsTopic, now: datetime) -> dict[str, Any]:
    every_min = float(topic.refresh_interval_minutes or 30)
    last = topic.last_sync_at
    age_min, phase, next_in_min = _cycle_fields(last, every_min, now)

    if not topic.enabled:
        state = "off"
        detail = "Assunto desativado pelo usuário."
    elif last is None:
        state = "idle"
        detail = "Ainda não buscou manchetes."
    elif age_min is not None and age_min > every_min * STALE_FACTOR:
        state = "stale"
        detail = f"Sem atualizar há {age_min:.0f} min (esperado a cada {every_min:.0f} min)."
    else:
        state = "ok"
        detail = "Manchetes em dia."

    return {
        "id": f"news:{topic.id}",
        "nome": f"Notícias · {topic.display_name}",
        "icon": "📰",
        "faz": f'Busca manchetes de "{topic.query}" via RSS do Google Notícias.',
        "every_min": every_min,
        "last": _aware(last).isoformat() if last else None,
        "age_min": age_min,
        "next_in_min": next_in_min,
        "phase": phase,
        "state": state,
        "metric": None,
        "detail": detail,
        "run": {"url": f"/personal/news/refresh?topic_id={topic.id}", "method": "POST", "body": None},
        "arquivo": "tabela news_topics",
    }


def _dispatcher_entry(id_: str, nome: str, icon: str, faz: str, alive: bool) -> dict[str, Any]:
    return {
        "id": id_,
        "nome": nome,
        "icon": icon,
        "faz": faz,
        "every_min": None,
        "last": None,
        "age_min": None,
        "next_in_min": None,
        "phase": None,
        "state": "ok" if alive else "error",
        "metric": None,
        "detail": "Processo em execução." if alive else "Loop não está rodando — reinicie o backend.",
        "run": None,
        "arquivo": "estado em memória do processo",
    }


async def snapshot(session: AsyncSession, user: User) -> dict[str, Any]:
    now = _now()
    agents: list[dict[str, Any]] = []

    accounts = (
        (await session.execute(select(IntegrationAccount).where(IntegrationAccount.user_id == user.id))).scalars().all()
    )
    for account in accounts:
        agents.append(_account_entry(account, now))

    topics = (await session.execute(select(NewsTopic).where(NewsTopic.user_id == user.id))).scalars().all()
    for topic in topics:
        agents.append(_news_entry(topic, now))

    agents.append(
        _dispatcher_entry(
            "dispatcher:integration-sync",
            "Sincronizador de integrações",
            "🔄",
            "Varre contas conectadas e assuntos de notícia vencidos e dispara a sincronização de cada um.",
            integration_sync.dispatcher.is_alive(),
        )
    )
    agents.append(
        _dispatcher_entry(
            "dispatcher:briefing",
            "Fila de briefings",
            "🗂️",
            "Recupera e executa briefings pendentes ou travados por queda do processo.",
            briefing_jobs.dispatcher.is_alive(),
        )
    )
    agents.append(
        _dispatcher_entry(
            "dispatcher:squad",
            "Fila de squads",
            "🧩",
            "Recupera e executa execuções de squads pendentes ou travadas por queda do processo.",
            squad_jobs.dispatcher.is_alive(),
        )
    )

    pior = min(agents, key=lambda a: _SEVERITY_ORDER[a["state"]])["id"] if agents else None
    resumo = {
        "total": len(agents),
        "ok": sum(1 for a in agents if a["state"] == "ok"),
        "atencao": sum(1 for a in agents if a["state"] in {"stale", "error", "idle"}),
        "off": sum(1 for a in agents if a["state"] == "off"),
        "pior": pior,
    }

    return {"ok": True, "now": now.isoformat(), "agents": agents, "resumo": resumo}
