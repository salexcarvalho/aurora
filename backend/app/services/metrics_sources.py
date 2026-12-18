"""Fontes de métricas de negócio (somente leitura) para o Bom dia.

Cada produto expõe `GET <base_url>/admin/business-metrics` com `Authorization: Bearer <token de serviço>`
(contrato v1: `source`, `name`, `as_of`, `period`, `metrics[]`, `warnings[]`). O Aurora nunca guarda chave de
terceiros (ex.: Stripe): os valores já chegam calculados na fonte. Só `GET` sai daqui.

Segurança: o token é cifrado no cofre `integration_vault` (contexto `metrics-source:<id>:<user_id>`), é write-only e
nunca sai por API nem por log; o conteúdo das métricas também não é logado. Ferramenta pessoal e local: `localhost`
e `host.docker.internal` são permitidos, mas só `http`/`https`, sem credenciais embutidas, sem redirecionamento.

Resiliência: timeout total de 5 s, resposta limitada em bytes, cache de 15 min por (usuário, fonte, URL, token) e
`as_of` com mais de 36 h vira `stale` (não entra na fala).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx

from app.services import integration_vault

logger = logging.getLogger(__name__)

TZ = ZoneInfo("America/Sao_Paulo")
METRICS_PATH = "/admin/business-metrics"
TOTAL_TIMEOUT_S = 5.0
REQUEST_TIMEOUT = httpx.Timeout(TOTAL_TIMEOUT_S, connect=3.0)
CACHE_TTL_S = 15 * 60
CACHE_MAX_ENTRIES = 64
STALE_AFTER = timedelta(hours=36)
MAX_BODY_BYTES = 256 * 1024
MAX_SOURCES = 10
MAX_METRICS = 20
MAX_WARNINGS = 5
MAX_URL = 300
MAX_NAME = 60
MAX_LABEL = 60
MAX_WARNING = 160
MAX_TOKEN = 400
UNITS = frozenset({"count", "BRL"})
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
KEY_RE = re.compile(r"^[a-z0-9_]{1,40}$")
CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
NON_SLUG_RE = re.compile(r"[^a-z0-9]+")

REASON_NOT_CONFIGURED = "not_configured"
REASON_ALL_UNAVAILABLE = "all_unavailable"
K_ID = "id"
K_NAME = "name"
K_ENABLED = "enabled"
K_BASE_URL = "base_url"
K_TOKEN_CIPHERTEXT = "token_ciphertext"
K_AS_OF = "as_of"
K_STALE = "stale"
K_METRICS = "metrics"
K_WARNINGS = "warnings"
K_ERROR = "error"
K_SOURCES = "sources"

# Transporte httpx injetável (testes); None usa o padrão.
_transport: httpx.AsyncBaseTransport | None = None
_cache: dict[tuple[str, str, str, str], tuple[float, dict[str, Any]]] = {}


class MetricsSourceInvalid(ValueError):
    """Configuração de fonte inválida (mensagem segura para o cliente; nunca cita o token)."""


class SourceError(Exception):
    """Falha controlada ao consultar uma fonte; mensagem curta, sem segredo nem corpo de resposta."""


@dataclass(frozen=True)
class SourceConfig:
    id: str
    name: str
    base_url: str
    token: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class SourceUpdate:
    """Item vindo da API: `token` None mantém o salvo; string vazia limpa; texto troca."""

    name: str
    base_url: str
    enabled: bool = True
    id: str | None = None
    token: str | None = field(default=None, repr=False)


# ------------------------------------------------------------------ configuração


def token_context(source_id: str, user_id: str) -> str:
    return f"metrics-source:{source_id}:{user_id}"


def normalize_base_url(value: str | None) -> str | None:
    """`http(s)://host[:porta][/prefixo]` sem credenciais, query nem fragmento; `None` se inválida."""
    raw = (value or "").strip()
    if not raw or len(raw) > MAX_URL or any(ord(c) <= 32 or ord(c) == 127 for c in raw):
        return None
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme not in {"http", "https"} or not parts.hostname or port == 0:
        return None
    if parts.username or parts.password or parts.query or parts.fragment:
        return None
    return raw.rstrip("/")


def slugify(name: str) -> str:
    return NON_SLUG_RE.sub("-", name.lower()).strip("-")[:40] or "fonte"


def _unique_id(base: str, taken: set[str]) -> str:
    candidate, n = base, 2
    while candidate in taken:
        suffix = f"-{n}"
        candidate, n = base[: 40 - len(suffix)] + suffix, n + 1
    return candidate


def _clean_name(value: str) -> str:
    name = CONTROL_RE.sub(" ", value).strip()
    if not name or len(name) > MAX_NAME:
        raise MetricsSourceInvalid(f"O nome da fonte deve ter de 1 a {MAX_NAME} caracteres")
    return name


def _resolve_id(item: SourceUpdate, taken: set[str]) -> str:
    if item.id is None:
        return _unique_id(slugify(item.name), taken)
    if not ID_RE.match(item.id):
        raise MetricsSourceInvalid("O id da fonte deve usar a-z, 0-9, hífen ou sublinhado (até 40 caracteres)")
    if item.id in taken:
        raise MetricsSourceInvalid("Id de fonte repetido")
    return item.id


def _token_cipher(
    item: SourceUpdate, previous: dict[str, Any] | None, source_id: str, user_id: str, base_url: str
) -> str | None:
    """Token novo cifrado; sem token no item, só mantém o salvo se o id veio explícito e a URL não mudou.

    Um id derivado do nome (colisão) ou uma URL diferente nunca herdam o token antigo: o segredo não pode ser
    enviado a outro destino. Nesse caso a fonte fica sem token e exige um novo.
    """
    if item.token is None:
        same = item.id is not None and previous is not None and normalize_base_url(previous.get(K_BASE_URL)) == base_url
        return previous.get(K_TOKEN_CIPHERTEXT) if same and previous else None
    value = item.token.strip()
    if not value:
        return None
    return integration_vault.encrypt_text(value, context=token_context(source_id, user_id))


def merge_sources(existing: list[dict[str, Any]], updates: list[SourceUpdate], user_id: str) -> list[dict[str, Any]]:
    """Lista final de fontes (substitui a anterior); o token só muda se `token` vier no item.

    Levanta `MetricsSourceInvalid` (dados) ou `IntegrationVaultError` (cofre sem chave-mestra).
    """
    if len(updates) > MAX_SOURCES:
        raise MetricsSourceInvalid("Fontes de métricas demais")
    previous = {s.get(K_ID): s for s in existing if isinstance(s, dict)}
    result: list[dict[str, Any]] = []
    taken: set[str] = set()
    for item in updates:
        base_url = normalize_base_url(item.base_url)
        if base_url is None:
            raise MetricsSourceInvalid("URL da fonte inválida (use http ou https, sem usuário, query ou fragmento)")
        name = _clean_name(item.name)
        source_id = _resolve_id(item, taken)
        taken.add(source_id)
        result.append(
            {
                K_ID: source_id,
                K_NAME: name,
                K_BASE_URL: base_url,
                K_ENABLED: bool(item.enabled),
                K_TOKEN_CIPHERTEXT: _token_cipher(item, previous.get(source_id), source_id, user_id, base_url),
            }
        )
    return result


def public_view(sources: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Fontes para a API: nunca inclui token nem texto cifrado (só `has_token`)."""
    return [
        {
            K_ID: s.get(K_ID),
            K_NAME: s.get(K_NAME),
            K_BASE_URL: s.get(K_BASE_URL),
            K_ENABLED: bool(s.get(K_ENABLED, True)),
            "has_token": bool(s.get(K_TOKEN_CIPHERTEXT)),
        }
        for s in sources or []
        if isinstance(s, dict)
    ]


def _decrypt(source: dict[str, Any], user_id: str) -> str | None:
    cipher = source.get(K_TOKEN_CIPHERTEXT)
    if not cipher:
        return None
    try:
        return integration_vault.decrypt_text(cipher, context=token_context(str(source.get(K_ID)), user_id))
    except integration_vault.IntegrationVaultError:
        return None


def config_of(source: dict[str, Any], user_id: str) -> SourceConfig | None:
    """Configuração pronta de uma fonte salva (token decifrado); `None` se id/URL/nome estão inválidos."""
    base_url = normalize_base_url(source.get(K_BASE_URL))
    source_id, name = source.get(K_ID), source.get(K_NAME)
    if base_url is None or not isinstance(source_id, str) or not isinstance(name, str):
        return None
    return SourceConfig(source_id, name, base_url, _decrypt(source, user_id))


def enabled_configs(sources: list[dict[str, Any]] | None, user_id: str) -> list[SourceConfig]:
    rows = [s for s in sources or [] if isinstance(s, dict) and s.get(K_ENABLED, True)]
    return [c for c in (config_of(s, user_id) for s in rows) if c is not None]


# ------------------------------------------------------------------ resposta da fonte


def _error_label(status: int) -> str:
    if status in {401, 403}:
        return "A fonte recusou o token (verifique o token de serviço)"
    if status == 404:
        return "Endpoint de métricas não encontrado ou desligado na fonte"
    return f"A fonte respondeu HTTP {status}"


async def _read_capped(response: httpx.Response) -> bytes:
    chunks: list[bytes] = []
    size = 0
    async for chunk in response.aiter_bytes():
        size += len(chunk)
        if size > MAX_BODY_BYTES:
            raise SourceError("Resposta da fonte grande demais")
        chunks.append(chunk)
    return b"".join(chunks)


async def _get_json(http: httpx.AsyncClient, config: SourceConfig) -> Any:
    if not config.token:
        raise SourceError("Fonte sem token configurado")
    headers = {"Authorization": f"Bearer {config.token}", "Accept": "application/json"}
    try:
        async with asyncio.timeout(TOTAL_TIMEOUT_S):
            async with http.stream("GET", config.base_url + METRICS_PATH, headers=headers) as response:
                if not response.is_success:
                    raise SourceError(_error_label(response.status_code))
                body = await _read_capped(response)
    except (TimeoutError, httpx.TimeoutException) as exc:
        raise SourceError("A fonte não respondeu a tempo") from exc
    except httpx.HTTPError as exc:
        raise SourceError("Fonte inacessível") from exc
    try:
        return json.loads(body)
    except ValueError as exc:
        raise SourceError("Resposta inválida da fonte") from exc


def _text(value: Any, limit: int) -> str:
    return CONTROL_RE.sub(" ", value).strip()[:limit] if isinstance(value, str) else ""


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def _clean_metric(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    key, unit, value = raw.get("key"), raw.get("unit"), _number(raw.get("value"))
    if not isinstance(key, str) or not KEY_RE.match(key) or unit not in UNITS or value is None:
        return None
    delta = _number(raw.get("delta_pct"))
    return {
        "key": key,
        "label": _text(raw.get("label"), MAX_LABEL) or key.replace("_", " "),
        "value": round(value, 2) if unit == "BRL" else (int(value) if value.is_integer() else round(value, 2)),
        "unit": unit,
        "delta_pct": round(delta, 1) if delta is not None else None,
    }


def parse_as_of(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=TZ)


def is_stale(as_of: datetime | None, now: datetime) -> bool:
    """Sem `as_of` legível não dá para garantir frescor: tratado como velho."""
    return as_of is None or now.astimezone(timezone.utc) - as_of.astimezone(timezone.utc) > STALE_AFTER


def normalize_payload(data: Any, config: SourceConfig, now: datetime) -> dict[str, Any]:
    """Resposta da fonte -> item da seção. Levanta `SourceError` se o formato não é o do contrato."""
    if not isinstance(data, dict) or not isinstance(data.get(K_METRICS), list):
        raise SourceError("Resposta inválida da fonte")
    metrics = [m for m in (_clean_metric(raw) for raw in data[K_METRICS][:MAX_METRICS]) if m is not None]
    raw_warnings = data.get(K_WARNINGS)
    warnings = [
        w for w in (_text(x, MAX_WARNING) for x in (raw_warnings if isinstance(raw_warnings, list) else [])) if w
    ]
    as_of = parse_as_of(data.get(K_AS_OF))
    return {
        K_ID: config.id,
        K_NAME: config.name,
        K_AS_OF: as_of.isoformat(timespec="seconds") if as_of else None,
        K_STALE: is_stale(as_of, now),
        K_METRICS: metrics,
        K_WARNINGS: warnings[:MAX_WARNINGS],
        K_ERROR: None,
    }


# ------------------------------------------------------------------ cache e coleta


def _cache_key(config: SourceConfig, user_id: str) -> tuple[str, str, str, str]:
    fingerprint = hashlib.sha256((config.token or "").encode("utf-8")).hexdigest()[:16]
    return (user_id, config.id, config.base_url, fingerprint)


def invalidate(user_id: str) -> None:
    """Esquece o cache do usuário (chamado quando as fontes ou tokens mudam)."""
    for key in [k for k in _cache if k[0] == user_id]:
        _cache.pop(key, None)


def clear_cache() -> None:
    _cache.clear()


def _cache_get(key: tuple[str, str, str, str]) -> dict[str, Any] | None:
    entry = _cache.get(key)
    if entry is None:
        return None
    if time.monotonic() - entry[0] > CACHE_TTL_S:
        _cache.pop(key, None)
        return None
    return entry[1]


def _cache_put(key: tuple[str, str, str, str], value: dict[str, Any]) -> None:
    if len(_cache) >= CACHE_MAX_ENTRIES:
        _cache.pop(min(_cache, key=lambda k: _cache[k][0]), None)
    _cache[key] = (time.monotonic(), value)


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=REQUEST_TIMEOUT, transport=_transport, follow_redirects=False)


async def fetch(
    config: SourceConfig,
    user_id: str,
    now: datetime | None = None,
    *,
    use_cache: bool = True,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Consulta uma fonte e devolve o item da seção. Levanta `SourceError` (a coleta converte em `error`)."""
    moment = now or datetime.now(timezone.utc)
    key = _cache_key(config, user_id)
    cached = _cache_get(key) if use_cache else None
    if cached is not None:
        return {**cached, K_STALE: is_stale(parse_as_of(cached[K_AS_OF]), moment)}
    if client is not None:
        data = await _get_json(client, config)
    else:
        async with _client() as http:
            data = await _get_json(http, config)
    item = normalize_payload(data, config, moment)
    _cache_put(key, item)
    return item


def _failed(config: SourceConfig, message: str) -> dict[str, Any]:
    return {
        K_ID: config.id,
        K_NAME: config.name,
        K_AS_OF: None,
        K_STALE: False,
        K_METRICS: [],
        K_WARNINGS: [],
        K_ERROR: message,
    }


async def _safe_fetch(config: SourceConfig, user_id: str, now: datetime, http: httpx.AsyncClient) -> dict[str, Any]:
    try:
        return await fetch(config, user_id, now, client=http)
    except SourceError as exc:
        logger.info("metrics_source_unavailable", extra={"source": config.id})
        return _failed(config, str(exc))


async def collect(configs: list[SourceConfig], user_id: str, now: datetime | None = None) -> list[dict[str, Any]]:
    moment = now or datetime.now(timezone.utc)
    async with _client() as http:
        return list(await asyncio.gather(*(_safe_fetch(c, user_id, moment, http) for c in configs)))


def usable(source: dict[str, Any]) -> bool:
    """Fonte com dado confiável para a fala: sem erro, fresca e com ao menos uma métrica."""
    return not source[K_ERROR] and not source[K_STALE] and bool(source[K_METRICS])


async def section_for(configs: list[SourceConfig], user_id: str, now: datetime | None = None) -> dict[str, Any]:
    """Contrato da seção `business` (sem o `available`, que o `_safe` do Bom dia acrescenta)."""
    if not configs:
        return {"reason": REASON_NOT_CONFIGURED, K_SOURCES: []}
    sources = await collect(configs, user_id, now)
    if any(usable(s) for s in sources):
        return {K_SOURCES: sources}
    return {"reason": REASON_ALL_UNAVAILABLE, K_SOURCES: sources}
