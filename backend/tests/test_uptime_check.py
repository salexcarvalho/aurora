"""Aurora L5 · disponibilidade: regras de incidente, TLS, retenção e endpoints (sem rede)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import func, select

from app.config import get_settings
from app.models import UptimeCheck, UptimeIncident
from app.services import aurora_alerts, uptime_check
from app.services.uptime_check import CheckResult, Target

T0 = datetime(2026, 11, 13, 12, 0, tzinfo=timezone.utc)
ALTA = Target(id="api", name="API", url="http://svc.test/health", criticality="alta")
MEDIA = Target(id="web", name="Web", url="http://web.test/", criticality="media")
FAIL = CheckResult(ok=False, status_code=503, latency_ms=20, error="HTTP 503 (esperado 200)")
OK = CheckResult(ok=True, status_code=200, latency_ms=30)


def _alerts() -> list[dict]:
    path = aurora_alerts.alerts_file()
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


async def _feed(session_factory, target: Target, results: list[CheckResult], step_min: int = 5, start=T0):
    async with session_factory() as session:
        for index, result in enumerate(results):
            await uptime_check.record_result(session, target, result, start + timedelta(minutes=step_min * index))


# ------------------------------------------------------------------ regra de 2 falhas


async def test_uma_falha_nao_alerta(session_factory):
    await _feed(session_factory, ALTA, [OK, FAIL])
    assert _alerts() == []


async def test_duas_falhas_alta_emitem_urgente(session_factory):
    await _feed(session_factory, ALTA, [OK, FAIL, FAIL])
    alerts = _alerts()
    assert len(alerts) == 1
    assert alerts[0]["level"] == "urgente"
    assert "API fora do ar" in alerts[0]["title"]
    assert "HTTP 503" in alerts[0]["body"]


async def test_duas_falhas_media_emitem_importante(session_factory):
    await _feed(session_factory, MEDIA, [FAIL, FAIL])
    assert [a["level"] for a in _alerts()] == ["importante"]


async def test_falhas_nao_consecutivas_nao_abrem_incidente(session_factory):
    await _feed(session_factory, ALTA, [FAIL, OK, FAIL, OK])
    assert _alerts() == []


async def test_sem_repeticao_enquanto_aberto(session_factory):
    await _feed(session_factory, ALTA, [FAIL, FAIL, FAIL, FAIL, FAIL])
    assert len(_alerts()) == 1
    async with session_factory() as session:
        count = await session.scalar(select(func.count()).select_from(UptimeIncident))
    assert count == 1


async def test_recuperacao_fecha_e_emite_info_com_duracao(session_factory):
    # falhas em T0 e T0+5min (incidente abre em T0+5); volta em T0+17min -> fora por 12 min
    results = [FAIL, FAIL, FAIL, FAIL, OK]
    async with session_factory() as session:
        times = [0, 5, 10, 15, 17]
        for minutes, result in zip(times, results, strict=True):
            await uptime_check.record_result(session, ALTA, result, T0 + timedelta(minutes=minutes))
    alerts = _alerts()
    assert [a["level"] for a in alerts] == ["urgente", "info"]
    assert alerts[1]["title"] == "API voltou"
    assert alerts[1]["body"] == "fora por 12 min"
    async with session_factory() as session:
        incident = (await session.execute(select(UptimeIncident))).scalar_one()
    assert incident.ended_at is not None


async def test_novo_incidente_depois_de_recuperar(session_factory):
    await _feed(session_factory, ALTA, [FAIL, FAIL, OK, FAIL, FAIL])
    assert [a["level"] for a in _alerts()] == ["urgente", "info", "urgente"]


async def test_estado_sobrevive_a_reinicio(session_factory):
    await _feed(session_factory, ALTA, [FAIL, FAIL])
    # "reinício": nova sessão, sem nada em memória -> terceira falha não repete
    await _feed(session_factory, ALTA, [FAIL], start=T0 + timedelta(minutes=10))
    assert len(_alerts()) == 1


def test_format_duration():
    assert uptime_check.format_duration(20) == "menos de 1 min"
    assert uptime_check.format_duration(12 * 60) == "12 min"
    assert uptime_check.format_duration(65 * 60) == "1 h 05 min"
    assert uptime_check.format_duration(27 * 3600) == "1 d 3 h"


# ------------------------------------------------------------------ TLS


def _tls_result(days: int) -> CheckResult:
    return CheckResult(ok=True, status_code=200, latency_ms=10, tls_expires_at=T0 + timedelta(days=days, minutes=1))


async def test_tls_menos_de_14_dias_alerta_uma_vez(session_factory):
    target = Target(id="site", name="Site", url="https://site.test/", criticality="media")
    await _feed(session_factory, target, [_tls_result(10), _tls_result(10), _tls_result(9)])
    alerts = _alerts()
    assert len(alerts) == 1
    assert alerts[0]["level"] == "importante"
    assert "expira em 10 dias" in alerts[0]["title"]


async def test_tls_com_30_dias_nao_alerta(session_factory):
    target = Target(id="site", name="Site", url="https://site.test/")
    await _feed(session_factory, target, [_tls_result(30), _tls_result(29)])
    assert _alerts() == []


async def test_tls_renovado_reabre_alerta_no_proximo_ciclo(session_factory):
    target = Target(id="site", name="Site", url="https://site.test/")
    await _feed(session_factory, target, [_tls_result(5), _tls_result(80), _tls_result(10)])
    assert len(_alerts()) == 2


async def test_tls_menos_de_3_dias_e_urgente(session_factory):
    target = Target(id="site", name="Site", url="https://site.test/")
    await _feed(session_factory, target, [_tls_result(2)])
    assert _alerts()[0]["level"] == "urgente"


async def test_run_check_usa_expiracao_mockada(monkeypatch):
    async def fake_expiry(url: str, timeout: float):
        return T0 + timedelta(days=30)

    monkeypatch.setattr(uptime_check, "fetch_tls_expiry", fake_expiry)
    target = Target(id="site", name="Site", url="https://site.test/")
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, text="ok")))
    result = await uptime_check.run_check(target, client)
    await client.aclose()
    assert result.ok and result.tls_expires_at == T0 + timedelta(days=30)


# ------------------------------------------------------------------ run_check (HTTP)


async def _check(target: Target, handler) -> CheckResult:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        return await uptime_check.run_check(target, client)
    finally:
        await client.aclose()


async def test_run_check_ok_com_texto():
    target = Target(id="a", name="A", url="http://a.test/", expected_text="ready")
    result = await _check(target, lambda r: httpx.Response(200, text="status: ready"))
    assert result.ok and result.status_code == 200 and result.latency_ms is not None


async def test_run_check_texto_ausente_falha():
    target = Target(id="a", name="A", url="http://a.test/", expected_text="ready")
    result = await _check(target, lambda r: httpx.Response(200, text="starting"))
    assert not result.ok and "texto esperado" in result.error


async def test_run_check_status_inesperado():
    result = await _check(ALTA, lambda r: httpx.Response(500))
    assert not result.ok and result.status_code == 500 and "HTTP 500" in result.error


async def test_run_check_timeout_e_conexao():
    def timeout(request):
        raise httpx.ReadTimeout("lento")

    def refused(request):
        raise httpx.ConnectError("recusado")

    assert "timeout" in (await _check(ALTA, timeout)).error
    assert "ConnectError" in (await _check(ALTA, refused)).error


# ------------------------------------------------------------------ retenção e configuração


async def test_retencao_apaga_so_mais_de_7_dias(session_factory):
    async with session_factory() as session:
        await uptime_check.record_result(session, MEDIA, OK, T0 - timedelta(days=8))
        await uptime_check.record_result(session, MEDIA, OK, T0 - timedelta(days=6))
        await uptime_check.record_result(session, MEDIA, OK, T0)
        removed = await uptime_check.prune(session, T0)
        remaining = await session.scalar(select(func.count()).select_from(UptimeCheck))
    assert removed == 1 and remaining == 2


def test_load_targets_valida_e_aplica_defaults(tmp_path):
    path = tmp_path / "m.yaml"
    path.write_text(
        "monitors:\n"
        "  - {id: a, nome: A, url: 'http://a.test/', criticidade: alta, intervalo_s: 5}\n"
        "  - {id: a, url: 'http://dup.test/'}\n"
        "  - {id: sem-url}\n"
        "  - {id: b, url: 'ftp://b.test/'}\n"
        "  - {id: c, url: 'https://c.test/', verify_tls: false, texto_esperado: ok}\n"
        "  - {id: d, url: 'http://d.test/', criticidade: estranha}\n",
        encoding="utf-8",
    )
    targets = uptime_check.load_targets(path)
    assert [t.id for t in targets] == ["a", "c", "d"]
    assert targets[0].interval_s == uptime_check.MIN_INTERVAL_S  # piso de 30 s
    assert targets[0].expected_status == 200 and targets[0].method == "GET"
    assert targets[1].verify_tls is False and targets[1].expected_text == "ok"
    assert targets[2].criticality == "media"
    assert uptime_check.load_targets(tmp_path / "nao-existe.yaml") == []


def test_monitors_yaml_versionado_e_valido():
    ids = [t.id for t in uptime_check.load_targets(get_settings().uptime_monitors_path)]
    assert ids == ["aurora-api", "postcraft", "meetbot"]


async def test_dispatcher_respeita_intervalo(session_factory, monkeypatch):
    calls: list[str] = []

    async def fake_check(target, client=None):
        calls.append(target.id)
        return OK

    monkeypatch.setattr(uptime_check, "check_target", fake_check)
    dispatcher = uptime_check.UptimeDispatcher()
    targets = [Target(id="x", name="X", url="http://x.test/", interval_s=300)]
    assert await dispatcher.tick(targets, monotonic=1000.0) == 1
    assert await dispatcher.tick(targets, monotonic=1100.0) == 0
    assert await dispatcher.tick(targets, monotonic=1301.0) == 1
    assert calls == ["x", "x"]


# ------------------------------------------------------------------ endpoints


@pytest.fixture
def monitors_file(tmp_path, monkeypatch):
    path = tmp_path / "monitors.yaml"
    path.write_text(
        "monitors:\n"
        "  - {id: api, nome: API, url: 'http://svc.test/health', criticidade: alta}\n"
        "  - {id: web, nome: Web, url: 'http://web.test/'}\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(get_settings(), "uptime_monitors_file", str(path))
    return path


async def test_uptime_restrito_ao_dono(client, viewer_client, monitors_file):
    # as URLs dos alvos e o último erro são infraestrutura pessoal do dono
    assert (await viewer_client.get("/api/aurora/uptime")).status_code == 403
    assert (await viewer_client.get("/api/aurora/uptime/api/history")).status_code == 403
    assert (await client.get("/api/aurora/uptime")).status_code == 200
    assert (await client.get("/api/aurora/uptime/api/history")).status_code == 200


async def test_endpoint_sem_dados_retorna_unknown(client, monitors_file):
    response = await client.get("/api/aurora/uptime")
    assert response.status_code == 200
    body = response.json()
    assert [t["id"] for t in body["targets"]] == ["api", "web"]
    first = body["targets"][0]
    assert first["status"] == "unknown" and first["uptime_24h"] is None and first["incident_open"] is False
    assert body["open_incidents"] == []


async def test_endpoint_resumo_com_checks_e_incidente(client, monitors_file, session_factory):
    now = datetime.now(timezone.utc)
    async with session_factory() as session:
        for minutes, result in [(-20, OK), (-15, CheckResult(True, 200, 100)), (-10, FAIL), (-5, FAIL)]:
            await uptime_check.record_result(session, ALTA, result, now + timedelta(minutes=minutes))
    body = (await client.get("/api/aurora/uptime")).json()
    api = body["targets"][0]
    assert api["status"] == "down" and api["incident_open"] is True
    assert api["uptime_24h"] == 50.0 and api["uptime_7d"] == 50.0
    assert api["p50_ms"] == 30 and api["p95_ms"] == 100
    assert api["last_status_code"] == 503 and api["last_error"].startswith("HTTP 503")
    assert api["tls_expires_at"] is None and api["tls_days_left"] is None
    assert body["open_incidents"] == [{"target_id": "api", "name": "API", "started_at": api["incident_started_at"]}]
    assert body["targets"][1]["status"] == "unknown"


async def test_endpoint_historico(client, monitors_file, session_factory):
    now = datetime.now(timezone.utc)
    async with session_factory() as session:
        await uptime_check.record_result(session, ALTA, OK, now - timedelta(hours=30))
        await uptime_check.record_result(session, ALTA, FAIL, now - timedelta(hours=2))
        await uptime_check.record_result(session, ALTA, OK, now - timedelta(hours=1))
    body = (await client.get("/api/aurora/uptime/api/history?hours=24")).json()
    assert body["target_id"] == "api"
    assert [i["ok"] for i in body["items"]] == [False, True]
    assert set(body["items"][0]) == {"checked_at", "ok", "status_code", "latency_ms", "error"}
    assert len((await client.get("/api/aurora/uptime/api/history?hours=168")).json()["items"]) == 3


async def test_historico_404_e_limite(client, monitors_file):
    assert (await client.get("/api/aurora/uptime/inexistente/history")).status_code == 404
    assert (await client.get("/api/aurora/uptime/api/history?hours=169")).status_code == 422


async def test_endpoints_exigem_login(client, monitors_file):
    client.headers.pop("Authorization")
    assert (await client.get("/api/aurora/uptime")).status_code == 401
