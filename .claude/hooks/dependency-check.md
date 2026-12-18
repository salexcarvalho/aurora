# Hook: Dependency Check

## Objective
Verify dependency changes are safe before merging.

## Checklist
- [ ] New dependencies added to `backend/pyproject.toml` or `frontend/package.json`
- [ ] No direct `pip install` without updating `pyproject.toml`
- [ ] No `npm install <pkg>` without updating `package.json`
- [ ] Check for known CVEs (use `pip-audit` or `npm audit`)
- [ ] Verify license compatibility
- [ ] Check package is actively maintained
- [ ] Optional dependencies in `[project.optional-dependencies]` not in core deps
- [ ] Docker image rebuild needed if Python package added (`--build` flag)
- [ ] `package-lock.json` committed if `package.json` changed

## Specific Checks for This Project
- `playwright` goes in `[automation]` optional group — not core
- `edge-tts` is the only TTS dependency (no local ONNX models)
- `anthropic` and `httpx` versions must be compatible
- `sqlalchemy[asyncio]` and `asyncpg` versions must match
