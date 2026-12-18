"""Liga as sessões do Orca aos projetos do banco (inclusive os descobertos pelo disco) e aplica a visibilidade.

O host agent devolve cada sessão com o `repo` do Orca (nome) e uma `path_key` (impressão digital do caminho da
worktree, nunca o caminho). Aqui a sessão vira o projeto do banco por `orca_host.project_for_row`: nome/`orca_repo`,
depois alias, depois a worktree associada ao pai (`project_worktrees`). Projeto restrito (`risk='restricted'` ou
grupo Corp) aparece só como contagem: sem nome, branch, worktree nem caminho (D-04). A `path_key` é interna e
nunca chega ao LLM.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Project, ProjectWorktree
from app.services import orca_exec, orca_host
from app.services.project_listing import RESTRICTED_GROUPS

logger = logging.getLogger(__name__)

K_ASSOCIATED = "worktree_associada"


@dataclass(frozen=True)
class ProjectIndex:
    """Projetos do banco e o índice `path_key -> projeto` (raiz do projeto e worktrees associadas)."""

    projects: list[Project] = field(default_factory=list)
    by_path_key: dict[str, Project] = field(default_factory=dict)
    worktree_keys: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Enriched:
    """Sessões visíveis (com o nome do banco) e quantas foram ocultadas por serem de projeto restrito."""

    sessions: list[dict[str, Any]]
    hidden: int
    renamed: bool = False


def is_restricted(project: Project) -> bool:
    return project.risk == "restricted" or (project.project_group or "") in RESTRICTED_GROUPS


async def load_index(session: AsyncSession) -> ProjectIndex:
    projects = list((await session.execute(select(Project))).scalars())
    by_id = {project.id: project for project in projects}
    by_key: dict[str, Project] = {}
    for project in projects:
        key = orca_exec.path_key(project.path_canonical)
        if key:
            by_key[key] = project
    worktree_keys: set[str] = set()
    for wt in (await session.execute(select(ProjectWorktree))).scalars():
        key = orca_exec.path_key(wt.path_canonical)
        parent = by_id.get(wt.project_id)
        if key and parent is not None:
            by_key.setdefault(key, parent)
            worktree_keys.add(key)
    return ProjectIndex(projects, by_key, frozenset(worktree_keys))


def _row_of(item: dict[str, Any]) -> dict[str, Any]:
    return {"repo": item.get(orca_exec.K_PROJECT), orca_exec.K_PATH_KEY: item.get(orca_exec.K_PATH_KEY)}


def _visible(item: dict[str, Any], project: Project | None, index: ProjectIndex) -> dict[str, Any]:
    view = {key: value for key, value in item.items() if key != orca_exec.K_PATH_KEY}
    if project is None:
        return view
    view[orca_exec.K_PROJECT] = project.name
    if item.get(orca_exec.K_PATH_KEY) in index.worktree_keys:
        view[K_ASSOCIATED] = True
    return view


def enrich(sessions: list[dict[str, Any]], index: ProjectIndex) -> Enriched:
    """Troca o nome do Orca pelo do banco, marca worktree associada e tira as sessões de projeto restrito."""
    visible: list[dict[str, Any]] = []
    hidden = 0
    renamed = False
    for item in sessions:
        project = orca_host.project_for_row(_row_of(item), index.projects, index.by_path_key)
        if project is not None and is_restricted(project):
            hidden += 1
            continue
        view = _visible(item, project, index)
        renamed = renamed or view.get(orca_exec.K_PROJECT) != item.get(orca_exec.K_PROJECT)
        visible.append(view)
    return Enriched(visible, hidden, renamed)


def strip_keys(sessions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sem acesso ao banco: devolve as sessões sem a chave interna."""
    return [{k: v for k, v in item.items() if k != orca_exec.K_PATH_KEY} for item in sessions]
