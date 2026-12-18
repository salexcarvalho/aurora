# Codex Prompt: Review PR

---

Review the following code change in Aurora.

**Changes:**
```
{PASTE_DIFF_HERE}
```

**Check:**
1. Async correctness — `async def`, no sync DB/IO
2. Auth — every new endpoint has `require_permission()`
3. LLM access — only via `llm.py`
4. Pydantic v2 — `model_validate()`, not `.from_orm()`
5. Security — no secrets, no injection
6. Tests — changed behavior has test coverage
7. DB — no N+1

**Output:**
```
Verdict: PASS | FAIL | NEEDS_REVIEW

CRITICAL: [must fix before merge]
HIGH: [fix soon]
MEDIUM: [improvement]
LOW: [minor]
POSITIVES: [good patterns]
```
