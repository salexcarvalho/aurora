# Codex Hook: Test Check

Test validation for Codex tasks in Aurora.

## Before Starting Any Task

```bash
cd backend && pytest
```

If tests fail before task: STOP. Report failure. Do not proceed until baseline is green.

## After Any Backend Change

```bash
cd backend && pytest
```

If any test fails: fix before continuing.

## After Any Frontend Change

```bash
cd frontend && npx tsc --noEmit
cd frontend && npm run test
```

## After Adding New Tests

```bash
# Run only new test file with verbose output
cd backend && pytest tests/test_<module>.py -v

# Check no shared state (run twice — should pass both times)
cd backend && pytest tests/test_<module>.py -v --count=2 2>/dev/null || pytest tests/test_<module>.py -v
```

## Blocking Conditions

NEVER mark task complete if:

- `pytest` has any FAILED or ERROR
- `tsc` has any type error (if frontend changed)
- New behavior was added but no test covers it
- Existing test was deleted without replacement

## Coverage Baseline

Check coverage hasn't decreased:
```bash
cd backend && pytest --cov=app --cov-report=term-missing | tail -3
```

If coverage decreased: add tests to compensate.
