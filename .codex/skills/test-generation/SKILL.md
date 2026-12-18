# Skill: Test Generation

Generate pytest or vitest tests following Aurora patterns.

## Trigger

When asked to add tests for a function, endpoint, or component.

## Steps

1. Read target function/endpoint/component
2. Read `backend/tests/conftest.py` for available fixtures
3. Identify test scenarios: happy path, invalid input, auth, edge cases
4. Write tests using existing fixture patterns
5. Ensure LLM calls are mocked or marked `@pytest.mark.llm`
6. Run: `cd backend && pytest tests/test_<module>.py -v`
7. Fix until passing

## Backend Test Pattern

```python
async def test_<function>_<scenario>(async_client, auth_headers, db_session):
    # arrange
    # act
    response = await async_client.post("/api/...", json={...}, headers=auth_headers)
    # assert
    assert response.status_code == 201
    assert response.json()["field"] == expected
```

## Mock LLM Pattern

```python
from unittest.mock import AsyncMock, patch

async def test_with_llm(async_client, auth_headers):
    with patch("app.services.llm.call_llm", new_callable=AsyncMock) as mock:
        mock.return_value = "mocked response"
        response = await async_client.get("/api/...", headers=auth_headers)
    assert response.status_code == 200
```

## Required Scenarios

- Happy path — valid input, correct response
- Unauthenticated — expect 401
- Invalid input — expect 400/422
- Not found — expect 404 (if applicable)
- At least 1 edge case specific to the function

## Constraints

- No real PostgreSQL — use `db_session` fixture (aiosqlite)
- No real LLM calls — mock or `@pytest.mark.llm`
- Tests must be independent — no state shared between tests
