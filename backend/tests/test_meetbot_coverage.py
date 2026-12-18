"""Cobertura do Meetbot sobre a agenda: casamento, classificação, aviso e degradação."""

from __future__ import annotations

import httpx
import pytest

from app.config import get_settings
from app.services import meetbot_coverage as cov

DAY = "2026-11-16"


def _event(title: str, hour: int, *, join_url: str | None = None, uid: str | None = None) -> dict:
    start = f"2026-11-16T{hour:02d}:00:00-03:00"
    return {
        "id": uid or f"id-{title}",
        "title": title,
        "start": start,
        "end": f"2026-11-16T{hour + 1:02d}:00:00-03:00",
        "join_url": join_url,
    }


def _meeting(**kwargs) -> dict:
    base = {
        "id": "m1",
        "icalUid": None,
        "title": "x",
        "start": "2026-11-16T12:00:00Z",
        "end": "2026-11-16T13:00:00Z",
        "url": None,
        "platform": "teams",
        "skipRecording": False,
        "status": "scheduled",
        "recurring": False,
    }
    return {**base, **kwargs}


@pytest.mark.parametrize(
    ("title", "kind"),
    [
        ("Daily do time", "daily"),
        ("DAILY", "daily"),
        ("Stand-up semanal", "daily"),
        ("Standup", "daily"),
        ("Retro da sprint", "retro"),
        ("Retrospectiva Q4", "retro"),
        ("RETROSPECTIVA", "retro"),
        ("Planejamento", "regular"),
        ("Dailyplanning", "regular"),
        ("Reunião com cliente", "regular"),
    ],
)
def test_classificacao_sem_caso_e_sem_acento(title, kind):
    assert cov.classify(title) == kind


def test_normalize_url_ignora_query_barra_e_caixa():
    a = cov.normalize_url("https://Teams.Microsoft.com/l/meetup-join/abc/?context=1#x")
    b = cov.normalize_url("https://teams.microsoft.com/l/meetup-join/abc")
    assert a == b == "teams.microsoft.com/l/meetup-join/abc"
    assert cov.normalize_url(None) is None and cov.normalize_url("sem-host") is None


def test_casa_por_uid_depois_url_depois_titulo_e_inicio():
    events = [
        _event("Por uid", 9, uid="uid-1"),
        _event("Por url", 10, join_url="https://teams.microsoft.com/l/x/1?ctx=2"),
        _event("Por Título", 11, join_url="https://teams.microsoft.com/l/x/9"),
    ]
    meetings = [
        _meeting(id="a", icalUid="uid-1", title="outro nome"),
        _meeting(id="b", url="https://teams.microsoft.com/l/x/1", title="outro"),
        _meeting(id="c", title="por titulo", start="2026-11-16T14:00:00Z"),  # 11h -03:00 == 14h UTC
    ]

    rows = cov.build_coverage(events, meetings)["meetings"]

    assert [r["meetbot_id"] for r in rows] == ["a", "b", "c"]
    assert all(r["matched"] and r["recording"] for r in rows)


def test_nao_grava_e_listado_mas_daily_e_retro_ficam_fora_do_aviso():
    events = [
        _event("Cliente", 9, join_url="https://teams.microsoft.com/l/a"),
        _event("Planejamento", 10, join_url="https://teams.microsoft.com/l/b"),
        _event("Revisão", 11, join_url="https://teams.microsoft.com/l/c"),
        _event("Daily", 12, join_url="https://teams.microsoft.com/l/d"),
        _event("Retrospectiva", 13, join_url="https://teams.microsoft.com/l/e"),
        _event("Almoço", 14),  # sem link e sem correspondência: não é gravável
    ]
    meetings = [
        _meeting(id="1", url="https://teams.microsoft.com/l/a"),
        _meeting(id="2", url="https://teams.microsoft.com/l/b", skipRecording=True),
        _meeting(id="3", url="https://teams.microsoft.com/l/c", status="skipped"),
        _meeting(id="4", url="https://teams.microsoft.com/l/d", skipRecording=True),
    ]

    result = cov.build_coverage(events, meetings)

    assert result["available"] is True and result["total"] == 6
    assert [m["title"] for m in result["missing_recording"]] == ["Planejamento", "Revisão"]
    by_title = {r["title"]: r for r in result["meetings"]}
    assert by_title["Cliente"]["recording"] is True
    assert by_title["Daily"]["kind"] == "daily" and by_title["Daily"]["recording"] is False
    assert by_title["Retrospectiva"]["matched"] is False and by_title["Retrospectiva"]["kind"] == "retro"
    assert by_title["Almoço"]["online"] is False
    assert result["recording_count"] == 1


@pytest.fixture
def meetbot(monkeypatch):
    monkeypatch.setattr(get_settings(), "meetbot_agent_token", "tok-meetbot")
    monkeypatch.setattr(get_settings(), "meetbot_url", "http://meetbot.test")
    calls: list[httpx.Request] = []

    def install(handler):
        def wrapper(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            return handler(request)

        monkeypatch.setattr(cov, "_transport", httpx.MockTransport(wrapper))
        return calls

    yield install
    monkeypatch.setattr(cov, "_transport", None)


async def test_section_chama_o_endpoint_com_bearer_e_data(meetbot):
    calls = meetbot(lambda _r: httpx.Response(200, json={"date": DAY, "meetings": [_meeting(icalUid="id-A")]}))

    section = await cov.section_for(DAY, [_event("A", 9)])

    assert section["available"] is True and section["recording_count"] == 1 and section["date"] == DAY
    assert calls[0].method == "GET"
    assert str(calls[0].url).startswith("http://meetbot.test/api/agent/meetings")
    assert calls[0].url.params["date"] == DAY
    assert calls[0].headers["Authorization"] == "Bearer tok-meetbot"


@pytest.mark.parametrize(
    ("handler", "reason"),
    [
        (lambda _r: httpx.Response(404), "atualize o Meetbot"),
        (lambda _r: httpx.Response(401), "HTTP 401"),
        (lambda _r: httpx.Response(200, text="não é json"), "inválida"),
        (lambda _r: httpx.Response(200, json={"meetings": "x"}), "inválida"),
    ],
)
async def test_endpoint_com_problema_vira_indisponivel_sem_aviso(meetbot, handler, reason):
    meetbot(handler)

    section = await cov.section_for(DAY, [_event("Cliente", 9, join_url="https://teams.microsoft.com/l/a")])

    assert section["available"] is False and reason in section["reason"]
    assert section["missing_recording"] == [] and section["total"] == 1
    assert section["meetings"][0]["matched"] is None and section["meetings"][0]["recording"] is None


async def test_meetbot_inacessivel_e_sem_token(meetbot, monkeypatch):
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("fora", request=request)

    meetbot(down)
    assert (await cov.section_for(DAY, []))["reason"] == "Meetbot inacessível"

    calls = meetbot(lambda _r: httpx.Response(200, json={"meetings": []}))
    calls.clear()
    monkeypatch.setattr(get_settings(), "meetbot_agent_token", "")
    monkeypatch.delenv("MEETBOT_AGENT_TOKEN", raising=False)
    section = await cov.section_for(DAY, [])
    assert section["available"] is False and "token" in section["reason"] and calls == []
