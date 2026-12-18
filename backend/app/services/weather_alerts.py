"""Aurora L3 · alertas meteorológicos do município (INMET e Defesa Civil/IDAP).

Este módulo é puro/sem rede: parseia e filtra as duas fontes, persiste em
`weather_alerts` (upsert por `external_id`) e dispara o alerta da Aurora
(`aurora_alerts`) UMA vez por alerta novo laranja/vermelho. A busca HTTP e o
worker ficam em `weather_sync.py`.

Cores (campo `color`): "yellow" | "orange" | "red" | "gray".
"""

from __future__ import annotations

import logging
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import defusedxml.ElementTree as defused_et
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.models import WeatherAlert
from app.services import aurora_alerts

COLOR_YELLOW = "yellow"
COLOR_ORANGE = "orange"
COLOR_GRAY = "gray"
MIN_POLYGON_POINTS = 3

logger = logging.getLogger(__name__)

TZ = ZoneInfo("America/Sao_Paulo")
CAP_NS = "{urn:oasis:names:tc:emergency:cap:1.2}"
ATOM_NS = "{http://www.w3.org/2005/Atom}"

COLOR_RANK = {"red": 3, COLOR_ORANGE: 2, COLOR_YELLOW: 1, COLOR_GRAY: 0}
# INMET: severidade textual -> cor. Comparado após normalização (minúsculas, sem acento).
INMET_COLORS = {"perigo potencial": COLOR_YELLOW, "perigo": COLOR_ORANGE, "grande perigo": "red"}
# CAP 1.2 severity -> cor (Defesa Civil: Moderate=potencial, Severe=perigo, Extreme=grande perigo).
CAP_COLORS = {
    "extreme": "red",
    "severe": COLOR_ORANGE,
    "moderate": COLOR_YELLOW,
    "minor": COLOR_GRAY,
    "unknown": COLOR_GRAY,
}
COLOR_LABEL_PT = {"red": "vermelho", COLOR_ORANGE: "laranja", COLOR_YELLOW: "amarelo", COLOR_GRAY: "cinza"}
ALERT_LEVELS = {"red": "urgente", COLOR_ORANGE: "importante"}
INMET_URL = "https://alertas2.inmet.gov.br/"  # portal público de alertas (link por aviso não verificado)


@dataclass(slots=True)
class AlertData:
    source: str
    external_id: str
    event: str
    severity: str
    color: str
    starts_at: datetime | None
    ends_at: datetime | None
    area: str
    description: str | None = None
    instruction: str | None = None
    url: str | None = None


def normalize(text: str | None) -> str:
    """Minúsculas, sem acento e com espaços colapsados — para comparar nomes."""
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(stripped.lower().split())


def aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _utc(value: datetime | None) -> datetime | None:
    """Grava sempre em UTC: o SQLite (testes) descarta o offset e releria o horário local como UTC."""
    return aware(value).astimezone(timezone.utc) if value else None


def _parse_iso(value: str | None) -> datetime | None:
    if not value or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=TZ)


class MunicipalityFilter:
    """Critérios para dizer que um aviso fala do município configurado."""

    def __init__(self, settings: Settings) -> None:
        self.name = settings.weather_city_name
        self.uf = settings.weather_uf
        self.ibge = settings.weather_ibge.strip()
        self.lat = settings.weather_lat
        self.lon = settings.weather_lon
        self.name_norm = normalize(self.name)
        self.uf_norm = normalize(self.uf)
        self.area_label = f"{self.name} - {self.uf}"

    def matches_ibge(self, geocode: str) -> bool:
        return bool(self.ibge) and geocode.strip() == self.ibge

    def matches_area_desc(self, area_desc: str | None) -> bool:
        """`areaDesc` do IDAP: "Cidade/UF" ou lista "Cidade/UF, Outra/UF"."""
        for token in (area_desc or "").replace(";", ",").split(","):
            token_norm = normalize(token)
            if not self.name_norm or self.name_norm not in token_norm:
                continue
            if "/" in token_norm and token_norm.rsplit("/", 1)[1].strip() != self.uf_norm:
                continue
            return True
        return False

    def matches_municipios(self, municipios: str | None) -> bool:
        """Campo `municipios` do INMET: "Nome - UF (ibge),Nome - UF (ibge),..."."""
        wanted = f"{self.name_norm} - {self.uf_norm}"
        return any(normalize(item).startswith(wanted) for item in (municipios or "").split(","))

    def polygon_contains(self, polygon: str | None) -> bool:
        """Polígono CAP: pares "lat,lon" separados por espaço. Ray casting."""
        points: list[tuple[float, float]] = []
        for pair in (polygon or "").split():
            lat_text, _, lon_text = pair.partition(",")
            try:
                points.append((float(lat_text), float(lon_text)))
            except ValueError:
                return False
        if len(points) < MIN_POLYGON_POINTS:
            return False
        inside = False
        previous = points[-1]
        for current in points:
            (lat1, lon1), (lat2, lon2) = previous, current
            if (lon1 > self.lon) != (lon2 > self.lon):
                crossing_lat = (lat2 - lat1) * (self.lon - lon1) / (lon2 - lon1) + lat1
                if self.lat < crossing_lat:
                    inside = not inside
            previous = current
        return inside


# ---------------------------------------------------------------- INMET


def inmet_color(severity: str | None) -> str:
    return INMET_COLORS.get(normalize(severity), COLOR_GRAY)


def _inmet_moment(day: str | None, hour: str | None) -> datetime | None:
    """`data_*` vem como meia-noite UTC do dia; `hora_*` é o horário local (Brasília)."""
    if not day:
        return None
    try:
        moment_date = date.fromisoformat(day[:10])
        hh, _, mm = (hour or "00:00").partition(":")
        return datetime.combine(moment_date, time(int(hh), int(mm or 0)), tzinfo=TZ)
    except ValueError:
        return None


def parse_inmet(payload: Any, settings: Settings | None = None, now: datetime | None = None) -> list[AlertData]:
    """Avisos ativos do INMET (`hoje` + `futuro`) que citam o município."""
    flt = MunicipalityFilter(settings or get_settings())
    now = now or datetime.now(timezone.utc)
    found: dict[str, AlertData] = {}
    if not isinstance(payload, dict):
        return []
    for key in ("hoje", "futuro"):
        for aviso in payload.get(key) or []:
            if not isinstance(aviso, dict):
                continue
            geocodes = [item.strip() for item in str(aviso.get("geocodes") or "").split(",")]
            cited = any(flt.matches_ibge(code) for code in geocodes) or flt.matches_municipios(aviso.get("municipios"))
            aviso_id = aviso.get("id_aviso")
            if not cited or aviso_id is None:
                continue
            ends_at = _inmet_moment(aviso.get("data_fim"), aviso.get("hora_fim"))
            if aviso.get("encerrado"):
                ends_at = min(ends_at, now) if ends_at else now
            severity = str(aviso.get("severidade") or "")
            found[f"inmet:{aviso_id}"] = AlertData(
                source="inmet",
                external_id=f"inmet:{aviso_id}",
                event=str(aviso.get("descricao") or "Aviso meteorológico"),
                severity=severity,
                color=inmet_color(severity),
                starts_at=_inmet_moment(aviso.get("data_inicio"), aviso.get("hora_inicio")),
                ends_at=ends_at,
                area=flt.area_label,
                description=" ".join(str(item).strip() for item in aviso.get("riscos") or []) or None,
                instruction=" ".join(str(item).strip() for item in aviso.get("instrucoes") or []) or None,
                url=INMET_URL,
            )
    return list(found.values())


# ---------------------------------------------------------------- IDAP / CAP


def cap_color(severity: str | None) -> str:
    return CAP_COLORS.get(normalize(severity), COLOR_GRAY)


def _cap_text(node: ET.Element, tag: str) -> str | None:
    value = node.findtext(f"{CAP_NS}{tag}")
    return value.strip() if value and value.strip() else None


def _area_matches(area: ET.Element, flt: MunicipalityFilter) -> bool:
    if flt.matches_area_desc(area.findtext(f"{CAP_NS}areaDesc")):
        return True
    if any(flt.matches_ibge(code.findtext(f"{CAP_NS}value") or "") for code in area.findall(f"{CAP_NS}geocode")):
        return True
    return any(flt.polygon_contains(poly.text) for poly in area.findall(f"{CAP_NS}polygon"))


def alert_from_cap(alert: ET.Element, flt: MunicipalityFilter) -> AlertData | None:
    """Converte um `<alert>` CAP 1.2 em AlertData se algum `<area>` for o município."""
    identifier = _cap_text(alert, "identifier")
    if not identifier or _cap_text(alert, "status") not in (None, "Actual"):
        return None
    if _cap_text(alert, "msgType") == "Cancel":
        return None
    for info in alert.findall(f"{CAP_NS}info"):
        for area in info.findall(f"{CAP_NS}area"):
            if not _area_matches(area, flt):
                continue
            severity = _cap_text(info, "severity") or ""
            start_text = _cap_text(info, "onset") or _cap_text(info, "effective") or _cap_text(alert, "sent")
            return AlertData(
                source="idap",
                external_id=f"idap:{identifier}",
                event=_cap_text(info, "event") or _cap_text(info, "headline") or "Alerta da Defesa Civil",
                severity=severity,
                color=cap_color(severity),
                starts_at=_parse_iso(start_text),
                ends_at=_parse_iso(_cap_text(info, "expires")),
                area=_cap_text(area, "areaDesc") or flt.area_label,
                description=_cap_text(info, "description") or _cap_text(info, "headline"),
                instruction=_cap_text(info, "instruction"),
                url=_cap_text(info, "web"),
            )
    return None


def parse_idap_file(path: str | Path, settings: Settings | None = None) -> tuple[int, list[AlertData]]:
    """Lê o Atom/CAP do IDAP de forma incremental (iterparse) e libera cada entry.

    Retorna `(total_de_entries, alertas_do_municipio)`. O arquivo tem ~20 MB:
    nunca se monta a árvore inteira. O feed é fonte externa: o parser é o do
    `defusedxml` com DTD/entidades/recursos externos proibidos (levanta
    `DefusedXmlException`, que o worker trata como falha da fonte).
    """
    flt = MunicipalityFilter(settings or get_settings())
    total = 0
    found: dict[str, AlertData] = {}
    root: ET.Element | None = None
    for event, elem in defused_et.iterparse(str(path), events=("start", "end"), forbid_dtd=True):
        if event == "start":
            if root is None:
                root = elem
            continue
        if elem.tag != f"{ATOM_NS}entry":
            continue
        total += 1
        alert = elem.find(f".//{CAP_NS}alert")
        if alert is not None:
            data = alert_from_cap(alert, flt)
            if data is not None:
                found[data.external_id] = data
        elem.clear()
        if root is not None:
            root.clear()
    return total, list(found.values())


# ---------------------------------------------------------------- persistência


def _is_active(ends_at: datetime | None, now: datetime) -> bool:
    ends_at = aware(ends_at)
    return ends_at is None or ends_at > now


async def upsert_alerts(
    session: AsyncSession, alerts: list[AlertData], now: datetime | None = None
) -> list[WeatherAlert]:
    """Upsert por `external_id`. Retorna só as linhas NOVAS (primeira vez vistas)."""
    if not alerts:
        return []
    now = now or datetime.now(timezone.utc)
    ids = [alert.external_id for alert in alerts]
    existing = {
        row.external_id: row
        for row in (await session.execute(select(WeatherAlert).where(WeatherAlert.external_id.in_(ids)))).scalars()
    }
    created: list[WeatherAlert] = []
    for data in alerts:
        row = existing.get(data.external_id)
        if row is None:
            row = WeatherAlert(external_id=data.external_id, first_seen_at=now)
            session.add(row)
            created.append(row)
        row.source = data.source
        row.event = data.event
        row.severity = data.severity
        row.color = data.color
        row.starts_at = _utc(data.starts_at)
        row.ends_at = _utc(data.ends_at)
        row.area = data.area
        row.description = data.description
        row.instruction = data.instruction
        row.url = data.url
    await session.commit()
    return created


def emit_new_alerts(created: list[WeatherAlert], now: datetime | None = None) -> int:
    """Uma linha em alerts.jsonl por alerta NOVO laranja/vermelho ainda ativo."""
    now = now or datetime.now(timezone.utc)
    emitted = 0
    for row in created:
        level = ALERT_LEVELS.get(row.color)
        if level is None or not _is_active(row.ends_at, now):
            continue
        title = f"Alerta {COLOR_LABEL_PT[row.color]}: {row.event}"
        parts = [f"{row.area} ({row.source.upper()}, {row.severity})."]
        if row.ends_at is not None:
            parts.append(f"Válido até {aware(row.ends_at).astimezone(TZ).strftime('%d/%m %H:%M')}.")
        if row.description:
            parts.append(row.description)
        aurora_alerts.emit(level, title, " ".join(parts))
        emitted += 1
    return emitted


async def persist_and_notify(session: AsyncSession, alerts: list[AlertData], now: datetime | None = None) -> int:
    """Upsert + notificação dos novos. Retorna quantos alertas novos foram inseridos."""
    created = await upsert_alerts(session, alerts, now)
    emit_new_alerts(created, now)
    return len(created)


async def active_alerts(session: AsyncSession, now: datetime | None = None) -> list[WeatherAlert]:
    """Alertas ativos (`ends_at` nulo ou futuro), do mais grave para o menos grave."""
    now = now or datetime.now(timezone.utc)
    rows = (await session.execute(select(WeatherAlert))).scalars().all()
    active = [row for row in rows if _is_active(row.ends_at, now)]
    far = datetime.max.replace(tzinfo=timezone.utc)
    active.sort(key=lambda row: (-COLOR_RANK.get(row.color, 0), aware(row.starts_at) or far, row.id or 0))
    return active
