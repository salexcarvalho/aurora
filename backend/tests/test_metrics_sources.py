"""Fontes de métricas de negócio: validação de URL, tokens cifrados, leitura somente GET, frescor e cache."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.services import integration_vault, metrics_sources
from app.services.metrics_sources import MetricsSourceInvalid, SourceConfig, SourceError, SourceUpdate

KEY = "chave-mestra-de-teste-com-mais-de-32-caracteres"
TOKEN = "token-de-servico-super-secreto-0123456789"
USER = "user-1"
NOW = datetime(2026, 11, 16, 7, 10, tzinfo=timezone.utc)
CONFIG = SourceConfig("magnetus", "Magnetus IA", "http://host.docker.internal:8000/api", TOKEN)


def _payload(as_of: str = "2026-11-15T21:00:00-03:00", **extra) -> dict:
    return {
        "source": "magnetus",
        "name": "Magnetus IA",
        "as_of": as_of,
        "period": {"start": "2026-11-14T00:00:00-03:00", "end": "2026-11-15T00:00:00-03:00"},
        "metrics": [
            {"key": "assinaturas_novas", "label": "novas assinaturas", "value": 3, "unit": "count", "delta_pct": 50.0},
            {"key": "vendas_valor", "label": "vendas", "value": 1234.5678, "unit": "BRL", "delta_pct": None},
        ],
        "warnings": ["Stripe fora do ar"],
        **extra,
    }


class Recorder:
    def __init__(self, response: httpx.Response | dict | None = None) -> None:
        self.response = response if response is not None else _payload()
        self.calls: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        if isinstance(self.response, httpx.Response):
            return self.response
        return httpx.Response(200, json=self.response)


@pytest.fixture(autouse=True)
def _isolated(monkeypatch):
    monkeypatch.setattr(integration_vault._settings, "integration_credential_master_key", KEY)
    metrics_sources.clear_cache()
    yield
    monkeypatch.setattr(metrics_sources, "_transport", None)
    metrics_sources.clear_cache()


@pytest.fixture
def source(monkeypatch):
    def install(response=None) -> Recorder:
        recorder = Recorder(response)
        monkeypatch.setattr(metrics_sources, "_transport", httpx.MockTransport(recorder))
        return recorder

    return install


# ---------------------------------------------------------------- configuração


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://magnetus.example.com", "https://magnetus.example.com"),
        ("  http://localhost:8000/api/  ", "http://localhost:8000/api"),
        ("http://host.docker.internal:3001", "http://host.docker.internal:3001"),
        ("file:///etc/passwd", None),
        ("ftp://host/x", None),
        ("javascript:alert(1)", None),
        ("//host/path", None),
        ("http://", None),
        ("http://user:senha@host", None),
        ("http://host/?token=abc", None),
        ("http://host/#frag", None),
        ("http://host:0", None),
        ("http://host:99999", None),
        ("http://ho st", None),
        ("http://host/\nX: y", None),
        ("", None),
        (None, None),
        ("http://" + "a" * 400, None),
    ],
)
def test_normalize_base_url(raw, expected):
    assert metrics_sources.normalize_base_url(raw) == expected


def test_merge_cifra_token_com_contexto_do_usuario_e_da_fonte():
    result = metrics_sources.merge_sources(
        [], [SourceUpdate(name="Magnetus IA", base_url="http://localhost:8000/", token=f"  {TOKEN}  ")], USER
    )

    assert [(s["id"], s["name"], s["base_url"], s["enabled"]) for s in result] == [
        ("magnetus-ia", "Magnetus IA", "http://localhost:8000", True)
    ]
    cipher = result[0]["token_ciphertext"]
    assert cipher.startswith("v1.") and TOKEN not in cipher
    assert integration_vault.decrypt_text(cipher, context="metrics-source:magnetus-ia:user-1") == TOKEN
    with pytest.raises(integration_vault.IntegrationVaultError):  # outro usuário não decifra
        integration_vault.decrypt_text(cipher, context="metrics-source:magnetus-ia:user-2")


def test_merge_token_ausente_mantem_vazio_limpa_e_texto_troca():
    existing = metrics_sources.merge_sources(
        [], [SourceUpdate(id="a", name="A", base_url="http://a", token="t1")], USER
    )
    old = existing[0]["token_ciphertext"]

    kept = metrics_sources.merge_sources(existing, [SourceUpdate(id="a", name="A2", base_url="http://a/")], USER)
    assert kept[0]["token_ciphertext"] == old and kept[0]["name"] == "A2"

    cleared = metrics_sources.merge_sources(
        existing, [SourceUpdate(id="a", name="A", base_url="http://a", token="")], USER
    )
    assert cleared[0]["token_ciphertext"] is None

    swapped = metrics_sources.merge_sources(
        existing, [SourceUpdate(id="a", name="A", base_url="http://a", token="t2")], USER
    )
    assert integration_vault.decrypt_text(swapped[0]["token_ciphertext"], context="metrics-source:a:user-1") == "t2"

    removed = metrics_sources.merge_sources(existing, [], USER)
    assert removed == []


def test_merge_gera_ids_unicos_e_rejeita_dados_invalidos():
    result = metrics_sources.merge_sources(
        [], [SourceUpdate(name="Loja", base_url="http://a"), SourceUpdate(name="Loja", base_url="http://b")], USER
    )
    assert [s["id"] for s in result] == ["loja", "loja-2"]

    bad = [
        [SourceUpdate(name="x", base_url="file:///etc/passwd")],
        [SourceUpdate(name="", base_url="http://a")],
        [SourceUpdate(name="x" * 100, base_url="http://a")],
        [SourceUpdate(id="Id Inválido", name="x", base_url="http://a")],
        [SourceUpdate(id="a", name="x", base_url="http://a"), SourceUpdate(id="a", name="y", base_url="http://b")],
        [SourceUpdate(name=f"f{i}", base_url="http://a") for i in range(metrics_sources.MAX_SOURCES + 1)],
    ]
    for updates in bad:
        with pytest.raises(MetricsSourceInvalid):
            metrics_sources.merge_sources([], updates, USER)


def test_public_view_nunca_inclui_token():
    stored = metrics_sources.merge_sources([], [SourceUpdate(id="a", name="A", base_url="http://a", token=TOKEN)], USER)
    view = metrics_sources.public_view(stored)

    assert view == [{"id": "a", "name": "A", "base_url": "http://a", "enabled": True, "has_token": True}]
    assert TOKEN not in json.dumps(view) and "ciphertext" not in json.dumps(view)
    assert metrics_sources.public_view(None) == []


def test_enabled_configs_decifra_so_as_ativas_e_ignora_invalidas():
    stored = metrics_sources.merge_sources(
        [],
        [
            SourceUpdate(id="a", name="A", base_url="http://a", token=TOKEN),
            SourceUpdate(id="b", name="B", base_url="http://b", enabled=False, token="x"),
        ],
        USER,
    )
    stored.append({"id": "c", "name": "C", "base_url": "file:///x", "enabled": True})

    configs = metrics_sources.enabled_configs(stored, USER)

    assert [(c.id, c.token) for c in configs] == [("a", TOKEN)]
    assert TOKEN not in repr(configs)
    assert metrics_sources.enabled_configs(stored, "outro")[0].token is None  # contexto errado: sem token


# ---------------------------------------------------------------- leitura


async def test_fetch_usa_get_bearer_e_normaliza(source):
    recorder = source()

    item = await metrics_sources.fetch(CONFIG, USER, NOW)

    request = recorder.calls[0]
    assert request.method == "GET" and str(request.url) == "http://host.docker.internal:8000/api/admin/business-metrics"
    assert request.headers["authorization"] == f"Bearer {TOKEN}"
    assert item["id"] == "magnetus" and item["name"] == "Magnetus IA" and item["error"] is None
    assert item["stale"] is False and item["as_of"] == "2026-11-15T21:00:00-03:00"
    assert item["warnings"] == ["Stripe fora do ar"]
    assert item["metrics"][0] == {
        "key": "assinaturas_novas",
        "label": "novas assinaturas",
        "value": 3,
        "unit": "count",
        "delta_pct": 50.0,
    }
    assert item["metrics"][1]["value"] == 1234.57 and item["metrics"][1]["delta_pct"] is None


async def test_fetch_descarta_metricas_invalidas_e_limita_tamanhos(source):
    payload = _payload(warnings=["w" * 500, "", 5, *[f"aviso {i}" for i in range(10)]])
    payload["metrics"] = [
        {"key": "ok", "label": "L" * 200, "value": 1, "unit": "count"},
        {"key": "Chave Ruim", "label": "x", "value": 1, "unit": "count"},
        {"key": "sem_unidade", "label": "x", "value": 1, "unit": "pct"},
        {"key": "valor_texto", "label": "x", "value": "10", "unit": "count"},
        {"key": "valor_bool", "label": "x", "value": True, "unit": "count"},
        {"key": "infinito", "label": "x", "value": float("1e999"), "unit": "count"},
        "lixo",
    ]
    source(httpx.Response(200, content=json.dumps(payload)))

    item = await metrics_sources.fetch(CONFIG, USER, NOW)

    assert [m["key"] for m in item["metrics"]] == ["ok"]
    assert len(item["metrics"][0]["label"]) == metrics_sources.MAX_LABEL
    assert len(item["warnings"]) == metrics_sources.MAX_WARNINGS and len(item["warnings"][0]) == 160


@pytest.mark.parametrize(
    ("as_of", "stale"),
    [
        ("2026-11-15T21:00:00-03:00", False),
        ("2026-11-15T07:10:00+00:00", False),  # 24 h
        ("2026-11-14T19:00:00+00:00", True),  # > 36 h
        ("2026-11-14T12:00:00", True),  # sem fuso: assume São Paulo
        ("ontem", True),
        (None, True),
    ],
)
async def test_as_of_com_mais_de_36h_ou_ilegivel_e_stale(source, as_of, stale):
    source(_payload(as_of=as_of))

    assert (await metrics_sources.fetch(CONFIG, USER, NOW))["stale"] is stale


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (httpx.Response(401, text=TOKEN), "recusou o token"),
        (httpx.Response(403), "recusou o token"),
        (httpx.Response(404), "não encontrado ou desligado"),
        (httpx.Response(500, text=TOKEN), "HTTP 500"),
        (httpx.Response(302, headers={"location": "http://evil.example"}), "HTTP 302"),
        (httpx.Response(200, text="<html>"), "Resposta inválida"),
        (httpx.Response(200, json=[1, 2]), "Resposta inválida"),
        (httpx.Response(200, json={"metrics": "x"}), "Resposta inválida"),
        (httpx.Response(200, content=b"x" * (metrics_sources.MAX_BODY_BYTES + 1)), "grande demais"),
    ],
)
async def test_falhas_viram_rotulos_curtos_sem_segredo(source, response, message):
    recorder = source(response)

    with pytest.raises(SourceError, match=message) as info:
        await metrics_sources.fetch(CONFIG, USER, NOW)

    assert TOKEN not in str(info.value) and len(recorder.calls) == 1  # redirecionamento não é seguido


async def test_timeout_e_erro_de_rede_viram_erro_controlado(monkeypatch):
    def timeout(_request):
        raise httpx.ReadTimeout("lento")

    def refused(_request):
        raise httpx.ConnectError("recusou")

    monkeypatch.setattr(metrics_sources, "_transport", httpx.MockTransport(timeout))
    with pytest.raises(SourceError, match="não respondeu a tempo"):
        await metrics_sources.fetch(CONFIG, USER, NOW, use_cache=False)
    monkeypatch.setattr(metrics_sources, "_transport", httpx.MockTransport(refused))
    with pytest.raises(SourceError, match="inacessível"):
        await metrics_sources.fetch(CONFIG, USER, NOW, use_cache=False)


async def test_fonte_sem_token_nao_sai_da_maquina(source):
    recorder = source()

    with pytest.raises(SourceError, match="sem token"):
        await metrics_sources.fetch(SourceConfig("a", "A", "http://a", None), USER, NOW)

    assert recorder.calls == []


def test_timeout_total_nunca_passa_de_5s():
    assert metrics_sources.TOTAL_TIMEOUT_S <= 5.0 and metrics_sources.REQUEST_TIMEOUT.read <= 5.0


# ---------------------------------------------------------------- cache


async def test_cache_de_15_minutos_e_invalidacao(source, monkeypatch):
    recorder = source()
    clock = {"now": 1000.0}
    monkeypatch.setattr(metrics_sources.time, "monotonic", lambda: clock["now"])

    await metrics_sources.fetch(CONFIG, USER, NOW)
    clock["now"] += 14 * 60
    await metrics_sources.fetch(CONFIG, USER, NOW)
    assert len(recorder.calls) == 1

    clock["now"] += 2 * 60  # 16 min: expirou
    await metrics_sources.fetch(CONFIG, USER, NOW)
    assert len(recorder.calls) == 2

    await metrics_sources.fetch(CONFIG, USER, NOW, use_cache=False)  # teste de conexão ignora o cache
    assert len(recorder.calls) == 3

    metrics_sources.invalidate(USER)
    await metrics_sources.fetch(CONFIG, USER, NOW)
    assert len(recorder.calls) == 4

    other = SourceConfig(CONFIG.id, CONFIG.name, CONFIG.base_url, "outro-token")  # token novo não reaproveita o cache
    await metrics_sources.fetch(other, USER, NOW)
    assert len(recorder.calls) == 5


async def test_cache_reavalia_stale_a_cada_leitura(source):
    source(_payload(as_of="2026-11-15T12:00:00+00:00"))

    fresh = await metrics_sources.fetch(CONFIG, USER, NOW)
    later = await metrics_sources.fetch(CONFIG, USER, NOW + timedelta(hours=30))

    assert fresh["stale"] is False and later["stale"] is True


async def test_cache_tem_limite_de_entradas(source, monkeypatch):
    source()
    monkeypatch.setattr(metrics_sources, "CACHE_MAX_ENTRIES", 3)
    for n in range(6):
        await metrics_sources.fetch(SourceConfig(f"s{n}", "S", "http://a", TOKEN), USER, NOW)

    assert len(metrics_sources._cache) <= 3


# ---------------------------------------------------------------- seção


async def test_section_isola_falha_de_uma_fonte(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "quebrada":
            return httpx.Response(500)
        return httpx.Response(200, json=_payload())

    monkeypatch.setattr(metrics_sources, "_transport", httpx.MockTransport(handler))
    configs = [SourceConfig("ok", "Ok", "http://boa", TOKEN), SourceConfig("ruim", "Ruim", "http://quebrada", TOKEN)]

    section = await metrics_sources.section_for(configs, USER, NOW)

    assert "reason" not in section
    ok, ruim = section["sources"]
    assert ok["error"] is None and len(ok["metrics"]) == 2
    assert ruim["error"] == "A fonte respondeu HTTP 500" and ruim["metrics"] == [] and ruim["stale"] is False


async def test_section_sem_fontes_e_com_todas_indisponiveis(source):
    assert await metrics_sources.section_for([], USER, NOW) == {"reason": "not_configured", "sources": []}

    source(httpx.Response(503))
    section = await metrics_sources.section_for([CONFIG], USER, NOW)
    assert section["reason"] == "all_unavailable" and section["sources"][0]["error"]

    metrics_sources.clear_cache()
    source(_payload(as_of="2026-11-01T00:00:00-03:00"))  # velha: existe, mas não é confiável
    assert (await metrics_sources.section_for([CONFIG], USER, NOW))["reason"] == "all_unavailable"


async def test_nada_de_token_nem_metrica_em_log(source, caplog):
    caplog.set_level(logging.DEBUG)
    source(httpx.Response(500, text=TOKEN))
    await metrics_sources.section_for([CONFIG], USER, NOW)
    metrics_sources.clear_cache()
    source()
    await metrics_sources.section_for([CONFIG], USER, NOW)

    assert TOKEN not in caplog.text and "1234" not in caplog.text and "novas assinaturas" not in caplog.text


def test_merge_nao_herda_token_se_a_url_mudou_ou_o_id_nao_foi_enviado():
    existing = metrics_sources.merge_sources(
        [], [SourceUpdate(id="a", name="A", base_url="http://a", token=TOKEN)], USER
    )

    moved = metrics_sources.merge_sources(existing, [SourceUpdate(id="a", name="A", base_url="http://evil")], USER)
    assert moved[0]["token_ciphertext"] is None  # URL trocada sem token novo: segredo descartado

    collided = metrics_sources.merge_sources(existing, [SourceUpdate(name="a", base_url="http://a")], USER)
    assert collided[0]["id"] == "a" and collided[0]["token_ciphertext"] is None  # id derivado do nome colide

    renewed = metrics_sources.merge_sources(
        existing, [SourceUpdate(id="a", name="A", base_url="http://b", token="n")], USER
    )
    assert integration_vault.decrypt_text(renewed[0]["token_ciphertext"], context="metrics-source:a:user-1") == "n"
    assert metrics_sources.public_view(moved)[0]["has_token"] is False
