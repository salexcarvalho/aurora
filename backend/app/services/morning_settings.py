"""Configurações da rotina "Aurora, bom dia" (por usuário) e confirmação diária (ack).

Persistência em `morning_settings` / `morning_briefing_acks`. O PAT do Azure DevOps é cifrado com o cofre
`integration_vault` (AES-GCM, contexto por usuário), é write-only e nunca sai por API nem por log.
O mesmo vale para o token GitHub (somente leitura) e para o token de cada fonte de métricas de negócio.
Sem linha de configuração valem os padrões do ambiente: `MORNING_BRIEFING_ENABLED`,
`MORNING_BRIEFING_RUN_AT` (HH:MM) e `MORNING_BRIEFING_WEEKDAYS` (ex.: "0,1,2,3,4").
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import MorningBriefingAck, MorningSettings, User
from app.services import azure_devops, github_actions, integration_vault, metrics_sources

TZ = ZoneInfo("America/Sao_Paulo")
ENABLED_ENV = "MORNING_BRIEFING_ENABLED"
RUN_AT_ENV = "MORNING_BRIEFING_RUN_AT"
WEEKDAYS_ENV = "MORNING_BRIEFING_WEEKDAYS"
DEFAULT_RUN_AT = "07:10"
DEFAULT_WEEKDAYS = (0, 1, 2, 3, 4)
RUN_AT_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
FALSY = {"0", "false", "no", "off"}
MAX_AZURE_PROJECTS = 50
MAX_PROJECT_NAME = 120


class MorningSettingsError(ValueError):
    """Valor de configuração inválido (mensagem segura para o cliente)."""


@dataclass(frozen=True)
class Schedule:
    enabled: bool
    run_at: time
    weekdays: frozenset[int]


def parse_run_at(value: str) -> time:
    match = RUN_AT_RE.match((value or "").strip())
    if not match:
        raise MorningSettingsError("run_at deve estar no formato HH:MM (00:00 a 23:59)")
    return time(int(match.group(1)), int(match.group(2)))


def parse_weekdays(values: Any) -> list[int]:
    if not isinstance(values, (list, tuple, set)):
        raise MorningSettingsError("weekdays deve ser uma lista de 0 (segunda) a 6 (domingo)")
    valid = all(isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 6 for v in values)
    days = sorted(set(values)) if valid else []
    if not days:
        raise MorningSettingsError("weekdays deve ter ao menos um dia entre 0 (segunda) e 6 (domingo)")
    return days


def env_schedule() -> Schedule:
    enabled = os.getenv(ENABLED_ENV, "true").strip().lower() not in FALSY
    try:
        run_at = parse_run_at(os.getenv(RUN_AT_ENV, "").strip() or DEFAULT_RUN_AT)
    except MorningSettingsError:
        run_at = parse_run_at(DEFAULT_RUN_AT)
    try:
        raw = os.getenv(WEEKDAYS_ENV, "").strip()
        days = parse_weekdays([int(p) for p in raw.split(",") if p.strip()]) if raw else list(DEFAULT_WEEKDAYS)
    except (MorningSettingsError, ValueError):
        days = list(DEFAULT_WEEKDAYS)
    return Schedule(enabled, run_at, frozenset(days))


def schedule_of(row: MorningSettings | None) -> Schedule:
    """Agenda do worker: a linha do usuário quando existe; senão o ambiente."""
    if row is None:
        return env_schedule()
    try:
        run_at = parse_run_at(row.run_at)
        days = parse_weekdays(row.weekdays)
    except MorningSettingsError:
        fallback = env_schedule()
        return Schedule(bool(row.enabled), fallback.run_at, fallback.weekdays)
    return Schedule(bool(row.enabled), run_at, frozenset(days))


async def get_row(session: AsyncSession, user_id: str) -> MorningSettings | None:
    return await session.get(MorningSettings, user_id)


async def ensure_row(session: AsyncSession, user_id: str) -> MorningSettings:
    row = await get_row(session, user_id)
    if row is None:
        base = env_schedule()
        row = MorningSettings(
            user_id=user_id,
            enabled=base.enabled,
            run_at=base.run_at.strftime("%H:%M"),
            weekdays=sorted(base.weekdays),
            speak_on_greeting=True,
            azure_projects=[],
            metrics_sources=[],
        )
        session.add(row)
        await session.flush()
    return row


def _pat_context(user_id: str) -> str:
    return f"azure-devops-pat:{user_id}"


def set_pat(row: MorningSettings, pat: str) -> None:
    """Cifra e grava o PAT; string vazia limpa. Levanta `IntegrationVaultError` sem a chave-mestra."""
    value = pat.strip()
    row.azure_pat_ciphertext = (
        integration_vault.encrypt_text(value, context=_pat_context(row.user_id)) if value else None
    )


def azure_config(row: MorningSettings | None) -> azure_devops.AzureConfig | None:
    """Config do Azure pronta para uso; `None` se organização ou PAT faltam ou o PAT não decifra."""
    if row is None or not row.azure_organization or not row.azure_pat_ciphertext:
        return None
    organization = azure_devops.normalize_organization(row.azure_organization)
    if organization is None:
        return None
    try:
        pat = integration_vault.decrypt_text(row.azure_pat_ciphertext, context=_pat_context(row.user_id))
    except integration_vault.IntegrationVaultError:
        return None
    return azure_devops.AzureConfig(organization, pat, tuple(row.azure_projects or ()))


def _github_context(user_id: str) -> str:
    return f"github-token:{user_id}"


def set_github_token(row: MorningSettings, token: str) -> None:
    """Cifra e grava o token GitHub; string vazia limpa. Levanta `IntegrationVaultError` sem a chave-mestra."""
    value = token.strip()
    row.github_token_ciphertext = (
        integration_vault.encrypt_text(value, context=_github_context(row.user_id)) if value else None
    )


def github_config(row: MorningSettings | None) -> github_actions.GithubConfig | None:
    """Token GitHub pronto para uso; `None` se não há token ou ele não decifra."""
    if row is None or not row.github_token_ciphertext:
        return None
    try:
        token = integration_vault.decrypt_text(row.github_token_ciphertext, context=_github_context(row.user_id))
    except integration_vault.IntegrationVaultError:
        return None
    return github_actions.GithubConfig(token)


def set_metrics_sources(row: MorningSettings, updates: list[metrics_sources.SourceUpdate]) -> None:
    """Substitui a lista de fontes (token só muda onde veio); invalida o cache de métricas do usuário."""
    row.metrics_sources = metrics_sources.merge_sources(list(row.metrics_sources or []), updates, row.user_id)
    metrics_sources.invalidate(row.user_id)


def metrics_configs(row: MorningSettings | None) -> list[metrics_sources.SourceConfig]:
    """Fontes de métricas ativas prontas para uso (token decifrado)."""
    return metrics_sources.enabled_configs(row.metrics_sources if row else None, row.user_id) if row else []


def clean_projects(values: Any) -> list[str]:
    if not isinstance(values, (list, tuple)):
        raise MorningSettingsError("azure.projects deve ser uma lista de nomes")
    names: list[str] = []
    for value in values:
        name = str(value).strip()
        if not name:
            continue
        if len(name) > MAX_PROJECT_NAME:
            raise MorningSettingsError("nome de projeto do Azure muito longo")
        if name not in names:
            names.append(name)
    if len(names) > MAX_AZURE_PROJECTS:
        raise MorningSettingsError("projetos demais no filtro do Azure")
    return names


async def owner_identity(session: AsyncSession, user_id: str | None) -> dict[str, str | None]:
    """Nome de exibição do usuário (para a saudação); nunca fixo em código."""
    user = await session.get(User, user_id) if user_id else None
    name = (user.name or "").strip() if user else ""
    return {"name": name or None, "first_name": name.split()[0] if name else None}


# ------------------------------------------------------------------ ack diário


def local_day(now: datetime | None = None) -> date:
    return (now or datetime.now(timezone.utc)).astimezone(TZ).date()


async def get_ack(session: AsyncSession, user_id: str, day: date) -> datetime | None:
    row = await session.get(MorningBriefingAck, (user_id, day))
    return _aware(row.acknowledged_at) if row else None


async def ack(session: AsyncSession, user_id: str, now: datetime | None = None) -> datetime:
    """Registra a 1ª ativação do dia (data local). Idempotente: chamadas seguintes devolvem a 1ª."""
    moment = (now or datetime.now(timezone.utc)).astimezone(TZ)
    day = moment.date()
    existing = await session.get(MorningBriefingAck, (user_id, day))
    if existing is not None:
        return _aware(existing.acknowledged_at)
    # Grava em UTC: o SQLite (testes) descarta o offset e releria o horário local como UTC.
    session.add(MorningBriefingAck(user_id=user_id, ack_date=day, acknowledged_at=moment.astimezone(timezone.utc)))
    try:
        await session.commit()
    except IntegrityError:  # corrida: outra requisição gravou a 1ª ativação
        await session.rollback()
        winner = await session.get(MorningBriefingAck, (user_id, day))
        return _aware(winner.acknowledged_at) if winner else moment
    return moment


def _aware(value: datetime) -> datetime:
    """Sempre no fuso de São Paulo (o SQLite devolve datas sem offset: tratadas como UTC)."""
    return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).astimezone(TZ)
