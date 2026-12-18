"""Testes do cliente STT remoto com agente local SIMULADO (httpx.MockTransport)."""

from __future__ import annotations

import json
import logging

import httpx
import pytest

from app.services import stt_remote as sr

HOST = "http://aurora-stt.example.ts.net:8765"  # placeholder, não é host real
TOKEN = "tok-" + "x" * 40  # valor fictício de teste
SECRET_TEXT = "texto confidencial da transcricao"


def make_settings(**overrides) -> sr.RemoteSTTSettings:
    base = {
        "enabled": True,
        "url": HOST,
        "token": TOKEN,
        "max_attempts": 3,
        "backoff_base_s": 0.0,
        "health_ttl_s": 15.0,
        "breaker_threshold": 3,
        "breaker_cooldown_s": 30.0,
    }
    base.update(overrides)
    return sr.RemoteSTTSettings(**base)


class FakeAgent:
    """Agente local simulado: contrato /v1/* + auth Bearer + idempotência."""

    def __init__(self):
        self.jobs: dict[str, str] = {}
        self.by_key: dict[str, str] = {}
        self.requests: list[httpx.Request] = []
        self.fail_with: Exception | None = None
        self.status_override: int | None = None
        self.result_body: bytes | None = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.fail_with is not None:
            raise self.fail_with
        if request.headers.get("authorization") != f"Bearer {TOKEN}":
            return httpx.Response(401, json={"detail": "unauthorized"})
        if self.status_override is not None:
            return httpx.Response(self.status_override, json={"detail": "x"})
        path = request.url.path
        if request.method == "GET" and path == "/v1/health":
            return httpx.Response(
                200,
                json={
                    "status": "ok",
                    "model": "large-v3-turbo",
                    "device": "cuda",
                    "gpu": {"name": "RTX 4050", "vram_total_mb": 6141, "vram_used_mb": 1500},
                    "queue_depth": 0,
                    "version": "1.0.0",
                },
            )
        if request.method == "POST" and path == "/v1/jobs":
            body = json.loads(request.content)
            job_id = self.by_key.setdefault(body["idempotency_key"], f"job-{len(self.by_key) + 1}")
            self.jobs[job_id] = "done"
            return httpx.Response(202, json={"job_id": job_id, "state": "queued"})
        if request.method == "GET" and path.endswith("/result"):
            if self.result_body is not None:
                return httpx.Response(200, content=self.result_body)
            return httpx.Response(
                200,
                json={
                    "text": SECRET_TEXT,
                    "segments": [{"start": 0.0, "end": 1.0, "text": SECRET_TEXT}],
                    "language": "pt",
                    "duration_s": 1.0,
                    "model": "large-v3-turbo",
                },
            )
        if request.method == "GET" and path.startswith("/v1/jobs/"):
            job_id = path.rsplit("/", 1)[-1]
            if job_id not in self.jobs:
                return httpx.Response(404, json={"detail": "not found"})
            return httpx.Response(200, json={"state": self.jobs[job_id], "progress": 1.0})
        return httpx.Response(404)


@pytest.fixture
def agent():
    return FakeAgent()


def client_for(agent: FakeAgent, **overrides) -> sr.RemoteSTTClient:
    return sr.RemoteSTTClient(make_settings(**overrides), transport=httpx.MockTransport(agent.handler))


# ------------------------------------------------------------------ contrato


async def test_health_contract(agent):
    result = await client_for(agent).health()
    assert result.available is True
    assert result.state == "ok"
    assert result.data["gpu"]["vram_total_mb"] == 6141
    assert result.data["queue_depth"] == 0


async def test_job_lifecycle_submit_status_result(agent):
    c = client_for(agent)
    sub = await c.submit_job("idem-1", "cap-abc123", language="pt", options={"beam_size": 2})
    assert sub.available and sub.status_code == 202
    job_id = sub.data["job_id"]
    status = await c.job_status(job_id)
    assert status.data["state"] == "done"
    res = await c.job_result(job_id)
    assert res.data["text"] == SECRET_TEXT
    assert res.data["segments"][0]["end"] == 1.0
    body = json.loads(agent.requests[0].content)
    assert body == {
        "idempotency_key": "idem-1",
        "source_ref": "cap-abc123",
        "language": "pt",
        "options": {"beam_size": 2},
    }


async def test_idempotency_same_key_same_job(agent):
    c = client_for(agent)
    a = await c.submit_job("idem-same", "cap-1")
    b = await c.submit_job("idem-same", "cap-1")
    other = await c.submit_job("idem-other", "cap-1")
    assert a.data["job_id"] == b.data["job_id"]
    assert other.data["job_id"] != a.data["job_id"]


async def test_bearer_header_sent_and_wrong_token_is_client_error(agent):
    c = client_for(agent)
    await c.health()
    assert agent.requests[0].headers["authorization"] == f"Bearer {TOKEN}"
    bad = client_for(agent, token="outro-token")
    result = await bad.health(force=True)
    assert result.available is False  # health com 401 => não utilizável
    assert result.status_code == 401
    assert len(agent.requests) == 2  # 4xx: sem retry


async def test_unknown_job_404_is_not_retried_nor_unavailable(agent):
    c = client_for(agent)
    result = await c.job_status("job-inexistente")
    assert result.available is True
    assert result.reason == "http_404"
    assert len(agent.requests) == 1


# ------------------------------------------------------------------- limites


async def test_request_body_over_8kib_rejected_without_network(agent):
    c = client_for(agent)
    result = await c.submit_job("idem-big", "cap-1", options={"blob": "a" * (sr.MAX_REQUEST_BYTES + 1)})
    assert result.available is False
    assert result.reason == "payload_too_large"
    assert agent.requests == []


async def test_response_over_1mib_rejected_streaming(agent):
    agent.result_body = b'{"text":"' + b"a" * (sr.MAX_RESPONSE_BYTES + 10) + b'"}'
    result = await client_for(agent).job_result("job-1")
    assert result.available is False
    assert result.reason == "response_too_large"
    assert result.data is None
    assert len(agent.requests) == 1  # sem retry


async def test_response_over_1mib_rejected_by_content_length():
    def handler(_request):
        return httpx.Response(200, headers={"content-length": str(sr.MAX_RESPONSE_BYTES + 1)}, content=b"{}")

    c = sr.RemoteSTTClient(make_settings(), transport=httpx.MockTransport(handler))
    result = await c.job_result("job-1")
    assert result.reason == "response_too_large"


async def test_invalid_json_response_is_degraded(agent):
    agent.result_body = b"not-json"
    result = await client_for(agent).job_result("job-1")
    assert result.available is False
    assert result.reason == "invalid_response"


@pytest.mark.parametrize("key", ["", "a b", "../etc/passwd", "x" * 129, "a/b", "C:\\audio.wav"])
async def test_opaque_ids_reject_paths_and_garbage(agent, key):
    c = client_for(agent)
    assert (await c.submit_job(key, "cap-1")).reason == "invalid_argument"
    assert (await c.submit_job("idem", key)).reason == "invalid_argument"
    assert agent.requests == []


async def test_job_id_cannot_inject_path(agent):
    result = await client_for(agent).job_status("../health")
    assert result.reason == "invalid_argument"
    assert agent.requests == []


# ------------------------------------------------------------- segurança de URL


def test_disabled_by_default(monkeypatch):
    for name in ("ENABLED", "URL", "TOKEN"):
        monkeypatch.delenv(f"AURORA_STT_REMOTE_{name}", raising=False)
    s = sr.RemoteSTTSettings.from_env()
    assert s.enabled is False
    assert s.allow_localhost is False
    assert s.allowed_suffixes == (".ts.net",)


async def test_disabled_makes_no_request(agent):
    c = client_for(agent, enabled=False)
    result = await c.health()
    assert result.available is False and result.reason == "disabled"
    assert result.state == "stt_indisponivel"
    assert agent.requests == []


async def test_missing_token_blocks(agent):
    result = await client_for(agent, token="").health()
    assert result.reason == "token_missing"
    assert agent.requests == []


@pytest.mark.parametrize(
    "url",
    [
        "https://api.openai.com",
        "https://example.com",
        "http://8.8.8.8:8765",
        "http://100.63.255.255",  # logo abaixo do CGNAT
        "http://100.128.0.1",  # logo acima do CGNAT
        "http://[2001:db8::1]:8765",
        "http://10.0.0.5",
        "http://localhost:8765",
        "http://127.0.0.1:8765",
        "http://evil.ts.net.example.com",  # sufixo fora do fim
        "http://evilts.net",
        "http://.ts.net",
        "http://user:pw@aurora-stt.example.ts.net",
        "http://aurora-stt.example.ts.net?x=1",
        "ftp://aurora-stt.example.ts.net",
        "file:///etc/passwd",
        "aurora-stt.example.ts.net",
        "",
        "http://aurora-stt.example.ts.net:notaport",
    ],
)
async def test_non_tailscale_urls_rejected_before_any_request(agent, url):
    c = client_for(agent, url=url)
    result = await c.health()
    assert result.available is False
    assert result.reason.startswith("invalid_url:")
    assert agent.requests == []


@pytest.mark.parametrize(
    "url",
    [
        "https://aurora-stt.example.ts.net",
        "http://aurora-stt.example.ts.net:8765/",
        "http://AURORA-STT.EXAMPLE.TS.NET.:8765",
        "http://100.64.0.1:8765",
        "http://100.127.255.254:8765",
        "http://[fd7a:115c:a1e0::1]:8765",
    ],
)
def test_tailscale_urls_accepted(url):
    assert sr.validate_remote_url(url).startswith(("http://", "https://"))


def test_localhost_only_with_explicit_dev_flag():
    with pytest.raises(sr.InvalidRemoteURL):
        sr.validate_remote_url("http://127.0.0.1:8765")
    assert sr.validate_remote_url("http://127.0.0.1:8765", allow_localhost=True)
    assert sr.validate_remote_url("http://localhost:8765", allow_localhost=True)
    with pytest.raises(sr.InvalidRemoteURL):  # flag dev não libera IP público
        sr.validate_remote_url("http://8.8.8.8", allow_localhost=True)


def test_custom_suffix_list():
    assert sr.validate_remote_url("http://stt.corp.example", suffixes=(".corp.example",))
    with pytest.raises(sr.InvalidRemoteURL):
        sr.validate_remote_url("http://stt.example.ts.net", suffixes=(".corp.example",))


def test_url_validation_never_resolves_dns(monkeypatch):
    import socket

    def boom(*_a, **_k):
        raise AssertionError("DNS resolvido durante validação")

    monkeypatch.setattr(socket, "getaddrinfo", boom)
    sr.validate_remote_url("http://aurora-stt.example.ts.net")
    with pytest.raises(sr.InvalidRemoteURL):
        sr.validate_remote_url("http://publico.example.com")


async def test_redirect_to_public_host_not_followed(agent):
    def handler(_request):
        return httpx.Response(302, headers={"location": "https://example.com/v1/health"})

    c = sr.RemoteSTTClient(make_settings(), transport=httpx.MockTransport(handler))
    result = await c.health()
    assert result.available is False  # 3xx não é 200; nada seguido


# ------------------------------------------------------- degradado / retry / breaker


@pytest.mark.parametrize(
    ("exc", "reason"),
    [
        (httpx.ConnectTimeout("t"), "timeout"),
        (httpx.ReadTimeout("t"), "timeout"),
        (httpx.ConnectError("refused"), "connect_error"),
    ],
)
async def test_agent_offline_yields_structured_degraded_state(agent, exc, reason):
    agent.fail_with = exc
    c = client_for(agent)
    result = await c.health()
    assert result.available is False
    assert result.state == "stt_indisponivel"
    assert result.reason == reason
    assert result.checked_at is not None
    assert len(agent.requests) == 3  # GET: retry até max_attempts
    assert all(r.url.host.endswith("ts.net") for r in agent.requests)  # sem outro provedor


async def test_5xx_is_degraded_and_retried(agent):
    agent.status_override = 503
    result = await client_for(agent).job_status("job-1")
    assert result.available is False and result.reason == "server_error" and result.status_code == 503
    assert len(agent.requests) == 3


async def test_idempotent_post_retried_on_5xx_then_ok():
    calls = {"n": 0}

    def handler(_request):
        calls["n"] += 1
        if calls["n"] < 3:
            return httpx.Response(502)
        return httpx.Response(202, json={"job_id": "job-9", "state": "queued"})

    c = sr.RemoteSTTClient(make_settings(), transport=httpx.MockTransport(handler))
    result = await c.submit_job("idem-r", "cap-1")
    assert result.available and result.data["job_id"] == "job-9"
    assert calls["n"] == 3


async def test_backoff_has_jitter_and_grows():
    sleeps: list[float] = []

    async def fake_sleep(d):
        sleeps.append(d)

    def handler(_request):
        raise httpx.ConnectError("x")

    c = sr.RemoteSTTClient(
        make_settings(backoff_base_s=0.1, max_attempts=4),
        transport=httpx.MockTransport(handler),
        sleep=fake_sleep,
    )
    await c.health()
    assert len(sleeps) == 3
    for i, d in enumerate(sleeps):
        base = 0.1 * (2**i)
        assert base <= d <= base * 1.5


async def test_no_exception_leaks_on_unexpected_errors(agent):
    agent.fail_with = httpx.RemoteProtocolError("boom")
    result = await client_for(agent).health()
    assert result.available is False


async def test_health_cached_within_ttl(agent):
    now = [100.0]
    c = sr.RemoteSTTClient(make_settings(), transport=httpx.MockTransport(agent.handler), clock=lambda: now[0])
    await c.health()
    await c.health()
    assert len(agent.requests) == 1
    now[0] += 16
    await c.health()
    assert len(agent.requests) == 2
    await c.health(force=True)
    assert len(agent.requests) == 3


async def test_circuit_breaker_opens_then_half_opens(agent):
    now = [0.0]
    agent.fail_with = httpx.ConnectError("down")
    c = sr.RemoteSTTClient(
        make_settings(max_attempts=1, breaker_threshold=2, breaker_cooldown_s=30),
        transport=httpx.MockTransport(agent.handler),
        clock=lambda: now[0],
    )
    await c.job_status("job-1")
    await c.job_status("job-1")
    assert len(agent.requests) == 2
    blocked = await c.job_status("job-1")
    assert blocked.reason == "circuit_open"
    assert len(agent.requests) == 2  # breaker aberto: nenhuma chamada
    now[0] += 31
    agent.fail_with = None
    ok = await c.job_status("job-1")  # meia-abertura: tenta e fecha
    assert ok.reason == "http_404" or ok.available
    assert (await c.job_status("job-1")).reason != "circuit_open"


# ------------------------------------------------------------------ auditoria


async def test_audit_logs_contain_no_sensitive_data(agent, caplog):
    caplog.set_level(logging.DEBUG)
    c = client_for(agent)
    sub = await c.submit_job("idem-audit-secret-key", "cap-1")
    await c.job_status(sub.data["job_id"])
    res = await c.job_result(sub.data["job_id"])
    assert res.data["text"] == SECRET_TEXT
    agent.fail_with = httpx.ConnectError("down")
    await c.health()
    blob = "\n".join(r.getMessage() for r in caplog.records)
    assert "stt_remote" in blob and "host_class=tailscale" in blob
    assert sub.data["job_id"] in blob
    for forbidden in (TOKEN, SECRET_TEXT, "aurora-stt", "ts.net", "8765", "idem-audit-secret-key", "Bearer"):
        assert forbidden not in blob
    assert sr._hash_key("idem-audit-secret-key") in blob


def test_public_view_and_repr_hide_secrets():
    settings = make_settings()
    assert TOKEN not in repr(settings)
    public = sr.STTRemoteResult(False, "timeout").to_public()
    assert set(public) == {"available", "state", "reason", "checked_at"}
    assert public["state"] == "stt_indisponivel"


# ------------------------------------------------------------------- endpoint


async def test_status_endpoint_degraded_when_disabled(monkeypatch):
    from app.routers import stt_remote as router

    monkeypatch.delenv("AURORA_STT_REMOTE_ENABLED", raising=False)
    sr.reset_client()
    try:
        body = await router.remote_status()
    finally:
        sr.reset_client()
    assert body["available"] is False
    assert body["state"] == "stt_indisponivel"
    assert body["reason"] == "disabled"
