# Codex Prompt: Refactor Module

---

Refactor the following module in Aurora without changing behavior.

**Target:** `{FILE_PATH}`  
**Goal:** {REFACTOR_GOAL}

**Steps:**
1. `cd backend && pytest` — record baseline
2. Read `{FILE_PATH}` fully
3. Find callers: `grep -r "from app.services.{MODULE}" backend/`
4. Apply changes
5. `pytest` after each change
6. Final: `pytest --cov=app` — confirm coverage maintained

**Rules:**
- No behavior change — tests prove this
- No new features
- Keep public API unless explicitly asked to rename
- If renaming: update all callers in same commit

**Output:** change list + pytest result + coverage delta.
