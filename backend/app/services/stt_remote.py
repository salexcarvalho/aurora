"""Cliente do agente STT remoto (Whisper na máquina local, acessível só via Tailscale).

A VPS nunca envia áudio: só um `source_ref` opaco de captura LOCAL. O agente
transcreve na GPU local e a VPS lê o resultado (texto) pela malha Tailscale.

Regras (ver docs/ADR do modo híbrido):
- DESLIGADO por padrão (`AURORA_STT_REMOTE_ENABLED=true` é obrigatório).
- A URL só é aceita se o host for Tailscale (sufixo `.ts.net`, IP CGNAT
  100.64.0.0/10 ou ULA fd7a:115c:a1e0::/48). A validação é sobre a string;
  nenhum DNS é resolvido para decidir. Sem redirects, sem fallback de provedor.
- Falha (offline, timeout, 5xx, breaker aberto) vira `STTRemoteResult` com
  `available=False` / `state="stt_indisponivel"`; nunca exceção para o chamador.
- Logs: só job_id, hash da idempotency_key, estado, latência e códigos.
  Nunca texto, token, URL ou hostname (apenas `host_class=tailscale`).
"""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import logging
import os
import random
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

import httpx

logger = logging.getLogger("app.stt_remote")

STATE_UNAVAILABLE = "stt_indisponivel"
MAX_REQUEST_BYTES = 8 * 1024
MAX_RESPONSE_BYTES = 1024 * 1024
HOST_CLASS = "host_class=tailscale"

_ENV = "AURORA_STT_REMOTE_"
_TAILSCALE_V4 = ipaddress.ip_network("100.64.0.0/10")
_TAILSCALE_V6 = ipaddress.ip_network("fd7a:115c:a1e0::/48")
_OPAQUE_ID = re.compile(r"[A-Za-z0-9._:-]{1,128}")
_LANGUAGE = re.compile(r"[a-z]{2,3}(-[A-Za-z]{2,4})?")
_JOB_ID = re.compile(r"[A-Za-z0-9._-]{1,128}")
_TRUE = {"1", "true", "yes", "on"}
R_INVALID_ARG = "invalid_argument"
R_TOO_LARGE = "response_too_large"
R_BAD_JSON = "invalid_response"
_NO_RETRY = {R_TOO_LARGE, R_BAD_JSON, "redirect_blocked"}


class InvalidRemoteURL(ValueError):
    """URL do agente recusada pela política Tailscale-only."""


def _env_bool(name: str, default: bool = False) -> bool:
    return os.environ.get(_ENV + name, str(default)).strip().lower() in _TRUE


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(_ENV + name, default))
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(_ENV + name, default))
    except ValueError:
        return default


@dataclass(frozen=True)
class RemoteSTTSettings:
    enabled: bool = False
    url: str = ""
    token: str = field(default="", repr=False)
    allowed_suffixes: tuple[str, ...] = (".ts.net",)
    allow_localhost: bool = False
    connect_timeout_s: float = 3.0
    read_timeout_s: float = 10.0
    total_timeout_s: float = 20.0
    max_attempts: int = 3
    backoff_base_s: float = 0.25
    health_ttl_s: float = 15.0
    breaker_threshold: int = 3
    breaker_cooldown_s: float = 30.0

    @classmethod
    def from_env(cls) -> RemoteSTTSettings:
        raw_suffixes = os.environ.get(_ENV + "ALLOWED_SUFFIXES", ".ts.net")
        suffixes = tuple(s.strip().lower() for s in raw_suffixes.split(",") if s.strip()) or (".ts.net",)
        return cls(
            enabled=_env_bool("ENABLED"),
            url=os.environ.get(_ENV + "URL", "").strip(),
            token=os.environ.get(_ENV + "TOKEN", "").strip(),
            allowed_suffixes=suffixes,
            allow_localhost=_env_bool("ALLOW_LOCALHOST"),
            connect_timeout_s=_env_float("CONNECT_TIMEOUT_S", 3.0),
            read_timeout_s=_env_float("READ_TIMEOUT_S", 10.0),
            total_timeout_s=_env_float("TOTAL_TIMEOUT_S", 20.0),
            max_attempts=max(1, _env_int("MAX_ATTEMPTS", 3)),
            backoff_base_s=_env_float("BACKOFF_BASE_S", 0.25),
            health_ttl_s=_env_float("HEALTH_TTL_S", 15.0),
            breaker_threshold=max(1, _env_int("BREAKER_THRESHOLD", 3)),
            breaker_cooldown_s=_env_float("BREAKER_COOLDOWN_S", 30.0),
        )


# --------------------------------------------------------------------------- URL


def _is_tailscale_ip(host: str) -> bool:
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip in (_TAILSCALE_V4 if ip.version == 4 else _TAILSCALE_V6)


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _host_allowed(host: str, suffixes: tuple[str, ...], allow_localhost: bool) -> bool:
    if _is_tailscale_ip(host):
        return True
    if allow_localhost and _is_loopback(host):
        return True
    try:
        ipaddress.ip_address(host)
    except ValueError:
        # Nome DNS: exige ao menos um rótulo antes do sufixo (".ts.net" sozinho não vale).
        return any(host.endswith(s) and len(host) > len(s) for s in suffixes)
    return False  # IP literal fora das faixas Tailscale (inclui públicos)


def validate_remote_url(url: str, suffixes: tuple[str, ...] = (".ts.net",), allow_localhost: bool = False) -> str:
    """Valida a STRING da URL (sem resolver DNS). Devolve a base normalizada, sem barra final."""
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower().rstrip(".")
        parts.port  # noqa: B018 - força ValueError para porta inválida
    except ValueError as exc:
        raise InvalidRemoteURL("url_malformed") from exc
    if parts.scheme not in {"http", "https"}:
        raise InvalidRemoteURL("scheme_not_allowed")
    if parts.username or parts.password:
        raise InvalidRemoteURL("userinfo_not_allowed")
    if parts.query or parts.fragment:
        raise InvalidRemoteURL("query_not_allowed")
    if not host or not _host_allowed(host, suffixes, allow_localhost):
        raise InvalidRemoteURL("host_not_tailscale")
    return url.strip().rstrip("/")


# ------------------------------------------------------------------------ resultado


@dataclass(frozen=True)
class STTRemoteResult:
    available: bool
    reason: str = "ok"
    checked_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    status_code: int | None = None
    data: dict[str, Any] | None = None

    @property
    def state(self) -> str:
        return "ok" if self.available else STATE_UNAVAILABLE

    def to_public(self) -> dict[str, Any]:
        """Forma segura para API/telemetria: sem URL, sem token, sem texto de transcrição."""
        return {
            "available": self.available,
            "state": self.state,
            "reason": self.reason,
            "checked_at": self.checked_at.isoformat(),
        }


class _Transient(Exception):
    def __init__(self, reason: str, status_code: int | None = None):
        super().__init__(reason)
        self.reason = reason
        self.status_code = status_code


def _hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]


def _audit(event: str, **fields: object) -> None:
    """Log estruturado; os campos são whitelisted por quem chama (nunca texto/token/URL)."""
    pairs = " ".join(f"{k}={v}" for k, v in fields.items() if v is not None)
    logger.info("stt_remote event=%s %s %s", event, pairs, HOST_CLASS)


def _quiet_http_loggers() -> None:
    # httpx/httpcore logam "HTTP Request: GET <url completa>" em INFO: vazaria o hostname.
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)


# ------------------------------------------------------------------------- cliente


class RemoteSTTClient:
    def __init__(
        self,
        settings: RemoteSTTSettings | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.settings = settings or RemoteSTTSettings.from_env()
        self._transport = transport
        self._sleep = sleep
        self._clock = clock
        self._failures = 0
        self._open_until = 0.0
        self._health_cache: tuple[float, STTRemoteResult] | None = None
        _quiet_http_loggers()

    # ---- pré-condições (sem rede)

    def _gate(self) -> tuple[str | None, str | None]:
        """(base_url, motivo_de_bloqueio)."""
        s = self.settings
        if not s.enabled:
            return None, "disabled"
        if not s.token:
            return None, "token_missing"
        try:
            return validate_remote_url(s.url, s.allowed_suffixes, s.allow_localhost), None
        except InvalidRemoteURL as exc:
            return None, f"invalid_url:{exc}"

    def _breaker_open(self) -> bool:
        return self._failures >= self.settings.breaker_threshold and self._clock() < self._open_until

    def _record_failure(self) -> None:
        self._failures += 1
        if self._failures >= self.settings.breaker_threshold:
            self._open_until = self._clock() + self.settings.breaker_cooldown_s

    def _record_success(self) -> None:
        self._failures = 0
        self._open_until = 0.0

    # ---- HTTP

    async def _once(self, base: str, method: str, path: str, body: bytes | None) -> tuple[int, dict[str, Any]]:
        s = self.settings
        headers = {"Authorization": f"Bearer {s.token}", "Accept": "application/json"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        timeout = httpx.Timeout(s.total_timeout_s, connect=s.connect_timeout_s, read=s.read_timeout_s)
        async with httpx.AsyncClient(
            transport=self._transport, timeout=timeout, follow_redirects=False, trust_env=False
        ) as http:
            async with http.stream(method, base + path, content=body, headers=headers) as resp:
                if resp.status_code >= 500:
                    raise _Transient("server_error", resp.status_code)
                if resp.status_code >= 400:
                    return resp.status_code, {}
                if resp.status_code >= 300:  # redirects nunca são seguidos
                    raise _Transient("redirect_blocked", resp.status_code)
                status = resp.status_code
                declared = resp.headers.get("content-length")
                if declared and declared.isdigit() and int(declared) > MAX_RESPONSE_BYTES:
                    raise _Transient(R_TOO_LARGE, resp.status_code)
                raw = bytearray()
                async for chunk in resp.aiter_bytes():
                    raw.extend(chunk)
                    if len(raw) > MAX_RESPONSE_BYTES:
                        raise _Transient(R_TOO_LARGE, resp.status_code)
        try:
            parsed = json.loads(bytes(raw))
        except ValueError as exc:
            raise _Transient(R_BAD_JSON, 200) from exc
        if not isinstance(parsed, dict):
            raise _Transient(R_BAD_JSON, 200)
        return status, parsed

    async def _attempts(self, base: str, method: str, path: str, body: bytes | None) -> tuple[int, dict[str, Any]]:
        """Retry com backoff+jitter. Só transitórios (rede/timeout/5xx); nunca 4xx."""
        s = self.settings
        last: _Transient | None = None
        for attempt in range(1, s.max_attempts + 1):
            try:
                return await self._once(base, method, path, body)
            except httpx.TimeoutException:
                last = _Transient("timeout")
            except httpx.TransportError:
                last = _Transient("connect_error")
            except _Transient as exc:
                last = exc
            if last.reason in _NO_RETRY or attempt == s.max_attempts:
                break
            delay = s.backoff_base_s * (2 ** (attempt - 1))
            await self._sleep(delay + random.uniform(0, delay / 2))  # noqa: S311 - jitter, não cripto
        raise last or _Transient("unknown")

    async def _request(self, op: str, method: str, path: str, body: dict[str, Any] | None = None) -> STTRemoteResult:
        base, blocked = self._gate()
        if base is None:
            return STTRemoteResult(False, blocked or "blocked")
        if self._breaker_open():
            return STTRemoteResult(False, "circuit_open")
        raw_body = None
        if body is not None:
            raw_body = json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            if len(raw_body) > MAX_REQUEST_BYTES:
                return STTRemoteResult(False, "payload_too_large")
        started = self._clock()
        try:
            async with asyncio.timeout(self.settings.total_timeout_s):
                status, data = await self._attempts(base, method, path, raw_body)
        except TimeoutError:
            return self._failed(op, started, _Transient("timeout"))
        except _Transient as exc:
            return self._failed(op, started, exc)
        latency_ms = round((self._clock() - started) * 1000)
        self._record_success()
        if status >= 400:  # 4xx: erro do pedido, não indisponibilidade do agente
            _audit(op, outcome="client_error", status=status, latency_ms=latency_ms)
            return STTRemoteResult(True, f"http_{status}", status_code=status)
        _audit(op, outcome="ok", status=status, latency_ms=latency_ms)
        return STTRemoteResult(True, "ok", status_code=status, data=data)

    def _failed(self, op: str, started: float, exc: _Transient) -> STTRemoteResult:
        self._record_failure()
        _audit(
            op,
            outcome="unavailable",
            reason=exc.reason,
            status=exc.status_code,
            latency_ms=round((self._clock() - started) * 1000),
        )
        return STTRemoteResult(False, exc.reason, status_code=exc.status_code)

    # ---- API pública

    async def health(self, *, force: bool = False) -> STTRemoteResult:
        """GET /v1/health com cache curto (TTL). Resultado 'indisponível' também é cacheado."""
        now = self._clock()
        cached = self._health_cache
        if not force and cached and now - cached[0] < self.settings.health_ttl_s:
            return cached[1]
        result = await self._request("health", "GET", "/v1/health")
        if result.available and (result.data or {}).get("status") != "ok":
            result = STTRemoteResult(False, "agent_not_ok", status_code=result.status_code)
        if result.available and result.status_code != 200:
            result = STTRemoteResult(False, result.reason, status_code=result.status_code)
        self._health_cache = (now, result)
        return result

    async def submit_job(
        self,
        idempotency_key: str,
        source_ref: str,
        *,
        language: str | None = None,
        options: dict[str, Any] | None = None,
    ) -> STTRemoteResult:
        if not _OPAQUE_ID.fullmatch(idempotency_key) or not _OPAQUE_ID.fullmatch(source_ref):
            return STTRemoteResult(False, R_INVALID_ARG)
        if language is not None and not _LANGUAGE.fullmatch(language):
            return STTRemoteResult(False, R_INVALID_ARG)
        payload: dict[str, Any] = {"idempotency_key": idempotency_key, "source_ref": source_ref}
        if language:
            payload["language"] = language
        if options:
            payload["options"] = options
        result = await self._request("submit", "POST", "/v1/jobs", payload)
        if result.data is not None:
            _audit("submit_accepted", job_id=result.data.get("job_id"), idem=_hash_key(idempotency_key))
        return result

    async def job_status(self, job_id: str) -> STTRemoteResult:
        if not _JOB_ID.fullmatch(job_id):
            return STTRemoteResult(False, R_INVALID_ARG)
        result = await self._request("job_status", "GET", f"/v1/jobs/{job_id}")
        if result.data is not None:
            _audit(
                "job_status", job_id=job_id, state=result.data.get("state"), error_code=result.data.get("error_code")
            )
        return result

    async def job_result(self, job_id: str) -> STTRemoteResult:
        """Resultado: o texto vai só em `data` (nunca logado)."""
        if not _JOB_ID.fullmatch(job_id):
            return STTRemoteResult(False, R_INVALID_ARG)
        return await self._request("result", "GET", f"/v1/jobs/{job_id}/result")


_client: RemoteSTTClient | None = None


def get_client() -> RemoteSTTClient:
    """Singleton de processo (mantém breaker e cache de health entre chamadas)."""
    global _client
    if _client is None:
        _client = RemoteSTTClient()
    return _client


def reset_client() -> None:
    global _client
    _client = None
