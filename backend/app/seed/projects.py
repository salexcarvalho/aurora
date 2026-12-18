"""Seed idempotente do catálogo de projetos a partir de config/projects.yaml.

Regras:
- upsert por id (slug do YAML é o `projects.id`);
- projeto legado (mesmo nome/alias, id uuid) é ADOTADO: ganha o id slug e as FKs
  (tasks, agent_memories) são repontadas antes de a linha antiga ser removida;
- os projetos fictícios do seed antigo (docs/reference/configs/projects.json) que
  não correspondem a nenhuma entrada do YAML são APAGADOS; `tasks.project_id` e
  `agent_memories.project_id` são zerados explicitamente (as FKs são SET NULL),
  e `tasks.project_name` é preservado como texto;
- YAML ausente ou inválido: log e nenhuma alteração (nada é apagado);
- descoberta pelo disco (spec descoberta-projetos-disco): linha `discovered_source='disco'` / `status='descoberto'` cujo
  caminho coincide com o de uma entrada do YAML é PROMOVIDA a curada (`status='active'`, `discovered_source='yaml'`),
  sem duplicar e sem perder `tasks`, `agent_memories`, `project_worktrees` nem os campos de descoberta. Linha
  descoberta que não está no YAML nunca é tocada (nem apagada como "fictícia").
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AgentMemory, Project, ProjectWorktree, Task
from app.services.project_aliases import (
    CatalogEntry,
    ProjectCatalogFileError,
    load_catalog,
    normalize,
)
from app.services.project_sync import SOURCE_DISK, SOURCE_YAML
from app.services.project_visibility import STATUS_DISCOVERED

logger = logging.getLogger(__name__)

CONFIG_FIELDS = (
    "name",
    "aliases",
    "path",
    "remote",
    "provider",
    "default_branch",
    "test_cmd",
    "lint_cmd",
    "risk",
    "orca_repo",
    "workspace",
)


# Campos de descoberta (preenchidos pelo sync); sobrevivem à adoção de uma linha descoberta pelo YAML.
DISCOVERY_FIELDS = (
    "path_canonical",
    "host_project_id",
    "disk_status",
    "first_seen_at",
    "last_seen_at",
    "missing_scans",
    "git_branch",
    "last_commit_at",
)
# O sync preenche estes campos quando nulos; um YAML sem valor não pode apagá-los a cada reinício do backend.
DISCOVERY_FILLED_FIELDS = frozenset({"remote", "provider"})
STATUS_CURATED = "active"


def legacy_project_names(reference_dir: Path) -> set[str]:
    """Nomes do seed antigo (projects.json), normalizados."""
    try:
        data = json.loads((reference_dir / "configs" / "projects.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {normalize(item["name"]) for item in data if isinstance(item, dict) and item.get("name")}


def _apply(project: Project, entry: CatalogEntry) -> None:
    for field in CONFIG_FIELDS:
        value = getattr(entry, field)
        if value is None and field in DISCOVERY_FILLED_FIELDS:
            continue
        setattr(project, field, value)
    if entry.group is not None or project.project_group is None:
        project.project_group = entry.group


def _promote(project: Project) -> None:
    """Linha descoberta casada com o YAML vira curada: entra em briefings/squads (status de negócio `active`)."""
    if project.status == STATUS_DISCOVERED:
        project.status = STATUS_CURATED
    if project.discovered_source in (None, SOURCE_DISK):
        project.discovered_source = SOURCE_YAML


async def _repoint_and_delete(session: AsyncSession, old: Project, new_id: str | None) -> None:
    await session.execute(update(Task).where(Task.project_id == old.id).values(project_id=new_id))
    await session.execute(update(AgentMemory).where(AgentMemory.project_id == old.id).values(project_id=new_id))
    if new_id is None:
        await session.execute(delete(ProjectWorktree).where(ProjectWorktree.project_id == old.id))
    else:
        await session.execute(
            update(ProjectWorktree).where(ProjectWorktree.project_id == old.id).values(project_id=new_id)
        )
    await session.delete(old)
    await session.flush()


async def _adopt(session: AsyncSession, old: Project, entry: CatalogEntry) -> Project:
    """Troca o id (uuid legado ou slug descoberto) pelo do YAML, preservando status, descoberta e vínculos."""
    old_name = old.name
    carried = {field: getattr(old, field) for field in DISCOVERY_FIELDS}
    old.name = f"{old_name}__migrando__{old.id}"
    old.path_canonical = None  # único: a linha nova assume o caminho
    await session.flush()
    project = Project(
        id=entry.id,
        name=old_name,
        priority=old.priority,
        status=old.status,
        next_action=old.next_action,
        created_at=old.created_at,
        discovered_source=old.discovered_source,
        **carried,
    )
    session.add(project)
    await session.flush()
    await _repoint_and_delete(session, old, project.id)
    return project


def _find_legacy(entry: CatalogEntry, rows: dict[str, Project], catalog_ids: set[str]) -> Project | None:
    """Linha antiga (id uuid) cujo nome é o nome ou um alias da entrada. Linha descoberta só casa por caminho."""
    keys = {normalize(entry.name), *(normalize(alias) for alias in entry.aliases)}
    return next(
        (
            row
            for row in rows.values()
            if row.id not in catalog_ids and row.discovered_source != SOURCE_DISK and normalize(row.name) in keys
        ),
        None,
    )


def _find_discovered(entry: CatalogEntry, rows: dict[str, Project], catalog_ids: set[str]) -> Project | None:
    """Linha descoberta pelo disco no mesmo caminho do YAML (`path` ou `path_canonical`)."""
    if not entry.path:
        return None
    return next(
        (
            row
            for row in rows.values()
            if row.id not in catalog_ids
            and row.discovered_source == SOURCE_DISK
            and entry.path in (row.path, row.path_canonical)
        ),
        None,
    )


async def _free_name(session: AsyncSession, rows: dict[str, Project], entry: CatalogEntry, keep: Project) -> None:
    """`projects.name` é único: uma linha descoberta com o nome do YAML (outro caminho) cede o nome."""
    clash = next((row for row in rows.values() if row is not keep and row.name == entry.name), None)
    if clash is None or clash.discovered_source != SOURCE_DISK:
        return
    base = f"{clash.project_group or SOURCE_DISK}/{clash.name}"
    clash.name = base if all(row.name != base for row in rows.values()) else f"{base}-{clash.id}"
    await session.flush()


async def _upsert_entry(
    session: AsyncSession, entry: CatalogEntry, rows: dict[str, Project], catalog_ids: set[str]
) -> Project:
    project = rows.get(entry.id)
    if project is None:
        legacy = _find_discovered(entry, rows, catalog_ids) or _find_legacy(entry, rows, catalog_ids)
        if legacy is not None:
            project = await _adopt(session, legacy, entry)
            rows.pop(legacy.id, None)
        else:
            project = Project(id=entry.id, name=entry.name)
            session.add(project)
        rows[entry.id] = project
    await _free_name(session, rows, entry, project)
    _apply(project, entry)
    _promote(project)
    await session.flush()
    return project


async def _remove_legacy(
    session: AsyncSession, rows: dict[str, Project], keep: set[str], legacy: set[str]
) -> list[str]:
    removed: list[str] = []
    for row in list(rows.values()):
        if row.id in keep or row.discovered_source == SOURCE_DISK or normalize(row.name) not in legacy:
            continue
        await _repoint_and_delete(session, row, None)
        rows.pop(row.id, None)
        removed.append(row.name)
    return removed


async def seed_projects(session: AsyncSession, reference_dir: Path, catalog_file: Path | None = None) -> dict:
    """Sincroniza projetos com o YAML. Não faz commit (o chamador decide)."""
    try:
        entries = load_catalog(catalog_file)
    except FileNotFoundError:
        logger.warning("Catálogo de projetos não encontrado; seed de projetos ignorado.")
        return {"skipped": True, "upserted": 0, "removed": []}
    except ProjectCatalogFileError as exc:
        logger.warning("Catálogo de projetos inválido; seed de projetos ignorado: %s", exc)
        return {"skipped": True, "upserted": 0, "removed": []}

    rows = {row.id: row for row in (await session.execute(select(Project))).scalars().all()}
    catalog_ids = {entry.id for entry in entries}
    for entry in entries:
        await _upsert_entry(session, entry, rows, catalog_ids)
    removed = await _remove_legacy(session, rows, catalog_ids, legacy_project_names(reference_dir))
    logger.info("Catálogo de projetos: %d upsert(s), %d fictício(s) removido(s).", len(entries), len(removed))
    return {"skipped": False, "upserted": len(entries), "removed": removed}
