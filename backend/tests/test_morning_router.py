"""Rotas do Bom dia: configurações, teste do Azure, refresh e ack (auth, permissão, PAT nunca devolvido)."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.models import MorningSettings, PersonalSettings, User, UserRole
from app.services import (
    auth,
    azure_devops,
    integration_vault,
    meetbot_coverage,
    morning_briefing,
    morning_settings,
    uptime_check,
    weather_location,
)

KEY = "chave-mestra-de-teste-com-mais-de-32-caracteres"
PAT = "pat-roteador-super-secreto-9876543210"
SETTINGS = "/api/aurora/morning/settings"
TEST = "/api/aurora/morning/azure/test"
TODAY = "/api/aurora/briefing/today"


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    monkeypatch.setenv(morning_briefing.DIR_ENV, str(tmp_path / "briefings"))
    monkeypatch.setattr(integration_vault._settings, "integration_credential_master_key", KEY)
    monkeypatch.setattr(uptime_check, "load_targets", lambda *_a, **_k: [])
    monkeypatch.setattr(meetbot_coverage, "_transport", httpx.MockTransport(lambda _r: httpx.Response(404)))
    monkeypatch.setattr(weather_location, "_transport", httpx.MockTransport(lambda _r: httpx.Response(200, json={})))
    yield
    monkeypatch.setattr(azure_devops, "_transport", None)
    monkeypatch.setattr(meetbot_coverage, "_transport", None)
    monkeypatch.setattr(weather_location, "_transport", None)


def _azure_ok(user_name: str = "Usuário C.", count: int = 2):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("connectionData"):
            return httpx.Response(200, json={"authenticatedUser": {"providerDisplayName": user_name}})
        if path.endswith("/_apis/projects"):
            return httpx.Response(200, json={"value": [{"name": "Alfa"}]})
        if path.endswith("/wiql"):
            return httpx.Response(200, json={"workItems": [{"id": i} for i in range(1, count + 1)]})
        rows = [
            {"id": i, "fields": {"System.TeamProject": "Alfa", "System.Title": f"T{i}"}} for i in range(1, count + 1)
        ]
        return httpx.Response(200, json={"value": rows})

    return httpx.MockTransport(handler)


# ---------------------------------------------------------------- settings


async def test_exige_autenticacao():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as anon:
        assert (await anon.get(SETTINGS)).status_code == 401
        assert (await anon.put(SETTINGS, json={})).status_code == 401
        assert (await anon.post(TEST)).status_code == 401
        assert (await anon.post(f"{TODAY}/ack")).status_code == 401
        assert (await anon.post(f"{TODAY}/refresh")).status_code == 401


async def test_nao_owner_recebe_403_em_tudo(client, viewer_client):
    for call in (
        viewer_client.get(SETTINGS),
        viewer_client.put(SETTINGS, json={"enabled": False}),
        viewer_client.post(TEST),
        viewer_client.get(TODAY),
        viewer_client.post(f"{TODAY}/ack"),
        viewer_client.post(f"{TODAY}/refresh"),
    ):
        assert (await call).status_code == 403


async def test_get_padrao_sem_linha_usa_ambiente(client):
    body = (await client.get(SETTINGS)).json()

    assert body["enabled"] is True and body["run_at"] == "07:10" and body["weekdays"] == [0, 1, 2, 3, 4]
    assert body["speak_on_greeting"] is True
    assert body["weather"]["source"] == "env" and body["weather"]["uf"] == "SP"
    assert body["weather"]["city_name"] == "São Paulo"
    assert body["azure"] == {"organization": None, "projects": [], "pat_configured": False}
    assert set(body["meetbot"]) == {"url", "enabled", "last_sent_at", "last_error", "consecutive_failures"}


async def test_put_grava_e_nunca_devolve_o_pat(client, session_factory, caplog):
    caplog.set_level(logging.DEBUG)
    payload = {
        "enabled": False,
        "run_at": "08:15",
        "weekdays": [0, 2, 4],
        "speak_on_greeting": False,
        "azure": {"organization": "https://dev.azure.com/minhaorg", "projects": [" Alfa ", "Beta", "Alfa", ""]},
        "azure_pat": f"  {PAT}  ",
    }

    response = await client.put(SETTINGS, json=payload)

    assert response.status_code == 200
    body = response.json()
    assert (body["enabled"], body["run_at"], body["weekdays"], body["speak_on_greeting"]) == (
        False,
        "08:15",
        [0, 2, 4],
        False,
    )
    assert body["azure"] == {"organization": "minhaorg", "projects": ["Alfa", "Beta"], "pat_configured": True}
    assert PAT not in response.text and PAT not in (await client.get(SETTINGS)).text and PAT not in caplog.text
    async with session_factory() as s:
        row = await s.get(MorningSettings, await _owner_id(s))
        assert row.azure_pat_ciphertext.startswith("v1.") and PAT not in row.azure_pat_ciphertext
        config = morning_settings.azure_config(row)
        assert config.pat == PAT and config.organization == "minhaorg"  # decifra com o contexto do usuário

    cleared = await client.put(SETTINGS, json={"azure_pat": ""})
    assert cleared.json()["azure"]["pat_configured"] is False
    untouched = await client.put(SETTINGS, json={"run_at": "09:00"})  # campos ausentes não mudam
    assert untouched.json()["azure"]["organization"] == "minhaorg" and untouched.json()["weekdays"] == [0, 2, 4]


async def _owner_id(session) -> str:
    from app.services import agenda_sync

    return await agenda_sync.owner_user_id(session)


@pytest.mark.parametrize(
    "payload",
    [
        {"run_at": "25:00"},
        {"run_at": "7:10"},
        {"weekdays": []},
        {"weekdays": [7]},
        {"weekdays": ["x"]},
        {"azure": {"organization": "com espaço"}},
        {"azure": {"organization": "https://evil.example.com/org"}},
        {"azure": {"projects": ["x" * 200]}},
        {"azure_pat": "x" * 1000},
        {"azure_pat": "com\nquebra"},
        {"azure_pat": 12345},
        {"desconhecido": 1},
    ],
)
async def test_put_invalido_vira_422_sem_ecoar_o_pat(client, payload):
    secret = {**payload, "azure_pat": payload.get("azure_pat", PAT)}

    response = await client.put(SETTINGS, json=secret)

    assert response.status_code == 422
    assert PAT not in response.text
    if "azure_pat" in payload and isinstance(payload["azure_pat"], str):
        assert payload["azure_pat"] not in response.text


async def test_put_sem_cofre_configurado_da_503_sem_vazar(client, monkeypatch):
    monkeypatch.setattr(integration_vault._settings, "integration_credential_master_key", "curta")

    response = await client.put(SETTINGS, json={"azure_pat": PAT})

    assert response.status_code == 503 and PAT not in response.text


async def test_put_cidade_define_a_cidade_do_usuario(client, session_factory):
    weather_location._transport = httpx.MockTransport(
        lambda _r: httpx.Response(
            200, json={"results": [{"latitude": -22.9, "longitude": -47.06, "admin1": "São Paulo"}]}
        )
    )

    body = (await client.put(SETTINGS, json={"weather": {"city_name": "Campinas-SP"}})).json()

    assert body["weather"] == {"city_name": "Campinas", "uf": "SP", "lat": -22.9, "lon": -47.06, "source": "user"}
    async with session_factory() as s:
        personal = await s.get(PersonalSettings, await _owner_id(s))
        assert personal.weather_city == "Campinas-SP"

    cleared = (await client.put(SETTINGS, json={"weather": {"city_name": ""}})).json()
    assert cleared["weather"]["source"] == "env"


# ---------------------------------------------------------------- teste do Azure


async def test_azure_test_sem_configuracao(client):
    body = (await client.post(TEST)).json()
    assert body["ok"] is False and "organização" in body["error"]


async def test_azure_test_com_configuracao_salva(client, monkeypatch):
    await client.put(SETTINGS, json={"azure": {"organization": "minhaorg"}, "azure_pat": PAT})
    monkeypatch.setattr(azure_devops, "_transport", _azure_ok(count=3))

    response = await client.post(TEST)

    assert response.json() == {"ok": True, "user_display_name": "Usuário C.", "count": 3}


async def test_azure_test_com_valores_do_formulario_antes_de_salvar(client, monkeypatch):
    monkeypatch.setattr(azure_devops, "_transport", _azure_ok(count=1))

    response = await client.post(TEST, json={"organization": "novaorg", "azure_pat": PAT, "projects": ["Alfa"]})

    assert response.json() == {"ok": True, "user_display_name": "Usuário C.", "count": 1}
    assert PAT not in response.text


async def test_azure_test_falha_devolve_erro_sem_pat(client, monkeypatch):
    monkeypatch.setattr(azure_devops, "_transport", httpx.MockTransport(lambda _r: httpx.Response(401, text=PAT)))

    response = await client.post(TEST, json={"organization": "minhaorg", "azure_pat": PAT})

    body = response.json()
    assert body["ok"] is False and "PAT" in body["error"] and PAT not in response.text


# ---------------------------------------------------------------- ack e refresh


async def test_ack_e_idempotente_e_aparece_no_briefing(client):
    first = await client.get(TODAY)
    assert first.json()["acknowledged_at"] is None

    ack1 = (await client.post(f"{TODAY}/ack")).json()["acknowledged_at"]
    ack2 = (await client.post(f"{TODAY}/ack")).json()["acknowledged_at"]
    after = await client.get(TODAY)

    assert ack1 == ack2 == after.json()["acknowledged_at"]
    assert datetime.fromisoformat(ack1).utcoffset() == timedelta(hours=-3)


async def test_get_aceita_period_e_refresh(client):
    night = (await client.get(TODAY, params={"period": "night"})).json()
    assert night["period"] == "night" and night["scope"] == "tomorrow"
    assert (await client.get(TODAY, params={"period": "invalido"})).status_code == 422
    assert (await client.get(TODAY, params={"period": "night", "refresh": "true"})).status_code == 200


async def test_post_refresh_devolve_o_existente_ate_30_minutos(client, monkeypatch):
    first = (await client.post(f"{TODAY}/refresh", params={"period": "morning"})).json()
    again = (await client.post(f"{TODAY}/refresh", params={"period": "morning"})).json()
    assert again["generated_at"] == first["generated_at"] and again["period"] == "morning"

    path = morning_briefing._paths(datetime.fromisoformat(first["date"]).date(), period="morning")[0]
    stale = {**json.loads(path.read_text()), "generated_at": "2020-01-01T07:00:00-03:00"}
    path.write_text(json.dumps(stale))
    refreshed = (await client.post(f"{TODAY}/refresh", params={"period": "morning"})).json()
    assert refreshed["generated_at"] != "2020-01-01T07:00:00-03:00"


# ---------------------------------------------------------------- ack no serviço


async def test_ack_isolado_por_usuario_e_zera_no_dia_seguinte(session_factory):
    day1 = datetime(2026, 11, 16, 7, 10, tzinfo=morning_settings.TZ)
    async with session_factory() as s:
        a = await auth.create_owner(s, "a@example.com", "strong-password", "A")
        b = User(email="b@example.com", name="B", password_hash=auth.hash_password("strong-password"))
        s.add(b)
        await s.flush()
        s.add(UserRole(user_id=b.id, role_id="viewer"))
        await s.commit()
        a_id, b_id = a.id, b.id

    async with session_factory() as s:
        first = await morning_settings.ack(s, a_id, day1)
        repeated = await morning_settings.ack(s, a_id, day1 + timedelta(hours=3))
        assert repeated == first == day1
        assert await morning_settings.get_ack(s, a_id, day1.date()) == day1
        assert await morning_settings.get_ack(s, b_id, day1.date()) is None  # outro usuário não é afetado

        other = await morning_settings.ack(s, b_id, day1 + timedelta(hours=1))
        assert other == day1 + timedelta(hours=1)

        next_day = day1 + timedelta(days=1)
        assert await morning_settings.get_ack(s, a_id, next_day.date()) is None  # reset no dia seguinte
        again = await morning_settings.ack(s, a_id, next_day)
        assert again == next_day and again != first


async def test_ack_usa_a_data_local_de_sao_paulo(session_factory):
    async with session_factory() as s:
        user = await auth.create_owner(s, "a@example.com", "strong-password", "A")
        late_utc = datetime(2026, 11, 17, 1, 30, tzinfo=timezone.utc)  # 22:30 de 16/11 em São Paulo
        stamped = await morning_settings.ack(s, user.id, late_utc)
        assert stamped.date().isoformat() == "2026-11-16"
        assert await morning_settings.get_ack(s, user.id, stamped.date()) == stamped
