"""Catálogo de projetos (config/projects.yaml) e resolução de aliases.

`resolve_project("bussola")` casa, nesta ordem de precedência, id, nome e
aliases, ignorando caixa e acentos (casefold + NFKD).
"""

from __future__ import annotations

import logging
import os
import posixpath
import unicodedata
from collections.abc import Iterable
from pathlib import Path
from typing import Literal, Protocol, TypeVar

import yaml
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import PROJECT_ROOT
from app.models import Project

logger = logging.getLogger(__name__)

CATALOG_ENV = "PROJECTS_CATALOG_FILE"
HOME_ENV = "PROJECTS_HOME"
WORKSPACE_SUFFIX = ".code-workspace"
WORKSPACE_MAX_CHARS = 300


class ProjectCatalogFileError(ValueError):
    """YAML do catálogo ausente de campos obrigatórios ou malformado."""


class CatalogEntry(BaseModel):
    """Um projeto do config/projects.yaml (contrato com o gerador do arquivo)."""

    id: str
    name: str
    aliases: list[str] = Field(default_factory=list)
    path: str | None = None
    remote: str | None = None
    provider: Literal["github", "azure"] | None = None
    default_branch: str | None = None
    test_cmd: str | None = None
    lint_cmd: str | None = None
    risk: Literal["normal", "restricted"] = "normal"
    orca_repo: str | None = None
    group: str | None = None
    workspace: str | None = None

    @field_validator("aliases", mode="before")
    @classmethod
    def _aliases_list(cls, value: object) -> object:
        return [] if value is None else value

    @field_validator("path")
    @classmethod
    def _expand_path(cls, value: str | None) -> str | None:
        return expand_path(value) if value else value

    @model_validator(mode="after")
    def _normalize_workspace(self) -> "CatalogEntry":
        self.workspace = normalize_workspace(self.path, self.workspace)
        return self


class _Named(Protocol):
    id: str
    name: str
    aliases: list[str]


T = TypeVar("T", bound=_Named)


def normalize(value: str) -> str:
    """casefold + NFKD sem marcas combinantes: 'Bússola' == 'bussola'."""
    decomposed = unicodedata.normalize("NFKD", value.strip().casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def expand_path(value: str) -> str:
    """Expande `~` usando PROJECTS_HOME quando definido (container não conhece o $HOME do host)."""
    home = os.environ.get(HOME_ENV, "").strip()
    if home and (value == "~" or value.startswith("~/")):
        return str(Path(home) / value[2:]) if value != "~" else home
    return str(Path(value).expanduser())


def normalize_workspace(project_path: str | None, workspace: str | None) -> str | None:
    """Override do `.code-workspace` (Estúdio v2): caminho RELATIVO à raiz do projeto, com `/` e sem `-` inicial.

    Aceita relativo, absoluto ou `~/...` (este vira relativo ao `path` do projeto, expandido do mesmo jeito). A
    validação contra `DESKTOP_ALLOWED_ROOTS` e a existência do arquivo ficam no host agent (única visão do disco).
    """
    raw = (workspace or "").strip().replace("\\", "/")
    if not raw:
        return None
    if any(ord(char) < 32 or ord(char) == 127 for char in raw):
        raise ValueError("workspace com caracteres de controle")
    if not raw.lower().endswith(WORKSPACE_SUFFIX):
        raise ValueError(f"workspace deve terminar em {WORKSPACE_SUFFIX}")
    if raw.startswith(("~", "/")) or posixpath.isabs(raw):
        if not project_path:
            raise ValueError("workspace absoluto exige o path do projeto")
        raw = os.path.relpath(expand_path(raw), project_path).replace(os.sep, "/")
    relative = posixpath.normpath(raw)
    if relative.startswith("-") or posixpath.isabs(relative) or len(relative) > WORKSPACE_MAX_CHARS:
        raise ValueError("workspace inválido")
    return relative


def catalog_path() -> Path:
    """YAML do catálogo: override por env, senão `config/projects.yaml` da raiz do código ou do diretório de trabalho.

    No container o código fica em `/app/app/`, então `PROJECT_ROOT` vira `/` e `config/` (montado em `/app/config`)
    só é achado pelo diretório de trabalho; sem esse segundo candidato o seed de projetos não encontrava o YAML.
    """
    override = os.environ.get(CATALOG_ENV, "").strip()
    if override:
        return Path(override).expanduser()
    default = PROJECT_ROOT / "config" / "projects.yaml"
    for candidate in (default, Path.cwd() / "config" / "projects.yaml"):
        if candidate.is_file():
            return candidate
    return default


def load_catalog(path: Path | None = None) -> list[CatalogEntry]:
    """Lê e valida o YAML. Levanta FileNotFoundError / ProjectCatalogFileError."""
    target = path or catalog_path()
    try:
        document = yaml.safe_load(target.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ProjectCatalogFileError(f"YAML inválido em {target}: {exc.__class__.__name__}") from exc
    rows = document.get("projects") if isinstance(document, dict) else None
    if not isinstance(rows, list):
        raise ProjectCatalogFileError(f"{target}: chave 'projects' ausente ou não é lista")
    try:
        entries = [CatalogEntry.model_validate(row) for row in rows]
    except ValidationError as exc:
        raise ProjectCatalogFileError(f"{target}: projeto inválido ({exc.error_count()} erro(s))") from exc
    ids = [normalize(entry.id) for entry in entries]
    if len(ids) != len(set(ids)):
        raise ProjectCatalogFileError(f"{target}: ids duplicados")
    return entries


def _keys_by_tier(item: _Named) -> tuple[set[str], set[str], set[str]]:
    return (
        {normalize(item.id)},
        {normalize(item.name)},
        {normalize(alias) for alias in (item.aliases or [])},
    )


def resolve_project(name: str, items: Iterable[T]) -> T | None:
    """Projeto cujo id, nome ou alias casa com `name` (id > nome > alias)."""
    needle = normalize(name or "")
    if not needle:
        return None
    candidates = [(item, _keys_by_tier(item)) for item in items]
    for tier in range(3):
        for item, keys in candidates:
            if needle in keys[tier]:
                return item
    return None


async def resolve_project_id(session: AsyncSession, name: str) -> str | None:
    """Versão com banco: devolve o id do Project que casa com `name`."""
    projects = (await session.execute(select(Project))).scalars().all()
    match = resolve_project(name, projects)
    return match.id if match else None
