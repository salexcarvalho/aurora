"""Bom dia por período (manhã, tarde, noite): escopo, filtros, saudação, cache e refresh."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest

from app.config import get_settings
from app.models import MorningSettings, Project
from app.services import (
    agenda_sync,
    agenda_view,
    aurora_alerts,
    auth,
    azure_devops,
    integration_vault,
    meetbot_coverage,
    morning_briefing,
    morning_settings,
    radar_ia,
    uptime_check,
    weather_sync,
)

TZ = morning_briefing.TZ
MONDAY = date(2026, 11, 16)
KEY = "chave-mestra-de-teste-com-mais-de-32-caracteres"
PAT = "pat-do-bom-dia-0123456789"
TEAMS = "https://teams.microsoft.com/l/meetup-join/"


def _at(hour: int, minute: int = 0, day: date = MONDAY) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=TZ)


def _raw(title: str, day: str, hour: int, slug: str | None) -> dict:
    event = {
        "title": title,
        "start": f"{day}T{hour:02d}:00:00-03:00",
        "end": f"{day}T{hour:02d}:45:00-03:00",
        "all_day": False,
        "organizer": "Fulano",
        "status": "Busy",
        "recurring": False,
        "teams": slug is not None,
        "canceled": False,
    }
    if slug:
        event["join_url"] = f"{TEAMS}{slug}?context=abc"
    return event


RAW_EVENTS = [
    _raw("Daily do time", "2026-11-16", 9, "d1"),
    _raw("Cliente X", "2026-11-16", 10, "a1"),
    _raw("Planejamento", "2026-11-16", 14, "b1"),
    _raw("Revisão tarde", "2026-11-16", 16, "c1"),
    _raw("Daily do time", "2026-11-17", 9, "d2"),
    _raw("Kickoff", "2026-11-17", 10, "e1"),
    _raw("Sprint review", "2026-11-17", 15, "f1"),
]


def _uid(title: str, day: str, hour: int) -> str:
    return agenda_view.event_id(title, f"{day}T{hour:02d}:00:00-03:00")


def _meeting(slug: str, title: str, *, skip: bool = False) -> dict:
    return {
        "id": slug,
        "icalUid": None,
        "title": title,
        "start": "2026-11-16T12:00:00Z",
        "end": "2026-11-16T13:00:00Z",
        "url": f"{TEAMS}{slug}",
        "platform": "teams",
        "skipRecording": skip,
        "status": "skipped" if skip else "scheduled",
        "recurring": False,
    }


MEETBOT_BY_DATE = {
    "2026-11-16": [_meeting("a1", "Cliente X", skip=True), _meeting("b1", "Planejamento")],
    "2026-11-17": [_meeting("e1", "Kickoff", skip=True), _meeting("f1", "Sprint review")],
}


def _hourly() -> list[dict]:
    rows = []
    for day, rainy in ((MONDAY, (7, 14, 15, 16)), (MONDAY + timedelta(days=1), (11, 12))):
        for hour in range(24):
            rows.append(
                {
                    "time": datetime(day.year, day.month, day.day, hour, tzinfo=TZ).isoformat(),
                    "temperature_c": 20.0,
                    "precipitation_probability": 85 if hour in rainy else 5,
                    "precipitation_mm": 0.0,
                    "weather_code": 1,
                }
            )
    return rows


@pytest.fixture
def world(monkeypatch, tmp_path, session_factory):
    """Dono da Aurora, agenda, Meetbot (mock), Azure (mock), clima, projeto e diretório de saída."""
    monkeypatch.setenv(morning_briefing.DIR_ENV, str(tmp_path / "briefings"))
    agenda = tmp_path / "agenda"
    agenda.mkdir()
    (agenda / "latest.json").write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "captured_at": "2026-11-16T06:00:00-03:00",
                "days": ["2026-11-16", "2026-11-17"],
                "events": RAW_EVENTS,
            }
        )
    )
    monkeypatch.setattr(agenda_sync.settings, "agenda_dir", str(agenda))
    monkeypatch.setattr(radar_ia.settings, "radar_ia_dir", str(tmp_path / "radar"))
    monkeypatch.setattr(uptime_check, "load_targets", lambda *_a, **_k: [])

    weather_sync.set_snapshot(
        {
            "current": {"temperature_c": 22.0, "description": "Nublado"},
            "hourly": _hourly(),
            "daily": [
                {
                    "date": "2026-11-16",
                    "t_min": 17.0,
                    "t_max": 29.0,
                    "precipitation_probability_max": 85,
                    "description": "Chuva",
                },
                {
                    "date": "2026-11-17",
                    "t_min": 16.0,
                    "t_max": 25.0,
                    "precipitation_probability_max": 85,
                    "description": "Chuva",
                },
            ],
        },
        _at(7).astimezone(timezone.utc),
    )

    monkeypatch.setattr(get_settings(), "meetbot_agent_token", "tok")
    monkeypatch.setattr(get_settings(), "meetbot_url", "http://meetbot.test")
    meetbot_dates: list[str] = []

    def meetbot(request: httpx.Request) -> httpx.Response:
        day = request.url.params["date"]
        meetbot_dates.append(day)
        return httpx.Response(200, json={"date": day, "meetings": MEETBOT_BY_DATE.get(day, [])})

    monkeypatch.setattr(meetbot_coverage, "_transport", httpx.MockTransport(meetbot))

    def azure(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/wiql"):
            return httpx.Response(200, json={"workItems": [{"id": 7}, {"id": 8}]})
        rows = [
            {
                "id": i,
                "fields": {
                    "System.Title": f"Tarefa {i}",
                    "System.State": "Active",
                    "System.WorkItemType": "Task",
                    "System.TeamProject": "Alfa",
                    "System.IterationPath": "Alfa\\S1",
                },
            }
            for i in (7, 8)
        ]
        return httpx.Response(200, json={"value": rows})

    monkeypatch.setattr(azure_devops, "_transport", httpx.MockTransport(azure))
    monkeypatch.setattr(integration_vault._settings, "integration_credential_master_key", KEY)

    project_dir = tmp_path / "proj"
    project_dir.mkdir()
    (project_dir / "STATUS.md").write_text("# Status\n\n## Pendências\n- [ ] Entregar o login interno\n")
    monkeypatch.setattr(
        "app.services.morning_projects.reader.git_summary",
        lambda _root: {
            "branch": "main",
            "commits_recentes": [{"sha": "abc", "data": "2026-11-14", "assunto": "feat: login"}],
            "nao_commitados": 0,
        },
    )
    yield {"meetbot_dates": meetbot_dates, "project_dir": project_dir}
    weather_sync.clear_snapshot()
    monkeypatch.setattr(meetbot_coverage, "_transport", None)
    monkeypatch.setattr(azure_devops, "_transport", None)


@pytest.fixture
async def owner(world, session_factory):
    async with session_factory() as s:
        user = await auth.create_owner(s, "usuario@example.com", "strong-password", "Usuário Exemplo")
        row = await morning_settings.ensure_row(s, user.id)
        row.azure_organization = "minhaorg"
        row.azure_projects = ["Alfa"]
        morning_settings.set_pat(row, PAT)
        s.add(
            Project(
                name="Aurora", status="active", priority="high", path=str(world["project_dir"]), next_action="Fechar V6"
            )
        )
        s.add(Project(name="Ideia", status="idea"))
        await s.commit()
        return user.id


def _alerts_count() -> int:
    path = aurora_alerts.alerts_file()
    return len(path.read_text().splitlines()) if path.exists() else 0


@pytest.mark.parametrize(
    ("moment", "period", "greeting"),
    [
        (_at(7, 10), "morning", "Bom dia"),
        (_at(11, 59), "morning", "Bom dia"),
        (_at(12, 0), "afternoon", "Boa tarde"),
        (_at(17, 59), "afternoon", "Boa tarde"),
        (_at(18, 0), "night", "Boa noite"),
        (_at(23, 30), "night", "Boa noite"),
    ],
)
def test_periodo_padrao_pela_hora_local(moment, period, greeting):
    from app.services import morning_speech

    assert morning_briefing.period_for(moment) == period
    assert morning_speech.greeting_for_hour(moment.hour) == greeting
    # Mesmo instante em UTC: a hora de São Paulo é que vale.
    assert morning_briefing.period_for(moment.astimezone(timezone.utc)) == period


async def test_manha_dia_todo_com_todas_as_secoes_e_fala(owner, world, session_factory):
    briefing = await morning_briefing.generate(_at(7, 10), session_factory=session_factory)

    assert (briefing["period"], briefing["scope"], briefing["target_date"]) == ("morning", "today", "2026-11-16")
    assert briefing["greeting"] == "Bom dia" and briefing["title"].startswith("Bom dia — 4 reuniões")
    sections = briefing["sections"]
    assert briefing["unavailable"] == ["radar"]  # sem relatório do Radar neste cenário
    meetings = sections["meetings"]
    assert meetings["total"] == 4 and meetings["recording_count"] == 1
    assert [m["title"] for m in meetings["missing_recording"]] == ["Cliente X", "Revisão tarde"]  # daily ignorada
    assert sections["weather"]["rain"]["periods"] == ["7h-8h", "14h-17h"]
    assert sections["weather"]["temp_now"] == 22.0
    azure = sections["azure_devops"]
    assert azure["configured"] is True and azure["count"] == 2 and azure["items"][0]["project"] == "Alfa"
    projects = sections["projects"]
    assert [p["name"] for p in projects["top"]] == ["Aurora"]  # status "idea" fica de fora
    assert projects["top"][0]["suggestion"] == "Avance em: Entregar o login interno"
    speech = briefing["speech"]
    assert speech.startswith("Bom dia, Usuário.") and len(speech) <= 900
    assert "das 14 às 17 horas" in speech and "Cliente X" in speech and "Daily" not in speech
    assert "Tarefa 7" in speech and "Aurora" in speech
    assert PAT not in json.dumps(briefing)
    assert world["meetbot_dates"] == ["2026-11-16"]


async def test_tarde_so_reunioes_e_chuva_restantes(owner, world, session_factory):
    briefing = await morning_briefing.generate(_at(13, 30), session_factory=session_factory)

    assert (briefing["period"], briefing["scope"], briefing["target_date"]) == ("afternoon", "today", "2026-11-16")
    meetings = briefing["sections"]["meetings"]
    assert [m["title"] for m in meetings["meetings"]] == ["Planejamento", "Revisão tarde"]
    assert [m["title"] for m in meetings["missing_recording"]] == ["Revisão tarde"]
    assert briefing["sections"]["agenda"]["total"] == 2
    assert briefing["sections"]["weather"]["rain"]["periods"] == ["14h-17h"]  # 7h já passou
    assert briefing["speech"].startswith("Boa tarde, Usuário.")
    assert "restantes hoje" in briefing["speech"]
    assert briefing["title"].startswith("Boa tarde — 2 reuniões")


async def test_noite_olha_para_amanha_com_cobertura_do_meetbot_de_amanha(owner, world, session_factory):
    briefing = await morning_briefing.generate(_at(19, 0), session_factory=session_factory)

    assert (briefing["period"], briefing["scope"], briefing["target_date"]) == ("night", "tomorrow", "2026-11-17")
    sections = briefing["sections"]
    assert world["meetbot_dates"] == ["2026-11-17"]  # GET ?date=amanhã
    assert sections["meetings"]["total"] == 3 and sections["meetings"]["date"] == "2026-11-17"
    assert [m["title"] for m in sections["meetings"]["missing_recording"]] == ["Kickoff"]
    assert sections["weather"]["temp_now"] is None and sections["weather"]["temp_max"] == 25.0
    assert sections["weather"]["rain"]["periods"] == ["11h-13h"]
    assert sections["azure_devops"]["count"] == 2 and sections["projects"]["top"]  # iguais aos do dia
    speech = briefing["speech"]
    assert speech.startswith("Boa noite, Usuário.") and "Amanhã" in speech and "amanhã" in speech
    assert "Kickoff" in speech


async def test_period_forcado_mantem_saudacao_pela_hora_real(owner, world, session_factory):
    briefing = await morning_briefing.generate(_at(10, 0), period="night", session_factory=session_factory)

    assert briefing["period"] == "night" and briefing["scope"] == "tomorrow"
    assert briefing["greeting"] == "Bom dia" and briefing["speech"].startswith("Bom dia, Usuário.")


async def test_cache_por_data_e_periodo_arquivos_separados(owner, world, session_factory, tmp_path):
    morning = await morning_briefing.generate(_at(7, 10), session_factory=session_factory)
    again = await morning_briefing.generate(_at(7, 20), session_factory=session_factory)
    night = await morning_briefing.generate(_at(19, 0), session_factory=session_factory)

    assert again == morning and night["period"] == "night" and night != morning
    names = sorted(p.name for p in (tmp_path / "briefings").glob("*.json"))
    assert names == ["2026-11-16-night.json", "2026-11-16.json"]
    assert _alerts_count() == 2  # um sino por (dia, período)


async def test_refresh_so_refaz_com_mais_de_30_minutos_e_nao_reemite_sino(owner, world, session_factory):
    first = await morning_briefing.generate(_at(7, 10), session_factory=session_factory)

    fresh = await morning_briefing.generate(_at(7, 35), refresh=True, session_factory=session_factory)
    stale = await morning_briefing.generate(_at(7, 41), refresh=True, session_factory=session_factory)

    assert fresh == first  # 25 min: devolve o existente
    assert stale["generated_at"] != first["generated_at"] and stale["generated_at"].startswith("2026-11-16T07:41")
    assert _alerts_count() == 1
    assert (
        morning_briefing.is_stale(
            first,
            _at(
                7,
                40,
            )
            + timedelta(minutes=1),
        )
        is True
    )
    assert morning_briefing.is_stale({"generated_at": "lixo"}, _at(7, 0)) is True


async def test_secao_com_falha_nao_derruba_as_demais_e_meetbot_fora_degrada(owner, world, session_factory, monkeypatch):
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("fora", request=request)

    monkeypatch.setattr(meetbot_coverage, "_transport", httpx.MockTransport(down))
    monkeypatch.setattr(azure_devops, "_transport", httpx.MockTransport(lambda r: httpx.Response(401)))

    briefing = await morning_briefing.generate(_at(7, 10), session_factory=session_factory)

    meetings = briefing["sections"]["meetings"]
    assert meetings["available"] is False and meetings["reason"] == "Meetbot inacessível"
    assert briefing["sections"]["azure_devops"]["error"]
    assert briefing["sections"]["weather"]["available"] is True and briefing["sections"]["projects"]["top"]
    assert "gravar" not in briefing["speech"] and "Não consegui consultar o Azure" in briefing["speech"]


async def test_sem_azure_configurado_a_secao_diz_isso(world, session_factory):
    async with session_factory() as s:
        await auth.create_owner(s, "x@example.com", "strong-password", "Maria Souza")

    briefing = await morning_briefing.generate(_at(7, 10), session_factory=session_factory)

    assert briefing["sections"]["azure_devops"] == {"available": True, "configured": False, "items": [], "count": 0}
    assert briefing["speech"].startswith("Bom dia, Maria.")  # nome do usuário, nunca fixo


async def test_worker_le_horario_e_dias_do_banco_com_fallback_no_ambiente(owner, session_factory, monkeypatch):
    schedule = await morning_briefing.load_schedule(session_factory)
    assert (schedule.enabled, schedule.run_at.strftime("%H:%M"), sorted(schedule.weekdays)) == (
        True,
        "07:10",
        [0, 1, 2, 3, 4],
    )

    async with session_factory() as s:
        row = await s.get(MorningSettings, owner)
        row.run_at, row.weekdays, row.enabled = "19:30", [5, 6], False
        await s.commit()
    custom = await morning_briefing.load_schedule(session_factory)
    assert (custom.enabled, custom.run_at.strftime("%H:%M"), sorted(custom.weekdays)) == (False, "19:30", [5, 6])

    after = morning_briefing.next_run_after(_at(8, 0), custom.run_at, custom.weekdays)
    assert after == datetime(2026, 11, 21, 19, 30, tzinfo=TZ)  # sábado

    monkeypatch.setenv(morning_settings.RUN_AT_ENV, "06:45")
    monkeypatch.setenv(morning_settings.WEEKDAYS_ENV, "0,2")
    env = morning_settings.env_schedule()
    assert (env.run_at.strftime("%H:%M"), sorted(env.weekdays)) == ("06:45", [0, 2])
    monkeypatch.setenv(morning_settings.RUN_AT_ENV, "25:99")
    monkeypatch.setenv(morning_settings.WEEKDAYS_ENV, "9,x")
    bad = morning_settings.env_schedule()
    assert (bad.run_at.strftime("%H:%M"), sorted(bad.weekdays)) == ("07:10", [0, 1, 2, 3, 4])
