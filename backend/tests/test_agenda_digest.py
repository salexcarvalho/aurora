"""Resumo da agenda interna no contexto do Aurora (briefing/conselho) e na ferramenta dos especialistas."""

from __future__ import annotations

import json
from datetime import datetime
from types import SimpleNamespace

import pytest
import pytest_asyncio

from app.models import Agent
from app.services import agenda_digest, agenda_sync, agenda_view, auth, briefing
from app.services.agent_registry import DayContext

NOW = datetime(2026, 11, 14, 10, 0, tzinfo=agenda_view.LOCAL_TZ)  # sábado


def _event(title: str, start: str, end: str, **extra) -> dict:
    return {"title": title, "start": start, "end": end, "organizer": "x@example.com", **extra}


def _write(root, days: list[str], events: list[dict]) -> None:
    payload = {"captured_at": "2026-11-14T08:00:00-03:00", "days": days, "events": events}
    (root / "latest.json").write_text(json.dumps(payload), encoding="utf-8")


@pytest.fixture
def agenda_dir(monkeypatch, tmp_path):
    root = tmp_path / "agenda"
    root.mkdir()
    monkeypatch.setattr(agenda_sync.settings, "agenda_dir", str(root))
    return root


@pytest_asyncio.fixture
async def db(session_factory):
    async with session_factory() as session:
        yield session


@pytest_asyncio.fixture
async def owner(db):
    return await auth.create_owner(db, "owner@example.com", "strong-password", "Owner")


def _two_days(agenda_dir) -> None:
    _write(
        agenda_dir,
        ["2026-11-14", "2026-11-15"],
        [
            _event("Daily", "2026-11-14T09:00:00-03:00", "2026-11-14T09:30:00-03:00", teams=True),
            _event("Revisão", "2026-11-14T09:15:00-03:00", "2026-11-14T10:00:00-03:00"),
            _event("Planejamento", "2026-11-15T14:00:00-03:00", "2026-11-15T15:00:00-03:00"),
        ],
    )


def test_digest_lists_today_and_tomorrow_with_conflict_flag(agenda_dir):
    _two_days(agenda_dir)

    text = agenda_digest.digest_text(2, NOW)

    assert "Agenda hoje, sáb 14/11: 2 evento(s)." in text
    assert "- 09:00-09:30 Daily (conflito) [Teams]" in text
    assert "Agenda amanhã, dom 15/11: 1 evento(s)." in text
    assert "- 14:00-15:00 Planejamento" in text
    assert "DADOS_NAO_CONFIAVEIS fonte=agenda" in text
    assert "não diga que não tem acesso à agenda" in text


def test_digest_detailed_adds_conflicts_and_free_blocks(agenda_dir):
    _two_days(agenda_dir)

    text = agenda_digest.digest_text(1, NOW, detailed=True)

    assert "conflito: Daily x Revisão" in text
    assert "janelas livres (>=60 min):" in text
    assert "horas ocupadas:" in text


def test_digest_marks_unsynced_day_instead_of_claiming_empty(agenda_dir):
    _write(agenda_dir, ["2026-11-14"], [])

    text = agenda_digest.digest_text(2, NOW)

    assert "Agenda hoje, sáb 14/11: nenhum evento." in text
    assert "Agenda amanhã, dom 15/11: SEM DADOS sincronizados" in text


def test_digest_without_snapshot_reports_never_synced(agenda_dir):
    assert "SEM DADOS sincronizados (nunca)" in agenda_digest.digest_text(1, NOW)


def test_digest_redacts_secrets_in_titles(agenda_dir):
    secret = "sk-ant-" + "a" * 30
    _write(
        agenda_dir,
        ["2026-11-14"],
        [_event(f"Chave {secret}", "2026-11-14T09:00:00-03:00", "2026-11-14T10:00:00-03:00")],
    )

    text = agenda_digest.digest_text(1, NOW)

    assert secret not in text
    assert "[REDACTED]" in text


def test_digest_caps_events_per_day(agenda_dir):
    events = [
        _event(
            f"Evento {i}",
            f"2026-11-14T{8 + i // 2:02d}:{(i % 2) * 30:02d}:00-03:00",
            f"2026-11-14T{8 + i // 2:02d}:{(i % 2) * 30 + 10:02d}:00-03:00",
        )
        for i in range(12)
    ]
    _write(agenda_dir, ["2026-11-14"], events)

    text = agenda_digest.digest_text(1, NOW)

    assert "12 evento(s)" in text
    assert "... mais 4 evento(s)" in text


async def test_owner_digest_is_empty_for_other_user_and_without_owner(db, agenda_dir):
    _two_days(agenda_dir)
    assert await agenda_digest.owner_digest(db, None, NOW) == ""  # sem dono cadastrado

    owner = await auth.create_owner(db, "owner@example.com", "strong-password", "Owner")
    assert await agenda_digest.owner_digest(db, "outro-usuario", NOW) == ""
    assert "Daily" in await agenda_digest.owner_digest(db, owner.id, NOW)
    assert "Daily" in await agenda_digest.owner_digest(db, None, NOW)  # rotina do sistema


# ------------------------------------------------------------------ contexto do briefing


async def test_gather_context_carries_agenda_into_prompt_text(db, owner, agenda_dir, monkeypatch):
    _two_days(agenda_dir)
    monkeypatch.setattr(briefing, "datetime", SimpleNamespace(now=lambda tz=None: NOW))

    ctx = await briefing._gather_context(db, owner.id)

    text = ctx.as_text()
    assert "Agenda interna (hoje e amanhã):" in text
    assert "Planejamento" in text
    assert "Memórias relevantes:" in text  # texto base do DayContext preservado


async def test_gather_context_for_other_user_has_no_agenda(db, owner, agenda_dir):
    _two_days(agenda_dir)

    ctx = await briefing._gather_context(db, "outro-usuario")

    assert ctx.agenda == ""
    assert "Agenda interna" not in ctx.as_text()


async def test_gather_context_survives_agenda_failure(db, owner, monkeypatch):
    async def boom(*_args, **_kwargs):
        raise OSError("disco")

    monkeypatch.setattr(briefing.agenda_digest, "owner_digest", boom)

    ctx = await briefing._gather_context(db, owner.id)

    assert ctx.agenda == ""


def test_scoped_context_keeps_agenda():
    ctx = briefing.BriefingContext(today="2026-11-14", agenda="AGENDA")
    agent = Agent(id="orbita", name="Órbita", role="Comunicação", color="#fff", system_prompt="")

    scoped = briefing._filter_context_for_agent(ctx, agent)

    assert scoped.agenda == "AGENDA"
    assert "AGENDA" in scoped.as_text()


def test_plain_day_context_text_is_unchanged_without_agenda():
    plain = DayContext(today="2026-11-14")
    assert briefing.BriefingContext(today="2026-11-14").as_text() == plain.as_text()
