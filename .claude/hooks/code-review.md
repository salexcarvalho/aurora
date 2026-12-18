# Hook: Code Review

## Objective
Review code changes for correctness, pattern compliance, and quality.

## Checklist

### Correctness
- [ ] Logic implements the intended behavior
- [ ] Edge cases handled (empty list, None, zero, max values)
- [ ] Error cases handled with appropriate HTTP status codes
- [ ] Async functions use `await` — no blocking calls in async context
- [ ] SQLAlchemy queries use async API (`select()`, `.scalars()`, `await session.execute()`)

### Patterns
- [ ] New code follows project conventions (see `.ai/conventions.md`)
- [ ] Router handles HTTP, service handles business logic — no mixing
- [ ] Settings accessed via `get_settings()`, not `os.environ` directly
- [ ] LLM calls only through `llm.py` service
- [ ] No direct `requests` or sync HTTP in async context

### Quality
- [ ] No duplicated code that could be extracted
- [ ] No magic strings/numbers — use constants or config
- [ ] No dead code (commented-out blocks, unused imports)
- [ ] No debug `print()` statements left in
- [ ] Variable/function names are clear and descriptive

### Tests
- [ ] Changed logic has test coverage
- [ ] New service has `tests/test_<service>.py`
- [ ] Tests don't use real LLM unless marked `@pytest.mark.llm`

### Contracts
- [ ] Existing Pydantic schemas preserved (no breaking field removal)
- [ ] New fields have defaults if added to existing schemas
- [ ] SSE event format unchanged for briefing endpoints
