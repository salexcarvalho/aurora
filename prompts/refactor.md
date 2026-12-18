# Prompt: Refactor Module

Use this prompt when refactoring existing code in Aurora.

---

Refactor the following module in the Aurora project.

**Target:** `{FILE_PATH}`  
**Goal:** {REFACTOR_GOAL — e.g., "split large service into smaller functions", "extract shared logic"}

**Context:**
- FastAPI async backend (Python 3.12)
- All DB via `AsyncSession`, all LLM via `llm.py`
- Pydantic v2 patterns throughout

**Rules:**
1. Behavior must not change — tests must still pass before and after
2. Run tests before refactor: `cd backend && pytest`
3. Make changes incrementally — one logical change at a time
4. No new features — refactor only
5. Keep existing public API (function names, signatures) unless explicitly asked to rename
6. If renaming, find all callers first

**Process:**
1. Read `{FILE_PATH}` fully
2. Run tests — confirm baseline
3. Identify what to change and why
4. Apply changes
5. Run tests — confirm still pass
6. Check coverage: `pytest --cov=app --cov-report=term-missing`

**Output:**
- What changed (per-function summary)
- Why (what problem this solves)
- Test result: `pytest` pass/fail
- Coverage delta (if changed)
