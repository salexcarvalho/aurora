# Codex Project Context

Core context about the Aurora project for Codex agents.

## What Aurora Is

Personal AI command center for Usuário. Local-only system. Not SaaS, not multi-tenant.

16 themed AI agents orchestrated by Aurora (chief). Morning briefing aggregates tasks, calendar, weather, news. Agents run in parallel via `asyncio.gather()`.

## Stack

- Backend: FastAPI (Python 3.12), async, SQLAlchemy async, Alembic, Pydantic v2
- Frontend: React 18, TypeScript, Tailwind CSS, Framer Motion, React Query
- DB: PostgreSQL 16
- LLM: OpenRouter (default) or Anthropic via `backend/app/services/llm.py`
- TTS: edge-tts (Microsoft neural voices, online)
- Docker Compose: backend (8091), frontend/nginx (56173), db (5432)

## Critical Patterns

```python
# Correct: async handler
async def get_task(task_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Task).where(Task.id == task_id))
    task = result.scalar_one_or_none()
    return TaskResponse.model_validate(task, from_attributes=True)

# Correct: LLM call
from app.services.llm import call_llm
response = await call_llm(prompt=..., model=...)

# Correct: permission check
@router.get("/tasks/{id}", dependencies=[Depends(require_permission("tasks:read"))])
async def get_task(...):
    ...
```

## Full Context

- Architecture: `.ai/architecture.md`
- All real commands: `.ai/commands.md`
- Risks: `.ai/risks.md`
- Conventions: `.ai/conventions.md`
- Decisions: `.ai/decisions.md`

## Start Every Session

1. Read `.ai/context.md` for neutral shared context
2. Read relevant agent role from `agents/`
3. Read relevant skill from `.codex/skills/`
4. Run tests to confirm baseline: `cd backend && pytest`
