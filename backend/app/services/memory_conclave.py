"""Memory Conclave — memória hierárquica e recuperável dos agentes.

Camadas:
- short_term: conversa recente enviada pelo cliente (virtual, não persistida)
- working: foco operacional atual (tarefas/projetos abertos, virtual + fonte task)
- long_term: aprendizados e eventos consolidados
- project: estado e decisões por projeto
- user: preferências/fatos do usuário
- agent: fatos e compromissos específicos de um agente

O desenho evita infraestrutura nova: Postgres + scoring textual leve. O ponto
de extensão futuro é trocar `_score_memory` por embeddings/pgvector sem mexer no
contrato do briefing.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from typing import Iterable

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Agent, AgentMemory, BriefingMessage, Project, Task
from app.services.agent_registry import DayContext

settings = get_settings()

MEMORY_TYPES = {"short_term", "working", "long_term", "project", "user", "agent"}
PERSISTED_TYPES = {"working", "long_term", "project", "user", "agent"}
TYPE_WEIGHTS = {
    "short_term": 8.0,
    "working": 7.0,
    "project": 6.0,
    "agent": 5.0,
    "user": 5.0,
    "long_term": 4.0,
}


@dataclass
class RetrievedMemory:
    memory_type: str
    scope: str
    content: str
    summary: str
    importance: int
    score: float
    source_type: str | None = None
    source_id: str | None = None
    row: AgentMemory | None = None

    def as_context(self) -> dict:
        return {
            "memory_type": self.memory_type,
            "scope": self.scope,
            "content": self.summary or self.content,
            "summary": self.summary or self.content,
            "importance": self.importance,
            "score": round(self.score, 3),
            "source_type": self.source_type,
            "source_id": self.source_id,
        }


def normalize_text(value: str) -> str:
    normalized = unicodedata.normalize("NFD", value.lower())
    without_accents = "".join(ch for ch in normalized if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", without_accents).strip()


def estimate_tokens(text: str) -> int:
    # Aproximação conservadora para português; suficiente para orçamentos locais.
    return max(1, len(text) // 4)


def memory_fingerprint(content: str) -> str:
    normalized = normalize_text(content)
    normalized = re.sub(r"[^a-z0-9 ]+", "", normalized)
    words = normalized.split()
    return sha256(" ".join(words[:80]).encode("utf-8")).hexdigest()


def _sentences(text: str) -> list[str]:
    chunks = re.split(r"(?<=[.!?])\s+|\n+", text.strip())
    return [re.sub(r"\s+", " ", chunk).strip() for chunk in chunks if chunk.strip()]


def compress_text(text: str, max_chars: int | None = None) -> str:
    max_chars = max_chars or settings.memory_summary_max_chars
    seen: set[str] = set()
    selected: list[str] = []
    for sentence in _sentences(text):
        key = normalize_text(sentence)
        if key in seen:
            continue
        seen.add(key)
        selected.append(sentence)
        if len(" ".join(selected)) >= max_chars:
            break
    compact = " ".join(selected) if selected else re.sub(r"\s+", " ", text.strip())
    if len(compact) <= max_chars:
        return compact
    return compact[: max_chars - 1].rstrip() + "…"


def _keywords(*parts: str) -> set[str]:
    stop = {
        "para",
        "com",
        "que",
        "uma",
        "por",
        "das",
        "dos",
        "nas",
        "nos",
        "tem",
        "ter",
        "hoje",
        "aurora",
        "tarefa",
        "tarefas",
        "projeto",
        "projetos",
    }
    words = re.findall(r"[a-z0-9]{3,}", normalize_text(" ".join(parts)))
    return {word for word in words if word not in stop}


def _overlap_score(query_terms: set[str], text: str) -> float:
    if not query_terms:
        return 0.0
    memory_terms = _keywords(text)
    if not memory_terms:
        return 0.0
    return len(query_terms & memory_terms) / len(query_terms)


def _scope_for(memory_type: str, scope: str | None) -> str:
    if scope:
        return scope
    return {
        "project": "project",
        "user": "user",
        "agent": "agent",
        "working": "agent",
        "long_term": "global",
    }.get(memory_type, "agent")


def _merge_tags(*tag_sets: Iterable[str]) -> list[str]:
    merged: list[str] = []
    seen: set[str] = set()
    for tags in tag_sets:
        for tag in tags or []:
            clean = str(tag).strip().lower()
            if clean and clean not in seen:
                seen.add(clean)
                merged.append(clean)
            if len(merged) >= 12:
                return merged
    return merged


async def upsert_memory(
    session: AsyncSession,
    *,
    memory_type: str,
    content: str,
    agent_id: str | None = None,
    project_id: str | None = None,
    user_id: str | None = None,
    scope: str | None = None,
    tags: list[str] | None = None,
    importance: int = 3,
    source_type: str | None = None,
    source_id: str | None = None,
    metadata: dict | None = None,
    created_by_user_id: str | None = None,
) -> AgentMemory:
    """Cria ou atualiza memória com deduplicação por origem/fingerprint."""
    if memory_type not in PERSISTED_TYPES:
        raise ValueError(f"memory_type persistente inválido: {memory_type}")
    clean = re.sub(r"\s+", " ", content.strip())
    if not clean:
        raise ValueError("memória vazia")

    fp = memory_fingerprint(clean)
    stmt = select(AgentMemory).where(AgentMemory.active.is_(True))
    if source_type and source_id:
        stmt = stmt.where(
            AgentMemory.source_type == source_type,
            AgentMemory.source_id == source_id,
            AgentMemory.memory_type == memory_type,
        )
    else:
        stmt = stmt.where(
            AgentMemory.fingerprint == fp,
            AgentMemory.memory_type == memory_type,
            AgentMemory.agent_id.is_(agent_id) if agent_id is None else AgentMemory.agent_id == agent_id,
            AgentMemory.project_id.is_(project_id) if project_id is None else AgentMemory.project_id == project_id,
            AgentMemory.user_id.is_(user_id) if user_id is None else AgentMemory.user_id == user_id,
        )
    existing = (await session.execute(stmt.limit(1))).scalar_one_or_none()

    summary = compress_text(clean)
    if existing:
        if normalize_text(existing.content) != normalize_text(clean):
            existing.content = clean
            existing.compressed_count += 1
        existing.summary = summary
        existing.importance = max(existing.importance, importance)
        existing.tags = _merge_tags(existing.tags, tags or [])
        existing.scope = _scope_for(memory_type, scope)
        existing.agent_id = agent_id
        existing.project_id = project_id
        existing.user_id = user_id
        existing.source_type = source_type or existing.source_type
        existing.source_id = source_id or existing.source_id
        existing.metadata_json = {**(existing.metadata_json or {}), **(metadata or {})}
        existing.tokens_estimate = estimate_tokens(summary)
        return existing

    memory = AgentMemory(
        agent_id=agent_id,
        project_id=project_id,
        user_id=user_id,
        memory_type=memory_type,
        scope=_scope_for(memory_type, scope),
        content=clean,
        summary=summary,
        tags=_merge_tags(tags or []),
        importance=max(1, min(5, importance)),
        source_type=source_type,
        source_id=source_id,
        fingerprint=fp,
        metadata_json=metadata or {},
        tokens_estimate=estimate_tokens(summary),
        created_by_user_id=created_by_user_id,
    )
    session.add(memory)
    return memory


def _history_memories(history: list[dict] | None) -> list[RetrievedMemory]:
    recent = (history or [])[-settings.memory_short_term_limit :]
    memories: list[RetrievedMemory] = []
    for idx, line in enumerate(recent):
        role = "Usuário" if line.get("role") == "user" else "Agente"
        content = f"{role}: {line.get('text', '')}"
        memories.append(
            RetrievedMemory(
                memory_type="short_term",
                scope="conversation",
                content=content,
                summary=compress_text(content, 240),
                importance=4,
                score=TYPE_WEIGHTS["short_term"] + idx / 10,
                source_type="history",
            )
        )
    return memories


def _working_memories(ctx: DayContext) -> list[RetrievedMemory]:
    tasks = sorted(
        ctx.open_tasks,
        key=lambda t: {"high": 0, "medium": 1, "low": 2}.get(t.get("priority"), 3),
    )[: settings.memory_working_limit]
    projects = sorted(
        ctx.projects,
        key=lambda p: {"high": 0, "medium": 1, "low": 2}.get(p.get("priority"), 3),
    )[: settings.memory_working_limit]
    chunks: list[RetrievedMemory] = []
    if tasks:
        text = "Tarefas em foco: " + "; ".join(
            f"{t.get('title')} ({t.get('priority')}, {t.get('project_name') or 'sem projeto'})" for t in tasks
        )
        chunks.append(
            RetrievedMemory(
                memory_type="working",
                scope="runtime",
                content=text,
                summary=compress_text(text, 360),
                importance=5,
                score=TYPE_WEIGHTS["working"] + 2,
                source_type="runtime",
            )
        )
    if projects:
        text = "Projetos ativos em foco: " + "; ".join(
            f"{p.get('name')} ({p.get('priority')}/{p.get('status')})" for p in projects
        )
        chunks.append(
            RetrievedMemory(
                memory_type="working",
                scope="runtime",
                content=text,
                summary=compress_text(text, 360),
                importance=4,
                score=TYPE_WEIGHTS["working"] + 1,
                source_type="runtime",
            )
        )
    return chunks


def _score_memory(row: AgentMemory, query_terms: set[str]) -> float:
    summary = row.summary or row.content
    score = TYPE_WEIGHTS.get(row.memory_type, 1.0)
    score += row.importance * 1.7
    score += _overlap_score(query_terms, " ".join([summary, " ".join(row.tags or [])])) * 10
    score += min(row.access_count or 0, 8) * 0.15
    return score


def _context_query(ctx: DayContext, command: str | None, history: list[dict] | None) -> str:
    parts = [command or ""]
    parts.extend(t.get("title", "") for t in ctx.open_tasks)
    parts.extend(t.get("description", "") for t in ctx.open_tasks)
    parts.extend(p.get("name", "") for p in ctx.projects)
    parts.extend(p.get("next_action") or "" for p in ctx.projects)
    parts.extend(line.get("text", "") for line in history or [])
    return " ".join(parts)


async def retrieve_for_agent(
    session: AsyncSession,
    *,
    agent: Agent,
    ctx: DayContext,
    command: str | None = None,
    history: list[dict] | None = None,
    user_id: str | None = None,
    limit: int | None = None,
) -> list[dict]:
    """Recupera memória contextual multi-tier para o prompt do agente."""
    limit = limit or settings.agent_context_memory_limit
    now = datetime.now(timezone.utc)
    project_ids = [p.get("id") for p in ctx.projects if p.get("id")]
    conditions = [
        AgentMemory.scope == "global",
        AgentMemory.agent_id == agent.id,
    ]
    if user_id:
        conditions.append(AgentMemory.user_id == user_id)
    if project_ids:
        conditions.append(AgentMemory.project_id.in_(project_ids))

    rows = (
        (
            await session.execute(
                select(AgentMemory)
                .where(
                    AgentMemory.active.is_(True),
                    or_(AgentMemory.expires_at.is_(None), AgentMemory.expires_at > now),
                    or_(*conditions),
                )
                .order_by(AgentMemory.importance.desc(), AgentMemory.updated_at.desc())
                .limit(settings.memory_retrieval_pool)
            )
        )
        .scalars()
        .all()
    )

    query_terms = _keywords(_context_query(ctx, command, history))
    candidates: list[RetrievedMemory] = [
        *_history_memories(history),
        *_working_memories(ctx),
    ]
    for row in rows:
        candidates.append(
            RetrievedMemory(
                memory_type=row.memory_type,
                scope=row.scope,
                content=row.content,
                summary=row.summary or compress_text(row.content),
                importance=row.importance,
                score=_score_memory(row, query_terms),
                source_type=row.source_type,
                source_id=row.source_id,
                row=row,
            )
        )

    deduped: dict[str, RetrievedMemory] = {}
    for candidate in candidates:
        key = memory_fingerprint(f"{candidate.memory_type}:{candidate.summary}")
        current = deduped.get(key)
        if current is None or candidate.score > current.score:
            deduped[key] = candidate

    selected = sorted(deduped.values(), key=lambda m: m.score, reverse=True)[:limit]
    for memory in selected:
        if memory.row:
            memory.row.access_count = (memory.row.access_count or 0) + 1
            memory.row.last_accessed_at = now
    await session.flush()
    return [memory.as_context() for memory in selected]


async def record_task_memory(
    session: AsyncSession,
    task: Task,
    *,
    user_id: str | None = None,
) -> list[AgentMemory]:
    memories: list[AgentMemory] = []
    status = "concluída" if task.status == "done" else "aberta"
    content = (
        f"Tarefa {status}: {task.title}. "
        f"Projeto: {task.project_name or 'sem projeto'}. "
        f"Prioridade: {task.priority}. "
        f"Descrição: {task.description or 'sem descrição'}."
    )
    tags = ["task", task.priority, task.status]
    if task.assignee_agent_id:
        memories.append(
            await upsert_memory(
                session,
                memory_type="agent",
                agent_id=task.assignee_agent_id,
                content=content,
                tags=[*tags, "assigned"],
                importance=5 if task.priority == "high" else 3,
                source_type="task",
                source_id=task.id,
                created_by_user_id=user_id,
            )
        )
        if task.status == "open":
            memories.append(
                await upsert_memory(
                    session,
                    memory_type="working",
                    agent_id=task.assignee_agent_id,
                    content=content,
                    tags=[*tags, "working"],
                    importance=4,
                    source_type="task",
                    source_id=task.id,
                    created_by_user_id=user_id,
                )
            )
    if task.project_id:
        memories.append(
            await upsert_memory(
                session,
                memory_type="project",
                project_id=task.project_id,
                content=content,
                tags=[*tags, "project"],
                importance=4 if task.priority == "high" else 3,
                source_type="task",
                source_id=task.id,
                created_by_user_id=user_id,
            )
        )
    if task.status == "done":
        memories.append(
            await upsert_memory(
                session,
                memory_type="long_term",
                agent_id=task.assignee_agent_id,
                project_id=task.project_id,
                content=content,
                tags=[*tags, "done"],
                importance=4,
                source_type="task_done",
                source_id=task.id,
                created_by_user_id=user_id,
            )
        )
    return memories


async def record_project_memory(
    session: AsyncSession,
    project: Project,
    *,
    user_id: str | None = None,
) -> AgentMemory:
    content = (
        f"Projeto {project.name}: status {project.status}, prioridade {project.priority}. "
        f"Próxima ação: {project.next_action or 'não definida'}."
    )
    return await upsert_memory(
        session,
        memory_type="project",
        project_id=project.id,
        content=content,
        tags=["project", project.status, project.priority],
        importance=5 if project.priority == "high" else 3,
        source_type="project",
        source_id=project.id,
        created_by_user_id=user_id,
    )


async def record_briefing_memory(
    session: AsyncSession,
    message: BriefingMessage,
    *,
    user_id: str | None = None,
) -> list[AgentMemory]:
    if not message.summary.strip():
        return []
    actions = "; ".join(message.suggested_actions or [])
    content = (
        f"Briefing do agente {message.agent_id}: status {message.status}. "
        f"Resumo: {message.summary}. Ações: {actions or 'nenhuma'}."
    )
    memories = [
        await upsert_memory(
            session,
            memory_type="agent",
            agent_id=message.agent_id,
            content=content,
            tags=["briefing", message.status.lower()],
            importance=5 if message.status in {"Crítico", "Atenção"} else 3,
            source_type="briefing_message",
            source_id=message.id,
            created_by_user_id=user_id,
        )
    ]
    if message.status in {"Crítico", "Atenção"}:
        memories.append(
            await upsert_memory(
                session,
                memory_type="long_term",
                agent_id=message.agent_id,
                content=content,
                tags=["briefing", "risk"],
                importance=5,
                source_type="briefing_message_long_term",
                source_id=message.id,
                created_by_user_id=user_id,
            )
        )
    return memories


async def compress_existing(
    session: AsyncSession,
    *,
    agent_id: str | None = None,
    memory_type: str | None = None,
) -> dict:
    stmt = select(AgentMemory).where(AgentMemory.active.is_(True))
    if agent_id:
        stmt = stmt.where(AgentMemory.agent_id == agent_id)
    if memory_type:
        stmt = stmt.where(AgentMemory.memory_type == memory_type)
    rows = (await session.execute(stmt)).scalars().all()
    scanned = len(rows)
    compressed = 0
    deduplicated = 0
    expired = 0
    orphaned = 0
    now = datetime.now(timezone.utc)

    for row in rows:
        expires_at = row.expires_at
        if expires_at and expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at and expires_at <= now:
            row.active = False
            expired += 1

    source_models = {
        "task": Task,
        "task_done": Task,
        "project": Project,
        "briefing_message": BriefingMessage,
        "briefing_message_long_term": BriefingMessage,
    }
    for source_type, model in source_models.items():
        ids = {row.source_id for row in rows if row.active and row.source_type == source_type and row.source_id}
        if not ids:
            continue
        existing_ids = set((await session.execute(select(model.id).where(model.id.in_(ids)))).scalars().all())
        for row in rows:
            if row.active and row.source_type == source_type and row.source_id and row.source_id not in existing_ids:
                row.active = False
                orphaned += 1

    groups: dict[tuple, list[AgentMemory]] = {}
    for row in rows:
        if not row.active:
            continue
        row.summary = compress_text(row.content)
        row.fingerprint = memory_fingerprint(row.summary)
        row.tokens_estimate = estimate_tokens(row.summary)
        if len(row.content) > len(row.summary):
            compressed += 1
            row.compressed_count += 1
        key = (row.memory_type, row.fingerprint, row.agent_id, row.project_id, row.user_id)
        groups.setdefault(key, []).append(row)

    for duplicates in groups.values():
        if len(duplicates) < 2:
            continue
        duplicates.sort(key=lambda m: (m.importance, m.updated_at), reverse=True)
        keeper = duplicates[0]
        for duplicate in duplicates[1:]:
            keeper.tags = _merge_tags(keeper.tags, duplicate.tags)
            keeper.importance = max(keeper.importance, duplicate.importance)
            keeper.compressed_count += 1
            duplicate.active = False
            deduplicated += 1
    await session.flush()
    return {
        "scanned": scanned,
        "compressed": compressed,
        "deduplicated": deduplicated,
        "expired": expired,
        "orphaned": orphaned,
    }
