"""Aurora system-first: consulta local da agenda e das tarefas do Aurora antes do LLM responder.

Quando o pedido fala de agenda/reuniões/compromissos (ou tarefas), o backend resolve a data
relativa em pt-BR (fuso do app), lê o snapshot interno (`storage/agenda`) e as tarefas do banco
e devolve um bloco de texto que o `aurora_chat` anexa ao turno do usuário. Determinístico: sem
LLM, só leitura de arquivo e uma consulta curta; nunca vai para o system prompt (cache estável).

Todo turno também recebe a data/hora local (`now_line`) e, havendo snapshot, um resumo mínimo de hoje e
amanhã (`brief_context`): é contexto barato e fica sempre no turno, nunca no system.

Eventos e títulos vêm de terceiros (Outlook): entram dentro de delimitadores de dados não
confiáveis. Nenhum texto do usuário nem título de evento é logado.
"""

from __future__ import annotations

import asyncio
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Task
from app.services import agenda_sync, agenda_view, injection_guard

WEEKDAY_NAMES = ("segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo")
MAX_PERIOD_DAYS = 7
MAX_EVENTS_PER_DAY = 15
MAX_TASKS = 8
BRIEF_DAYS = 2
BRIEF_MAX_EVENTS = 5
LOCAL_TZ_NAME = "America/Sao_Paulo"
TITLE_MAX_CHARS = 80
SOURCE_AGENDA = "agenda"
SOURCE_TAREFAS = "tarefas"
CONTEXT_HEADER = "[Contexto interno do Aurora, consultado agora antes de responder. É a fonte primária.]"
CONTEXT_FOOTER = "[fim do contexto interno]"

_WEEKDAY_INDEX = {"segunda": 0, "terca": 1, "quarta": 2, "quinta": 3, "sexta": 4, "sabado": 5, "domingo": 6}
# Palavras que sozinhas indicam agenda; as fracas ("tenho", "livre"...) só valem com uma referência de tempo.
_AGENDA_INTENT = re.compile(
    r"\b(?:agenda|reuni(?:ao|oes)|compromissos?|eventos?|calendario|calls?|meetings?|videochamadas?)\b"
)
_AGENDA_WEAK = re.compile(
    r"\b(?:tenho|tem|marcad[oa]s?|livres?|ocupad[oa]s?|horarios?|disponivel|disponiveis|vag[oa])\b"
)
_TIME_REF = re.compile(
    r"\b(?:hoje|amanha|ontem|segunda|terca|quarta|quinta|sexta|sabado|domingo|semana)\b"
    r"|\bdia\s+\d{1,2}\b|\b\d{1,2}/\d{1,2}\b|\b\d{4}-\d{2}-\d{2}\b"
)
_TASKS_INTENT = re.compile(r"\b(?:tarefas?|pendencias?|afazeres)\b")
_WEEKDAY = re.compile(r"\b(segunda|terca|quarta|quinta|sexta|sabado|domingo)\b")
_NEXT_WEEK = re.compile(r"\b(?:semana\s+que\s+vem|proxima\s+semana|semana\s+seguinte)\b")
_THIS_WEEK = re.compile(r"\bsemana\b")
_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_SLASH_DATE = re.compile(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{4}))?\b")
_DAY_NUMBER = re.compile(r"\bdia\s+(\d{1,2})\b")
_NEXT_MARKER = re.compile(r"\b(?:proxima|que\s+vem)\b")
_RELATIVE_DAYS = (("depois de amanha", 2), ("amanha", 1), ("hoje", 0), ("ontem", -1))


@dataclass(frozen=True)
class Period:
    """Intervalo de dias inclusivo, com rótulo falável."""

    start: date
    end: date
    label: str

    @property
    def days(self) -> list[date]:
        count = min((self.end - self.start).days + 1, MAX_PERIOD_DAYS)
        return [self.start + timedelta(days=offset) for offset in range(count)]


def _plain(value: str) -> str:
    decomposed = unicodedata.normalize("NFD", value.lower())
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def day_label(day: date, today: date) -> str:
    name = WEEKDAY_NAMES[day.weekday()]
    relative = {0: "hoje, ", 1: "amanhã, ", -1: "ontem, "}.get((day - today).days, "")
    return f"{relative}{name} {day:%d/%m/%Y}"


def _single(day: date, today: date) -> Period:
    return Period(day, day, day_label(day, today))


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _explicit_date(text: str, today: date) -> date | None:
    iso = _ISO_DATE.search(text)
    if iso:
        return _safe_date(int(iso[1]), int(iso[2]), int(iso[3]))
    slash = _SLASH_DATE.search(text)
    if slash:
        return _safe_date(int(slash[3] or today.year), int(slash[2]), int(slash[1]))
    number = _DAY_NUMBER.search(text)
    if number:
        found = _safe_date(today.year, today.month, int(number[1]))
        if found and found < today:  # "dia 5" já passou neste mês: vale o do mês seguinte
            found = _safe_date(today.year + (today.month == 12), today.month % 12 + 1, int(number[1]))
        return found
    return None


def _weekday_date(text: str, today: date) -> date | None:
    match = _WEEKDAY.search(text)
    if not match:
        return None
    index = _WEEKDAY_INDEX[match[1]]
    if _NEXT_WEEK.search(text):
        return today - timedelta(days=today.weekday()) + timedelta(days=7 + index)
    delta = (index - today.weekday()) % 7
    if delta == 0 and _NEXT_MARKER.search(text):
        delta = 7
    return today + timedelta(days=delta)


def _week_period(text: str, today: date) -> Period | None:
    if _NEXT_WEEK.search(text):
        monday = today - timedelta(days=today.weekday()) + timedelta(days=7)
        return Period(
            monday,
            monday + timedelta(days=6),
            f"semana que vem ({monday:%d/%m} a {monday + timedelta(days=6):%d/%m/%Y})",
        )
    if _THIS_WEEK.search(text):
        sunday = today + timedelta(days=6 - today.weekday())
        return Period(today, sunday, f"esta semana ({today:%d/%m} a {sunday:%d/%m/%Y})")
    return None


def resolve_period(text: str, today: date) -> Period:
    """Resolve a data/período do pedido em pt-BR; sem data explícita vale hoje."""
    plain = _plain(text)
    for phrase, offset in _RELATIVE_DAYS:
        if re.search(rf"\b{phrase}\b", plain):
            return _single(today + timedelta(days=offset), today)
    found = _explicit_date(plain, today) or _weekday_date(plain, today)
    if found:
        return _single(found, today)
    return _week_period(plain, today) or _single(today, today)


def wants_agenda(text: str) -> bool:
    plain = _plain(text)
    if _AGENDA_INTENT.search(plain):
        return True
    return bool(_AGENDA_WEAK.search(plain) and _TIME_REF.search(plain))


def now_line(now: datetime) -> str:
    """Data e hora locais com o dia da semana, para o turno do usuário (nunca para o system)."""
    return f"[Agora: {WEEKDAY_NAMES[now.weekday()]}, {now:%d/%m/%Y %H:%M} ({LOCAL_TZ_NAME})]"


def wants_tasks(text: str) -> bool:
    return bool(_TASKS_INTENT.search(_plain(text)))


# ------------------------------------------------------------------- agenda


def snapshot_covers(snapshot: agenda_sync.AgendaSnapshot | None, day: date) -> bool:
    """O snapshot só prova "sem eventos" para dias que ele realmente cobre."""
    if snapshot is None:
        return False
    if snapshot.days:
        return day in snapshot.days
    window = snapshot.window()
    return window is None or window[0] <= day <= window[1]


def _load_views(days: list[date], now: datetime) -> list[tuple[date, dict[str, Any] | None, str | None]]:
    """(dia, visão, captured_at); visão None = sem dados sincronizados para o dia. Leitura local de arquivo."""
    result: list[tuple[date, dict[str, Any] | None, str | None]] = []
    for day in days:
        snapshot = agenda_sync.load_snapshot_for_day(day)
        if snapshot_covers(snapshot, day) and snapshot is not None:
            result.append(
                (day, agenda_view.build_day_view(snapshot.events, day, now, snapshot.captured_at), snapshot.captured_at)
            )
        else:
            result.append((day, None, snapshot.captured_at if snapshot else None))
    return result


def _freshness(views: list[tuple[date, dict[str, Any] | None, str | None]], now: datetime) -> str | None:
    """Frescor do snapshot mais recente entre os dias lidos (gerado pelo backend, fora do bloco não confiável)."""
    stamps = [(agenda_view.parse_captured_at(captured), captured) for _, _, captured in views]
    valid = [(parsed, raw) for parsed, raw in stamps if parsed is not None]
    if not valid:
        return None
    return agenda_view.freshness_line(max(valid, key=lambda item: item[0])[1], now)


def _clean_title(value: Any) -> str:
    text = " ".join(str(value or "sem título").split())
    return injection_guard.redact_secrets(text)[:TITLE_MAX_CHARS]


def _hhmm(iso: str) -> str:
    return datetime.fromisoformat(iso).astimezone(agenda_view.LOCAL_TZ).strftime("%H:%M")


def _event_line(event: dict[str, Any]) -> str:
    if event.get("all_day"):
        when = "dia inteiro"
    else:
        when = f"{_hhmm(event['start'])}-{_hhmm(event['end'])}"
    flags = (" (conflito de horário)" if event.get("conflict") else "") + (" [Teams]" if event.get("teams") else "")
    return f"- {when} {_clean_title(event.get('title'))}{flags}"


def _agenda_day_block(day: date, view: dict[str, Any] | None, captured_at: str | None, today: date) -> list[str]:
    label = day_label(day, today)
    if view is None:
        synced = f"última sincronização {captured_at}" if captured_at else "nenhuma sincronização"
        return [
            f"Agenda do Aurora, {label}: SEM DADOS sincronizados para esse dia ({synced}). Não afirme que está vazia."
        ]
    events = view["events"][:MAX_EVENTS_PER_DAY]
    if not events:
        return [f"Agenda do Aurora, {label}: nenhum evento."]
    total = len(view["events"])
    lines = [f"Agenda do Aurora, {label}: {total} evento{'s' if total != 1 else ''}."]
    lines.extend(_event_line(event) for event in events)
    return lines


def _agenda_guidance(has_events: bool, has_gap: bool) -> str:
    if has_gap:
        return "Diga que a agenda do Aurora não foi sincronizada para o dia pedido; não invente eventos."
    if has_events:
        return "Responda a partir dessa agenda. Não diga que não tem acesso à agenda: ela é a do Aurora."
    return (
        "Diga que na agenda do Aurora não há eventos nesse período. Só avise que e-mail não está conectado "
        "se a ferramenta `emails` responder `conectado:false`."
    )


async def agenda_context(session: AsyncSession, user_id: str, period: Period, now: datetime) -> str | None:
    """Bloco da agenda interna do período; None se o usuário não é o dono da agenda."""
    if user_id != await agenda_sync.owner_user_id(session):
        return None
    views = await asyncio.to_thread(_load_views, period.days, now)
    body: list[str] = []
    for day, view, captured_at in views:
        body.extend(_agenda_day_block(day, view, captured_at, now.date()))
    has_events = any(view and view["events"] for _, view, _ in views)
    has_gap = any(view is None for _, view, _ in views)
    wrapped = injection_guard.wrap_untrusted(SOURCE_AGENDA, "\n".join(body))
    guidance = _agenda_guidance(has_events, has_gap)
    fresh = _freshness(views, now)
    return f"{wrapped}\n{fresh}\n{guidance}" if fresh else f"{wrapped}\n{guidance}"


def _brief_lines(views: list[tuple[date, dict[str, Any] | None, str | None]], today: date) -> list[str]:
    lines: list[str] = []
    for day, view, _ in views:
        if view is None:  # sem snapshot para o dia: não afirma nada
            continue
        events = view["events"]
        label = day_label(day, today)
        if not events:
            lines.append(f"{label}: nenhum evento.")
            continue
        lines.append(f"{label}: {len(events)} evento{'s' if len(events) != 1 else ''}.")
        lines.extend(_event_line(event) for event in events[:BRIEF_MAX_EVENTS])
        if len(events) > BRIEF_MAX_EVENTS:
            lines.append(f"- (+{len(events) - BRIEF_MAX_EVENTS} mais)")
    return lines


async def brief_context(
    session: AsyncSession, user_id: str, now: datetime, skip: set[date] | None = None
) -> str | None:
    """Resumo mínimo de hoje e amanhã da agenda interna; None sem snapshot ou fora do dono."""
    days = [now.date() + timedelta(days=offset) for offset in range(BRIEF_DAYS)]
    days = [day for day in days if day not in (skip or set())]
    if not days or user_id != await agenda_sync.owner_user_id(session):
        return None
    views = await asyncio.to_thread(_load_views, days, now)
    lines = _brief_lines(views, now.date())
    if not lines:
        return None
    wrapped = injection_guard.wrap_untrusted(SOURCE_AGENDA, "Resumo da agenda do Aurora:\n" + "\n".join(lines))
    fresh = _freshness(views, now)
    return f"{wrapped}\n{fresh}" if fresh else wrapped


# ------------------------------------------------------------------- tarefas


async def tasks_context(session: AsyncSession, period: Period) -> str:
    """Tarefas abertas com prazo até o fim do período (atrasadas incluídas)."""
    rows = list(
        (
            await session.execute(
                select(Task)
                .where(Task.status == "open", Task.end_date <= period.end)
                .order_by(Task.end_date, Task.created_at)
                .limit(MAX_TASKS)
            )
        ).scalars()
    )
    if not rows:
        return f"Tarefas abertas do Aurora com prazo até {period.end:%d/%m/%Y}: nenhuma."
    lines = [f"Tarefas abertas do Aurora com prazo até {period.end:%d/%m/%Y}:"]
    lines.extend(f"- {_clean_title(task.title)} (prazo {task.end_date:%d/%m})" for task in rows)
    return injection_guard.wrap_untrusted(SOURCE_TAREFAS, "\n".join(lines))


# ---------------------------------------------------------------- composição


async def build_context(session: AsyncSession, user_id: str, text: str, now: datetime) -> str | None:
    """Bloco de contexto interno do turno: agenda/tarefas pedidas e o resumo de hoje e amanhã.

    None quando não há nada a acrescentar (sem pedido de agenda/tarefas e sem snapshot de agenda).
    """
    agenda, tasks = wants_agenda(text), wants_tasks(text)
    period = resolve_period(text, now.date())
    parts: list[str] = []
    if agenda:
        block = await agenda_context(session, user_id, period, now)
        if block:
            parts.append(block)
    if tasks:
        parts.append(await tasks_context(session, period))
    brief = await brief_context(session, user_id, now, set(period.days) if agenda else None)
    if brief:
        parts.append(brief)
    if not parts:
        return None
    return "\n".join([CONTEXT_HEADER, *parts, CONTEXT_FOOTER])
