# CLAUDE.md — Aurora Command Center

## Persistent Project Context

Local personal command center. 16 themed AI agents perform daily briefings. Aurora (chief) orchestrates 15 specialists in parallel, consolidates top 3 daily priorities. Voice-operated. Not SaaS — runs entirely on local Docker.

Read `AGENTS.md` and `.ai/context.md` before starting any task.

---

## Architecture

- **Frontend:** React 18 + Vite + TypeScript + Tailwind + Framer Motion → served by nginx on port 56173
- **Backend:** Python 3.12 + FastAPI async + SQLAlchemy async + Alembic → port 8091
- **Database:** PostgreSQL 16 → port 56433 (host)
- **LLM:** OpenRouter (default) or Anthropic, routed via `backend/app/services/llm.py`
- **Voice:** Kokoro local (`pf_dora`) as primary with edge-tts (Microsoft, online) as automatic fallback, via `tts_engine`; browser Web Speech only with a natural/neural voice, otherwise text only
- **Auth:** JWT access token + HTTP-only refresh token. RBAC via `require_permission()` FastAPI dependency
- **Streaming:** SSE (Server-Sent Events) for briefing output — `sse-starlette`

Key service chain: `briefing.py` → `chief_agent.py` → `agent_runtime.py` (×16 parallel) → `llm.py` → OpenRouter/Anthropic

Memory system: `memory_conclave.py` — inter-agent shared memory with limits set by env vars.

Optional: `browser_automation.py` (Playwright), `desktop_automation.py`, `obsidian_kb.py` (Obsidian vault integration).

---

## Coding Standards

- **Python:** async/await throughout (SQLAlchemy async, FastAPI async handlers)
- **Pydantic v2:** use `model_validate`, not `.from_orm()`
- **FastAPI DI:** inject `SessionLocal` via `Depends`, inject settings via `get_settings()`
- **Error handling:** raise `HTTPException` with appropriate status codes at router level
- **TypeScript:** strict mode, functional components only, React Query for server state
- **CSS:** Tailwind utility classes, no inline styles except Framer Motion
- **Tests:** pytest + pytest-asyncio for backend; vitest + Testing Library for frontend
- **Coverage:** `[tool.coverage.run] concurrency = ["greenlet", "thread"]` required for async SQLAlchemy

---

## Commands

```bash
# Start (Docker recommended)
docker compose up -d --build

# Backend dev
cd backend && uvicorn app.main:app --reload --port 8091

# Frontend dev
cd frontend && npm run dev

# Tests
cd backend && pytest
cd backend && pytest --cov=app --cov-report=term-missing
cd frontend && npm run test

# CI local único (substitui o GitHub Actions; ver docs/ci-local.md)
./scripts/ci-local.sh                  # tudo; auditoria sempre ativa; --help lista --only/--skip-<etapa>

# Migrations
cd backend && alembic upgrade head
cd backend && alembic revision --autogenerate -m "description"

# Logs
docker compose logs -f backend
docker compose logs -f frontend

# Backup / restore (segundo cérebro: banco + vault + relatórios)
./scripts/backup.sh                                    # snapshot em storage/backups/
RESTORE_DB=jarvis_teste ./scripts/restore.sh <snap>     # restaura sem tocar no banco real
CONFIRM_OVERWRITE=yes ./scripts/restore.sh <snap>       # sobrescreve o banco real
```

---

## Testing

- Backend: `pytest` (no LLM markers by default). LLM integration tests opt-in via `pytest -m llm`.
- Frontend: `npm run test` (vitest). Watch mode: `npm run test:watch`.
- Coverage config in `backend/pyproject.toml` — greenlet+thread concurrency required.
- Tests in `backend/tests/` — 16 test files covering all services.

---

## Validation Rules

- All API endpoints behind `require_permission()` except `/api/health` and `/api/auth/*`
- Security guard validates all user inputs in `backend/app/services/security_guard.py`
- LLM calls cached (configurable TTL) — don't disable cache in tests without reason
- Agent runtime max attempts configurable via `AGENT_RUNTIME_MAX_ATTEMPTS` env var
- Memory limits enforced: `MEMORY_WORKING_LIMIT`, `MEMORY_SHORT_TERM_LIMIT`

---

## Security Rules

- JWT secret in `AUTH_JWT_SECRET` env var — must be set before production use
- Never commit `.env` (protected by `.gitignore`)
- CORS restricted to `FRONTEND_ORIGIN` env var
- Browser automation disabled by default (`BROWSER_AUTOMATION_ENABLED=false`)
- Desktop automation disabled by default (`DESKTOP_AUTOMATION_ENABLED=false`)
- Native host control disabled by default (`DESKTOP_HOST_CONTROL_ENABLED=false`) — `desktop_host.py` launches apps via subprocess/PowerShell and captures+OCRs the screen server-side (WSL2: acts on the Windows host). Only enable on a trusted personal machine. OCR text and export content are never logged (sizes only)
- docker-compose has hardcoded postgres creds (jarvis/jarvis) — change for production
- See `docs/reference/SECURITY.md` for full threat model

---

## Claude Code Instructions

1. Read `AGENTS.md` before starting.
2. Read `.ai/context.md` before altering code.
3. Use `specs/` when implementing features — create spec first.
4. Update `sessions/` when starting a significant task.
5. Update `results/` when completing a significant task.
6. Don't ignore hooks in `.claude/hooks/`.
7. Don't alter `backend/app/services/auth.py` or security files without analysis.
8. Prefer small, traceable, testable changes.
9. For LLM features, always go through `backend/app/services/llm.py`.
10. Check `.ai/decisions.md` before making architectural choices.
11. Run `pytest` before reporting backend task as complete.
12. Check `mcp__code-review-graph__*` tools before grep — graph is faster.

<!-- rtk-instructions v2 -->
# RTK (Rust Token Killer) - Token-Optimized Commands

## Golden Rule

**Always prefix commands with `rtk`**. If RTK has a dedicated filter, it uses it. If not, it passes through unchanged. This means RTK is always safe to use.

**Important**: Even in command chains with `&&`, use `rtk`:
```bash
# ❌ Wrong
git add . && git commit -m "msg" && git push

# ✅ Correct
rtk git add . && rtk git commit -m "msg" && rtk git push
```

## RTK Commands by Workflow

### Build & Compile (80-90% savings)
```bash
rtk cargo build         # Cargo build output
rtk cargo check         # Cargo check output
rtk cargo clippy        # Clippy warnings grouped by file (80%)
rtk tsc                 # TypeScript errors grouped by file/code (83%)
rtk lint                # ESLint/Biome violations grouped (84%)
rtk prettier --check    # Files needing format only (70%)
rtk next build          # Next.js build with route metrics (87%)
```

### Test (60-99% savings)
```bash
rtk cargo test          # Cargo test failures only (90%)
rtk go test             # Go test failures only (90%)
rtk jest                # Jest failures only (99.5%)
rtk vitest              # Vitest failures only (99.5%)
rtk playwright test     # Playwright failures only (94%)
rtk pytest              # Python test failures only (90%)
rtk rake test           # Ruby test failures only (90%)
rtk rspec               # RSpec test failures only (60%)
rtk test <cmd>          # Generic test wrapper - failures only
```

### Git (59-80% savings)
```bash
rtk git status          # Compact status
rtk git log             # Compact log (works with all git flags)
rtk git diff            # Compact diff (80%)
rtk git show            # Compact show (80%)
rtk git add             # Ultra-compact confirmations (59%)
rtk git commit          # Ultra-compact confirmations (59%)
rtk git push            # Ultra-compact confirmations
rtk git pull            # Ultra-compact confirmations
rtk git branch          # Compact branch list
rtk git fetch           # Compact fetch
rtk git stash           # Compact stash
rtk git worktree        # Compact worktree
```

Note: Git passthrough works for ALL subcommands, even those not explicitly listed.

### GitHub (26-87% savings)
```bash
rtk gh pr view <num>    # Compact PR view (87%)
rtk gh pr checks        # Compact PR checks (79%)
rtk gh run list         # Compact workflow runs (82%)
rtk gh issue list       # Compact issue list (80%)
rtk gh api              # Compact API responses (26%)
```

### JavaScript/TypeScript Tooling (70-90% savings)
```bash
rtk pnpm list           # Compact dependency tree (70%)
rtk pnpm outdated       # Compact outdated packages (80%)
rtk pnpm install        # Compact install output (90%)
rtk npm run <script>    # Compact npm script output
rtk npx <cmd>           # Compact npx command output
rtk prisma              # Prisma without ASCII art (88%)
rtk uv run <cmd>        # Compact uv project command output
```

### Files & Search (60-75% savings)
```bash
rtk ls <path>           # Tree format, compact (65%)
rtk read <file>         # Code reading with filtering (60%)
rtk grep <pattern>      # Search grouped by file (75%). Format flags (-c, -l, -L, -o, -Z) run raw.
rtk find <pattern>      # Find grouped by directory (70%)
```

### Analysis & Debug (70-90% savings)
```bash
rtk err <cmd>           # Filter errors only from any command
rtk log <file>          # Deduplicated logs with counts
rtk json <file>         # JSON structure without values
rtk deps                # Dependency overview
rtk env                 # Environment variables compact
rtk summary <cmd>       # Smart summary of command output
rtk diff                # Ultra-compact diffs
```

### Infrastructure (85% savings)
```bash
rtk docker ps           # Compact container list
rtk docker images       # Compact image list
rtk docker logs <c>     # Deduplicated logs
rtk kubectl get         # Compact resource list
rtk kubectl logs        # Deduplicated pod logs
```

### Network (65-70% savings)
```bash
rtk curl <url>          # Compact HTTP responses (70%)
rtk wget <url>          # Compact download output (65%)
```

### Meta Commands
```bash
rtk gain                # View token savings statistics
rtk gain --history      # View command history with savings
rtk discover            # Analyze Claude Code sessions for missed RTK usage
rtk proxy <cmd>         # Run command without filtering (for debugging)
rtk init                # Add RTK instructions to CLAUDE.md
rtk init --global       # Add RTK to ~/.claude/CLAUDE.md
```

## Token Savings Overview

| Category | Commands | Typical Savings |
|----------|----------|-----------------|
| Tests | vitest, playwright, cargo test | 90-99% |
| Build | next, tsc, lint, prettier | 70-87% |
| Git | status, log, diff, add, commit | 59-80% |
| GitHub | gh pr, gh run, gh issue | 26-87% |
| Package Managers | pnpm, npm, npx | 70-90% |
| Files | ls, read, grep, find | 60-75% |
| Infrastructure | docker, kubectl | 85% |
| Network | curl, wget | 65-70% |

Overall average: **60-90% token reduction** on common development operations.
<!-- /rtk-instructions -->

## graphify

This project has a knowledge graph at graphify-out/ with god nodes, community structure, and cross-file relationships.

Rules:
- For codebase questions, first run `graphify query "<question>"` when graphify-out/graph.json exists. Use `graphify path "<A>" "<B>"` for relationships and `graphify explain "<concept>"` for focused concepts. These return a scoped subgraph, usually much smaller than GRAPH_REPORT.md or raw grep output.
- If graphify-out/wiki/index.md exists, use it for broad navigation instead of raw source browsing.
- Read graphify-out/GRAPH_REPORT.md only for broad architecture review or when query/path/explain do not surface enough context.
- After modifying code, run `graphify update .` to keep the graph current (AST-only, no API cost).
