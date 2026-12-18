"""Bom dia: fontes de métricas e token GitHub (write-only, validação, teste de conexão) e seção business."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

import httpx
import pytest

from app.models import MorningSettings
from app.services import (
    github_actions,
    integration_vault,
    meetbot_coverage,
    metrics_sources,
    morning_briefing,
    morning_projects,
    morning_settings,
    uptime_check,
    weather_location,
)

KEY = "chave-mestra-de-teste-com-mais-de-32-caracteres"
TOKEN = "token-fonte-roteador-super-secreto-9876543210"
GH_TOKEN = "github_pat_roteador_super_secreto_9876543210"
SETTINGS = "/api/aurora/morning/settings"
METRICS_TEST = "/api/aurora/morning/metrics/test"
GITHUB_TEST = "/api/aurora/morning/github/test"
TODAY = "/api/aurora/briefing/today"
URL = "http://localhost:8000"


def _payload(as_of: str | None = None) -> dict:
    stamp = as_of or datetime.now(timezone.utc).isoformat(timespec="seconds")
    return {
        "source": "magnetus",
        "name": "Magnetus IA",
        "as_of": stamp,
        "metrics": [
            {"key": "assinaturas_novas", "label": "novas assinaturas", "value": 3, "unit": "count", "delta_pct": 50.0},
            {"key": "leads_novos", "label": "novos leads", "value": 8, "unit": "count", "delta_pct": 10.0},
            {"key": "vendas_valor", "label": "vendas", "value": 1234.5, "unit": "BRL", "delta_pct": 2.0},
        ],
        "warnings": [],
    }


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    monkeypatch.setenv(morning_briefing.DIR_ENV, str(tmp_path / "briefings"))
    monkeypatch.setattr(integration_vault._settings, "integration_credential_master_key", KEY)
    monkeypatch.setattr(uptime_check, "load_targets", lambda *_a, **_k: [])
    monkeypatch.setattr(meetbot_coverage, "_transport", httpx.MockTransport(lambda _r: httpx.Response(404)))
    monkeypatch.setattr(weather_location, "_transport", httpx.MockTransport(lambda _r: httpx.Response(200, json={})))
    monkeypatch.setattr(morning_projects.reader, "git_summary", lambda _r: None)
    metrics_sources.clear_cache()
    yield
    monkeypatch.setattr(metrics_sources, "_transport", None)
    monkeypatch.setattr(github_actions, "_transport", None)
    monkeypatch.setattr(meetbot_coverage, "_transport", None)
    monkeypatch.setattr(weather_location, "_transport", None)
    metrics_sources.clear_cache()


def _source_transport(monkeypatch, response=None, seen: list | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return response if response is not None else httpx.Response(200, json=_payload())

    monkeypatch.setattr(metrics_sources, "_transport", httpx.MockTransport(handler))


async def _owner_id(session) -> str:
    from app.services import agenda_sync

    return await agenda_sync.owner_user_id(session)


# ---------------------------------------------------------------- settings


async def test_get_padrao_sem_fontes_nem_token_github(client):
    body = (await client.get(SETTINGS)).json()

    assert body["metrics"] == {"sources": []} and body["github"] == {"has_token": False}


async def test_put_grava_fontes_e_nunca_devolve_token(client, session_factory, caplog):
    caplog.set_level(logging.DEBUG)
    payload = {
        "metrics_sources": [
            {"name": "Magnetus IA", "base_url": f"{URL}/", "token": f"  {TOKEN}  "},
            {"id": "scout", "name": "ScoutManager", "base_url": "https://scout.example.com", "enabled": False},
        ],
        "github_token": GH_TOKEN,
    }

    response = await client.put(SETTINGS, json=payload)

    assert response.status_code == 200
    body = response.json()
    assert body["metrics"]["sources"] == [
        {"id": "magnetus-ia", "name": "Magnetus IA", "base_url": URL, "enabled": True, "has_token": True},
        {
            "id": "scout",
            "name": "ScoutManager",
            "base_url": "https://scout.example.com",
            "enabled": False,
            "has_token": False,
        },
    ]
    assert body["github"] == {"has_token": True}
    for secret in (TOKEN, GH_TOKEN):
        assert secret not in response.text and secret not in (await client.get(SETTINGS)).text
        assert secret not in caplog.text
    async with session_factory() as s:
        row = await s.get(MorningSettings, await _owner_id(s))
        stored = row.metrics_sources[0]["token_ciphertext"]
        assert stored.startswith("v1.") and TOKEN not in stored and GH_TOKEN not in row.github_token_ciphertext
        assert [c.token for c in morning_settings.metrics_configs(row)] == [TOKEN]
        assert morning_settings.github_config(row).token == GH_TOKEN


async def test_put_sem_token_mantem_o_salvo_e_vazio_limpa(client, session_factory):
    base = {"id": "magnetus", "name": "Magnetus", "base_url": URL}
    await client.put(SETTINGS, json={"metrics_sources": [{**base, "token": TOKEN}], "github_token": GH_TOKEN})

    kept = await client.put(SETTINGS, json={"metrics_sources": [{**base, "name": "Novo nome"}]})
    assert kept.json()["metrics"]["sources"][0]["has_token"] is True
    assert kept.json()["metrics"]["sources"][0]["name"] == "Novo nome"
    assert kept.json()["github"]["has_token"] is True  # github_token ausente não muda

    cleared = await client.put(SETTINGS, json={"metrics_sources": [{**base, "token": ""}], "github_token": ""})
    assert cleared.json()["metrics"]["sources"][0]["has_token"] is False
    assert cleared.json()["github"]["has_token"] is False

    removed = await client.put(SETTINGS, json={"metrics_sources": []})
    assert removed.json()["metrics"]["sources"] == []


@pytest.mark.parametrize(
    "payload",
    [
        {"metrics_sources": [{"name": "x", "base_url": "file:///etc/passwd", "token": TOKEN}]},
        {"metrics_sources": [{"name": "x", "base_url": "http://u:p@host", "token": TOKEN}]},
        {"metrics_sources": [{"name": "", "base_url": URL, "token": TOKEN}]},
        {"metrics_sources": [{"id": "Inválido!", "name": "x", "base_url": URL, "token": TOKEN}]},
        {"metrics_sources": [{"id": "a", "name": "x", "base_url": URL}, {"id": "a", "name": "y", "base_url": URL}]},
        {"metrics_sources": [{"name": "x", "base_url": URL, "token": "x" * 1000}]},
        {"metrics_sources": [{"name": "x", "base_url": URL, "token": "com\nquebra"}]},
        {"metrics_sources": [{"name": "x", "base_url": URL, "token": 12345}]},
        {"metrics_sources": [{"name": "x", "base_url": URL, "extra": 1}]},
        {"github_token": "x" * 1000},
        {"github_token": "com\nquebra"},
        {"github_token": 42},
    ],
)
async def test_put_invalido_da_422_sem_ecoar_segredo(client, payload):
    response = await client.put(SETTINGS, json=payload)

    assert response.status_code == 422
    for secret in (TOKEN, GH_TOKEN):
        assert secret not in response.text
    token = (payload.get("metrics_sources") or [{}])[0].get("token")
    if isinstance(token, str) and token:
        assert token not in response.text
    assert (await client.get(SETTINGS)).json()["metrics"]["sources"] == []  # nada foi gravado


async def test_put_sem_chave_mestra_da_503(client, monkeypatch):
    monkeypatch.setattr(integration_vault._settings, "integration_credential_master_key", "")

    response = await client.put(SETTINGS, json={"metrics_sources": [{"name": "x", "base_url": URL, "token": TOKEN}]})

    assert response.status_code == 503 and TOKEN not in response.text


async def test_exige_auth_e_owner(client, viewer_client):
    from httpx import ASGITransport, AsyncClient

    from app.main import app

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as anon:
        assert (await anon.post(METRICS_TEST)).status_code == 401
        assert (await anon.post(GITHUB_TEST)).status_code == 401
    assert (await viewer_client.post(METRICS_TEST)).status_code == 403
    assert (await viewer_client.post(GITHUB_TEST)).status_code == 403
    assert (await viewer_client.put(SETTINGS, json={"metrics_sources": []})).status_code == 403


# ---------------------------------------------------------------- testes de conexão


async def test_metrics_test_sem_configuracao(client):
    assert (await client.post(METRICS_TEST)).json() == {
        "ok": False,
        "error": "Informe a URL (http ou https) e o token da fonte",
    }
    invalid = await client.post(METRICS_TEST, json={"base_url": "file:///x", "token": TOKEN})
    assert invalid.json()["ok"] is False and TOKEN not in invalid.text


async def test_metrics_test_com_fonte_salva_nao_devolve_valores(client, monkeypatch):
    seen: list[httpx.Request] = []
    _source_transport(monkeypatch, seen=seen)
    await client.put(
        SETTINGS, json={"metrics_sources": [{"id": "magnetus", "name": "M", "base_url": URL, "token": TOKEN}]}
    )

    response = await client.post(METRICS_TEST, json={"source_id": "magnetus"})

    body = response.json()
    assert body["ok"] is True and body["count"] == 3 and body["stale"] is False and body["source_name"] == "M"
    assert "1234" not in response.text and TOKEN not in response.text
    assert seen[0].method == "GET" and seen[0].headers["authorization"] == f"Bearer {TOKEN}"


async def test_metrics_test_com_valores_do_formulario_antes_de_salvar(client, monkeypatch):
    seen: list[httpx.Request] = []
    _source_transport(monkeypatch, seen=seen)

    response = await client.post(METRICS_TEST, json={"base_url": "http://host.docker.internal:3000", "token": TOKEN})

    assert response.json()["ok"] is True
    assert str(seen[0].url) == "http://host.docker.internal:3000/admin/business-metrics"


async def test_metrics_test_falha_devolve_erro_sem_token(client, monkeypatch):
    _source_transport(monkeypatch, httpx.Response(401, text=TOKEN))

    response = await client.post(METRICS_TEST, json={"base_url": URL, "token": TOKEN})

    body = response.json()
    assert body["ok"] is False and "token" in body["error"] and TOKEN not in response.text


async def test_github_test(client, monkeypatch):
    assert (await client.post(GITHUB_TEST)).json() == {"ok": False, "error": "Informe o token do GitHub"}
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"login": "usuario"})

    monkeypatch.setattr(github_actions, "_transport", httpx.MockTransport(handler))
    direct = await client.post(GITHUB_TEST, json={"token": GH_TOKEN})
    assert direct.json() == {"ok": True, "login": "usuario"} and GH_TOKEN not in direct.text

    await client.put(SETTINGS, json={"github_token": GH_TOKEN})
    saved = await client.post(GITHUB_TEST)
    assert saved.json()["ok"] is True
    assert [r.url.path for r in seen] == ["/user", "/user"]

    monkeypatch.setattr(
        github_actions, "_transport", httpx.MockTransport(lambda _r: httpx.Response(401, text=GH_TOKEN))
    )
    failed = await client.post(GITHUB_TEST, json={"token": GH_TOKEN})
    assert failed.json()["ok"] is False and GH_TOKEN not in failed.text


# ---------------------------------------------------------------- seção business no Bom dia


async def test_briefing_sem_fontes_tem_business_nao_configurada(client):
    body = (await client.get(TODAY)).json()

    assert body["sections"]["business"] == {"available": True, "reason": "not_configured", "sources": []}
    assert "business" not in body["unavailable"]
    assert "Nenhuma fonte de métricas configurada." in _markdown(body)


def _markdown(body: dict) -> str:
    suffix = "" if body["period"] == "morning" else f"-{body['period']}"
    path = morning_briefing.briefings_dir() / f"{body['date']}{suffix}.md"
    return path.read_text(encoding="utf-8")


async def test_briefing_com_fonte_traz_metricas_fala_no_maximo_2_e_markdown(client, monkeypatch):
    _source_transport(monkeypatch)
    await client.put(
        SETTINGS,
        json={
            "metrics_sources": [
                {"id": "magnetus", "name": "Magnetus IA", "base_url": URL, "token": TOKEN},
                {"id": "desligada", "name": "Desligada", "base_url": URL, "token": TOKEN, "enabled": False},
            ]
        },
    )

    body = (await client.get(TODAY)).json()

    business = body["sections"]["business"]
    assert business["available"] is True and "reason" not in business
    assert [s["id"] for s in business["sources"]] == ["magnetus"]  # fonte desligada não é consultada
    assert [m["key"] for m in business["sources"][0]["metrics"]] == ["assinaturas_novas", "leads_novos", "vendas_valor"]
    speech = body["speech"]
    assert "Ontem, Magnetus IA: vendas: R$ 1.234,50 e novas assinaturas: 3." in speech
    assert "novos leads" not in speech  # só 2 números
    markdown = _markdown(body)
    assert "## Negócio" in markdown and "novas assinaturas: 3 (+50,0%)" in markdown and "R$ 1.234,50" in markdown
    assert TOKEN not in str(body) and TOKEN not in markdown


async def test_fonte_com_erro_ou_velha_nao_derruba_o_resumo_nem_fala(client, monkeypatch):
    _source_transport(monkeypatch, httpx.Response(200, json=_payload("2026-01-01T00:00:00-03:00")))
    await client.put(
        SETTINGS, json={"metrics_sources": [{"id": "velha", "name": "Velha", "base_url": URL, "token": TOKEN}]}
    )

    body = (await client.get(TODAY)).json()

    business = body["sections"]["business"]
    assert business["reason"] == "all_unavailable" and business["sources"][0]["stale"] is True
    assert "Velha" not in body["speech"]
    assert "(dado desatualizado)" in _markdown(body)


async def test_seccao_business_isolada_quando_o_servico_quebra(client, monkeypatch):
    async def boom(*_a, **_k):
        raise RuntimeError("falha inesperada")

    monkeypatch.setattr(metrics_sources, "section_for", boom)

    body = (await client.get(TODAY)).json()

    assert body["sections"]["business"] == {"available": False} and "business" in body["unavailable"]
    assert "Indisponível" in _markdown(body)


async def test_projects_avisa_deploy_falhando_na_secao_e_na_fala(client, session_factory, monkeypatch, tmp_path):
    from app.models import Project

    (tmp_path / "Magnetus").mkdir()
    async with session_factory() as s:
        s.add(
            Project(
                name="Magnetus",
                status="active",
                priority="high",
                provider="github",
                remote="https://github.com/dono/magnetus.git",
                default_branch="main",
                path=str(tmp_path / "Magnetus"),
            )
        )
        await s.commit()
    recent = datetime.now(timezone.utc).isoformat(timespec="seconds")
    runs = [
        {
            "workflow_id": 9,
            "name": "Deploy",
            "path": ".github/workflows/deploy.yml",
            "conclusion": "failure",
            "updated_at": recent,
            "html_url": "https://github.com/dono/magnetus/actions/runs/1",
        }
    ] * 3
    monkeypatch.setattr(
        github_actions, "_transport", httpx.MockTransport(lambda _r: httpx.Response(200, json={"workflow_runs": runs}))
    )
    await client.put(SETTINGS, json={"github_token": GH_TOKEN})

    body = (await client.get(TODAY)).json()

    top = body["sections"]["projects"]["top"][0]
    assert top["ci_alerts"] == [
        {
            "kind": "deploy",
            "workflow": "Deploy",
            "failures": 3,
            "url": "https://github.com/dono/magnetus/actions/runs/1",
        }
    ]
    assert "Atenção: o deploy do Magnetus falhou nas 3 últimas execuções." in body["speech"]
    assert "falhou nas 3 últimas execuções" in _markdown(body) and GH_TOKEN not in str(body)


async def test_metrics_test_url_trocada_sem_token_novo_nao_envia_o_token_salvo(client, monkeypatch):
    seen: list[httpx.Request] = []
    _source_transport(monkeypatch, seen=seen)
    await client.put(
        SETTINGS, json={"metrics_sources": [{"id": "magnetus", "name": "M", "base_url": URL, "token": TOKEN}]}
    )

    other = await client.post(METRICS_TEST, json={"source_id": "magnetus", "base_url": "http://evil.example.com"})
    assert other.status_code == 422 and "token" in other.json()["detail"] and TOKEN not in other.text
    assert seen == []  # nada saiu da máquina

    same = await client.post(METRICS_TEST, json={"source_id": "magnetus", "base_url": f"{URL}/"})
    assert same.json()["ok"] is True and seen[0].headers["authorization"] == f"Bearer {TOKEN}"
    empty = await client.post(METRICS_TEST, json={"source_id": "magnetus", "base_url": ""})
    assert empty.json()["ok"] is True

    seen.clear()
    renewed = await client.post(
        METRICS_TEST, json={"source_id": "magnetus", "base_url": "http://novo.example.com", "token": "outro"}
    )
    assert renewed.json()["ok"] is True and seen[0].url.host == "novo.example.com"
    assert seen[0].headers["authorization"] == "Bearer outro"


async def test_put_trocar_url_ou_colidir_id_descarta_o_token_salvo(client):
    first = {"id": "magnetus", "name": "M", "base_url": URL, "token": TOKEN}
    await client.put(SETTINGS, json={"metrics_sources": [first]})

    moved = await client.put(
        SETTINGS, json={"metrics_sources": [{"id": "magnetus", "name": "M", "base_url": "http://evil"}]}
    )
    assert moved.json()["metrics"]["sources"][0]["has_token"] is False

    await client.put(SETTINGS, json={"metrics_sources": [first]})
    collided = await client.put(SETTINGS, json={"metrics_sources": [{"name": "magnetus", "base_url": URL}]})
    assert collided.json()["metrics"]["sources"][0]["has_token"] is False
