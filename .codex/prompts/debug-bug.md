# Codex Prompt: Debug Bug

---

Debug the following bug in Aurora.

**Bug:** {BUG_DESCRIPTION}

**Error:**
```
{ERROR_OR_TRACEBACK}
```

**Context:** FastAPI async Python 3.12, SQLAlchemy async, Pydantic v2.

**Debug steps:**
1. Find smallest reproduction case
2. Locate root cause (not symptom)
3. Apply minimal fix
4. Add regression test
5. Run `pytest` — confirm fix

**Known async gotchas:**
- `MissingGreenlet` → sync call in async context
- `422` → Pydantic validation fail (check request schema)
- `403` without `401` → wrong permission or role

**Output:** root cause + fix diff + regression test + `pytest` result.
