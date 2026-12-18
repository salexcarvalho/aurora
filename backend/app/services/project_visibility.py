"""Quais projetos entram nos fluxos curados (briefing, squads, fim do dia, catálogo do Estúdio).

Projetos achados pelo disco nascem `status='descoberto'` (D-03) e ficam fora até o usuário promovê-los; os que
sumiram do disco (`disk_status='nao_encontrado'`) também saem do contexto. `status` é de negócio, `disk_status` é de
disco; nenhum dos dois é apagado, só filtrado.
"""

from __future__ import annotations

from sqlalchemy import ColumnElement, and_, or_

from app.models import Project

STATUS_DISCOVERED = "descoberto"
DISK_ACTIVE = "ativo"
DISK_MISSING = "nao_encontrado"


def curated_clause() -> ColumnElement[bool]:
    """Cláusula SQL: projeto curado e presente (ou nunca rastreado no disco)."""
    return and_(
        Project.status != STATUS_DISCOVERED,
        or_(Project.disk_status.is_(None), Project.disk_status != DISK_MISSING),
    )


def is_curated(project: Project) -> bool:
    """Mesmo critério de `curated_clause`, para listas já carregadas."""
    return project.status != STATUS_DISCOVERED and project.disk_status != DISK_MISSING
