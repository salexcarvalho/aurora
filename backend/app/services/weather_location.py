"""Cidade efetiva do clima: a do usuário (PersonalSettings) tem prioridade sobre o ambiente.

Regra única para `weather_sync` (previsão + filtro de alertas) e para o Bom dia:
1. se o dono da agenda definiu `PersonalSettings.weather_city`, ela manda — as coordenadas são
   resolvidas uma vez pela geocodificação do Open-Meteo e guardadas em
   `weather_latitude/longitude` (o `PUT /personal/settings` zera o cache ao trocar a cidade);
2. senão valem os padrões do ambiente (`WEATHER_CITY_NAME`, `WEATHER_UF`, `WEATHER_LAT`...).

A cidade do usuário não traz código IBGE: o filtro de alertas cai para nome + UF e polígono.
Se a cidade do usuário é a mesma do ambiente, o IBGE do ambiente é mantido.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.models import PersonalSettings
from app.services import agenda_sync, weather_alerts

logger = logging.getLogger(__name__)

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
GEOCODING_TIMEOUT = httpx.Timeout(10.0, connect=5.0)
SOURCE_USER = "user"
SOURCE_ENV = "env"
UF_SUFFIX_RE = re.compile(r"^(?P<name>.+?)\s*(?:[-,/]\s*|\s+)(?P<uf>[A-Za-z]{2})$")
UF_BY_STATE = {
    "acre": "AC", "alagoas": "AL", "amapa": "AP", "amazonas": "AM", "bahia": "BA", "ceara": "CE",
    "distrito federal": "DF", "espirito santo": "ES", "goias": "GO", "maranhao": "MA", "mato grosso": "MT",
    "mato grosso do sul": "MS", "minas gerais": "MG", "para": "PA", "paraiba": "PB", "parana": "PR",
    "pernambuco": "PE", "piaui": "PI", "rio de janeiro": "RJ", "rio grande do norte": "RN",
    "rio grande do sul": "RS", "rondonia": "RO", "roraima": "RR", "santa catarina": "SC", "sao paulo": "SP",
    "sergipe": "SE", "tocantins": "TO",
}  # fmt: skip
VALID_UFS = frozenset(UF_BY_STATE.values())

# Cache em memória (por processo): UF obtida na geocodificação, indexada pelas coordenadas.
_uf_cache: dict[tuple[float, float], str] = {}
# Transporte httpx injetável (testes); None usa o padrão.
_transport: httpx.AsyncBaseTransport | None = None


@dataclass(frozen=True)
class Location:
    name: str
    uf: str | None
    lat: float
    lon: float
    source: str
    ibge: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"city_name": self.name, "uf": self.uf, "lat": self.lat, "lon": self.lon, "source": self.source}


def split_city(raw: str) -> tuple[str, str | None]:
    """ "São Paulo-SP" / "..., SP" / "... SP" -> (nome, UF); sem UF válida devolve (texto, None)."""
    text = raw.strip()
    match = UF_SUFFIX_RE.match(text)
    if match and match.group("uf").upper() in VALID_UFS:
        return match.group("name").strip(), match.group("uf").upper()
    return text, None


def env_location(settings: Settings | None = None) -> Location:
    cfg = settings or get_settings()
    return Location(
        cfg.weather_city_name, cfg.weather_uf or None, cfg.weather_lat, cfg.weather_lon, SOURCE_ENV, cfg.weather_ibge
    )


async def candidates(city: str) -> list[tuple[float, float, str | None]]:
    """Resultados do Open-Meteo para a cidade, como (lat, lon, UF); vazio se não achar ou falhar a rede."""
    params = {"name": city, "count": 10, "language": "pt", "format": "json", "countryCode": "BR"}
    try:
        async with httpx.AsyncClient(timeout=GEOCODING_TIMEOUT, transport=_transport) as client:
            response = await client.get(GEOCODING_URL, params=params)
            response.raise_for_status()
            results = response.json().get("results") or []
    except (httpx.HTTPError, ValueError):
        logger.info("weather_geocode_failed")
        return []
    parsed = []
    for item in results:
        if not isinstance(item, dict) or "latitude" not in item or "longitude" not in item:
            continue
        state = UF_BY_STATE.get(weather_alerts.normalize(str(item.get("admin1") or "")))
        parsed.append((float(item["latitude"]), float(item["longitude"]), state))
    return parsed


async def geocode(city: str, uf: str | None) -> tuple[float, float, str | None] | None:
    """Melhor resultado (lat, lon, UF): o da UF pedida quando houver, senão o primeiro."""
    found = await candidates(city)
    if uf:
        found = [p for p in found if p[2] == uf] or found
    return found[0] if found else None


async def _uf_near(city: str, lat: float, lon: float) -> str | None:
    """UF do resultado mais próximo das coordenadas já guardadas (uma geocodificação por processo)."""
    found = await candidates(city)
    if not found:
        return None
    nearest = min(found, key=lambda p: (p[0] - lat) ** 2 + (p[1] - lon) ** 2)
    _uf_cache[(lat, lon)] = nearest[2] or ""
    return nearest[2]


def _same_city(name: str, uf: str | None, env: Location) -> bool:
    same_name = weather_alerts.normalize(name) == weather_alerts.normalize(env.name)
    return same_name and (uf is None or env.uf is None or uf == env.uf)


async def _coordinates(
    session: AsyncSession, row: PersonalSettings, name: str, uf: str | None
) -> tuple[float, float, str | None] | None:
    if row.weather_latitude is not None and row.weather_longitude is not None:
        lat, lon = row.weather_latitude, row.weather_longitude
        known = uf or _uf_cache.get((lat, lon))
        if known is None:
            known = await _uf_near(name, lat, lon)
        return lat, lon, known or None
    found = await geocode(name, uf)
    if found is None:
        return None
    row.weather_latitude, row.weather_longitude = found[0], found[1]
    await session.commit()
    if found[2]:
        _uf_cache[(found[0], found[1])] = found[2]
    return found[0], found[1], uf or found[2]


async def resolve(session: AsyncSession, user_id: str | None, settings: Settings | None = None) -> Location:
    """Cidade efetiva: a do usuário quando definida e resolvida; senão a do ambiente."""
    env = env_location(settings)
    if not user_id:
        return env
    row = await session.get(PersonalSettings, user_id)
    city = (row.weather_city or "").strip() if row else ""
    if row is None or not city:
        return env
    name, uf = split_city(city)
    if _same_city(name, uf, env):
        return Location(env.name, env.uf, env.lat, env.lon, SOURCE_USER, env.ibge)
    coords = await _coordinates(session, row, name, uf)
    if coords is None:
        logger.info("weather_city_unresolved")
        return env
    return Location(name, coords[2], coords[0], coords[1], SOURCE_USER)


async def effective_settings(session: AsyncSession, settings: Settings | None = None) -> tuple[Settings, Location]:
    """`Settings` com a cidade efetiva aplicada (para `weather_sync` e `MunicipalityFilter`)."""
    base = settings or get_settings()
    try:
        location = await resolve(session, await agenda_sync.owner_user_id(session), base)
    except Exception as exc:  # noqa: BLE001 - qualquer falha cai no ambiente
        logger.warning("weather_location_failed", extra={"error": exc.__class__.__name__})
        location = env_location(base)
    if location.source == SOURCE_ENV:
        return base, location
    update = {
        "weather_city_name": location.name,
        "weather_uf": location.uf or "",
        "weather_ibge": location.ibge,
        "weather_lat": location.lat,
        "weather_lon": location.lon,
    }
    return base.model_copy(update=update), location
