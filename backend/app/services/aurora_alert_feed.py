"""Aurora L7 · feed do sino: leitura tolerante de `alerts.jsonl` + marca de leitura por usuário.

Não altera o contrato de `aurora_alerts` (que só grava). Aqui o arquivo é lido:

  * linhas inválidas (JSON quebrado, sem `at`/`title`, `at` não-ISO) são puladas e só a
    contagem é logada, nunca o conteúdo;
  * `id` estável do alerta = sha1(f"{at}|{title}") em hex, primeiros 16 caracteres, com `at`
    exatamente como está no arquivo;
  * `level` desconhecido vira "importante" (mesma normalização de `aurora_alerts.emit`);
  * `source` ausente vira "aurora" (arquivo antigo do script do host não grava source);
  * lê no máximo as MAX_LINES linhas mais recentes do arquivo;
  * `seen` = `at <= seen_until` do usuário (sem marca = tudo não lido).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuroraAlertSeen
from app.services import aurora_alerts

logger = logging.getLogger(__name__)

MAX_LINES = 5000
DEFAULT_LEVEL = "importante"
DEFAULT_SOURCE = "aurora"
_TZ = ZoneInfo("America/Sao_Paulo")


@dataclass(frozen=True)
class FeedAlert:
    id: str
    at_raw: str
    at: datetime
    level: str
    title: str
    body: str
    source: str


def to_utc(value: datetime) -> datetime:
    """Sem offset = horário de Brasília (como o script do host grava)."""
    return (value if value.tzinfo else value.replace(tzinfo=_TZ)).astimezone(timezone.utc)


def _db_utc(value: datetime) -> datetime:
    """Datetime lido do banco: sem offset (SQLite) é UTC, não Brasília."""
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def alert_id(at_raw: str, title: str) -> str:
    return hashlib.sha1(f"{at_raw}|{title}".encode(), usedforsecurity=False).hexdigest()[:16]


def _parse_line(line: str) -> FeedAlert | None:
    try:
        data = json.loads(line)
        at_raw = data["at"]
        title = data["title"]
        if not isinstance(at_raw, str) or not isinstance(title, str) or not title:
            return None
        moment = to_utc(datetime.fromisoformat(at_raw))
    except (ValueError, KeyError, TypeError):
        return None
    level = data.get("level")
    body = data.get("body")
    source = data.get("source")
    return FeedAlert(
        id=alert_id(at_raw, title),
        at_raw=at_raw,
        at=moment,
        level=level if level in aurora_alerts.LEVELS else DEFAULT_LEVEL,
        title=title,
        body=body if isinstance(body, str) else "",
        source=source if isinstance(source, str) and source else DEFAULT_SOURCE,
    )


def _read_alerts_sync() -> list[FeedAlert]:
    path = aurora_alerts.alerts_file()
    try:
        with path.open(encoding="utf-8", errors="replace") as handle:
            lines = deque((ln for ln in handle if ln.strip()), maxlen=MAX_LINES)
    except OSError:
        return []
    alerts: list[FeedAlert] = []
    skipped = 0
    for line in lines:
        alert = _parse_line(line)
        if alert is None:
            skipped += 1
        else:
            alerts.append(alert)
    if skipped:
        logger.warning("aurora_alerts_lines_skipped", extra={"count": skipped})
    # Mais recente primeiro; empate mantém a ordem inversa do arquivo.
    alerts.reverse()
    alerts.sort(key=lambda a: a.at, reverse=True)
    return alerts


async def read_alerts() -> list[FeedAlert]:
    return await asyncio.to_thread(_read_alerts_sync)


def is_seen(alert: FeedAlert, seen_until: datetime | None) -> bool:
    return seen_until is not None and alert.at <= seen_until


def unread_count(alerts: list[FeedAlert], seen_until: datetime | None) -> int:
    return sum(1 for a in alerts if not is_seen(a, seen_until))


def to_item(alert: FeedAlert, seen_until: datetime | None) -> dict[str, Any]:
    return {
        "id": alert.id,
        "at": alert.at_raw,
        "level": alert.level,
        "title": alert.title,
        "body": alert.body,
        "source": alert.source,
        "seen": is_seen(alert, seen_until),
    }


def select_page(
    alerts: list[FeedAlert],
    seen_until: datetime | None,
    since: datetime | None,
    unread_only: bool,
    limit: int,
    offset: int,
) -> tuple[list[dict[str, Any]], int]:
    """Aplica filtros e paginação. Devolve (itens da página, total após filtros)."""
    filtered = [a for a in alerts if (since is None or a.at >= since) and not (unread_only and is_seen(a, seen_until))]
    page = filtered[offset : offset + limit]
    return [to_item(a, seen_until) for a in page], len(filtered)


async def get_seen_until(session: AsyncSession, user_id: str) -> datetime | None:
    row = await session.get(AuroraAlertSeen, user_id)
    if row is None:
        return None
    return _db_utc(row.seen_until)


async def mark_seen(session: AsyncSession, user_id: str, until: datetime) -> datetime:
    """Grava seen_until = max(atual, until). `until` nunca passa de agora (não esconde alertas futuros)."""
    target = min(to_utc(until), datetime.now(timezone.utc))
    row = await session.get(AuroraAlertSeen, user_id)
    if row is None:
        session.add(AuroraAlertSeen(user_id=user_id, seen_until=target))
        await session.commit()
        return target
    current = _db_utc(row.seen_until)
    if target > current:
        row.seen_until = target
        await session.commit()
        return target
    return current
