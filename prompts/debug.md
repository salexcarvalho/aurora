# Prompt: Debug Bug

Use this prompt when investigating a bug in Aurora.

---

Debug the following issue in the Aurora project.

**Bug description:** {BUG_DESCRIPTION}

**Error message / traceback:**
```
{ERROR_OR_TRACEBACK}
```

**When it happens:** {WHEN_BUG_OCCURS}

**Context:**
- FastAPI async backend (Python 3.12), React 18 + TypeScript frontend
- DB: PostgreSQL via SQLAlchemy async (AsyncSession)
- Test runner: `cd backend && pytest`

**Debug process:**
1. Reproduce — find smallest failing case
2. Locate — which file, function, and line is the source
3. Understand — why is it failing (root cause, not symptom)
4. Fix — minimal change that addresses root cause
5. Regression test — add test that would have caught this
6. Verify — run `pytest`, confirm fix

**Known gotchas:**
- `greenlet_spawn` errors = sync call inside async context
- `MissingGreenlet` = SQLAlchemy relationship accessed outside session
- `422 Unprocessable Entity` = Pydantic validation failure (check request schema)
- Auth 403 without 401 = user authenticated but missing permission

**Output format:**
- Root cause: [one sentence]
- Fix: [minimal diff]
- Regression test: [test function]
- Verified: `pytest` output showing pass
