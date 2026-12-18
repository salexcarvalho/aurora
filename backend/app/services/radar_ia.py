"""Radar IA — leitura dos relatórios diários de notícias de IA.

Os arquivos `YYYY-MM-DD.json` são gravados por um job externo (cron do Hermes)
em `settings.radar_ia_path`. Este serviço apenas lê: nunca escreve, nunca segue
caminhos fora do diretório configurado e tolera campos opcionais ausentes.
Arquivos inválidos são ignorados com um aviso no log (sem o conteúdo).
"""

from __future__ import annotations

import json
import logging
import re
from datetime import date as date_type
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_LIST_LIMIT = 365


class InvalidReportDate(ValueError):
    """Data fora do formato YYYY-MM-DD (bloqueia path traversal)."""


class RadarSource(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = ""
    url: str

    @field_validator("url")
    @classmethod
    def _only_http(cls, value: str) -> str:
        # Evita links `javascript:`/`data:` chegando ao frontend.
        value = value.strip()
        if not value.lower().startswith(("http://", "https://")):
            raise ValueError("url deve ser http(s)")
        return value


class RadarItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    rank: int | None = None
    title: str
    summary: str = ""
    why_it_matters: str = ""
    category: str | None = None
    impact: str | None = None
    companies: list[str] = Field(default_factory=list)
    relevance: list[str] = Field(default_factory=list)
    published_at: str | None = None
    sources: list[RadarSource] = Field(default_factory=list)

    @field_validator("sources", mode="before")
    @classmethod
    def _drop_invalid_sources(cls, value: Any) -> list[Any]:
        if not isinstance(value, list):
            return []
        valid: list[Any] = []
        for raw in value:
            try:
                valid.append(RadarSource.model_validate(raw))
            except ValidationError:
                continue
        return valid

    @field_validator("impact", "category", mode="before")
    @classmethod
    def _normalize_tag(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value


class RadarReport(BaseModel):
    model_config = ConfigDict(extra="ignore")

    schema_version: str = "1.0"
    date: str
    generated_at: str | None = None
    headline: str = ""
    items: list[RadarItem] = Field(default_factory=list)
    market_pulse: list[str] = Field(default_factory=list)
    watchlist: list[str] = Field(default_factory=list)
    content_angle: str | None = None

    @field_validator("items", mode="before")
    @classmethod
    def _drop_invalid_items(cls, value: Any) -> list[Any]:
        """Um item malformado não derruba o relatório inteiro."""
        if not isinstance(value, list):
            return []
        valid: list[RadarItem] = []
        for raw in value:
            try:
                valid.append(RadarItem.model_validate(raw))
            except ValidationError:
                logger.warning("radar_ia: item inválido ignorado")
        return sorted(valid, key=lambda item: (item.rank is None, item.rank or 0))

    @field_validator("market_pulse", "watchlist", mode="before")
    @classmethod
    def _string_list(cls, value: Any) -> list[str]:
        if not isinstance(value, list):
            return []
        return [str(entry) for entry in value if isinstance(entry, str | int | float) and str(entry).strip()]


class RadarReportSummary(BaseModel):
    date: str
    headline: str
    items_count: int


def base_dir() -> Path:
    return settings.radar_ia_path


def _is_valid_date(value: str) -> bool:
    if not DATE_RE.match(value):
        return False
    try:
        date_type.fromisoformat(value)
    except ValueError:
        return False
    return True


def _candidate_files() -> list[Path]:
    """Arquivos `YYYY-MM-DD.json` do diretório, mais recentes primeiro."""
    root = base_dir()
    if not root.is_dir():
        return []
    files = [
        path
        for path in root.iterdir()
        if path.suffix == ".json" and _is_valid_date(path.stem) and path.is_file() and not path.is_symlink()
    ]
    return sorted(files, key=lambda path: path.stem, reverse=True)


def _load(path: Path) -> RadarReport | None:
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            logger.warning("radar_ia: %s ignorado (arquivo grande demais)", path.name)
            return None
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("raiz não é objeto")
        # O nome do arquivo é a fonte de verdade da data.
        raw["date"] = path.stem
        return RadarReport.model_validate(raw)
    except (OSError, UnicodeDecodeError, ValueError, ValidationError) as exc:
        logger.warning("radar_ia: %s ignorado (%s)", path.name, type(exc).__name__)
        return None


def get_report(report_date: str) -> RadarReport | None:
    if not _is_valid_date(report_date):
        raise InvalidReportDate(report_date)
    root = base_dir()
    path = root / f"{report_date}.json"
    try:
        resolved_root = root.resolve()
        if path.is_symlink() or path.resolve().parent != resolved_root or not path.is_file():
            return None
    except OSError:
        return None
    return _load(path)


def latest_report() -> RadarReport | None:
    for path in _candidate_files():
        report = _load(path)
        if report is not None:
            return report
    return None


def list_reports(limit: int = 30) -> list[RadarReportSummary]:
    limit = max(1, min(limit, MAX_LIST_LIMIT))
    summaries: list[RadarReportSummary] = []
    for path in _candidate_files():
        report = _load(path)
        if report is None:
            continue
        summaries.append(RadarReportSummary(date=report.date, headline=report.headline, items_count=len(report.items)))
        if len(summaries) >= limit:
            break
    return summaries
