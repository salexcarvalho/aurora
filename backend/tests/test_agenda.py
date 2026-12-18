"""Agenda do Outlook: cálculo do dia, sync idempotente e endpoint."""

from __future__ import annotations

import asyncio
import json
import shutil
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.models import CalendarEvent, IntegrationAccount
from app.services import agenda_sync, agenda_view, auth

FIXTURE = Path(__file__).parent / "fixtures" / "agenda" / "latest.json"
TZ = agenda_view.LOCAL_TZ
MONDAY = date(2026, 11, 16)


def _now(hour: int, minute: int = 0, day: date = MONDAY) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=TZ)


def _fixture_data() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


@pytest.fixture
def agenda_dir(monkeypatch, tmp_path):
    root = tmp_path / "agenda"
    root.mkdir()
    shutil.copy(FIXTURE, root / "latest.json")
    monkeypatch.setattr(agenda_sync.settings, "agenda_dir", str(root))
    return root


def _events() -> list[dict]:
    return agenda_view.normalize_events(_fixture_data()["events"])


# ---------- cálculo puro ----------


def test_day_view_filters_free_and_canceled_and_sorts():
    view = agenda_view.build_day_view(_events(), MONDAY, _now(7), "cap")
    titles = [e["title"] for e in view["events"]]
    assert titles == ["Reuniao Alfa", "Reuniao Beta", "Planejamento"]
    assert "Almoco livre" not in titles
    assert "Cancelada: Sync" not in titles
    assert view["captured_at"] == "cap"
    assert view["date"] == "2026-11-16"


def test_all_day_free_event_is_excluded_and_does_not_count():
    view = agenda_view.build_day_view(_events(), MONDAY, _now(7))
    assert all(not e["all_day"] for e in view["events"])


def test_conflicts_and_flags():
    view = agenda_view.build_day_view(_events(), MONDAY, _now(7))
    assert len(view["conflicts"]) == 1
    conflict = view["conflicts"][0]
    assert {conflict["a_title"], conflict["b_title"]} == {"Reuniao Alfa", "Reuniao Beta"}
    assert conflict["overlap_minutes"] == 30
    flagged = {e["title"] for e in view["events"] if e["conflict"]}
    assert flagged == {"Reuniao Alfa", "Reuniao Beta"}


def test_busy_hours_is_union_not_sum():
    view = agenda_view.build_day_view(_events(), MONDAY, _now(7))
    # 09:00-10:30 (união Alfa+Beta = 1,5h) + 15:00-16:00 (1h)
    assert view["busy_hours"] == 2.5


def test_free_blocks_between_8_and_18_min_60():
    view = agenda_view.build_day_view(_events(), MONDAY, _now(7))
    blocks = [(b["start"][11:16], b["end"][11:16], b["minutes"]) for b in view["free_blocks"]]
    assert blocks == [("08:00", "09:00", 60), ("10:30", "15:00", 270), ("16:00", "18:00", 120)]


def test_free_blocks_drop_gaps_under_60():
    raw = [
        {"title": "A", "start": "2026-11-16T08:00:00-03:00", "end": "2026-11-16T08:30:00-03:00"},
        {"title": "B", "start": "2026-11-16T09:00:00-03:00", "end": "2026-11-16T17:30:00-03:00"},
    ]
    view = agenda_view.build_day_view(agenda_view.normalize_events(raw), MONDAY, _now(7))
    assert view["free_blocks"] == []


def test_next_event_today_is_first_after_now():
    view = agenda_view.build_day_view(_events(), MONDAY, _now(9, 15))
    assert view["next_event"]["title"] == "Reuniao Beta"
    after_all = agenda_view.build_day_view(_events(), MONDAY, _now(17))
    assert after_all["next_event"] is None


def test_next_event_other_day_is_first_of_day():
    other = date(2026, 11, 17)
    view = agenda_view.build_day_view(_events(), other, _now(23, day=MONDAY))
    assert view["next_event"]["title"] == "Daily"


def test_empty_day():
    view = agenda_view.build_day_view([], MONDAY, _now(7))
    assert view["events"] == [] and view["busy_hours"] == 0
    assert view["free_blocks"][0]["minutes"] == 600
    assert view["next_event"] is None


def test_invalid_events_are_skipped():
    assert (
        agenda_view.normalize_events([{"title": "x"}, "lixo", {"title": 1, "start": "2026-11-16T09:00:00-03:00"}]) == []
    )


# ---------- leitura de arquivo ----------


def test_load_snapshot_tolerates_missing_and_invalid(tmp_path, caplog):
    assert agenda_sync.load_snapshot(tmp_path / "nao-existe.json") is None
    bad = tmp_path / "latest.json"
    bad.write_text("{not json", encoding="utf-8")
    assert agenda_sync.load_snapshot(bad) is None
    bad.write_text(json.dumps({"events": "x"}), encoding="utf-8")
    assert agenda_sync.load_snapshot(bad) is None


def test_load_snapshot_for_day_falls_back_to_daily_file(agenda_dir):
    daily = _fixture_data()
    daily.pop("days")
    daily["date"] = "2026-11-20"
    daily["events"] = [daily["events"][-1]]
    (agenda_dir / "2026-11-20.json").write_text(json.dumps(daily), encoding="utf-8")
    snap = agenda_sync.load_snapshot_for_day(date(2026, 11, 20), agenda_dir)
    assert snap is not None and len(snap.events) == 1


# ---------- sync ----------


@pytest.fixture
async def owner_id(session_factory):
    async with session_factory() as s:
        user = await auth.create_owner(s, "owner@example.com", "strong-password", "Owner")
        return user.id


async def _count(session) -> int:
    return await session.scalar(select(func.count(CalendarEvent.id)))


async def test_sync_upserts_and_is_idempotent(session_factory, owner_id, agenda_dir):
    async with session_factory() as s:
        first = await agenda_sync.sync_once(s, agenda_dir)
        assert first == {"created": 7, "updated": 0, "removed": 0, "total": 7}
        assert await _count(s) == 7
        second = await agenda_sync.sync_once(s, agenda_dir)
        assert second == {"created": 0, "updated": 0, "removed": 0, "total": 7}
        assert await _count(s) == 7
        account = (await s.execute(select(IntegrationAccount))).scalar_one()
        assert account.provider == "outlook-web" and account.status == "local_file"
        assert account.user_id == owner_id
        canceled = (await s.execute(select(CalendarEvent).where(CalendarEvent.title.like("Cancelada%")))).scalar_one()
        assert canceled.status == "cancelled"


def test_log_sync_ok_does_not_collide_with_logrecord_attrs(caplog):
    # Regressão: extra={"created": ...} levantava KeyError (LogRecord.created reservado).
    with caplog.at_level("INFO", logger=agenda_sync.logger.name):
        agenda_sync._log_sync_ok({"created": 3, "updated": 1, "removed": 0, "total": 4})
    assert "agenda_sync_ok created=3 updated=1 removed=0 total=4" in caplog.text


async def test_sync_updates_changed_event(session_factory, owner_id, agenda_dir):
    async with session_factory() as s:
        await agenda_sync.sync_once(s, agenda_dir)
        data = _fixture_data()
        data["events"][0]["end"] = "2026-11-16T10:15:00-03:00"
        (agenda_dir / "latest.json").write_text(json.dumps(data), encoding="utf-8")
        result = await agenda_sync.sync_once(s, agenda_dir)
        assert result["updated"] == 1 and result["created"] == 0


async def test_sync_removes_vanished_events_inside_window_only(session_factory, owner_id, agenda_dir):
    async with session_factory() as s:
        await agenda_sync.sync_once(s, agenda_dir)
        account = (await s.execute(select(IntegrationAccount))).scalar_one()
        outside = CalendarEvent(
            user_id=owner_id,
            account_id=account.id,
            provider_event_id="fora-da-janela",
            title="Fora",
            starts_at=datetime(2026, 12, 1, 12, tzinfo=timezone.utc),
            ends_at=datetime(2026, 12, 1, 13, tzinfo=timezone.utc),
        )
        s.add(outside)
        await s.commit()
        data = _fixture_data()
        data["events"] = [e for e in data["events"] if e["title"] != "Reuniao Beta"]
        (agenda_dir / "latest.json").write_text(json.dumps(data), encoding="utf-8")
        result = await agenda_sync.sync_once(s, agenda_dir)
        assert result["removed"] == 1
        titles = set((await s.execute(select(CalendarEvent.title))).scalars().all())
        assert "Reuniao Beta" not in titles and "Fora" in titles


async def test_sync_without_file_or_owner_is_noop(session_factory, tmp_path, agenda_dir):
    async with session_factory() as s:
        assert await agenda_sync.sync_once(s, tmp_path / "vazio") is None
        # arquivo existe, mas não há usuário owner
        assert await agenda_sync.sync_once(s, agenda_dir) is None
        assert await _count(s) == 0


async def test_unique_constraint_account_event(session_factory, owner_id, agenda_dir):
    async with session_factory() as s:
        await agenda_sync.sync_once(s, agenda_dir)
        row = (await s.execute(select(CalendarEvent).limit(1))).scalar_one()
        s.add(
            CalendarEvent(
                user_id=owner_id,
                account_id=row.account_id,
                provider_event_id=row.provider_event_id,
                title="dup",
                starts_at=row.starts_at + timedelta(hours=1),
                ends_at=row.ends_at + timedelta(hours=1),
            )
        )
        with pytest.raises(IntegrityError):
            await s.commit()


# ---------- endpoint ----------


async def test_endpoint_contract(client, agenda_dir):
    response = await client.get("/api/aurora/agenda/today", params={"date": "2026-11-16"})
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"date", "captured_at", "events", "conflicts", "free_blocks", "busy_hours", "next_event"}
    assert body["captured_at"] == "2026-11-16T07:30:00-03:00"
    assert body["busy_hours"] == 2.5
    assert set(body["events"][0]) == {
        "id", "title", "start", "end", "all_day", "organizer", "status", "recurring", "teams", "join_url", "conflict",
    }  # fmt: skip
    assert len(body["conflicts"]) == 1


async def test_endpoint_defaults_to_today_and_handles_missing_file(client, monkeypatch, tmp_path):
    monkeypatch.setattr(agenda_sync.settings, "agenda_dir", str(tmp_path / "nada"))
    response = await client.get("/api/aurora/agenda/today")
    assert response.status_code == 200
    body = response.json()
    assert body["date"] == datetime.now(TZ).date().isoformat()
    assert body["captured_at"] is None and body["events"] == []


async def test_endpoint_rejects_bad_date(client, agenda_dir):
    assert (await client.get("/api/aurora/agenda/today", params={"date": "16/11/2026"})).status_code == 422
    assert (await client.get("/api/aurora/agenda/today", params={"date": "2026-13-45"})).status_code == 422


async def test_endpoint_requires_auth(client, agenda_dir):
    from httpx import ASGITransport, AsyncClient

    from app.main import app

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as anon:
        assert (await anon.get("/api/aurora/agenda/today")).status_code == 401


async def test_endpoint_forbidden_for_non_owner(client, session_factory, agenda_dir):
    from httpx import ASGITransport, AsyncClient

    from app.main import app
    from app.models import User, UserRole

    async with session_factory() as s:
        other = User(email="viewer@example.com", name="Viewer", password_hash=auth.hash_password("strong-password"))
        s.add(other)
        await s.flush()
        s.add(UserRole(user_id=other.id, role_id="viewer"))
        await s.commit()
        grants = await auth.user_permissions(s, other.id)
        assert "integrations.read" in grants
        token = auth.create_access_token(other, grants)

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"Authorization": f"Bearer {token}"},
    ) as viewer:
        assert (await viewer.get("/api/aurora/agenda/today")).status_code == 403
    # o owner (cliente padrão) continua com acesso
    assert (await client.get("/api/aurora/agenda/today", params={"date": "2026-11-16"})).status_code == 200


# ---------- link da reunião (join_url) e frescor ----------

JOIN = "https://teams.microsoft.com/l/meetup-join/abc"


def _raw(**extra) -> dict:
    return {"title": "Daily", "start": "2026-11-16T09:00:00-03:00", "end": "2026-11-16T09:15:00-03:00", **extra}


@pytest.mark.parametrize("key", ["join_url", "joinUrl", "onlineMeetingUrl", "online_meeting_url", "teams_url"])
def test_join_url_is_captured_from_known_keys(key):
    event = agenda_view.normalize_event(_raw(teams=True, **{key: f"  {JOIN} "}))
    assert event is not None and event["join_url"] == JOIN
    view = agenda_view.build_day_view([event], MONDAY, _now(8))
    assert view["events"][0]["join_url"] == JOIN


@pytest.mark.parametrize("value", [None, "", "javascript:alert(1)", "teams.microsoft.com/x", "https://a b", 42])
def test_join_url_rejects_invalid_values(value):
    event = agenda_view.normalize_event(_raw(join_url=value))
    assert event is not None and event["join_url"] is None


def test_join_url_absent_in_collector_fixture():
    assert all(e["join_url"] is None for e in _events())


def test_freshness_line_same_day_and_stale():
    fresh = agenda_view.freshness_line("2026-11-16T09:30:00-03:00", _now(10))
    assert fresh == "Agenda sincronizada às 09:30."
    stale = agenda_view.freshness_line("2026-11-16T07:00:00-03:00", _now(10))
    assert stale is not None and "às 07:00" in stale and "desatualizada" in stale
    old = agenda_view.freshness_line("2026-11-13T13:51:27-03:00", _now(10))
    assert old is not None and "em 13/11 às 13:51" in old and "desatualizada" in old


def test_freshness_line_without_valid_captured_at():
    assert agenda_view.freshness_line(None, _now(10)) is None
    assert agenda_view.freshness_line("lixo", _now(10)) is None


async def test_dispatcher_disabled_when_interval_is_zero(monkeypatch):
    monkeypatch.setattr(agenda_sync.settings, "agenda_sync_interval_minutes", 0)
    worker = agenda_sync.AgendaDispatcher()
    await worker.start()
    assert worker.is_alive() is False
    await worker.stop()


async def test_dispatcher_runs_at_boot_without_blocking(monkeypatch):
    calls: list[int] = []

    async def fake_sync_once(_session):
        calls.append(1)
        return None

    monkeypatch.setattr(agenda_sync.settings, "agenda_sync_interval_minutes", 15)
    monkeypatch.setattr(agenda_sync, "sync_once", fake_sync_once)
    monkeypatch.setattr(agenda_sync, "_warn_if_stale", lambda: None)
    worker = agenda_sync.AgendaDispatcher()
    await worker.start()
    assert worker.is_alive() is True
    for _ in range(50):
        if calls:
            break
        await asyncio.sleep(0.02)
    await worker.stop()
    assert calls == [1]


def test_warn_if_stale_logs_without_content(agenda_dir, caplog):
    stamp = (datetime.now(timezone.utc) - timedelta(hours=5)).isoformat()
    payload = {"captured_at": stamp, "events": [_raw(join_url=JOIN)]}
    (agenda_dir / "latest.json").write_text(json.dumps(payload), encoding="utf-8")
    with caplog.at_level("WARNING"):
        agenda_sync._warn_if_stale()
    assert any("agenda_snapshot_stale age_hours=5" in r.getMessage() for r in caplog.records)
    assert "http" not in caplog.text


def test_warn_if_stale_is_silent_when_fresh(agenda_dir, caplog):
    payload = {"captured_at": datetime.now(timezone.utc).isoformat(), "events": []}
    (agenda_dir / "latest.json").write_text(json.dumps(payload), encoding="utf-8")
    with caplog.at_level("WARNING"):
        agenda_sync._warn_if_stale()
    assert "agenda_snapshot_stale" not in caplog.text
