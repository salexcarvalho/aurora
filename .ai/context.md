# Shared AI Context

## Project Summary
Personal Command Center — local personal productivity system. Sixteen domain agents participate in a budgeted daily briefing. Presentation is selected by `BRAND_PROFILE`: `aurora` (default, original codenames) or `neutral` (purely functional names). React + FastAPI + PostgreSQL + Docker.

## Important Rules
1. All LLM calls go through `backend/app/services/llm.py` only
2. All API endpoints require `require_permission()` except health and auth
3. All user inputs validated by `security_guard.py` before reaching agents
4. Never bypass auth, never expose secrets in output
5. DB schema changes require Alembic migration with downgrade()
6. Agent personas defined in `docs/reference/agents/` — don't alter without design review
7. Tests default exclude LLM calls (`pytest -m 'not llm'`)
8. Coverage needs `concurrency = ["greenlet", "thread"]` for async SQLAlchemy

## Known Constraints
- Single user / local deployment only (no multi-tenancy)
- LLM API costs incurred per briefing — cache enabled by default
- Browser/desktop automation opt-in (safety default = disabled)
- Voz = Kokoro local (principal) + edge-tts online (reserva): só se os dois falharem o TTS devolve 503 e o frontend só fala com voz natural do navegador ou fica em texto
- O vault interno usa `OBSIDIAN_VAULT_DIR`; um vault pessoal externo só é
  consultado quando `OBSIDIAN_EXTERNAL_VAULT_DIR` é configurado e nunca recebe
  escrita do Aurora.
- CI local (`scripts/ci-local.sh`, sem GitHub Actions; ver docs/ci-local.md) validates locked installs, tests, audits, migrations, builds and Docker
- Agentes agora possuem manifestos operacionais e orçamento de chamadas; a
  identidade visual/persona continua separada do contrato de execução.
- O Piper (TTS local) foi removido: só vozes neurais do edge-tts, sem extra `voice`
  nem `requirements-voice.lock`.

## Known Risks
- docker-compose hardcoded postgres creds (jarvis/jarvis) — ok for local, change for any shared env
- JWT secret empty by default — must set `AUTH_JWT_SECRET` before use
- No rate limiting on `/api/briefing` — design assumes infrequent manual use
- `async_generator` cleanup warnings in tests — known SQLAlchemy async edge case
- Perfil neutro reduz referências de terceiros, mas nome definitivo ainda exige
  busca de marca e revisão jurídica antes de publicação.

## Current Architecture
```
Browser → nginx:56173 → /api → backend:8091 → PostgreSQL:56433
                                            → multi-provider AI router
                                            → kokoro (voz local, TTS) → edge-tts (reserva, Microsoft)
```

Briefing streaming uses durable PostgreSQL events with `Last-Event-ID` replay.
`briefing_jobs.py` owns the local dispatcher, lease/heartbeat and checkpoint
recovery. `automation_runs.py` stores a sanitized idempotency ledger for the
unified operational tool endpoint.

Personal integrations use read-only Google/Microsoft OAuth with PKCE and a
separate encrypted token vault. Gmail and Microsoft Mail share normalized
AÇÃO/INFO/RUÍDO triage; Google Calendar, news, weather and daily digest are
served under `/api/integrations` and `/api/personal`. Docker publishes the
OAuth callbacks through `http://localhost:56173`; real provider credentials are
still an operator-owned `.env` concern.

Agent governance is defined by `docs/reference/configs/agent-manifests.json`.
The Chief keeps all specialists visible but caps LLM turns and uses scoped,
deterministic results for irrelevant/out-of-budget agents. Crivo is the declared
logical quality gate; validation is deterministic and adds no LLM call.

Critical voice flow uses explicit boot activation and never starts the Daily
Council or Morning Digest on its own. High-confidence local intents run first,
then a compact semantic router for ambiguity, then Aurora direct fallback.
OpenAI-compatible providers stream real deltas with first-token telemetry;
interactions have correlated stage timeouts, persistent cancellation and an
opt-in diagnostic panel. The editable glossary preserves raw transcripts and
keeps Claude Code and Google Cloud Code distinct.

Temporary squads are defined in `docs/reference/configs/squads.json` and use
their own PostgreSQL runs, steps, artifacts and events. `squad_jobs.py` owns
lease/heartbeat recovery; `squad_runtime.py` executes sequentially through the
existing agent runtime with no tool context. Human checkpoints and
`squads.read`/`squads.manage` guard progress and mutations.

Instagram Content Intelligence is a deterministic Eco domain module.
It persists a per-user research workspace, normalized manual/CSV/JSON metrics
and comparable weekly reports. It never scrapes Instagram, never executes
caption content and never calls an LLM or tool. Scoring uses medians isolated by
profile and format; missing and immature data remain explicit.

Project discovery reads the disk, not only `config/projects.yaml`. The host agent
(`repo_scan.py`, verb `POST /host/projects/scan`, R0, read-only, no file contents) lists
git repositories under `PROJECT_SCAN_ROOTS` (`group=path`, default depth 2). `project_sync.py`
upserts them into `projects` by canonical path (`discovered_source`, `disk_status`,
`last_seen_at`, `missing_scans`; worktrees go to `project_worktrees`), never deletes rows and
only marks `nao_encontrado` after `PROJECT_SYNC_MISS_THRESHOLD` complete scans. Triggers: boot,
every `PROJECT_SYNC_INTERVAL_SECONDS` (`ProjectSyncDispatcher`, `PROJECT_SYNC_ENABLED`),
`POST /api/projects/sync` and the Aurora tool `atualizar_projetos`. `project_visibility.py`
keeps `descoberto`/`nao_encontrado` projects out of briefings, squads, end-of-day and the Studio
catalog; `project_matcher.py` (pure, exact > tokens > phonetic fuzzy) resolves spoken names for
`lookup_project`; `project_listing.py` feeds `listar_projetos` (counts per group, never paths;
the Corp group is restricted and only counted); `orca_projects.py` maps Orca sessions to
database projects, including worktrees of a parent. `PROJECTS_HOME` expands `~` of the catalog
inside the container; `PROJECTS_CATALOG_FILE` overrides the voice-alias catalog file. Runbook:
`docs/runbooks/descoberta-projetos.md`; spec: `specs/features/descoberta-projetos-disco.spec.md`.

## Main Commands
```bash
docker compose up -d --build    # start everything
docker compose down              # stop
docker compose logs -f backend  # watch backend
cd backend && pytest             # run tests
cd backend && alembic upgrade head  # migrate
```

## Testing Commands
```bash
cd backend && pytest                            # all (no LLM)
cd backend && pytest -m llm                    # LLM integration (needs API key)
cd backend && pytest --cov=app --cov-report=term-missing
cd frontend && npm run test                     # vitest
```

## Deployment Notes
- Docker Compose is the only supported deployment
- Backend auto-runs migrations and seed on startup (`docker-entrypoint.sh`)
- Reports volume must be writable: `./storage/reports:/app/storage/reports`
- Troca de perfil (`aurora`/`neutral`): `BRAND_PROFILE`, novo seed e rebuild do frontend.
- A validação final de 2026-07-14 deixou db/backend/frontend saudáveis. O `.env`
  local contém apenas a configuração operacional desta instalação e permanece
  ignorado pelo Git; valores reais nunca devem ser copiados para documentação.
- VS Code, Claude Code e Google Cloud Code permanecem termos distintos no
  glossário de voz. A abertura recebe apenas ID opaco de projeto,
  revalida `DESKTOP_ALLOWED_ROOTS` no host e exige confirmação no Cockpit.
- O host agent está supervisionado por `systemd --user` e usa PATH controlado;
  não herda chaves de IA, JWT ou banco. A instalação atual detectou VS Code,
  PowerShell, CMD, Windows Terminal, WSL, Codex e Claude.
- Os conceitos compatíveis do Squads100 vivem em três squads temporários; a
  matriz completa de adoção está em
  `docs/reference/agent-architecture-review.md`.
- Microsoft Agenda usa `Calendars.Read` e o mesmo cache normalizado da Agenda
  Google; contas existentes precisam de novo consentimento para ganhar o escopo.
- O STT local progressivo usa `faster-whisper` opcional e mantém Web Speech como
  fallback. O modelo fica no volume `storage/whisper`.
- O modo imersivo contém os seis cards do Cockpit e um núcleo de voz reativo
  compartilhado entre boot, escuta, processamento e fala.
- Auditoria Python e SBOM CycloneDX por perfil são executados por
  `scripts/python-supply-chain.sh`.
- O Analista de Instagram usa coleta guiada de métricas reais, referências com
  fonte/data e relatórios semanais versionados sob `/api/instagram`.
- A camada visual progressiva vive em `frontend/public/design-layer.css`, é
  carregada por último e controla tokens, composição bento e efeitos da FACE.
- FACE abre pela topbar, tecla `F` ou `?face=1` e fecha com `Esc`; seus efeitos
  usam transform/opacidade e respeitam a preferência de movimento reduzido.
- O perfil local `aurora` mantém o orquestrador visível como Aurora e os
  especialistas com nomes funcionais; publicação continua exigindo `neutral`.
- A voz principal é o Kokoro local (`pf_dora`, serviço `kokoro` do compose) e o
  edge-tts `pt-BR-ThalitaMultilingualNeural` é a reserva (`AURORA_TTS_ENGINE` inverte);
  o roteador é `tts_engine`. Os demais agentes têm perfil próprio em
  `tts_edge.AGENT_PROFILES` (mapeado para `pf_dora`/`pm_alex` no Kokoro), com cache LRU por motor.
- O STT local usa piso de ruído adaptativo, snapshot já baixado, VAD com margem
  de fala e contexto fonético repassado pelo Compose; descarta áudio parcial
  durante TTS/cancelamento e rejeita hesitações isoladas antes do roteamento.
- A ativação por duas palmas é opt-in e processa apenas pico/RMS no navegador.
  Ela arma somente com STT/TTS inativos, não grava nem persiste áudio e libera o
  stream quando o canal de voz assume o microfone.
- A tela inicial autenticada é `/cockpit/immersive`; `/` redireciona para essa
  rota. O Cockpit completo continua disponível em `/cockpit`.
- A ativação por clique ou espaço produz apenas a saudação curta; Conselho e
  Digest exigem ordem explícita. Respostas usam streaming real, cancelamento
  persistente e telemetria opt-in por estágio.

## Do Not Change Without Review
- `backend/app/services/auth.py` — JWT + RBAC core
- `backend/app/services/security_guard.py` — input validation
- `backend/app/services/chief_agent.py` — briefing orchestration
- `backend/app/services/llm.py` — LLM routing + cache
- `backend/migrations/` — always use alembic, never raw SQL
- `docker-compose.yml` — port changes affect all tooling

## Last Updated
2026-11-18