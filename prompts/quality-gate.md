# Prompt: Final Quality Gate

Use this prompt before marking any task complete in Aurora.

---

Run the final quality gate for the following task in Aurora.

**Task completed:** {TASK_DESCRIPTION}  
**Files changed:** {LIST_OF_CHANGED_FILES}

**Run these checks:**

### 1. Tests
```bash
cd backend && pytest
cd frontend && npm run test 2>/dev/null || echo "No frontend tests changed"
```

### 2. Type Check (if frontend changed)
```bash
cd frontend && npx tsc --noEmit
```

### 3. Security Scan
- [ ] No hardcoded secrets in changed files
- [ ] No new bypass of `require_permission()`
- [ ] No raw SQL strings

### 4. Pattern Check
- [ ] All new handlers are `async def`
- [ ] No sync DB calls in async context
- [ ] LLM calls only via `llm.py`
- [ ] Pydantic v2 patterns (`model_validate`, not `.from_orm()`)

### 5. Coverage
```bash
cd backend && pytest --cov=app --cov-report=term-missing | tail -20
```
Coverage must not decrease vs baseline.

### 6. Migration (if schema changed)
```bash
cd backend && alembic downgrade -1 && alembic upgrade head
```

**Output:**
- PASSED: all checks green
- PASSED_WITH_WARNINGS: checks pass, minor notes
- FAILED: [list what failed — do not mark task complete]
- NEEDS_REVIEW: [ambiguous — escalate]
