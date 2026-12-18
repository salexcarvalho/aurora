# Hook: Test Check

## Objective
Verify test coverage before completing a task.

## Checklist
- [ ] `cd backend && pytest` passes (all non-LLM tests)
- [ ] `cd frontend && npm run test` passes (if frontend touched)
- [ ] `cd frontend && npx tsc --noEmit` passes (no type errors)
- [ ] New service has corresponding test file
- [ ] New router endpoint has at least one integration test
- [ ] Changed logic has test covering the new behavior
- [ ] Changed security logic has test covering permission checks
- [ ] LLM integration changes have `@pytest.mark.llm` tests (optional but recommended)
- [ ] Regression: existing tests still pass (no regressions introduced)

## Blocking Conditions
- [ ] Do not report task as complete if `pytest` fails
- [ ] Do not disable or skip tests to make build pass
- [ ] Do not mark non-LLM tests as `@pytest.mark.llm` to exclude them

## Coverage Guidance
Target: meaningful path coverage for changed files.
Check with: `cd backend && pytest --cov=app --cov-report=term-missing`
