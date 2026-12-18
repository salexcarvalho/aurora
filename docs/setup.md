# Setup Guide

Local development setup for Aurora.

## Prerequisites

- Docker Desktop (or Docker Engine + Compose plugin)
- Python 3.12 (for local backend dev without Docker)
- Node.js 20+ (for local frontend dev without Docker)
- Git

## Quick Start (Docker)

```bash
# 1. Clone
git clone <repo> aurora && cd aurora

# 2. Copy env file
cp .env.example .env
# Edit .env — at minimum set:
#   AUTH_JWT_SECRET=<long-random-string>
#   BRAND_PROFILE=neutral
#   OPENROUTER_API_KEY=<your-key>  (or leave blank for degraded mode)

# 3. Start all services
docker compose up -d

# 4. Verify
curl http://localhost:8091/api/health
# → {"status":"ok"}
curl -I http://localhost:56173
# → HTTP/1.1 200 OK
```

## Local Backend Dev (no Docker)

```bash
cd backend
python3 -m venv .venv && . .venv/bin/activate
pip install --require-hashes -r requirements-dev.lock
pip install --no-deps -e .
cp ../.env.example ../.env  # edit as above

# Start dev server
uvicorn app.main:app --reload --port 8091

# Run migrations
alembic upgrade head

# Seed data
python -m app.seed.seed
```

## Local Frontend Dev (no Docker)

```bash
cd frontend
npm ci

# Start dev server (proxies API to localhost:8091)
npm run dev
# → http://localhost:5173
```

## Environment Variables

See `.env.example` for all variables. Required ones:

| Variable | Description | Default |
|----------|-------------|---------|
| `AUTH_JWT_SECRET` | JWT signing secret | **required in production** |
| `BRAND_PROFILE` | `aurora` (original codenames) or `neutral` (purely functional names) | `aurora` in code |
| `LOG_FORMAT` | Structured `json` or developer-friendly `text` | `text` |
| `DATABASE_URL` | PostgreSQL connection | `postgresql+asyncpg://jarvis:jarvis@db/jarvis` |
| `OPENROUTER_API_KEY` | LLM API key | empty (degraded mode) |
| `OPENAI_API_KEY` | OpenAI Platform API key | empty |
| `NVIDIA_API_KEY` | NVIDIA API Catalog/NIM key | empty |
| `LLM_FALLBACK_PROVIDERS` | Ordered provider fallback list | empty |
| `AI_CREDENTIAL_MASTER_KEY` | Encrypts provider keys saved through the UI | empty |
| `COMPATIBLE_ALLOWED_HOSTS` | Allowlist for generic OpenAI-compatible endpoints | local hosts |
| `FRONTEND_ORIGIN` | CORS allowed origin | `http://localhost:56173` |
| `BRIEFING_LEASE_SECONDS` | Lease renewed while a briefing runs | `45` |
| `BRIEFING_DISPATCH_INTERVAL_SECONDS` | Recovery scan interval | `2` |
| `INSTALL_LOCAL_STT` | Include optional faster-whisper dependencies | `false` |
| `LOCAL_STT_ENABLED` | Prefer local progressive STT over browser recognition | `false` |
| `AURORA_TTS_ENGINE` | Primary TTS engine: `kokoro` (local) or `edge`; the other is the automatic fallback | `kokoro` |
| `AURORA_TTS_KOKORO_URL` | Kokoro-FastAPI server (compose service `kokoro`) | `http://kokoro:8880` |
| `AURORA_TTS_KOKORO_VOICE` | Kokoro pt-BR voice for Aurora (`pf_dora`, `pm_alex`, `pm_santa`) | `pf_dora` |
| `AURORA_TTS_KOKORO_TIMEOUT_SECONDS` | Ceiling for the Kokoro timeout (real timeout scales with text length: 2 s + 0.15 s/char) before falling back | `20` |
| `AURORA_TTS_VOICE` | Neural edge-tts voice for Aurora (fallback; must end in `Neural`) | `pt-BR-ThalitaMultilingualNeural` |
| `AURORA_TTS_TIMEOUT_SECONDS` | Per-phrase edge-tts time budget (includes quick connection retries) | `18` |
| `AURORA_TTS_CACHE_MAX_ENTRIES` | In-memory audio cache for repeated phrases | `64` |
| `LOCAL_STT_INITIAL_PROMPT` | Short pt-BR glossary for names used in this installation | project glossary |
| `LOCAL_STT_BEAM_SIZE` | Accuracy/latency trade-off for local Whisper | `2` |
| `LOCAL_STT_VAD_MIN_SILENCE_MS` | Server-side silence boundary | `500` |
| `LOCAL_STT_VAD_SPEECH_PAD_MS` | Speech padding to avoid clipped words | `250` |

## Ports

| Service | Port | URL |
|---------|------|-----|
| Backend API | 8091 | `http://localhost:8091/api/` |
| Frontend | 56173 | `http://localhost:56173` |
| PostgreSQL | 56433 | `localhost:56433` (internal: `db:5432`) |

## First Login

Set `AUTH_BOOTSTRAP_EMAIL` and `AUTH_BOOTSTRAP_PASSWORD` before the first start.
The bootstrap creates the owner only when the user table is empty; no default
password is embedded in the seed.

## Troubleshooting

See `docs/troubleshooting.md`.
