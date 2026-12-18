"""Projetos em andamento para o Bom dia: top 3 com última atividade, próxima ação e 1 sugestão.

Tudo determinístico e somente leitura (git local + pendências de specs/STATUS/BACKLOG via
`aurora_project_reader`). Não chama LLM. Com token GitHub somente leitura configurado, os projetos do top
(provider github) ganham `ci_alerts`: deploy/CI com falhas seguidas no GitHub Actions (`github_actions`).
Projetos do grupo `corp` ou `risk=restricted` só são lidos, nunca alterados, e saem marcados com `restricted: true`.
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Project
from app.services import aurora_project_reader as reader
from app.services import aurora_tools, github_actions
from app.services.project_visibility import curated_clause

logger = logging.getLogger(__name__)

IN_PROGRESS = ("active", "mvp")
TOP_PROJECTS = 3
RECENT_DAYS = 14
PRIORITY_RANK = {"high": 3, "medium": 2, "low": 1}
SUGGESTION_MAX = 160
K_LAST_ACTIVITY = "last_activity"
K_CI_ALERTS = "ci_alerts"
NO_NEXT_STEP = "Defina o próximo passo do projeto."
SOURCE_SUFFIX_RE = re.compile(r"\s*\([^()]*:\d+\)\s*$")  # "(STATUS.md:4)": útil na tela, ruim na fala


def _restricted(project: Project) -> bool:
    return project.risk == "restricted" or (project.project_group or "") in aurora_tools.RESTRICTED_GROUPS


def _last_commit(git: dict[str, Any] | None) -> tuple[str | None, str | None]:
    commits = (git or {}).get("commits_recentes") or []
    first = commits[0] if commits else {}
    return first.get("data"), first.get("assunto")


def _ordinal(day: str | None) -> int:
    """Dia ISO como inteiro (0 se ausente ou inválido), para ordenar do mais recente ao mais antigo."""
    try:
        return date.fromisoformat(day).toordinal() if day else 0
    except ValueError:
        return 0


def _is_recent(day: str | None, today: date) -> bool:
    ordinal = _ordinal(day)
    return ordinal > 0 and today.toordinal() - ordinal <= RECENT_DAYS


def suggest(pending_next: str | None, git: dict[str, Any] | None, db_next: str | None) -> str:
    """Uma sugestão curta a partir de pendências, mudanças não commitadas ou da próxima ação cadastrada."""
    if pending_next:
        text = f"Avance em: {SOURCE_SUFFIX_RE.sub('', pending_next)}"
    elif git and git.get("nao_commitados"):
        text = f"Feche as {git['nao_commitados']} mudanças não commitadas na branch {git['branch']}"
    elif db_next:
        text = f"Retome: {db_next}"
    else:
        text = NO_NEXT_STEP
    return text[:SUGGESTION_MAX]


async def _inspect(project: Project) -> dict[str, Any]:
    git: dict[str, Any] | None = None
    pending_next: str | None = None
    root = Path(project.path) if project.path else None
    if root is not None and root.is_dir():
        git = await asyncio.to_thread(reader.git_summary, root)
        info = await aurora_tools.o_que_falta(project.name, root=root)
        pending_next = info.get(aurora_tools.K_PROXIMA)
    last_day, last_subject = _last_commit(git)
    return {
        "name": project.name,
        "group": project.project_group,
        "restricted": _restricted(project),
        "priority": project.priority,
        K_LAST_ACTIVITY: last_day,
        "last_activity_subject": last_subject,
        "next_action": pending_next or project.next_action,
        "suggestion": suggest(pending_next, git, project.next_action),
    }


async def _ci_for(
    http: httpx.AsyncClient, config: github_actions.GithubConfig, project: Project, now: datetime
) -> dict[str, Any]:
    repo = github_actions.parse_repo(project.remote) if project.provider == "github" else None
    if repo is None:
        return {}
    try:
        alerts = await github_actions.ci_alerts(config, *repo, project.default_branch, http, now)
    except github_actions.GithubError as exc:
        logger.info("morning_projects_ci_unavailable", extra={"project": project.name})
        return {"ci_error": str(exc)}
    return {K_CI_ALERTS: alerts}


async def _attach_ci(
    top: list[dict[str, Any]], projects: dict[str, Project], config: github_actions.GithubConfig
) -> None:
    """Acrescenta `ci_alerts` (ou `ci_error`) aos projetos do top; uma falha não afeta os demais."""
    now = datetime.now(timezone.utc)
    async with github_actions.open_client() as http:
        extras = await asyncio.gather(*(_ci_for(http, config, projects[p["name"]], now) for p in top))
    for item, extra in zip(top, extras, strict=True):
        item.update(extra)


async def top_projects(
    session: AsyncSession,
    today: date,
    limit: int = TOP_PROJECTS,
    github: github_actions.GithubConfig | None = None,
) -> dict[str, Any]:
    query = select(Project).where(Project.status.in_(IN_PROGRESS), curated_clause())
    rows = (await session.execute(query)).scalars().all()
    inspected = await asyncio.gather(*(_inspect(p) for p in rows))
    inspected.sort(
        key=lambda p: (
            not _is_recent(p[K_LAST_ACTIVITY], today),
            -PRIORITY_RANK.get(p["priority"], 0),
            -_ordinal(p[K_LAST_ACTIVITY]),
            p["name"],
        )
    )
    top = inspected[:limit]
    if github is not None:
        await _attach_ci(top, {p.name: p for p in rows}, github)
    return {"total": len(inspected), "top": top, "ci_configured": github is not None}
