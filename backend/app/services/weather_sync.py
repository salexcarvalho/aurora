"""Aurora L3 · clima e alertas em tempo real (worker sem LLM).

Três fontes independentes, cada uma tolerante a falha:
  (a) Open-Meteo: atual + 12h + 3 dias → snapshot em memória deste módulo;
  (b) INMET `avisos/ativos` → alertas do município;
  (c) Defesa Civil/IDAP (CAP, ~20 MB) → baixado em streaming para arquivo
      temporário e parseado de forma incremental.
Roda no startup e a cada `WEATHER_SYNC_INTERVAL_SECONDS` (padrão 10 min).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import tempfile
from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app import db as db_module
from app.config import Settings, get_settings
from app.services import weather_alerts, weather_location

K_CURRENT = "current"
K_WEATHER_CODE = "weather_code"
K_HOURLY = "hourly"
K_DAILY = "daily"
K_DESCRIPTION = "description"
K_PRECIP_MAX = "precipitation_probability_max"
K_UPDATED_AT = "updated_at"
SOURCE_INMET = "inmet"
K_ERROR = "error"


def _error_label(exc: Exception) -> str:
    return f"erro:{exc.__class__.__name__}"


logger = logging.getLogger(__name__)

USER_AGENT = "Aurora/0.1"
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
INMET_URL = "https://apiprevmet3.inmet.gov.br/avisos/ativos"
IDAP_URL = "https://idapfile.mdr.gov.br/idap/api/rss/cap"
HTTP_TIMEOUT = httpx.Timeout(30.0, connect=10.0)
IDAP_TIMEOUT = httpx.Timeout(120.0, connect=10.0)
IDAP_MAX_BYTES = 80 * 1024 * 1024
HOURLY_COUNT = 12
DAILY_COUNT = 3
TZ = weather_alerts.TZ

# Código WMO (Open-Meteo `weather_code`) -> descrição PT-BR.
WMO_PT = {
    0: "Céu limpo",
    1: "Predominantemente limpo",
    2: "Parcialmente nublado",
    3: "Nublado",
    45: "Nevoeiro",
    48: "Nevoeiro com geada",
    51: "Garoa leve",
    53: "Garoa moderada",
    55: "Garoa intensa",
    56: "Garoa congelante leve",
    57: "Garoa congelante intensa",
    61: "Chuva fraca",
    63: "Chuva moderada",
    65: "Chuva forte",
    66: "Chuva congelante leve",
    67: "Chuva congelante forte",
    71: "Neve fraca",
    73: "Neve moderada",
    75: "Neve forte",
    77: "Grãos de neve",
    80: "Pancadas de chuva fracas",
    81: "Pancadas de chuva moderadas",
    82: "Pancadas de chuva violentas",
    85: "Pancadas de neve fracas",
    86: "Pancadas de neve fortes",
    95: "Trovoada",
    96: "Trovoada com granizo leve",
    99: "Trovoada com granizo forte",
}

# Último snapshot do Open-Meteo (somente em memória; o endpoint lê daqui).
_snapshot: dict[str, Any] | None = None


def describe_weather(code: int | None) -> str:
    if code is None:
        return "Sem informação"
    return WMO_PT.get(int(code), "Condição desconhecida")


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _int(value: Any) -> int | None:
    number = _num(value)
    return round(number) if number is not None else None


def _local_iso(value: str | None) -> str | None:
    """Open-Meteo devolve hora local sem offset (timezone pedido) -> ISO com offset."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return (parsed if parsed.tzinfo else parsed.replace(tzinfo=TZ)).isoformat()


def _column(block: dict[str, Any], name: str, index: int) -> Any:
    values = block.get(name)
    return values[index] if isinstance(values, list) and index < len(values) else None


def parse_open_meteo(payload: dict[str, Any]) -> dict[str, Any]:
    """Converte a resposta crua em {current, hourly (todas as horas), daily}."""
    raw_current = payload.get(K_CURRENT) or {}
    current = None
    temperature = _num(raw_current.get("temperature_2m"))
    if temperature is not None:
        code = _int(raw_current.get(K_WEATHER_CODE))
        current = {
            "time": _local_iso(raw_current.get("time")),
            "temperature_c": temperature,
            "apparent_c": _num(raw_current.get("apparent_temperature")),
            "humidity": _int(raw_current.get("relative_humidity_2m")),
            "precipitation_mm": _num(raw_current.get("precipitation")),
            "wind_kmh": _num(raw_current.get("wind_speed_10m")),
            K_WEATHER_CODE: code,
            K_DESCRIPTION: describe_weather(code),
        }

    hourly_block = payload.get(K_HOURLY) or {}
    hourly = []
    for index, moment in enumerate(hourly_block.get("time") or []):
        temp = _num(_column(hourly_block, "temperature_2m", index))
        if temp is None:
            continue
        hourly.append(
            {
                "time": _local_iso(moment),
                "temperature_c": temp,
                "precipitation_probability": _int(_column(hourly_block, "precipitation_probability", index)),
                "precipitation_mm": _num(_column(hourly_block, "precipitation", index)),
                K_WEATHER_CODE: _int(_column(hourly_block, K_WEATHER_CODE, index)),
            }
        )

    daily_block = payload.get(K_DAILY) or {}
    daily = []
    for index, day in enumerate(daily_block.get("time") or []):
        t_min = _num(_column(daily_block, "temperature_2m_min", index))
        t_max = _num(_column(daily_block, "temperature_2m_max", index))
        if t_min is None or t_max is None:
            continue
        code = _int(_column(daily_block, K_WEATHER_CODE, index))
        daily.append(
            {
                "date": str(day)[:10],
                "t_min": t_min,
                "t_max": t_max,
                "precipitation_sum_mm": _num(_column(daily_block, "precipitation_sum", index)),
                K_PRECIP_MAX: _int(_column(daily_block, K_PRECIP_MAX, index)),
                K_WEATHER_CODE: code,
                K_DESCRIPTION: describe_weather(code),
            }
        )
    return {K_CURRENT: current, K_HOURLY: hourly, K_DAILY: daily[:DAILY_COUNT]}


def set_snapshot(
    parsed: dict[str, Any], updated_at: datetime | None = None, location: tuple[float, float] | None = None
) -> None:
    """Guarda o snapshot; `location` (lat, lon) identifica a cidade da previsão (troca de cidade invalida)."""
    global _snapshot
    _snapshot = {**parsed, K_UPDATED_AT: updated_at or datetime.now(timezone.utc), "location": location}


def snapshot_matches(settings: Settings) -> bool:
    """False só quando o snapshot foi gravado para outra cidade (sem etiqueta = compatível)."""
    tag = _snapshot.get("location") if _snapshot else None
    return tag is None or tuple(tag) == (settings.weather_lat, settings.weather_lon)


async def refresh_forecast(settings: Settings, now: datetime | None = None) -> None:
    """Rebusca só a previsão do Open-Meteo para a cidade de `settings` (sem alertas)."""
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT, follow_redirects=False) as client:
        parsed = parse_open_meteo(await fetch_open_meteo(client, settings))
    set_snapshot(parsed, now, (settings.weather_lat, settings.weather_lon))


def get_snapshot() -> dict[str, Any] | None:
    return _snapshot


def clear_snapshot() -> None:
    global _snapshot
    _snapshot = None


def next_hours(hourly: list[dict[str, Any]], now: datetime | None = None) -> list[dict[str, Any]]:
    """As próximas `HOURLY_COUNT` horas a partir da hora cheia atual (fuso de Brasília)."""
    start = (now or datetime.now(timezone.utc)).astimezone(TZ).replace(minute=0, second=0, microsecond=0)
    upcoming = [item for item in hourly if item["time"] and datetime.fromisoformat(item["time"]) >= start]
    return upcoming[:HOURLY_COUNT]


def _alert_to_dict(row: Any) -> dict[str, Any]:
    def iso(value: datetime | None) -> str | None:
        return weather_alerts.aware(value).isoformat() if value else None

    return {
        "id": row.id,
        "source": row.source,
        "event": row.event,
        "severity": row.severity,
        "color": row.color,
        "starts_at": iso(row.starts_at),
        "ends_at": iso(row.ends_at),
        "area": row.area,
        K_DESCRIPTION: row.description,
        "instruction": row.instruction,
        "url": row.url,
    }


async def build_response(
    session: AsyncSession, now: datetime | None = None, settings: Settings | None = None
) -> dict[str, Any]:
    """Payload do `GET /api/aurora/weather` (contrato em specs/aurora-l3-clima.md)."""
    if settings is None:
        settings, _location = await weather_location.effective_settings(session)
    now = now or datetime.now(timezone.utc)
    snapshot = get_snapshot()
    alerts = await weather_alerts.active_alerts(session, now)
    return {
        "location": {
            "name": settings.weather_city_name,
            "uf": settings.weather_uf,
            "ibge": settings.weather_ibge,
            "lat": settings.weather_lat,
            "lon": settings.weather_lon,
        },
        K_UPDATED_AT: snapshot[K_UPDATED_AT].isoformat() if snapshot else None,
        K_CURRENT: snapshot[K_CURRENT] if snapshot else None,
        K_HOURLY: next_hours(snapshot[K_HOURLY], now) if snapshot else [],
        K_DAILY: snapshot[K_DAILY] if snapshot else [],
        "alerts": [_alert_to_dict(row) for row in alerts],
    }


# ---------------------------------------------------------------- fetch


async def fetch_open_meteo(client: httpx.AsyncClient, settings: Settings) -> dict[str, Any]:
    response = await client.get(
        OPEN_METEO_URL,
        params={
            "latitude": settings.weather_lat,
            "longitude": settings.weather_lon,
            K_CURRENT: "temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,weather_code,"
            "wind_speed_10m",
            K_HOURLY: "temperature_2m,precipitation_probability,precipitation,weather_code",
            K_DAILY: "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,"
            "precipitation_probability_max",
            "timezone": "America/Sao_Paulo",
            "forecast_days": DAILY_COUNT,
            "wind_speed_unit": "kmh",
        },
    )
    response.raise_for_status()
    return response.json()


async def fetch_inmet(client: httpx.AsyncClient) -> Any:
    # O UA padrão de curl/httpx derruba a conexão; o INMET exige um UA próprio.
    response = await client.get(INMET_URL, headers={"User-Agent": USER_AGENT})
    response.raise_for_status()
    return response.json()


async def download_idap(client: httpx.AsyncClient, destination: str) -> int:
    """Baixa o feed CAP em streaming para `destination`. Retorna os bytes gravados."""
    written = 0
    # Sem seguir redirects: o host do feed é fixo e não pode ser trocado por uma resposta externa.
    async with client.stream(
        "GET", IDAP_URL, headers={"User-Agent": USER_AGENT}, timeout=IDAP_TIMEOUT, follow_redirects=False
    ) as response:
        response.raise_for_status()
        with open(destination, "wb") as handle:
            async for chunk in response.aiter_bytes(chunk_size=256 * 1024):
                written += len(chunk)
                if written > IDAP_MAX_BYTES:
                    raise ValueError("feed do IDAP maior que o limite permitido")
                handle.write(chunk)
    return written


async def fetch_idap_alerts(
    client: httpx.AsyncClient, settings: Settings
) -> tuple[int, list[weather_alerts.AlertData]]:
    fd, path = tempfile.mkstemp(prefix="idap-cap-", suffix=".xml")
    os.close(fd)
    try:
        await download_idap(client, path)
        return await asyncio.to_thread(weather_alerts.parse_idap_file, path, settings)
    finally:
        with contextlib.suppress(OSError):
            os.unlink(path)


# ---------------------------------------------------------------- sync


async def sync_once(
    client: httpx.AsyncClient | None = None,
    settings: Settings | None = None,
    session_factory: Any = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Uma rodada: cada fonte falha sozinha sem derrubar as outras."""
    factory = session_factory or db_module.SessionLocal
    if settings is None:
        async with factory() as session:
            settings, _location = await weather_location.effective_settings(session)
    owns_client = client is None
    client = client or httpx.AsyncClient(timeout=HTTP_TIMEOUT, follow_redirects=False)
    summary: dict[str, Any] = {"open_meteo": "ok", SOURCE_INMET: "ok", "idap": "ok", "new_alerts": 0}
    try:
        try:
            set_snapshot(
                parse_open_meteo(await fetch_open_meteo(client, settings)),
                now,
                (settings.weather_lat, settings.weather_lon),
            )
        except Exception as exc:  # noqa: BLE001 - fonte isolada
            summary["open_meteo"] = _error_label(exc)
            logger.warning("weather_open_meteo_failed", extra={K_ERROR: exc.__class__.__name__})

        sources: dict[str, list[weather_alerts.AlertData]] = {}
        try:
            sources[SOURCE_INMET] = weather_alerts.parse_inmet(await fetch_inmet(client), settings, now)
        except Exception as exc:  # noqa: BLE001
            summary[SOURCE_INMET] = _error_label(exc)
            logger.warning("weather_inmet_failed", extra={K_ERROR: exc.__class__.__name__})
        try:
            _total, sources["idap"] = await fetch_idap_alerts(client, settings)
        except Exception as exc:  # noqa: BLE001
            summary["idap"] = _error_label(exc)
            logger.warning("weather_idap_failed", extra={K_ERROR: exc.__class__.__name__})

        for name, alerts in sources.items():
            try:
                async with factory() as session:
                    summary["new_alerts"] += await weather_alerts.persist_and_notify(session, alerts, now)
            except Exception as exc:  # noqa: BLE001
                summary[name] = f"erro_db:{exc.__class__.__name__}"
                logger.warning("weather_persist_failed", extra={"source": name, K_ERROR: exc.__class__.__name__})
    finally:
        if owns_client:
            await client.aclose()
    return summary


class WeatherDispatcher:
    """Loop de sync: roda no startup e depois a cada intervalo configurado."""

    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()

    async def start(self) -> None:
        if not get_settings().weather_enabled:
            return
        if self._task and not self._task.done():
            return
        self._stop.clear()
        self._task = asyncio.create_task(self._run(), name="weather-sync-dispatcher")

    def is_alive(self) -> bool:
        return self._task is not None and not self._task.done()

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _run(self) -> None:
        while not self._stop.is_set():
            try:
                await sync_once()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("weather_dispatcher_tick_failed")
            interval = max(30.0, get_settings().weather_sync_interval_seconds)
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._stop.wait(), timeout=interval)


dispatcher = WeatherDispatcher()
