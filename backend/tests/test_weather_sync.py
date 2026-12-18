"""Aurora L3 · Open-Meteo, sync das 3 fontes (httpx.MockTransport, sem rede) e endpoint.

As fixtures são as mesmas de test_weather_alerts.py (ver docstring de lá);
open_meteo_forecast.json é uma resposta real inteira (72 horas, 3 dias).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.config import get_settings
from app.main import app
from app.models import WeatherAlert
from app.services import aurora_alerts, weather_sync

FIXTURES = Path(__file__).parent / "fixtures" / "weather"
INMET_BODY = (FIXTURES / "inmet_avisos_ativos.json").read_bytes()
IDAP_BODY = (FIXTURES / "idap_cap.xml").read_bytes()
OPEN_METEO_BODY = (FIXTURES / "open_meteo_forecast.json").read_bytes()
NOW = datetime(2026, 11, 13, 17, 40, tzinfo=timezone.utc)  # 14:40 em Brasília; IDAP expira 05:25
EARLY = datetime(2026, 11, 13, 7, 0, tzinfo=timezone.utc)  # 04:00 em Brasília: IDAP ainda válido


@pytest.fixture(autouse=True)
def _clean_snapshot():
    weather_sync.clear_snapshot()
    yield
    weather_sync.clear_snapshot()


def _client(overrides: dict[str, httpx.Response] | None = None, seen: list[httpx.Request] | None = None):
    routes = {
        "api.open-meteo.com": httpx.Response(200, content=OPEN_METEO_BODY),
        "apiprevmet3.inmet.gov.br": httpx.Response(200, content=INMET_BODY),
        "idapfile.mdr.gov.br": httpx.Response(200, content=IDAP_BODY),
    }
    routes.update(overrides or {})

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return routes[request.url.host]

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _lines() -> list[dict]:
    path = aurora_alerts.alerts_file()
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


# ------------------------------------------------------------------ Open-Meteo


def test_describe_weather_wmo_ptbr():
    assert weather_sync.describe_weather(0) == "Céu limpo"
    assert weather_sync.describe_weather(95) == "Trovoada"
    assert weather_sync.describe_weather(51) == "Garoa leve"
    assert weather_sync.describe_weather(12345) == "Condição desconhecida"
    assert weather_sync.describe_weather(None) == "Sem informação"


def test_parse_open_meteo_fixture():
    parsed = weather_sync.parse_open_meteo(json.loads(OPEN_METEO_BODY))
    assert parsed["current"] == {
        "time": "2026-11-13T14:30:00-03:00",
        "temperature_c": 22.3,
        "apparent_c": 24.5,
        "humidity": 87,
        "precipitation_mm": 0.1,
        "wind_kmh": 10.6,
        "weather_code": 51,
        "description": "Garoa leve",
    }
    assert len(parsed["hourly"]) == 72
    assert len(parsed["daily"]) == 3
    day = parsed["daily"][0]
    assert day["date"] == "2026-11-13"
    assert day["t_min"] <= day["t_max"]
    assert day["description"]


def test_next_hours_comeca_na_hora_cheia_atual_e_traz_12():
    parsed = weather_sync.parse_open_meteo(json.loads(OPEN_METEO_BODY))
    hours = weather_sync.next_hours(parsed["hourly"], NOW)
    assert len(hours) == 12
    assert hours[0]["time"] == "2026-11-13T14:00:00-03:00"
    assert hours[-1]["time"] == "2026-11-14T01:00:00-03:00"
    assert set(hours[0]) == {"time", "temperature_c", "precipitation_probability", "precipitation_mm", "weather_code"}


def test_parse_open_meteo_tolera_campos_ausentes():
    parsed = weather_sync.parse_open_meteo({"current": {"temperature_2m": 20}, "hourly": {}, "daily": {}})
    assert parsed["current"]["humidity"] is None
    assert parsed["current"]["description"] == "Sem informação"
    assert parsed["hourly"] == [] and parsed["daily"] == []
    assert weather_sync.parse_open_meteo({})["current"] is None


# ------------------------------------------------------------------ download / sync


async def test_download_idap_em_streaming_e_limite(tmp_path, monkeypatch):
    dest = tmp_path / "cap.xml"
    async with _client() as client:
        assert await weather_sync.download_idap(client, str(dest)) == len(IDAP_BODY)
    assert dest.read_bytes() == IDAP_BODY
    monkeypatch.setattr(weather_sync, "IDAP_MAX_BYTES", 100)
    async with _client() as client:
        with pytest.raises(ValueError, match="limite"):
            await weather_sync.download_idap(client, str(dest))


async def test_download_idap_nao_segue_redirect(tmp_path):
    redirect = httpx.Response(302, headers={"Location": "https://evil.example/cap"})
    seen: list[httpx.Request] = []
    async with _client({"idapfile.mdr.gov.br": redirect}, seen) as client:
        with pytest.raises(httpx.HTTPStatusError):
            await weather_sync.download_idap(client, str(tmp_path / "cap.xml"))
    assert {r.url.host for r in seen} == {"idapfile.mdr.gov.br"}


async def test_sync_once_persiste_snapshot_e_jsonl_uma_vez(session_factory):
    seen: list[httpx.Request] = []
    async with _client(seen=seen) as client:
        summary = await weather_sync.sync_once(client, get_settings(), session_factory, EARLY)
        assert summary == {"open_meteo": "ok", "inmet": "ok", "idap": "ok", "new_alerts": 3}
        again = await weather_sync.sync_once(client, get_settings(), session_factory, EARLY)
        assert again["new_alerts"] == 0
    inmet_calls = [r for r in seen if r.url.host == "apiprevmet3.inmet.gov.br"]
    assert inmet_calls and all(r.headers["user-agent"] == "Aurora/0.1" for r in inmet_calls)
    om = next(r for r in seen if r.url.host == "api.open-meteo.com")
    assert om.url.params["timezone"] == "America/Sao_Paulo" and om.url.params["latitude"] == "-23.55"
    assert weather_sync.get_snapshot()["current"]["temperature_c"] == 22.3
    async with session_factory() as session:
        rows = (await session.execute(select(WeatherAlert))).scalars().all()
    assert sorted(r.external_id for r in rows) == ["idap:197721/2026", "inmet:28692", "inmet:28698"]
    # só o IDAP é laranja (Severe); INMET do fixture é amarelo => exatamente uma linha, mesmo após 2 syncs
    lines = _lines()
    assert [(x["level"], x["title"]) for x in lines] == [("importante", "Alerta laranja: CHUVAS INTENSAS")]


async def test_sync_once_falha_de_uma_fonte_nao_derruba_as_outras(session_factory):
    broken = {
        "apiprevmet3.inmet.gov.br": httpx.Response(500),
        "idapfile.mdr.gov.br": httpx.Response(200, content=b"<feed><entry>"),
    }
    async with _client(broken) as client:
        summary = await weather_sync.sync_once(client, get_settings(), session_factory, EARLY)
    assert summary["open_meteo"] == "ok"
    assert summary["inmet"].startswith("erro:")
    assert summary["idap"].startswith("erro:")
    assert weather_sync.get_snapshot() is not None
    async with session_factory() as session:
        assert (await session.execute(select(WeatherAlert))).scalars().all() == []


async def test_sync_once_idap_com_dtd_e_rejeitado_sem_derrubar_o_worker(session_factory):
    hostile = (
        b'<?xml version="1.0"?><!DOCTYPE f [<!ENTITY a "aaaa">]><feed xmlns="http://www.w3.org/2005/Atom">&a;</feed>'
    )
    async with _client({"idapfile.mdr.gov.br": httpx.Response(200, content=hostile)}) as client:
        summary = await weather_sync.sync_once(client, get_settings(), session_factory, EARLY)
    assert summary["idap"].startswith("erro:")
    assert summary["open_meteo"] == "ok" and summary["inmet"] == "ok"
    assert summary["new_alerts"] == 2  # os dois do INMET seguem sendo gravados


async def test_dispatcher_respeita_weather_enabled(monkeypatch):
    monkeypatch.setattr(get_settings(), "weather_enabled", False)
    dispatcher = weather_sync.WeatherDispatcher()
    await dispatcher.start()
    assert not dispatcher.is_alive()
    await dispatcher.stop()


# ------------------------------------------------------------------ endpoint


async def test_endpoint_exige_autenticacao(client):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as anon:
        response = await anon.get("/api/aurora/weather")
    assert response.status_code == 401


async def test_endpoint_sem_snapshot_devolve_estrutura_vazia(client):
    body = (await client.get("/api/aurora/weather")).json()
    assert body["location"] == {
        "name": "São Paulo",
        "uf": "SP",
        "ibge": "3550308",
        "lat": -23.55,
        "lon": -46.63,
    }
    assert body["updated_at"] is None and body["current"] is None
    assert body["hourly"] == [] and body["daily"] == [] and body["alerts"] == []


async def test_endpoint_contrato_completo(client, session_factory):
    async with _client() as http:
        # now real: o IDAP do fixture (expirou em 13/11 05:25) fica de fora; INMET (amarelo) entra se ainda válido.
        await weather_sync.sync_once(http, get_settings(), session_factory, EARLY)
    response = await client.get("/api/aurora/weather")
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"location", "updated_at", "current", "hourly", "daily", "alerts"}
    assert body["updated_at"] is not None
    assert set(body["current"]) == {
        "time",
        "temperature_c",
        "apparent_c",
        "humidity",
        "precipitation_mm",
        "wind_kmh",
        "weather_code",
        "description",
    }
    assert len(body["daily"]) == 3
    assert set(body["daily"][0]) == {
        "date",
        "t_min",
        "t_max",
        "precipitation_sum_mm",
        "precipitation_probability_max",
        "weather_code",
        "description",
    }
    # O fixture de previsão é de 13/11; as horas são fatiadas pelo relógio real, então só valida o formato.
    assert len(body["hourly"]) <= 12
    for alert in body["alerts"]:
        assert set(alert) == {
            "id",
            "source",
            "event",
            "severity",
            "color",
            "starts_at",
            "ends_at",
            "area",
            "description",
            "instruction",
            "url",
        }
        assert alert["source"] in {"inmet", "idap"}
        assert alert["color"] in {"yellow", "orange", "red", "gray"}


async def test_build_response_alertas_ativos_ordenados(session_factory):
    async with _client() as http:
        await weather_sync.sync_once(http, get_settings(), session_factory, EARLY)
    async with session_factory() as session:
        body = await weather_sync.build_response(session, EARLY)
    assert [a["source"] for a in body["alerts"]] == ["idap", "inmet", "inmet"]  # laranja antes de amarelos
    assert [a["color"] for a in body["alerts"]] == ["orange", "yellow", "yellow"]
    assert body["current"]["description"] == "Garoa leve"
    async with session_factory() as session:
        later = await weather_sync.build_response(session, NOW)
    assert [a["source"] for a in later["alerts"]] == ["inmet", "inmet"]  # IDAP expirou às 05:25
    assert later["hourly"][0]["time"] == "2026-11-13T14:00:00-03:00"
