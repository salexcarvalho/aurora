"""Obsidian Knowledge Base.

Obsidian é o cérebro permanente legível por humanos. O Postgres/Memory Conclave
continua sendo o índice operacional. A ponte anti-duplicação é `jarvis_id` no
frontmatter e `metadata_json.obsidian_path` nas memórias.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Agent, AgentMemory, Project, Report, Task
from app.services import memory_conclave

settings = get_settings()

FOLDERS = [
    "Projects",
    "Tasks",
    "Decisions",
    "Clients",
    "Meetings",
    "Knowledge",
    "Automations",
    "Prompts",
    "Reports",
    "Agents",
    "Memories",
]

# Memory types routed to specialized folders instead of "Memories"
_MEMORY_FOLDER_MAP: dict[str, str] = {
    "decision": "Decisions",
    "correction": "Decisions",
    "learning": "Knowledge",
}


@dataclass
class Note:
    path: str
    kind: str
    title: str
    body: str
    frontmatter: dict
    backlinks: list[str]
    summary: str | None = None


def vault_root() -> Path:
    return settings.obsidian_vault_path


def ensure_vault() -> Path:
    root = vault_root()
    root.mkdir(parents=True, exist_ok=True)
    for folder in FOLDERS:
        (root / folder).mkdir(parents=True, exist_ok=True)
    index = root / "Aurora Knowledge Index.md"
    if not index.exists():
        links = "\n".join(f"- [[{folder}/_index|{folder}]]" for folder in FOLDERS)
        _write_markdown(
            index,
            "# Aurora Knowledge Index\n\n" + links + "\n",
            {
                "jarvis_id": "index:root",
                "jarvis_type": "index",
                "title": "Aurora Knowledge Index",
                "updated_at": _iso_now(),
            },
        )
    for folder in FOLDERS:
        path = root / folder / "_index.md"
        if not path.exists():
            _write_markdown(
                path,
                f"# {folder}\n\nBacklink: [[Aurora Knowledge Index]]\n",
                {
                    "jarvis_id": f"index:{folder.lower()}",
                    "jarvis_type": "index",
                    "kind": folder,
                    "title": folder,
                    "updated_at": _iso_now(),
                },
            )
    return root


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def slugify(value: str) -> str:
    normalized = memory_conclave.normalize_text(value)
    slug = re.sub(r"[^a-z0-9]+", "-", normalized).strip("-")
    return slug[:80] or "nota"


def _safe_relpath(path: str) -> Path:
    rel = Path(path)
    if rel.is_absolute() or ".." in rel.parts:
        raise ValueError("Caminho de nota inválido.")
    if rel.suffix != ".md":
        rel = rel.with_suffix(".md")
    return rel


def _abs_path(path: str) -> Path:
    root = ensure_vault().resolve()
    resolved = (root / _safe_relpath(path)).resolve()
    if root not in resolved.parents and resolved != root:
        raise ValueError("Caminho fora do vault.")
    return resolved


def _yaml_scalar(value) -> str:
    if value is None:
        return ""
    text = str(value).replace("\n", " ").strip()
    if not text:
        return '""'
    if re.search(r"[:#\[\]\{\},&*?!|>'\"%@`]", text):
        return '"' + text.replace('"', '\\"') + '"'
    return text


def _render_frontmatter(metadata: dict) -> str:
    lines = ["---"]
    for key in sorted(metadata):
        value = metadata[key]
        if value is None:
            continue
        if isinstance(value, list):
            lines.append(f"{key}:")
            for item in value:
                lines.append(f"  - {_yaml_scalar(item)}")
        elif isinstance(value, dict):
            lines.append(f"{key}:")
            for sub_key, sub_value in sorted(value.items()):
                lines.append(f"  {sub_key}: {_yaml_scalar(sub_value)}")
        else:
            lines.append(f"{key}: {_yaml_scalar(value)}")
    lines.append("---")
    return "\n".join(lines) + "\n"


def _write_markdown(target: Path, body: str, metadata: dict) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    metadata = {**metadata, "updated_at": _iso_now()}
    target.write_text(_render_frontmatter(metadata) + body.rstrip() + "\n", encoding="utf-8")


def _parse_scalar(value: str):
    value = value.strip()
    if value in {"", '""'}:
        return ""
    if len(value) >= 2 and value[0] == value[-1] == '"':
        return value[1:-1].replace('\\"', '"')
    if value.lower() in {"true", "false"}:
        return value.lower() == "true"
    return value


def parse_frontmatter(markdown: str) -> tuple[dict, str]:
    if not markdown.startswith("---\n"):
        return {}, markdown
    end = markdown.find("\n---", 4)
    if end == -1:
        return {}, markdown
    raw = markdown[4:end].splitlines()
    body = markdown[end + 4 :].lstrip("\n")
    data: dict = {}
    current: str | None = None
    for line in raw:
        if not line.strip():
            continue
        if line.startswith("  - ") and current:
            data.setdefault(current, []).append(_parse_scalar(line[4:]))
            continue
        if ":" in line and not line.startswith(" "):
            key, value = line.split(":", 1)
            key = key.strip()
            if value.strip():
                data[key] = _parse_scalar(value)
                current = None
            else:
                data[key] = []
                current = key
    return data, body


def _extract_title(body: str, fallback: str) -> str:
    for line in body.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return fallback


def _backlinks(body: str) -> list[str]:
    return sorted(set(re.findall(r"\[\[([^\]]+)\]\]", body)))


def summarize(text: str, max_chars: int = 420) -> str:
    clean = re.sub(r"\n{3,}", "\n\n", text.strip())
    clean = re.sub(r"```.*?```", "", clean, flags=re.DOTALL)
    clean = re.sub(r"#+\s*", "", clean)
    return memory_conclave.compress_text(clean, max_chars)


def write_note(path: str, body: str, metadata: dict) -> Note:
    target = _abs_path(path)
    _write_markdown(target, body, metadata)
    return read_note(path)


def read_note(path: str) -> Note:
    target = _abs_path(path)
    markdown = target.read_text(encoding="utf-8")
    frontmatter, body = parse_frontmatter(markdown)
    rel = target.relative_to(ensure_vault()).as_posix()
    kind = rel.split("/", 1)[0] if "/" in rel else "Knowledge"
    title = str(frontmatter.get("title") or _extract_title(body, target.stem))
    return Note(
        path=rel,
        kind=kind,
        title=title,
        body=body,
        frontmatter=frontmatter,
        backlinks=_backlinks(body),
        summary=summarize(body),
    )


def list_notes(kind: str | None = None) -> list[Note]:
    root = ensure_vault()
    base = root / kind if kind else root
    if not base.exists():
        return []
    notes = []
    for path in sorted(base.rglob("*.md")):
        notes.append(read_note(path.relative_to(root).as_posix()))
    return notes


def find_by_jarvis_id(jarvis_id: str) -> Note | None:
    for note in list_notes():
        if note.frontmatter.get("jarvis_id") == jarvis_id:
            return note
    return None


def note_path(kind: str, title: str, jarvis_id: str | None = None, subfolder: str | None = None) -> str:
    prefix = f"{slugify(subfolder)}/" if subfolder else ""
    suffix = "-" + slugify(jarvis_id.split(":", 1)[-1])[:12] if jarvis_id else ""
    return f"{kind}/{prefix}{slugify(title)}{suffix}.md"


def create_note(
    *,
    kind: str,
    title: str,
    body: str,
    metadata: dict | None = None,
    jarvis_id: str | None = None,
    subfolder: str | None = None,
) -> Note:
    if kind not in FOLDERS:
        raise ValueError(f"Tipo de nota inválido: {kind}")
    metadata = metadata or {}
    jarvis_id = jarvis_id or f"manual:{kind}:{slugify(title)}"
    existing = find_by_jarvis_id(jarvis_id)
    path = existing.path if existing else note_path(kind, title, jarvis_id, subfolder)
    full_body = body if body.lstrip().startswith("# ") else f"# {title}\n\n{body}"
    return write_note(
        path,
        full_body,
        {
            **metadata,
            "jarvis_id": jarvis_id,
            "jarvis_type": metadata.get("jarvis_type") or kind.lower(),
            "kind": kind,
            "title": title,
        },
    )


def update_note(path: str, *, title: str | None = None, body: str | None = None, metadata: dict | None = None) -> Note:
    note = read_note(path)
    next_body = body if body is not None else note.body
    next_title = title or note.title
    if title and not next_body.lstrip().startswith("# "):
        next_body = f"# {next_title}\n\n{next_body}"
    frontmatter = {**note.frontmatter, **(metadata or {}), "title": next_title}
    return write_note(note.path, next_body, frontmatter)


def add_backlink(path: str, target_path: str, label: str | None = None) -> Note:
    note = read_note(path)
    target = read_note(target_path)
    link_target = target.path[:-3]
    link = f"[[{link_target}|{label or target.title}]]"
    if link not in note.body:
        body = note.body.rstrip() + f"\n\n## Links\n\n- {link}\n"
        return write_note(note.path, body, note.frontmatter)
    return note


def _terms(*parts: str) -> set[str]:
    return memory_conclave._keywords(*parts)  # noqa: SLF001 - shared lightweight scorer


def search_notes(
    *,
    query: str = "",
    kind: str | None = None,
    agent_id: str | None = None,
    project_id: str | None = None,
    limit: int = 12,
) -> list[dict]:
    query_terms = _terms(query)
    normalized_query = memory_conclave.normalize_text(query)
    results = []
    for note in list_notes(kind):
        fm = note.frontmatter
        if agent_id and fm.get("agent_id") != agent_id:
            continue
        if project_id and fm.get("project_id") != project_id:
            continue
        haystack = " ".join([note.title, note.body, " ".join(map(str, fm.get("tags") or []))])
        normalized_haystack = memory_conclave.normalize_text(haystack)
        if query and not query_terms:
            if normalized_query not in normalized_haystack:
                continue
            score = 2.0
        else:
            score = 1.0 + memory_conclave._overlap_score(query_terms, haystack) * 10  # noqa: SLF001
        if query and score <= 1.0:
            continue
        results.append(
            {
                "path": note.path,
                "kind": note.kind,
                "title": note.title,
                "summary": note.summary or "",
                "score": round(score, 3),
                "frontmatter": fm,
            }
        )
    return sorted(results, key=lambda item: item["score"], reverse=True)[:limit]


def _metadata_base(jarvis_id: str, jarvis_type: str, title: str, tags: Iterable[str] = ()) -> dict:
    return {
        "jarvis_id": jarvis_id,
        "jarvis_type": jarvis_type,
        "title": title,
        "tags": list(dict.fromkeys([str(tag) for tag in tags if tag])),
        "created_by": "aurora",
    }


async def export_memory(session: AsyncSession, memory: AgentMemory) -> Note:
    title = f"{memory.memory_type}: {memory.summary or memory.content[:80]}"
    jarvis_id = f"memory:{memory.id}"
    body = f"# {title}\n\n{memory.summary or memory.content}\n\n## Conteúdo completo\n\n{memory.content}\n"
    links = []
    if memory.agent_id:
        links.append(f"[[Agents/{memory.agent_id}|Agente]]")
    if memory.project_id:
        links.append(f"[[Projects/{memory.project_id}|Projeto]]")
    if links:
        body += "\n## Backlinks\n\n" + "\n".join(f"- {link}" for link in links) + "\n"
    metadata = {
        **_metadata_base(jarvis_id, "memory", title, memory.tags),
        "memory_id": memory.id,
        "memory_type": memory.memory_type,
        "scope": memory.scope,
        "agent_id": memory.agent_id,
        "project_id": memory.project_id,
        "source_type": memory.source_type,
        "source_id": memory.source_id,
    }
    existing_path = (memory.metadata_json or {}).get("obsidian_path")
    if existing_path:
        note = write_note(str(existing_path), body, metadata)
    else:
        note = create_note(
            kind="Memories",
            title=title,
            body=body,
            jarvis_id=jarvis_id,
            subfolder=memory.memory_type,
            metadata=metadata,
        )
    memory.metadata_json = {**(memory.metadata_json or {}), "obsidian_path": note.path}
    return note


async def export_memories(session: AsyncSession, memories: Iterable[AgentMemory]) -> int:
    count = 0
    for memory in memories:
        if memory.active:
            await export_memory(session, memory)
            count += 1
    await session.flush()
    return count


async def export_project(project: Project) -> Note:
    title = project.name
    jarvis_id = f"project:{project.id}"
    body = (
        f"# {title}\n\n"
        f"- Status: {project.status}\n"
        f"- Prioridade: {project.priority}\n"
        f"- Próxima ação: {project.next_action or 'não definida'}\n\n"
        "## Backlinks\n\n"
        "- [[Aurora Knowledge Index]]\n"
    )
    return create_note(
        kind="Projects",
        title=title,
        body=body,
        jarvis_id=jarvis_id,
        metadata={
            **_metadata_base(jarvis_id, "project", title, ["project", project.status, project.priority]),
            "project_id": project.id,
            "status": project.status,
            "priority": project.priority,
        },
    )


async def export_agent(agent: Agent) -> Note:
    title = agent.name
    jarvis_id = f"agent:{agent.id}"
    body = (
        f"# {title}\n\n"
        f"- Papel: {agent.role}\n"
        f"- Ativo: {agent.enabled}\n"
        f"- Ordem: {agent.order}\n\n"
        "## Prompt base\n\n"
        f"{agent.system_prompt or 'Sem prompt cadastrado.'}\n\n"
        "## Backlinks\n\n"
        "- [[Aurora Knowledge Index]]\n"
    )
    return create_note(
        kind="Agents",
        title=title,
        body=body,
        jarvis_id=jarvis_id,
        metadata={
            **_metadata_base(jarvis_id, "agent", title, ["agent", agent.id]),
            "agent_id": agent.id,
            "enabled": agent.enabled,
        },
    )


async def export_report(report: Report) -> Note:
    title = f"Relatório {report.kind} {report.date}"
    jarvis_id = f"report:{report.id}"
    return create_note(
        kind="Reports",
        title=title,
        body=report.markdown,
        jarvis_id=jarvis_id,
        subfolder=str(report.date),
        metadata={
            **_metadata_base(jarvis_id, "report", title, ["report", report.kind]),
            "report_id": report.id,
            "kind": report.kind,
            "date": str(report.date),
        },
    )


async def export_task(task: Task, project: Project | None = None) -> Note:
    title = task.title
    jarvis_id = f"task:{task.id}"
    project_link = ""
    if task.project_id:
        proj_note = find_by_jarvis_id(f"project:{task.project_id}")
        if proj_note:
            project_link = f"\n## Projeto\n\n- [[{proj_note.path[:-3]}|{proj_note.title}]]\n"
        elif project:
            project_link = f"\n## Projeto\n\n- {project.name}\n"
    body = (
        f"# {title}\n\n"
        f"- Status: {task.status}\n"
        f"- Prioridade: {task.priority}\n"
        f"- Início: {task.start_date}\n"
        f"- Fim: {task.end_date}\n"
    )
    if task.description:
        body += f"\n## Descrição\n\n{task.description}\n"
    body += project_link or "\n## Backlinks\n\n- [[Aurora Knowledge Index]]\n"
    return create_note(
        kind="Tasks",
        title=title,
        jarvis_id=jarvis_id,
        body=body,
        metadata={
            **_metadata_base(jarvis_id, "task", title, ["task", task.status, task.priority]),
            "task_id": task.id,
            "project_id": task.project_id,
            "project_name": task.project_name,
            "status": task.status,
            "priority": task.priority,
        },
    )


def export_decision(
    title: str,
    content: str,
    *,
    agent_id: str | None = None,
    project_id: str | None = None,
    tags: Iterable[str] = (),
) -> Note:
    jarvis_id = f"decision:{slugify(title)}"
    links = []
    if agent_id:
        links.append(f"[[Agents/{agent_id}|Agente]]")
    if project_id:
        proj_note = find_by_jarvis_id(f"project:{project_id}")
        if proj_note:
            links.append(f"[[{proj_note.path[:-3]}|Projeto]]")
    backlinks_section = ""
    if links:
        backlinks_section = "\n## Backlinks\n\n" + "\n".join(f"- {link}" for link in links) + "\n"
    body = f"# {title}\n\n{content}\n{backlinks_section}"
    return create_note(
        kind="Decisions",
        title=title,
        jarvis_id=jarvis_id,
        body=body,
        metadata={
            **_metadata_base(jarvis_id, "decision", title, list(tags) + ["decision"]),
            "agent_id": agent_id,
            "project_id": project_id,
        },
    )


async def import_memories_from_vault(session: AsyncSession, *, created_by_user_id: str | None = None) -> int:
    imported = 0
    for note in list_notes("Memories"):
        fm = note.frontmatter
        if fm.get("jarvis_type") != "memory":
            continue
        memory_id = fm.get("memory_id")
        if memory_id and await session.get(AgentMemory, str(memory_id)):
            continue
        source_id = note.path
        existing = (
            await session.execute(
                select(AgentMemory).where(
                    AgentMemory.source_type == "obsidian",
                    AgentMemory.source_id == source_id,
                    AgentMemory.active.is_(True),
                )
            )
        ).scalar_one_or_none()
        if existing:
            continue
        await memory_conclave.upsert_memory(
            session,
            memory_type=str(fm.get("memory_type") or "long_term"),
            scope=str(fm.get("scope") or "global"),
            agent_id=fm.get("agent_id") or None,
            project_id=fm.get("project_id") or None,
            user_id=created_by_user_id if fm.get("scope") == "user" else None,
            content=note.body,
            tags=list(fm.get("tags") or []),
            importance=3,
            source_type="obsidian",
            source_id=source_id,
            metadata={"obsidian_path": note.path},
            created_by_user_id=created_by_user_id,
        )
        imported += 1
    await session.flush()
    return imported


async def sync_all(session: AsyncSession, *, user_id: str | None = None) -> dict:
    ensure_vault()
    exported = 0
    imported = await import_memories_from_vault(session, created_by_user_id=user_id)
    projects = (await session.execute(select(Project))).scalars().all()
    agents = (await session.execute(select(Agent))).scalars().all()
    tasks = (await session.execute(select(Task))).scalars().all()
    reports = (await session.execute(select(Report).order_by(Report.created_at.desc()).limit(50))).scalars().all()
    memories = (await session.execute(select(AgentMemory).where(AgentMemory.active.is_(True)))).scalars().all()
    for project in projects:
        await export_project(project)
        exported += 1
    for agent in agents:
        await export_agent(agent)
        exported += 1
    for task in tasks:
        await export_task(task)
        exported += 1
    for report in reports:
        await export_report(report)
        exported += 1
    exported += await export_memories(session, memories)
    await session.flush()
    return {
        "exported": exported,
        "imported": imported,
        "updated": exported + imported,
        "skipped": 0,
        "path": str(ensure_vault()),
    }


def vault_status() -> dict:
    root = ensure_vault()
    return {
        "enabled": settings.obsidian_enabled,
        "path": str(root),
        "folders": FOLDERS,
        "notes": len(list(root.rglob("*.md"))),
    }
