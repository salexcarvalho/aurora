from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

InstagramFormat = Literal["reel", "carousel", "image"]
InstagramSignal = Literal["likes", "comments", "views", "saves", "shares", "dms"]
InstagramObjective = Literal["grow_followers", "authority", "sales", "dm"]
InstagramCollectionMethod = Literal["guided", "manual", "csv", "json"]

_HANDLE = re.compile(r"^[a-z0-9._]{1,30}$")
DEFAULT_WEIGHTS = {
    "likes": 1.0,
    "comments": 2.0,
    "views": 1.0,
    "saves": 3.0,
    "shares": 3.0,
    "dms": 3.0,
}


def normalize_handle(value: str) -> str:
    normalized = value.strip().lower().lstrip("@")
    if not _HANDLE.fullmatch(normalized):
        raise ValueError("Handle inválido; use apenas letras, números, ponto e sublinhado.")
    return normalized


def validate_optional_url(value: str | None) -> str | None:
    if not value:
        return None
    normalized = value.strip()
    parsed = urlsplit(normalized)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("A URL precisa usar HTTP ou HTTPS.")
    return normalized


class InstagramProfileInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    handle: str
    display_name: str | None = Field(default=None, max_length=120)
    followers: int | None = Field(default=None, ge=0, le=2_000_000_000)
    followers_source_url: str | None = Field(default=None, max_length=2000)
    followers_observed_at: datetime | None = None

    _normalize_handle = field_validator("handle")(normalize_handle)
    _validate_source = field_validator("followers_source_url")(validate_optional_url)


class InstagramWorkspaceUpsert(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    niche: str = Field(min_length=2, max_length=120)
    sub_niche: str | None = Field(default=None, max_length=120)
    own_handle: str
    objectives: list[InstagramObjective] = Field(min_length=1, max_length=4)
    win_signals: list[InstagramSignal] = Field(min_length=1, max_length=6)
    signal_weights: dict[InstagramSignal, float] = Field(default_factory=lambda: dict(DEFAULT_WEIGHTS))
    formats: list[InstagramFormat] = Field(
        default_factory=lambda: ["reel", "carousel", "image"], min_length=1, max_length=3
    )
    research_frequency: Literal["weekly", "biweekly", "monthly"] = "weekly"
    suspected_themes: list[str] = Field(default_factory=list, max_length=8)
    collection_method: InstagramCollectionMethod = "guided"
    comment_rate_threshold: float = Field(default=0.30, ge=0.05, le=0.95)
    references: list[InstagramProfileInput] = Field(min_length=5, max_length=15)

    _normalize_handle = field_validator("own_handle")(normalize_handle)

    @field_validator("objectives", "win_signals", "formats")
    @classmethod
    def unique_options(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(value))

    @field_validator("signal_weights")
    @classmethod
    def validate_weights(cls, value: dict[str, float]) -> dict[str, float]:
        merged = dict(DEFAULT_WEIGHTS)
        for key, weight in value.items():
            if weight < 0 or weight > 10:
                raise ValueError(f"Peso inválido para {key}.")
            merged[key] = round(float(weight), 4)
        return merged

    @field_validator("suspected_themes")
    @classmethod
    def clean_themes(cls, value: list[str]) -> list[str]:
        clean = [" ".join(item.split())[:80] for item in value if item.strip()]
        return list(dict.fromkeys(clean))

    @model_validator(mode="after")
    def validate_references(self):
        handles = [profile.handle for profile in self.references]
        if len(handles) != len(set(handles)):
            raise ValueError("A lista de referências contém handles repetidos.")
        if self.own_handle in handles:
            raise ValueError("O perfil principal não deve ser repetido entre as referências.")
        return self


class InstagramProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    handle: str
    display_name: str | None = None
    followers: int | None = None
    followers_source_url: str | None = None
    followers_observed_at: datetime | None = None
    is_baseline: bool
    active: bool


class InstagramWorkspaceOut(BaseModel):
    id: str
    niche: str
    sub_niche: str | None = None
    own_handle: str
    objectives: list[str]
    win_signals: list[str]
    signal_weights: dict[str, float]
    formats: list[str]
    research_frequency: str
    suspected_themes: list[str]
    collection_method: str
    comment_rate_threshold: float
    profiles: list[InstagramProfileOut]
    posts_count: int = 0
    analyses_count: int = 0
    updated_at: datetime


class InstagramPostImportItem(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    handle: str
    published_at: datetime
    format: InstagramFormat
    caption_excerpt: str = Field(default="", max_length=1000)
    likes: int | None = Field(default=None, ge=0)
    comments: int | None = Field(default=None, ge=0)
    views: int | None = Field(default=None, ge=0)
    saves: int | None = Field(default=None, ge=0)
    shares: int | None = Field(default=None, ge=0)
    dms: int | None = Field(default=None, ge=0)
    followers: int | None = Field(default=None, ge=0, le=2_000_000_000)
    link: str | None = Field(default=None, max_length=2000)
    external_id: str | None = Field(default=None, max_length=200)

    _normalize_handle = field_validator("handle")(normalize_handle)
    _validate_link = field_validator("link")(validate_optional_url)

    @field_validator("caption_excerpt")
    @classmethod
    def first_line_only(cls, value: str) -> str:
        return " ".join(value.splitlines()[0].split())[:200] if value else ""

    @model_validator(mode="after")
    def validate_timestamp(self):
        published = self.published_at
        if published.tzinfo is None:
            published = published.replace(tzinfo=timezone.utc)
            self.published_at = published
        if published > datetime.now(timezone.utc) + timedelta(minutes=5):
            raise ValueError("A data do post não pode estar no futuro.")
        return self


class InstagramPostImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: Literal["manual", "csv", "json"] = "manual"
    posts: list[InstagramPostImportItem] = Field(min_length=1, max_length=500)


class InstagramPostImportOut(BaseModel):
    imported: int
    updated: int
    profiles_updated: int
    total_received: int


class InstagramPostOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    profile_id: str
    handle: str
    published_at: datetime
    format: str
    caption_excerpt: str
    likes: int | None = None
    comments: int | None = None
    views: int | None = None
    saves: int | None = None
    shares: int | None = None
    dms: int | None = None
    followers: int | None = None
    link: str | None = None
    source: str
    immature: bool


class InstagramAnalysisSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    period_start: datetime | None = None
    period_end: datetime
    post_count: int
    mature_post_count: int
    engine_version: str
    created_at: datetime


class InstagramAnalysisOut(InstagramAnalysisSummaryOut):
    report: dict
    markdown: str
