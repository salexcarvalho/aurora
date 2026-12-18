# Skill: Feature Generation

## Purpose
Implement a new feature end-to-end (backend service + router + migration + frontend + tests) following Aurora patterns.

## When to Use
- When implementing a feature from a spec
- When asked to add a new capability to the system

## Required Context
- Spec in `specs/features/<name>.spec.md`
- `.ai/context.md` for current architecture
- `.ai/conventions.md` for patterns
- Existing similar feature for pattern reference

## Inputs
- Feature spec (or verbal description if spec missing)
- Scope: backend only / frontend only / full stack

## Steps
1. Read feature spec — identify acceptance criteria
2. Assess DB impact — plan migration if needed
3. Assess API impact — design endpoints and schemas
4. Assess frontend impact — plan components/hooks
5. Create Alembic migration if schema changes
6. Implement service in `backend/app/services/`
7. Implement router in `backend/app/routers/`
8. Register router in `backend/app/main.py`
9. Add Pydantic schemas in `backend/app/schemas/`
10. Write tests in `backend/tests/`
11. Implement frontend: hook → component → page
12. Run full test suite
13. Update documentation

## Validation
- [ ] All acceptance criteria in spec met
- [ ] Migration has downgrade()
- [ ] New endpoint has `require_permission()`
- [ ] Tests pass (`pytest` + `npm test`)
- [ ] No type errors (`tsc --noEmit`)
- [ ] Docker build succeeds
- [ ] Manual smoke test of happy path

## Output Format
List of created/modified files with brief purpose description.

## Safety Rules
- Create spec first if it doesn't exist
- Never skip migration if schema changes
- Never skip `require_permission()` on new endpoint
