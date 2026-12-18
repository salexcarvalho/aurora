"""Bom dia da Aurora: montagem, persistência, idempotência, fontes isoladas, worker e endpoint."""

from __future__ import annotations

import asyncio
import json
import shutil
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.db import get_session
from app.models import Task, UptimeIncident, User, UserRole, WeatherAlert
from app.routers import aurora_briefing
from app.services import agenda_sync, aurora_alerts, auth, llm, morning_briefing, radar_ia, uptime_check, weather_sync

TZ = morning_briefing.TZ
NOW = datetime(2026, 11, 16, 7, 10, tzinfo=TZ)  # segunda-feira
DAY = NOW.date()
AGENDA_FIXTURE = Path(__file__).parent / "fixtures" / "agenda" / "latest.json"
TITLE = "Bom dia — 3 reuniões, 2 alertas"


@pytest.fixture(autouse=True)
def _no_llm(monkeypatch):
    """Por padrão não há chave Anthropic e o LLM nunca é chamado."""
    monkeypatch.setattr(llm, "anthropic_key_configured", AsyncMock(return_value=False))
    monkeypatch.setattr(llm, "converse", AsyncMock(side_effect=AssertionError("LLM não deve ser chamado")))


@pytest.fixture
def out_dir(monkeypatch, tmp_path):
    root = tmp_path / "briefings"
    monkeypatch.setenv(morning_briefing.DIR_ENV, str(root))
    return root


@pytest.fixture
def sources(monkeypatch, tmp_path, session_factory):
    """Agenda, radar, clima, uptime e tarefas populados para segunda-feira 16/11/2026."""
    agenda = tmp_path / "agenda"
    agenda.mkdir()
    shutil.copy(AGENDA_FIXTURE, agenda / "latest.json")
    monkeypatch.setattr(agenda_sync.settings, "agenda_dir", str(agenda))

    radar = tmp_path / "radar-ia"
    radar.mkdir()
    items = [{"rank": n, "title": f"Notícia {n}", "why_it_matters": f"Porque {n}"} for n in range(1, 5)]
    (radar / f"{DAY.isoformat()}.json").write_text(json.dumps({"headline": "Dia de IA", "items": items}))
    monkeypatch.setattr(radar_ia.settings, "radar_ia_dir", str(radar))

    weather_sync.set_snapshot(
        {
            "current": {"temperature_c": 22.5, "description": "Parcialmente nublado"},
            "hourly": [],
            "daily": [
                {
                    "date": DAY.isoformat(),
                    "t_min": 17.0,
                    "t_max": 29.0,
                    "precipitation_probability_max": 40,
                    "description": "Pancadas de chuva",
                }
            ],
        },
        NOW.astimezone(timezone.utc),
    )
    monkeypatch.setattr(
        uptime_check,
        "load_targets",
        lambda *_a, **_k: [uptime_check.Target(id="api", name="API Aurora", url="https://x")],
    )
    yield
    weather_sync.clear_snapshot()


@pytest.fixture
async def populated(sources, session_factory):
    async with session_factory() as s:
        s.add(
            WeatherAlert(
                source="inmet",
                external_id="inmet:1",
                event="Chuvas intensas",
                severity="Perigo",
                color="orange",
                ends_at=NOW.astimezone(timezone.utc) + timedelta(hours=6),
            )
        )
        s.add(
            UptimeIncident(target_id="api", kind="down", started_at=NOW.astimezone(timezone.utc) - timedelta(hours=1))
        )
        s.add(
            Task(
                title="Atrasada",
                priority="high",
                status="open",
                start_date=date(2026, 11, 10),
                end_date=date(2026, 11, 12),
            )
        )
        s.add(Task(title="Futura", priority="low", status="open", start_date=DAY, end_date=date(2026, 11, 30)))
        s.add(Task(title="Feita", status="done", start_date=DAY, end_date=DAY))
        await s.commit()


def _alert_lines() -> list[dict]:
    path = aurora_alerts.alerts_file()
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


# ---------- conteúdo ----------


async def test_conteudo_json_e_markdown(populated, out_dir, session_factory):
    briefing = await morning_briefing.generate(NOW, session_factory=session_factory)

    assert briefing["date"] == "2026-11-16"
    assert briefing["title"] == TITLE
    assert briefing["unavailable"] == ["meetings"]  # sem token do Meetbot neste cenário
    assert briefing["opening_source"] == "deterministic"
    agenda = briefing["sections"]["agenda"]
    assert (agenda["total"], agenda["busy_hours"], agenda["conflicts"]) == (3, 2.5, 1)
    assert agenda["first_meeting"]["title"] == "Reuniao Alfa"
    weather = briefing["sections"]["weather"]
    assert weather["current"]["temperature_c"] == 22.5
    assert weather["today"]["t_max"] == 29.0
    assert [a["event"] for a in weather["alerts"]] == ["Chuvas intensas"]
    assert [i["name"] for i in briefing["sections"]["uptime"]["open_incidents"]] == ["API Aurora"]
    radar = briefing["sections"]["radar"]
    assert radar["is_today"] is True
    assert [i["title"] for i in radar["top"]] == ["Notícia 1", "Notícia 2", "Notícia 3"]
    tasks = briefing["sections"]["tasks"]
    assert (tasks["open"], tasks["overdue"]) == (2, 1)
    assert [t["title"] for t in tasks["top"]] == ["Atrasada", "Futura"]

    assert json.loads((out_dir / "2026-11-16.json").read_text(encoding="utf-8")) == briefing
    markdown = (out_dir / "2026-11-16.md").read_text(encoding="utf-8")
    for expected in (
        f"# {TITLE}",
        "## Agenda",
        "Reuniao Alfa",
        "Chuvas intensas",
        "API Aurora",
        "Notícia 3",
        "Atrasada",
    ):
        assert expected in markdown
    assert "Notícia 4" not in markdown


async def test_emite_um_alerta_info_com_o_titulo(populated, out_dir, session_factory):
    await morning_briefing.generate(NOW, session_factory=session_factory)

    lines = _alert_lines()
    assert len(lines) == 1
    assert lines[0]["level"] == "info"
    assert lines[0]["title"] == TITLE
    assert lines[0]["body"] == morning_briefing.ALERT_BODY
    assert "reuni" not in lines[0]["body"].lower()


async def test_titulo_singular_e_sem_dados(sources, out_dir, session_factory, monkeypatch, tmp_path):
    monkeypatch.setattr(agenda_sync.settings, "agenda_dir", str(tmp_path / "nada"))
    briefing = await morning_briefing.generate(NOW, session_factory=session_factory)

    assert briefing["title"] == "Bom dia — 0 reuniões, 0 alertas"
    assert "agenda" in briefing["unavailable"]


# ---------- idempotência ----------


async def test_idempotente_por_dia_e_force_reemite(populated, out_dir, session_factory):
    first = await morning_briefing.generate(NOW, session_factory=session_factory)
    again = await morning_briefing.generate(NOW + timedelta(hours=2), session_factory=session_factory)

    assert again == first
    assert len(_alert_lines()) == 1

    forced = await morning_briefing.generate(NOW + timedelta(hours=2), force=True, session_factory=session_factory)
    assert forced["generated_at"] != first["generated_at"]
    assert len(_alert_lines()) == 2


async def test_novo_dia_gera_novo_arquivo(populated, out_dir, session_factory):
    await morning_briefing.generate(NOW, session_factory=session_factory)
    await morning_briefing.generate(NOW + timedelta(days=1), session_factory=session_factory)

    assert {p.name for p in out_dir.glob("*.json")} == {"2026-11-16.json", "2026-11-17.json"}
    assert len(_alert_lines()) == 2


# ---------- fonte falhando ----------


async def test_fonte_falhando_nao_derruba_o_resumo(populated, out_dir, session_factory, monkeypatch):
    def boom(_day: str):
        raise RuntimeError("radar quebrado")

    monkeypatch.setattr(radar_ia, "get_report", boom)
    monkeypatch.setattr(uptime_check, "build_overview", AsyncMock(side_effect=ValueError("db fora")))

    briefing = await morning_briefing.generate(NOW, session_factory=session_factory)

    assert briefing["unavailable"] == ["meetings", "uptime", "radar"]
    assert briefing["sections"]["radar"] == {"available": False}
    assert briefing["sections"]["agenda"]["total"] == 3
    assert briefing["sections"]["tasks"]["open"] == 2
    assert briefing["title"] == "Bom dia — 3 reuniões, 1 alerta"
    markdown = (out_dir / "2026-11-16.md").read_text(encoding="utf-8")
    assert markdown.count("_Indisponível no momento._") == 2
    assert len(_alert_lines()) == 1


# ---------- LLM opcional ----------


async def test_sem_chave_usa_texto_deterministico_sem_chamar_llm(populated, out_dir, session_factory):
    briefing = await morning_briefing.generate(NOW, session_factory=session_factory)

    assert briefing["opening_source"] == "deterministic"
    assert "3 reuniões (2,5 h ocupadas), a primeira às 09:00, com 1 conflito" in briefing["opening"]
    assert "Atenção: 1 alerta de clima e 1 incidente aberto." in briefing["opening"]
    llm.converse.assert_not_called()


async def test_com_chave_usa_paragrafo_do_llm(populated, out_dir, session_factory, monkeypatch):
    monkeypatch.setattr(llm, "anthropic_key_configured", AsyncMock(return_value=True))
    converse = AsyncMock(return_value=SimpleNamespace(text="  Bom dia! Dia cheio, mas controlado.  "))
    monkeypatch.setattr(llm, "converse", converse)

    briefing = await morning_briefing.generate(NOW, session_factory=session_factory)

    assert briefing["opening"] == "Bom dia! Dia cheio, mas controlado."
    assert briefing["opening_source"] == "llm"
    kwargs = converse.call_args.kwargs
    assert kwargs["role"] == "fast"
    assert "Reuniao" not in kwargs["user"]  # títulos de reuniões não vão para o LLM


@pytest.mark.parametrize("failure", ["erro", "timeout"])
async def test_falha_ou_timeout_do_llm_cai_no_deterministico(populated, out_dir, session_factory, monkeypatch, failure):
    monkeypatch.setattr(llm, "anthropic_key_configured", AsyncMock(return_value=True))
    monkeypatch.setattr(morning_briefing, "LLM_TIMEOUT_S", 0.01)

    async def hang(**_kwargs):
        await asyncio.sleep(5)

    if failure == "erro":
        monkeypatch.setattr(llm, "converse", AsyncMock(side_effect=llm.LLMUnavailable("sem rede")))
    else:
        monkeypatch.setattr(llm, "converse", hang)
        monkeypatch.setattr(asyncio, "wait_for", _fast_wait_for(asyncio.wait_for))

    briefing = await morning_briefing.generate(NOW, session_factory=session_factory)

    assert briefing["opening_source"] == "deterministic"
    assert briefing["opening"].startswith("Bom dia.")


def _fast_wait_for(real):
    async def wrapper(awaitable, timeout):
        return await real(awaitable, timeout=min(timeout, 0.05))

    return wrapper


# ---------- agendamento ----------


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        (datetime(2026, 11, 16, 6, 0, tzinfo=TZ), datetime(2026, 11, 16, 7, 10, tzinfo=TZ)),
        (datetime(2026, 11, 16, 7, 10, tzinfo=TZ), datetime(2026, 11, 17, 7, 10, tzinfo=TZ)),
        (datetime(2026, 11, 16, 15, 0, tzinfo=TZ), datetime(2026, 11, 17, 7, 10, tzinfo=TZ)),
        (datetime(2026, 11, 20, 8, 0, tzinfo=TZ), datetime(2026, 11, 23, 7, 10, tzinfo=TZ)),
        (datetime(2026, 11, 21, 6, 0, tzinfo=TZ), datetime(2026, 11, 23, 7, 10, tzinfo=TZ)),
        (datetime(2026, 11, 22, 23, 0, tzinfo=TZ), datetime(2026, 11, 23, 7, 10, tzinfo=TZ)),
        (datetime(2026, 11, 16, 9, 30, tzinfo=timezone.utc), datetime(2026, 11, 16, 7, 10, tzinfo=TZ)),
    ],
)
def test_proximo_disparo_07h10_dia_util_sao_paulo(now, expected):
    result = morning_briefing.next_run_after(now)
    assert result == expected
    assert result.weekday() < 5


async def test_dispatcher_respeita_flag_e_start_stop(monkeypatch):
    dispatcher = morning_briefing.MorningBriefingDispatcher()
    monkeypatch.setenv(morning_briefing.ENABLED_ENV, "false")
    await dispatcher.start()
    assert not dispatcher.is_alive()

    monkeypatch.setenv(morning_briefing.ENABLED_ENV, "true")
    await dispatcher.start()
    assert dispatcher.is_alive()
    await dispatcher.stop()
    assert not dispatcher.is_alive()


async def test_dispatcher_gera_no_horario(monkeypatch):
    calls: list[int] = []
    done = asyncio.Event()

    async def fake_generate(*_a, **_k):
        calls.append(1)
        done.set()
        return {}

    def fake_next(now, *_args):
        return now + timedelta(seconds=0.05 if not calls else 3600)

    monkeypatch.setattr(morning_briefing, "generate", fake_generate)
    monkeypatch.setattr(morning_briefing, "next_run_after", fake_next)
    dispatcher = morning_briefing.MorningBriefingDispatcher()
    await dispatcher.start()
    await asyncio.wait_for(done.wait(), timeout=3)
    await dispatcher.stop()

    assert calls == [1]


# ---------- endpoint ----------


@pytest.fixture
async def api(client, session_factory):
    """App mínimo com o router (o registro em `main.py` é feito pelo integrador)."""
    mini = FastAPI()
    mini.include_router(aurora_briefing.router, prefix="/api")

    async def _session():
        async with session_factory() as s:
            yield s

    mini.dependency_overrides[get_session] = _session
    headers = {"Authorization": client.headers["Authorization"]}
    async with AsyncClient(transport=ASGITransport(app=mini), base_url="http://test", headers=headers) as c:
        yield c, mini


async def test_endpoint_gera_sob_demanda_e_e_idempotente(api, sources, out_dir):
    client, _ = api
    response = await client.get("/api/aurora/briefing/today")

    assert response.status_code == 200
    body = response.json()
    assert set(body) >= {"date", "generated_at", "title", "opening", "opening_source", "unavailable", "sections"}
    assert set(body["sections"]) == {
        "agenda",
        "meetings",
        "weather",
        "azure_devops",
        "business",
        "projects",
        "uptime",
        "radar",
        "tasks",
    }
    assert body["period"] in {"morning", "afternoon", "night"}
    assert body["acknowledged_at"] is None
    assert body["title"].split(" — ")[0] in {"Bom dia", "Boa tarde", "Boa noite"}
    suffix = "" if body["period"] == "morning" else f"-{body['period']}"
    assert (out_dir / f"{body['date']}{suffix}.md").exists()

    again = await client.get("/api/aurora/briefing/today")
    assert again.json()["generated_at"] == body["generated_at"]
    assert len(_alert_lines()) == 1


async def test_endpoint_exige_autenticacao(api, out_dir):
    _, mini = api
    async with AsyncClient(transport=ASGITransport(app=mini), base_url="http://test") as anon:
        assert (await anon.get("/api/aurora/briefing/today")).status_code == 401


async def test_endpoint_proibido_para_nao_owner(api, session_factory, sources, out_dir):
    _, mini = api
    async with session_factory() as s:
        other = User(email="viewer@example.com", name="Viewer", password_hash=auth.hash_password("strong-password"))
        s.add(other)
        await s.flush()
        s.add(UserRole(user_id=other.id, role_id="viewer"))
        await s.commit()
        token = auth.create_access_token(other, await auth.user_permissions(s, other.id))

    async with AsyncClient(
        transport=ASGITransport(app=mini), base_url="http://test", headers={"Authorization": f"Bearer {token}"}
    ) as viewer:
        assert (await viewer.get("/api/aurora/briefing/today")).status_code == 403
    assert not list(out_dir.glob("*"))
