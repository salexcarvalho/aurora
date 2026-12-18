# Testing Guide

How to run and write tests for Aurora.

## Running Tests

### Backend (pytest)

```bash
cd backend

# All tests (excludes LLM tests by default)
pytest

# With coverage
pytest --cov=app --cov-report=term-missing

# Specific file
pytest tests/test_agent_registry.py -v

# Including LLM tests (requires OPENROUTER_API_KEY)
pytest -m llm

# Verbose output
pytest -v
```

### Frontend (vitest)

```bash
cd frontend

# Run tests
npm run test

# Type check
npx tsc --noEmit
```

## Test Setup

### Backend Test Configuration

- `asyncio_mode = "auto"` — async tests work without `@pytest.mark.asyncio`
- `concurrency = ["greenlet", "thread"]` — required for async SQLAlchemy coverage
- In-memory SQLite (`aiosqlite`) — no real PostgreSQL needed in tests
- LLM tests marked `@pytest.mark.llm` — excluded from default run

Key fixtures in `backend/tests/conftest.py`:
- `async_client` — `httpx.AsyncClient` connected to test app
- `db_session` — `AsyncSession` with in-memory SQLite
- `auth_headers` — JWT auth headers for authenticated requests

### Writing Backend Tests

```python
async def test_create_task_success(async_client, auth_headers):
    response = await async_client.post(
        "/api/tasks",
        json={"title": "Test task", "priority": "high"},
        headers=auth_headers,
    )
    assert response.status_code == 201
    data = response.json()
    assert data["title"] == "Test task"

async def test_create_task_unauthenticated(async_client):
    response = await async_client.post("/api/tasks", json={"title": "x"})
    assert response.status_code == 401
```

### Mocking LLM Calls

```python
from unittest.mock import AsyncMock, patch

async def test_briefing_degraded_mode(async_client, auth_headers):
    with patch("app.services.llm.call_llm", new_callable=AsyncMock) as mock_llm:
        mock_llm.return_value = "Mocked briefing content"
        response = await async_client.get("/api/briefing", headers=auth_headers)
    assert response.status_code == 200
```

## Coverage Requirements

- Backend: maintain existing coverage (do not decrease)
- Frontend: component tests for all new components
- Coverage report: `pytest --cov=app --cov-report=html` → `htmlcov/index.html`

## CI

No CI pipeline yet. Run manually before any release. See `prompts/release.md` for full checklist.
