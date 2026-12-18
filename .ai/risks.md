# Risks

## Critical

### R01 — JWT Secret Not Set
**File:** `.env` / `AUTH_JWT_SECRET`
**Risk:** Default empty secret makes all tokens predictable.
**Mitigation:** Set strong random value before any use. Documented in README.

### R02 — LLM API Key in .env
**File:** `.env`
**Risk:** Leaked key = unbounded API costs.
**Mitigation:** `.env` in `.gitignore`. Never commit. Rotate if exposed.

## High

### R03 — Hardcoded PostgreSQL Credentials in docker-compose
**File:** `docker-compose.yml`
**Risk:** jarvis/jarvis credentials visible in source.
**Mitigation:** Acceptable for local-only use. Must change for any shared or networked environment.

### R04 — No Rate Limiting on /api/briefing
**Risk:** If exposed externally, anyone can trigger expensive LLM calls.
**Mitigation:** System designed for local use only. nginx not exposed publicly. LLM cache reduces repeat costs.

### R05 — Browser Automation Security
**File:** `backend/app/services/browser_automation.py`
**Risk:** Playwright with `BROWSER_AUTOMATION_HEADLESS=false` in graphical environment can take real actions.
**Mitigation:** Disabled by default (`BROWSER_AUTOMATION_ENABLED=false`). Confirmation required for destructive actions.

## Medium

### R06 — Obsidian Vault Sync Not Real-Time
**File:** `backend/app/services/obsidian_kb.py`
**Risk:** Stale knowledge if vault updated externally during briefing.
**Mitigation:** Read on briefing start. Acceptable eventual consistency for personal use.

### R07 — LLM Response Cache Memory Growth
**Risk:** In-memory cache unbounded growth in long-running container.
**Mitigation:** `LLM_CACHE_MAX_ENTRIES` env var (default 512). Monitor container memory.

### R08 — async_generator Cleanup in Tests
**Risk:** SQLAlchemy async teardown warnings in test suite.
**Mitigation:** Known edge case. `concurrency = ["greenlet", "thread"]` in coverage config. Not a production risk.

## Low

### R09 — Frontend Test Coverage Incomplete
**Risk:** Vitest configured but limited frontend tests exist.
**Mitigation:** Backend well-tested (16 test files). Frontend coverage TBD.

### R10 — Voz depende do serviço online do edge-tts
**Risk:** Sem rede/timeout o TTS neural falha e o texto falado sai da máquina (Microsoft).
**Mitigation:** 1 retry em falha rápida, cache de frases, 503 explícito; o frontend só usa voz natural do navegador, senão fica em texto.

## Security Risks
- R01 (JWT secret), R02 (API key exposure), R04 (no rate limit), R05 (browser automation)
- Input validation: `security_guard.py` guards against prompt injection
- CORS restricted to `FRONTEND_ORIGIN` — no wildcard
- No SQL injection risk — SQLAlchemy parameterized queries

## Architecture Risks
- Chief agent is a single point of failure for briefing — no partial recovery
- Memory conclave in-process — no distributed memory for future multi-host setup

## Operational Risks
- No automated backups for PostgreSQL `jarvis_pgdata` volume
- Container restart policy not configured — services don't auto-restart on crash

## Data Risks
- Reports stored as markdown files — no structured indexing
- Memories stored in DB — lost if volume deleted

## Dependency Risks
- `edge-tts>=7.2.8` — API não oficial da Microsoft, pode mudar sem aviso
- `playwright>=1.40` — optional, requires `playwright install chromium` separately
- `anthropic>=0.40` — breaking changes possible on minor updates
