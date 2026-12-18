"""L6 · envio da agenda ao Meetbot: payload, janela, resiliência e status."""

from __future__ import annotations

import json
import logging
from datetime import date, datetime
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.config import get_settings
from app.db import get_session
from app.routers import aurora_meetbot
from app.services import agenda_sync, agenda_view, auth, meetbot_sync

TZ = agenda_view.LOCAL_TZ
FIXTURE = Path(__file__).parent / "fixtures" / "agenda" / "latest.json"
TOKEN = "tok-secreto-123"
MONDAY = datetime(2026, 11, 16, 8, 0, tzinfo=TZ)
FRIDAY = datetime(2026, 11, 13, 8, 0, tzinfo=TZ)
SATURDAY = datetime(2026, 11, 14, 9, 0, tzinfo=TZ)
SUNDAY = datetime(2026, 11, 15, 9, 0, tzinfo=TZ)
URL = "http://meetbot.test"


class Recorder:
    """Transporte httpx falso: grava as requisições e responde por script."""

    def __init__(self, statuses: list[int] | None = None, raise_error: bool = False) -> None:
        self.calls: list[httpx.Request] = []
        self.statuses = statuses or []
        self.raise_error = raise_error

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        if self.raise_error:
            raise httpx.ConnectError("recusou", request=request)
        status = self.statuses.pop(0) if self.statuses else 200
        return httpx.Response(status, json={"ok": True})

    def bodies(self) -> list[dict]:
        return [json.loads(c.content) for c in self.calls]


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), "alerts_dir", str(tmp_path / "alerts"))
    monkeypatch.setattr(get_settings(), "meetbot_url", URL)
    monkeypatch.setattr(get_settings(), "meetbot_agent_token", TOKEN)
    monkeypatch.setattr(meetbot_sync, "BACKOFF_SECONDS", (0.0, 0.0))
    monkeypatch.setattr(meetbot_sync, "_disabled_logged", False)
    monkeypatch.setattr(meetbot_sync, "_transport", None)


@pytest.fixture
def alerts(monkeypatch):
    emitted: list[tuple[str, str, str]] = []
    monkeypatch.setattr(
        meetbot_sync.aurora_alerts, "emit", lambda level, title, body: emitted.append((level, title, body))
    )
    return emitted


def _install(monkeypatch, recorder: Recorder) -> Recorder:
    monkeypatch.setattr(meetbot_sync, "_transport", httpx.MockTransport(recorder))
    return recorder


def _events() -> list[dict]:
    return agenda_view.normalize_events(json.loads(FIXTURE.read_text(encoding="utf-8"))["events"])


# ---------- payload ----------


def test_payload_filters_free_and_canceled_and_uses_event_id_as_uid():
    events = _events()
    payload = meetbot_sync.build_payload(events, date(2026, 11, 16), MONDAY)
    assert payload["source"] == "aurora-outlook"
    assert payload["date"] == "2026-11-16"
    titles = [e["title"] for e in payload["events"]]
    assert titles == ["Reuniao Alfa", "Reuniao Beta", "Planejamento"]
    alfa = payload["events"][0]
    assert alfa["uid"] == agenda_view.event_id("Reuniao Alfa", "2026-11-16T09:00:00-03:00")
    assert alfa == {
        "uid": alfa["uid"],
        "title": "Reuniao Alfa",
        "start": "2026-11-16T09:00:00-03:00",
        "end": "2026-11-16T10:00:00-03:00",
        "organizer": "Pessoa Um",
        "teams": None,
        "status": "Busy",
        "recurring": True,
    }


def _teams_for(join_url, teams_flag=True) -> object:
    raw = {
        "title": "Reuniao Teams",
        "start": "2026-11-16T09:00:00-03:00",
        "end": "2026-11-16T10:00:00-03:00",
        "teams": teams_flag,
    }
    if join_url is not None:
        raw["join_url"] = join_url
    payload = meetbot_sync.build_payload(agenda_view.normalize_events([raw]), date(2026, 11, 16), MONDAY)
    return payload["events"][0]["teams"]


def test_teams_never_boolean_and_https_join_url_is_sent():
    url = "https://teams.microsoft.com/l/meetup-join/abc"
    assert _teams_for(url) == url
    for value in (_teams_for(None), _teams_for(None, teams_flag=False), _teams_for(url)):
        assert not isinstance(value, bool)


def test_teams_null_when_http_or_missing_or_too_long():
    assert _teams_for("http://teams.microsoft.com/l/meetup-join/abc") is None
    assert _teams_for(None) is None
    assert _teams_for("https://t.example/" + "a" * 2000) is None


def test_payload_respects_contract_limits_and_omits_confirm_empty():
    raws = [
        {
            "title": f"{'T' * 400} {i}",
            "start": "2026-11-16T09:00:00-03:00",
            "end": "2026-11-16T10:00:00-03:00",
            "organizer": "O" * 300,
            "status": "S" * 60,
        }
        for i in range(120)
    ]
    payload = meetbot_sync.build_payload(agenda_view.normalize_events(raws), date(2026, 11, 16), MONDAY)
    assert len(payload["events"]) == 100
    first = payload["events"][0]
    assert len(first["title"]) <= 300 and len(first["organizer"]) <= 200 and len(first["status"]) <= 40
    assert "confirmEmpty" not in payload
    empty = meetbot_sync.build_payload([], date(2026, 11, 16), MONDAY)
    assert empty["events"] == [] and "confirmEmpty" not in empty


def _raw(title: str, hour: int = 9) -> dict:
    return {
        "title": title,
        "start": f"2026-11-16T{hour:02d}:00:00-03:00",
        "end": f"2026-11-16T{hour:02d}:30:00-03:00",
    }


def test_payload_excludes_daily_meetings_by_whole_word_case_insensitive():
    raws = [
        _raw("Produto - Daily", 9),
        _raw("DAILY sync", 10),
        _raw("daily", 11),
        _raw("Dailymotion review", 12),
        _raw("Refinamento", 13),
    ]
    events = agenda_view.normalize_events(raws)
    payload = meetbot_sync.build_payload(events, date(2026, 11, 16), MONDAY)
    assert [e["title"] for e in payload["events"]] == ["Dailymotion review", "Refinamento"]
    _, skipped = meetbot_sync._build_day(events, date(2026, 11, 16), MONDAY)
    assert skipped == 3
    # O bom dia do Aurora continua vendo as dailies.
    view_titles = [e["title"] for e in agenda_view.build_day_view(events, date(2026, 11, 16), MONDAY)["events"]]
    assert "Produto - Daily" in view_titles


async def test_daily_not_sent_and_skipped_count_recorded_without_titles(monkeypatch, caplog):
    rec = _install(monkeypatch, Recorder())
    events = agenda_view.normalize_events([_raw("Equipe Daily", 9), _raw("Refinamento", 10)])
    with caplog.at_level(logging.INFO, logger="app.services.meetbot_sync"):
        result = await meetbot_sync.on_agenda_synced(events, now=MONDAY)
    assert result == {"days": 2, "sent": 1, "skipped_daily": 1, "error": None}
    assert [e["title"] for e in rec.bodies()[0]["events"]] == ["Refinamento"]
    assert json.loads(meetbot_sync.state_file().read_text(encoding="utf-8"))["skipped_daily"] == 1
    assert meetbot_sync.get_status()["last_count"] == 1
    assert "Daily" not in caplog.text


def test_target_days_skip_weekend():
    assert meetbot_sync.target_days(MONDAY) == [date(2026, 11, 16), date(2026, 11, 17)]
    assert meetbot_sync.target_days(FRIDAY) == [date(2026, 11, 13)]  # amanhã é sábado
    assert meetbot_sync.target_days(SATURDAY) == []
    assert meetbot_sync.target_days(SUNDAY) == [date(2026, 11, 16)]  # hoje é domingo


# ---------- envio ----------


async def test_sends_today_and_tomorrow_with_bearer(monkeypatch):
    rec = _install(monkeypatch, Recorder())
    result = await meetbot_sync.on_agenda_synced(_events(), now=MONDAY)
    assert result == {"days": 2, "sent": 3, "skipped_daily": 1, "error": None}
    assert [str(c.url) for c in rec.calls] == [URL + "/api/agent/calendar/import"] * 2
    assert all(c.headers["Authorization"] == f"Bearer {TOKEN}" for c in rec.calls)
    assert [b["date"] for b in rec.bodies()] == ["2026-11-16", "2026-11-17"]
    assert [len(b["events"]) for b in rec.bodies()] == [3, 0]
    status = meetbot_sync.get_status()
    assert status["last_count"] == 3 and status["last_error"] is None
    assert status["last_sent_at"] == MONDAY.isoformat(timespec="seconds")


async def test_weekend_sends_nothing(monkeypatch):
    rec = _install(monkeypatch, Recorder())
    assert await meetbot_sync.on_agenda_synced(_events(), now=SATURDAY) is None
    assert rec.calls == []


async def test_friday_sends_only_friday(monkeypatch):
    rec = _install(monkeypatch, Recorder())
    await meetbot_sync.on_agenda_synced(_events(), now=FRIDAY)
    assert [b["date"] for b in rec.bodies()] == ["2026-11-13"]


# ---------- janela de 30 min ----------


async def test_window_blocks_resend_within_30_minutes(monkeypatch):
    rec = _install(monkeypatch, Recorder())
    await meetbot_sync.on_agenda_synced(_events(), now=MONDAY)
    assert len(rec.calls) == 2
    assert await meetbot_sync.on_agenda_synced(_events(), now=MONDAY.replace(minute=29)) is None
    assert len(rec.calls) == 2
    await meetbot_sync.on_agenda_synced(_events(), now=MONDAY.replace(minute=30))
    assert len(rec.calls) == 4


async def test_window_is_per_target_day(monkeypatch):
    rec = _install(monkeypatch, Recorder())
    await meetbot_sync.on_agenda_synced(_events(), now=MONDAY.replace(hour=23, minute=40))  # seg + ter
    assert len(rec.calls) == 2
    # 30+ min depois, já é terça 00:10: terça (já enviada há 30 min) e quarta (nova)
    nxt = datetime(2026, 11, 17, 0, 15, tzinfo=TZ)
    await meetbot_sync.on_agenda_synced(_events(), now=nxt)
    assert [b["date"] for b in rec.bodies()[2:]] == ["2026-11-17", "2026-11-18"]


# ---------- desligado ----------


async def test_without_token_is_disabled_and_logs_once(monkeypatch, caplog):
    monkeypatch.setattr(get_settings(), "meetbot_agent_token", "")
    rec = _install(monkeypatch, Recorder())
    with caplog.at_level(logging.INFO, logger="app.services.meetbot_sync"):
        for _ in range(3):
            assert await meetbot_sync.on_agenda_synced(_events(), now=MONDAY) is None
    assert rec.calls == []
    assert len([r for r in caplog.records if r.getMessage() == "meetbot_sync_disabled"]) == 1
    assert meetbot_sync.get_status()["enabled"] is False


async def test_token_never_logged(monkeypatch, caplog):
    _install(monkeypatch, Recorder(raise_error=True))
    with caplog.at_level(logging.DEBUG):
        await meetbot_sync.on_agenda_synced(_events(), now=MONDAY)
    assert TOKEN not in caplog.text
    assert TOKEN not in json.dumps(meetbot_sync.get_status())


# ---------- resiliência ----------


async def test_retries_then_succeeds(monkeypatch):
    rec = _install(monkeypatch, Recorder(statuses=[503, 500, 200, 200]))
    result = await meetbot_sync.on_agenda_synced(_events(), now=MONDAY)
    assert result["error"] is None
    assert len(rec.calls) == 4  # 3 tentativas no 1º dia + 1 no 2º
    assert meetbot_sync.get_status()["consecutive_failures"] == 0


async def test_client_error_is_not_retried(monkeypatch):
    rec = _install(monkeypatch, Recorder(statuses=[401, 401]))
    result = await meetbot_sync.on_agenda_synced(_events(), now=MONDAY)
    assert result["error"] == "HTTP 401"
    assert len(rec.calls) == 2  # uma por dia, sem retry


async def test_failure_does_not_consume_window(monkeypatch):
    rec = _install(monkeypatch, Recorder(raise_error=True))
    await meetbot_sync.on_agenda_synced(_events(), now=MONDAY)
    assert len(rec.calls) == 6  # 3 tentativas x 2 dias
    rec.raise_error = False
    await meetbot_sync.on_agenda_synced(_events(), now=MONDAY.replace(minute=5))
    assert len(rec.calls) == 8  # reenvia sem esperar 30 min


async def test_alert_once_after_three_failed_cycles_and_resets_on_success(monkeypatch, alerts):
    rec = _install(monkeypatch, Recorder(raise_error=True))
    for i in range(2):
        await meetbot_sync.on_agenda_synced(_events(), now=MONDAY.replace(minute=i))
    assert alerts == []
    for i in range(2, 6):
        await meetbot_sync.on_agenda_synced(_events(), now=MONDAY.replace(minute=i))
    assert len(alerts) == 1
    level, title, body = alerts[0]
    assert level == "importante" and "Meetbot" in title
    assert TOKEN not in body

    rec.raise_error = False
    await meetbot_sync.on_agenda_synced(_events(), now=MONDAY.replace(minute=10))
    assert meetbot_sync.get_status()["consecutive_failures"] == 0

    rec.raise_error = True
    for i in range(3):
        await meetbot_sync.on_agenda_synced(_events(), now=MONDAY.replace(hour=12 + i))
    assert len(alerts) == 2  # novo ciclo de falhas, novo (único) alerta


async def test_unexpected_error_is_swallowed(monkeypatch, caplog):
    async def boom(*_a, **_k):
        raise RuntimeError("bug interno")

    monkeypatch.setattr(meetbot_sync, "_send_days", boom)
    with caplog.at_level(logging.ERROR, logger="app.services.meetbot_sync"):
        assert await meetbot_sync.on_agenda_synced(_events(), now=MONDAY) is None
    assert any(r.getMessage() == "meetbot_sync_failed" for r in caplog.records)


# ---------- integração com agenda_sync ----------


@pytest.fixture
async def owner_id(session_factory):
    async with session_factory() as s:
        user = await auth.create_owner(s, "owner@example.com", "strong-password", "Owner")
        return user.id


@pytest.fixture
def agenda_dir(monkeypatch, tmp_path):
    root = tmp_path / "agenda"
    root.mkdir()
    (root / "latest.json").write_text(FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(agenda_sync.settings, "agenda_dir", str(root))
    return root


async def test_agenda_sync_calls_hook_after_success(monkeypatch, session_factory, owner_id, agenda_dir):
    seen: list[int] = []

    async def hook(events):
        seen.append(len(events))

    monkeypatch.setattr(agenda_sync.meetbot_sync, "on_agenda_synced", hook)
    async with session_factory() as s:
        result = await agenda_sync.sync_once(s)
    assert result["total"] == 7 and seen == [7]


async def test_agenda_sync_survives_meetbot_failure(monkeypatch, session_factory, owner_id, agenda_dir):
    _install(monkeypatch, Recorder(raise_error=True))
    real_hook = meetbot_sync.on_agenda_synced

    async def hook_on_weekday(events):
        # sync_once não injeta o relógio: fixa um dia útil para não depender do dia real
        return await real_hook(events, now=MONDAY)

    monkeypatch.setattr(agenda_sync.meetbot_sync, "on_agenda_synced", hook_on_weekday)
    async with session_factory() as s:
        result = await agenda_sync.sync_once(s)
    assert result["created"] == 7
    assert meetbot_sync.get_status()["last_error"] == "ConnectError"


async def test_agenda_sync_survives_hook_exception(monkeypatch, session_factory, owner_id, agenda_dir):
    async def boom(*_a, **_k):
        raise RuntimeError("falha inesperada")

    monkeypatch.setattr(meetbot_sync, "_run_cycle", boom)
    async with session_factory() as s:
        result = await agenda_sync.sync_once(s)
    assert result["created"] == 7


# ---------- endpoint ----------


@pytest.fixture
async def meetbot_client(session_factory):
    app = FastAPI()
    app.include_router(aurora_meetbot.router, prefix="/api")

    async def _override():
        async with session_factory() as s:
            yield s

    app.dependency_overrides[get_session] = _override
    async with session_factory() as s:
        user = await auth.create_owner(s, "owner@example.com", "strong-password", "Owner")
        token = auth.create_access_token(user, await auth.user_permissions(s, user.id))
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", headers={"Authorization": f"Bearer {token}"}
    ) as c:
        yield c, app


async def test_status_endpoint_contract_and_no_token(monkeypatch, meetbot_client):
    client, _ = meetbot_client
    _install(monkeypatch, Recorder(statuses=[200, 200]))
    await meetbot_sync.on_agenda_synced(_events(), now=MONDAY)
    response = await client.get("/api/aurora/meetbot/status")
    assert response.status_code == 200
    assert response.json() == {
        "enabled": True,
        "url": URL,
        "last_sent_at": MONDAY.isoformat(timespec="seconds"),
        "last_count": 3,
        "last_error": None,
        "consecutive_failures": 0,
    }
    assert TOKEN not in response.text


async def test_status_endpoint_disabled_by_default(monkeypatch, meetbot_client):
    client, _ = meetbot_client
    monkeypatch.setattr(get_settings(), "meetbot_agent_token", "")
    monkeypatch.setattr(get_settings(), "meetbot_url", "")
    body = (await client.get("/api/aurora/meetbot/status")).json()
    assert body["enabled"] is False
    assert body["url"] == meetbot_sync.DEFAULT_URL
    assert body["last_sent_at"] is None and body["consecutive_failures"] == 0


async def test_status_endpoint_requires_auth(meetbot_client):
    _, app = meetbot_client
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as anon:
        assert (await anon.get("/api/aurora/meetbot/status")).status_code in (401, 403)
