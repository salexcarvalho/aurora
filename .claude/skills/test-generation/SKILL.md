# Skill: Test Generation

## Purpose
Generate pytest tests for backend services and routers, and vitest tests for frontend components.

## When to Use
- After implementing a new service or router
- When asked to increase coverage
- When fixing a bug (add regression test)

## Required Context
- The service/component file to test
- `backend/tests/conftest.py` for fixtures
- Understanding of test patterns in existing `tests/test_*.py` files

## Inputs
- Target file path
- What behavior to test

## Steps
1. Read the target file completely
2. Read `conftest.py` for available fixtures
3. Read a similar existing test file for patterns
4. Identify: happy paths, error cases, permission checks, edge cases
5. Generate test file following `test_<service>.py` naming
6. Mark any LLM-dependent tests with `@pytest.mark.llm`
7. Run tests to verify they pass

## Validation
- [ ] Tests run with `pytest` without errors
- [ ] Happy path tested
- [ ] Key error cases tested
- [ ] Permission checks tested (401/403 scenarios)
- [ ] No real LLM calls unless marked `@pytest.mark.llm`
- [ ] Async tests use `async def` with `asyncio_mode = "auto"`

## Output Format
Complete test file with:
- Imports
- Fixtures (if needed)
- Test functions with clear names (`test_<function>_<scenario>`)
- Assertions with meaningful messages

## Safety Rules
- Use `aiosqlite` in-memory DB in tests — never point at real postgres
- Never use real API keys in tests
- `@pytest.mark.llm` tests are excluded by default — always justify their inclusion
