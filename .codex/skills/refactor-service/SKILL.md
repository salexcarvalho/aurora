# Skill: Refactor Service

Refactor a backend service module without changing behavior.

## Trigger

When asked to refactor, clean up, or restructure a service.

## Pre-conditions

- [ ] `pytest` passes at baseline (run before any change)
- [ ] Refactor goal is clear (no "improve it" — must have specific goal)

## Steps

1. Run `cd backend && pytest` — record baseline
2. Read the target file fully
3. Identify callers: `grep -r "from app.services.<module>" backend/`
4. Plan changes (list what moves where)
5. Apply changes incrementally (one logical unit at a time)
6. Run `pytest` after each significant change
7. Fix until passing
8. Final: `pytest --cov=app --cov-report=term-missing` — ensure coverage maintained

## Rules

- Public function signatures must not change unless explicitly asked
- If renaming: find all callers first, update all in same commit
- No new features during refactor
- No behavior changes — tests prove this
- Comments explaining WHY (not what) are acceptable; remove "what" comments

## Output

- List of changes (function by function)
- Coverage before/after
- `pytest` result
