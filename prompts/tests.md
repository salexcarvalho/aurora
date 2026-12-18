# Prompt: Generate Tests

Use this prompt when generating tests for Aurora.

---

Generate tests for the following in the Aurora project.

**Target:** {FUNCTION_OR_MODULE_TO_TEST}  
**Test type:** unit | integration | e2e

**Context:**
- pytest with `asyncio_mode = "auto"` (no `@pytest.mark.asyncio` needed)
- DB: `aiosqlite` in-memory (see `backend/tests/conftest.py` for fixtures)
- LLM calls: mock with `unittest.mock.AsyncMock` or mark `@pytest.mark.llm`
- Follow pattern: `test_<function>_<scenario>`

**conftest.py key fixtures:**
- `async_client` — `AsyncClient` with override for `get_db`
- `db_session` — `AsyncSession` with in-memory SQLite
- `auth_headers` — JWT headers for authenticated requests

**Generate tests for:**
- [ ] Happy path (valid input, expected output)
- [ ] Invalid input (400 response)
- [ ] Unauthenticated (401 response)
- [ ] Unauthorized (403 response)
- [ ] Not found (404 response)
- [ ] Edge case: {SPECIFIC_EDGE_CASE}

**Constraints:**
- No real PostgreSQL — use `aiosqlite` fixture
- No real LLM calls — mock or mark `@pytest.mark.llm`
- Tests must be independent (no shared state)
- Verify by running: `cd backend && pytest tests/test_{MODULE}.py -v`
