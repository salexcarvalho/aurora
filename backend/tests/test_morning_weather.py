"""Clima do Bom dia (chuva por faixa, alertas por dia-alvo) e cidade efetiva (usuário > ambiente)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select

from app.config import get_settings
from app.models import PersonalSettings, User, UserRole, WeatherAlert
from app.services import morning_weather, weather_location, weather_sync

TZ = morning_weather.TZ
DAY = date(2026, 11, 16)
TOMORROW = date(2026, 11, 17)
NOW = datetime(2026, 11, 16, 13, 30, tzinfo=TZ)


def _hour(day: date, hour: int, prob: int | None = 0, mm: float = 0.0) -> dict:
    return {
        "time": datetime(day.year, day.month, day.day, hour, tzinfo=TZ).isoformat(),
        "temperature_c": 20.0,
        "precipitation_probability": prob,
        "precipitation_mm": mm,
    }


def _daily(day: date, tmin=17.0, tmax=29.0, prob=70) -> dict:
    return {
        "date": day.isoformat(),
        "t_min": tmin,
        "t_max": tmax,
        "precipitation_probability_max": prob,
        "description": "Pancadas de chuva",
    }


@pytest.fixture
def snapshot():
    hourly = [_hour(DAY, h, 10) for h in range(0, 24)]
    for h in (6, 7):
        hourly[h] = _hour(DAY, h, 60)
    for h in (14, 15, 16):
        hourly[h] = _hour(DAY, h, 80)
    hourly[20] = _hour(DAY, 20, 20, mm=1.2)  # chuva por volume, mesmo com probabilidade baixa
    hourly += [_hour(TOMORROW, h, 90 if 9 <= h <= 10 else 5) for h in range(24)]
    weather_sync.set_snapshot(
        {
            "current": {"temperature_c": 22.5, "description": "Parcialmente nublado"},
            "hourly": hourly,
            "daily": [_daily(DAY), _daily(TOMORROW, 15.0, 24.0, 90)],
        },
        NOW.astimezone(timezone.utc),
    )
    yield
    weather_sync.clear_snapshot()


def test_faixas_de_chuva_agrupam_horas_contiguas_com_fim_exclusivo(snapshot):
    hours = morning_weather.day_hours(weather_sync.get_snapshot()["hourly"], DAY)
    assert morning_weather.rain_periods(hours) == ["6h-8h", "14h-17h", "20h-21h"]


def test_tarde_so_considera_as_horas_restantes(snapshot):
    hourly = weather_sync.get_snapshot()["hourly"]
    rain = morning_weather.rain_block(hourly, DAY, _daily(DAY), from_hour=13)
    assert rain == {"will_rain": True, "prob_max": 80, "periods": ["14h-17h", "20h-21h"]}
    late = morning_weather.rain_block(hourly, DAY, _daily(DAY), from_hour=21)
    assert late["will_rain"] is False and late["periods"] == []


def test_sem_previsao_horaria_usa_a_probabilidade_diaria():
    assert morning_weather.rain_block([], DAY, _daily(DAY, prob=70), 0) == {
        "will_rain": True,
        "prob_max": 70,
        "periods": [],
    }
    assert morning_weather.rain_block([], DAY, _daily(DAY, prob=20), 0)["will_rain"] is False


def _alert(color: str, starts: datetime | None, ends: datetime | None, event="Chuvas intensas") -> dict:
    return {
        "event": event,
        "color": color,
        "severity": "Perigo",
        "starts_at": starts.isoformat() if starts else None,
        "ends_at": ends.isoformat() if ends else None,
    }


def test_alertas_por_nivel_e_so_os_que_cobrem_o_dia_alvo():
    start_of_tomorrow = datetime(2026, 11, 17, 0, 0, tzinfo=TZ)
    alerts = [
        _alert("yellow", NOW, NOW + timedelta(hours=5), "Vendaval"),
        _alert("red", start_of_tomorrow + timedelta(hours=2), start_of_tomorrow + timedelta(hours=9), "Tempestade"),
        _alert("gray", None, None, "Informativo"),
        _alert("orange", None, None, "Sem horário"),
    ]

    today = morning_weather.alerts_for(alerts, DAY)
    tomorrow = morning_weather.alerts_for(alerts, TOMORROW)

    assert [(a["level"], a["event"]) for a in today] == [("laranja", "Sem horário"), ("amarelo", "Vendaval")]
    assert [(a["level"], a["event"]) for a in tomorrow] == [("vermelho", "Tempestade"), ("laranja", "Sem horário")]
    assert set(today[0]) >= {"level", "event", "start", "end"}


async def test_secao_da_manha_traz_temperaturas_chuva_e_alerta_amarelo(snapshot, session_factory):
    async with session_factory() as s:
        s.add(
            WeatherAlert(
                source="inmet",
                external_id="inmet:9",
                event="Vendaval",
                severity="Perigo Potencial",
                color="yellow",
                ends_at=NOW.astimezone(timezone.utc) + timedelta(hours=8),
            )
        )
        await s.commit()
    async with session_factory() as s:
        section = await morning_weather.build(s, NOW, DAY, today=True, afternoon=False)

    assert (section["temp_now"], section["temp_min"], section["temp_max"]) == (22.5, 17.0, 29.0)
    assert section["rain"]["periods"] == ["6h-8h", "14h-17h", "20h-21h"]
    assert section["has_yellow_alert"] is True and section["max_alert_level"] == "amarelo"
    assert section["alerts"][0]["level"] == "amarelo"
    assert section["city"]["source"] == "env" and section["city"]["uf"] == "SP"
    assert section["current"]["temperature_c"] == 22.5  # chave antiga mantida


async def test_secao_da_noite_e_a_previsao_de_amanha_sem_temperatura_atual(snapshot, session_factory):
    async with session_factory() as s:
        section = await morning_weather.build(s, NOW, TOMORROW, today=False, afternoon=False)

    assert section["temp_now"] is None and section["current"] is None
    assert (section["temp_min"], section["temp_max"]) == (15.0, 24.0)
    assert section["rain"]["periods"] == ["9h-11h"] and section["target_date"] == "2026-11-17"


async def test_sem_dados_e_indisponivel(session_factory):
    weather_sync.clear_snapshot()
    async with session_factory() as s:
        assert await morning_weather.build(s, NOW, DAY, today=True, afternoon=False) == {"available": False}


# ---------------------------------------------------------------- cidade efetiva


def test_split_city():
    assert weather_location.split_city("São Paulo-SP") == ("São Paulo", "SP")
    assert weather_location.split_city("Campinas, sp") == ("Campinas", "SP")
    assert weather_location.split_city("Campinas SP") == ("Campinas", "SP")
    assert weather_location.split_city("Santos") == ("Santos", None)
    assert weather_location.split_city("Rio XX") == ("Rio XX", None)


GEO_RESULTS = {
    "results": [
        {"name": "Campinas", "latitude": -5.0, "longitude": -40.0, "admin1": "Ceará"},
        {"name": "Campinas", "latitude": -22.9, "longitude": -47.06, "admin1": "São Paulo"},
    ]
}


@pytest.fixture
def geocoder(monkeypatch):
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json=GEO_RESULTS)

    monkeypatch.setattr(weather_location, "_transport", httpx.MockTransport(handler))
    weather_location._uf_cache.clear()
    yield calls
    monkeypatch.setattr(weather_location, "_transport", None)
    weather_location._uf_cache.clear()


async def _owner_with_city(session_factory, city: str | None, lat=None, lon=None) -> str:
    async with session_factory() as s:
        user = User(email="o@example.com", name="Owner", password_hash="x")
        s.add(user)
        await s.flush()
        s.add(UserRole(user_id=user.id, role_id="owner"))
        s.add(PersonalSettings(user_id=user.id, weather_city=city, weather_latitude=lat, weather_longitude=lon))
        await s.commit()
        return user.id


async def test_sem_cidade_do_usuario_vale_o_ambiente(session_factory, geocoder):
    user_id = await _owner_with_city(session_factory, None)
    async with session_factory() as s:
        location = await weather_location.resolve(s, user_id)
    assert location.source == "env" and location.name == get_settings().weather_city_name
    assert geocoder == []


async def test_cidade_do_usuario_e_geocodificada_uma_vez_e_fica_em_cache(session_factory, geocoder):
    user_id = await _owner_with_city(session_factory, "Campinas-SP")

    async with session_factory() as s:
        first = await weather_location.resolve(s, user_id)
    async with session_factory() as s:
        second = await weather_location.resolve(s, user_id)
        row = await s.get(PersonalSettings, user_id)

    assert (
        first.as_dict()
        == second.as_dict()
        == {
            "city_name": "Campinas",
            "uf": "SP",
            "lat": -22.9,
            "lon": -47.06,
            "source": "user",
        }
    )
    assert (row.weather_latitude, row.weather_longitude) == (-22.9, -47.06)
    assert len(geocoder) == 1  # a 2ª resolução usa as coordenadas guardadas
    assert geocoder[0].url.params["name"] == "Campinas" and geocoder[0].url.params["countryCode"] == "BR"


async def test_uf_vem_da_geocodificacao_quando_nao_ha_sufixo(session_factory, geocoder):
    user_id = await _owner_with_city(session_factory, "Campinas", lat=-22.9, lon=-47.06)
    async with session_factory() as s:
        location = await weather_location.resolve(s, user_id)
    assert location.uf == "SP" and location.lat == -22.9  # coordenadas do cache; UF pelo Open-Meteo


async def test_cidade_do_usuario_igual_a_do_ambiente_mantem_o_ibge(session_factory, geocoder):
    user_id = await _owner_with_city(session_factory, "são paulo - SP")
    async with session_factory() as s:
        location = await weather_location.resolve(s, user_id)
    assert location.source == "user" and location.ibge == get_settings().weather_ibge and geocoder == []


async def test_geocodificacao_falha_cai_no_ambiente(session_factory, monkeypatch):
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("fora", request=request)

    monkeypatch.setattr(weather_location, "_transport", httpx.MockTransport(down))
    user_id = await _owner_with_city(session_factory, "Campinas-SP")
    async with session_factory() as s:
        location = await weather_location.resolve(s, user_id)
    assert location.source == "env"
    monkeypatch.setattr(weather_location, "_transport", None)


async def test_cidade_do_usuario_comanda_previsao_e_filtro_de_alertas(session_factory, geocoder, monkeypatch):
    await _owner_with_city(session_factory, "Campinas-SP")
    seen: dict = {}

    async def fake_open_meteo(_client, settings):
        seen["lat"], seen["lon"] = settings.weather_lat, settings.weather_lon
        return {"current": {"temperature_2m": 25.0, "weather_code": 0}}

    monkeypatch.setattr(weather_sync, "fetch_open_meteo", fake_open_meteo)

    async def no_alerts(*_a, **_k):
        return []

    monkeypatch.setattr(weather_sync, "fetch_inmet", no_alerts)

    async def fake_idap(_client, settings):
        seen["idap_city"] = settings.weather_city_name
        return 0, []

    monkeypatch.setattr(weather_sync, "fetch_idap_alerts", fake_idap)
    weather_sync.clear_snapshot()

    summary = await weather_sync.sync_once(session_factory=session_factory)

    assert summary["open_meteo"] == "ok"
    assert (seen["lat"], seen["lon"]) == (-22.9, -47.06) and seen["idap_city"] == "Campinas"
    snapshot = weather_sync.get_snapshot()
    assert snapshot["location"] == (-22.9, -47.06)
    async with session_factory() as s:
        response = await weather_sync.build_response(s)
    assert response["location"]["name"] == "Campinas" and response["location"]["lat"] == -22.9
    weather_sync.clear_snapshot()


async def test_snapshot_de_outra_cidade_e_refeito_pelo_bom_dia(session_factory, geocoder, monkeypatch):
    await _owner_with_city(session_factory, "Campinas-SP")
    weather_sync.set_snapshot({"current": None, "hourly": [], "daily": []}, NOW, (-23.55, -46.63))
    refreshed: list = []

    async def fake_refresh(settings, now=None):
        refreshed.append((settings.weather_lat, settings.weather_lon))
        weather_sync.set_snapshot(
            {"current": {"temperature_c": 30.0, "description": "Céu limpo"}, "hourly": [], "daily": [_daily(DAY)]},
            now,
            (settings.weather_lat, settings.weather_lon),
        )

    monkeypatch.setattr(weather_sync, "refresh_forecast", fake_refresh)
    async with session_factory() as s:
        section = await morning_weather.build(s, NOW, DAY, today=True, afternoon=False)

    assert refreshed == [(-22.9, -47.06)] and section["temp_now"] == 30.0
    assert section["city"]["city_name"] == "Campinas"
    weather_sync.clear_snapshot()


def test_snapshot_matches_sem_etiqueta_e_compativel(monkeypatch):
    weather_sync.set_snapshot({"current": None, "hourly": [], "daily": []})
    assert weather_sync.snapshot_matches(get_settings()) is True
    weather_sync.clear_snapshot()


async def test_personal_settings_nao_duplica(session_factory):
    await _owner_with_city(session_factory, "Campinas-SP")
    async with session_factory() as s:
        assert len((await s.execute(select(PersonalSettings))).scalars().all()) == 1
