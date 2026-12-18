"""Listagem de projetos para a Aurora (descoberta pelo disco, Fase 4): lê o banco, nunca devolve caminho.

O banco reúne os projetos do YAML e os achados pelo disco. A resposta ao LLM é curta (contagem por grupo e até 30
itens, mais recentes primeiro). Projeto restrito (Corp) só aparece quando o grupo é pedido de propósito; no
resto entra apenas na contagem. Projeto ausente do disco só aparece com `incluir_ausentes`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Project
from app.services import project_matcher, project_sync
from app.services.project_visibility import DISK_MISSING

MAX_ITEMS = 30
MAX_SPOKEN_NAMES = 3
NO_GROUP = "sem_grupo"
RESTRICTED_GROUPS = frozenset({"corp"})
MSG_HOST_DOWN = "não consegui varrer o disco agora; mantive a lista anterior"
MSG_FAILED = "a varredura não concluiu; mantive a lista anterior"


@dataclass(frozen=True)
class _Row:
    id: str
    name: str
    aliases: tuple[str, ...]
    group: str | None
    status: str
    risk: str
    disk_status: str | None
    last_commit_at: datetime | None

    @property
    def restricted(self) -> bool:
        return self.risk == "restricted" or (self.group or "") in RESTRICTED_GROUPS

    def matches(self, wanted: str) -> bool:
        return any(wanted in project_matcher.compact(text) for text in (self.id, self.name, *self.aliases))


async def _rows(session: AsyncSession) -> list[_Row]:
    stmt = select(
        Project.id,
        Project.name,
        Project.aliases,
        Project.project_group,
        Project.status,
        Project.risk,
        Project.disk_status,
        Project.last_commit_at,
    ).order_by(Project.last_commit_at.is_(None), Project.last_commit_at.desc(), Project.name)
    return [
        _Row(pid, name, tuple(str(a) for a in aliases or []), group, status or "", risk or "normal", disk, commit)
        for pid, name, aliases, group, status, risk, disk, commit in (await session.execute(stmt)).all()
    ]


def _item(row: _Row) -> dict:
    return {
        "id": row.id,
        "nome": row.name,
        "grupo": row.group,
        "restrito": row.restricted,
        "status": row.status,
        "disk_status": row.disk_status,
        "ultimo_commit": row.last_commit_at.date().isoformat() if row.last_commit_at else None,
    }


def _filter(rows: list[_Row], grupo: str | None, busca: str | None, incluir_ausentes: bool) -> list[_Row]:
    wanted_group = project_matcher.compact(grupo or "")
    wanted_text = project_matcher.compact(busca or "")
    return [
        row
        for row in rows
        if (incluir_ausentes or row.disk_status != DISK_MISSING)
        and (not wanted_group or project_matcher.compact(row.group or "") == wanted_group)
        and (not wanted_text or row.matches(wanted_text))
    ]


def _by_group(rows: list[_Row]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        key = row.group or NO_GROUP
        counts[key] = counts.get(key, 0) + 1
    return counts


async def list_projects(
    session: AsyncSession, *, grupo: str | None = None, busca: str | None = None, incluir_ausentes: bool = False
) -> dict | None:
    """Resumo para o LLM, ou `None` se o banco não tem projeto nenhum (o chamador cai no YAML)."""
    rows = await _rows(session)
    if not rows:
        return None
    selected = _filter(rows, grupo, busca, incluir_ausentes)
    show_restricted = bool((grupo or "").strip())
    visible = [row for row in selected if show_restricted or not row.restricted]
    shown = visible[:MAX_ITEMS]
    out: dict = {
        "total": len(selected),
        "por_grupo": _by_group(selected),
        "mostrando": len(shown),
        "projetos": [_item(row) for row in shown],
    }
    hidden = len(selected) - len(visible)
    if hidden:
        out["restritos_nao_listados"] = hidden  # Corp: só contagem; peça `grupo` para listar
    if len(visible) > len(shown):
        out["restantes"] = len(visible) - len(shown)
    return out


def sync_result(summary: project_sync.SyncSummary) -> dict:
    """Resultado do `atualizar_projetos` para o LLM: contagens e, no máximo, 3 nomes livres de cada lado."""
    if summary.status != project_sync.STATUS_OK:
        reason = MSG_HOST_DOWN if summary.status == project_sync.STATUS_HOST_DOWN else MSG_FAILED
        return {"atualizado": False, "motivo": reason}
    data: dict = {
        "atualizado": True,
        "total": summary.total,
        "novos": summary.novos,
        "novos_nomes": summary.novos_nomes[:MAX_SPOKEN_NAMES],
        "novos_restritos": summary.novos_restritos,
        "ausentes": summary.ausentes,
        "ausentes_nomes": summary.ausentes_nomes[:MAX_SPOKEN_NAMES],
        "ausentes_restritos": summary.ausentes_restritos,
        "voltaram": summary.voltaram,
    }
    if summary.truncated:
        data["aviso"] = "a varredura bateu no limite; a lista pode estar incompleta"
    return data
