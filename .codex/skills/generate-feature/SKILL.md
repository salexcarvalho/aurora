# Skill: Generate Feature

Implement a complete feature end-to-end in Aurora.

## Trigger

When asked to implement a feature that has a spec in `specs/features/`.

## Pre-conditions

- [ ] Spec exists in `specs/features/`
- [ ] Spec has acceptance criteria
- [ ] `pytest` passes at baseline

## Steps

1. Read spec: `specs/features/<feature>.spec.md`
2. Read `.ai/conventions.md` for naming patterns
3. Check existing patterns in target module (read 1-2 similar files)
4. If schema change needed: generate Alembic migration
5. Write service function in `backend/app/services/`
6. Write router endpoint in `backend/app/routers/`
7. Write Pydantic schemas in `backend/app/schemas/`
8. Register router in `backend/app/main.py` if new
9. Write tests in `backend/tests/test_<module>.py`
10. If frontend needed: write component/hook in `frontend/src/`
11. Run `cd backend && pytest` — fix until pass
12. Run `cd frontend && npx tsc --noEmit` if frontend changed
13. Mark spec `status: Implemented`

## Layer Rules

```
Router (no business logic, no DB)
  ↓ calls
Service (business logic, DB via AsyncSession)
  ↓ uses
Models (SQLAlchemy ORM)
```

## Required Patterns

```python
# Service function
async def create_task(db: AsyncSession, data: TaskCreate, user_id: int) -> Task:
    task = Task(**data.model_dump(), user_id=user_id)
    db.add(task)
    await db.commit()
    await db.refresh(task)
    return task

# Router endpoint
@router.post("/tasks", response_model=TaskResponse, status_code=201)
async def create_task_endpoint(
    data: TaskCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("tasks:write")),
):
    task = await create_task(db, data, current_user.id)
    return TaskResponse.model_validate(task, from_attributes=True)
```
