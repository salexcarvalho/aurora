# Codex Prompt: Generate Tests

---

Generate tests for the following in Aurora.

**Target:** `{FILE_PATH}` — function/class: `{FUNCTION_NAME}`

**Test setup:**
- pytest + `asyncio_mode = "auto"`
- DB: `db_session` fixture (aiosqlite in-memory)
- Auth: `auth_headers` fixture (JWT headers)
- Client: `async_client` fixture (httpx AsyncClient)

**Generate:**
- Happy path
- Invalid input (400/422)
- Unauthenticated (401)
- Unauthorized (403)
- Not found (404) — if applicable
- Edge case: {EDGE_CASE}

**Constraints:**
- Mock LLM: `patch("app.services.llm.call_llm", new_callable=AsyncMock)`
- No real DB — use `db_session` fixture
- Independent tests — no shared state

**Run after:** `cd backend && pytest tests/test_{MODULE}.py -v`
