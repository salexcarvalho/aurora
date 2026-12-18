# Glossary

## Aurora
Just A Rather Very Intelligent System. The chief AI orchestrator agent. Coordinates all 16 specialist agents and consolidates the daily briefing.

## Briefing
Daily morning session where all 16 agents analyze relevant data and produce insights. Output: top 3 priorities + full report.

## Agent Runtime
`backend/app/services/agent_runtime.py`. The engine that executes one LLM call per agent, with retry logic and timeout.

## Chief Agent
`backend/app/services/chief_agent.py`. Orchestrates parallel agent execution and runs Aurora consolidation after all agents finish.

## Memory Conclave
`backend/app/services/memory_conclave.py`. Shared inter-agent memory store. Allows agents to read each other's findings during briefing.

## LLM Gateway
`backend/app/services/llm.py`. Routes LLM calls to OpenRouter or Anthropic based on `LLM_PROVIDER` env var. Applies in-memory response cache.

## Security Guard
`backend/app/services/security_guard.py`. Validates all user inputs before they reach agent or LLM logic. Guards against prompt injection.

## Prompt Builder
`backend/app/services/prompt_builder.py`. Assembles context (projects, tasks, memories, goals) for each agent's LLM prompt.

## Agent Identity
`backend/app/services/agent_identity.py`. Defines each agent's persona: name, codename, role, tone, capabilities.

## Agent Registry
`backend/app/services/agent_registry.py`. Runtime registry of all 16 agents with their config (model overrides, guardrails, capabilities).

## SSE
Server-Sent Events. Used for streaming briefing progress to frontend in real-time.

## RBAC
Role-Based Access Control. Implemented via `require_permission("scope")` FastAPI dependency.

## edge-tts
edge-tts — Microsoft neural text-to-speech (online). Each Avenger agent has its own voice profile (voice + rate/pitch).

## OpenRouter
LLM API aggregator. Default LLM provider. Supports many models (GPT-5, Claude, etc.) via unified API.

## Obsidian KB
Optional integration with Obsidian vault. Aurora can read/write knowledge notes. Configured via `OBSIDIAN_ENABLED`.

## Browser Automation
Optional Playwright-based automation. Allows agents to interact with browser. Disabled by default — requires `BROWSER_AUTOMATION_ENABLED=true`.

## Desktop Automation
Optional native desktop automation. Disabled by default — requires `DESKTOP_AUTOMATION_ENABLED=true`.

## Degraded Mode
When no LLM API key is configured. System responds with template-based responses instead of real LLM output.

## Storage Volume
`storage/` directory mounted as Docker volume. Contains `reports/` (markdown files), `obsidian/` (knowledge vault).

## Aurora Agents
The 16 themed specialists: Aurora, Bússola, Atlas, Pilar, Crivo, Farol, Eco, Cume, Alicerce, Sentinela, Vigia, Acervo, Lume, Sonda, Órbita, Engrenagem.

## Bootstrap
Process run at startup: `ensure_roles_and_permissions()` + `bootstrap_from_env()` create owner user and RBAC setup from env vars.

## ADR
Architecture Decision Record. Documents key technical decisions. Stored in `docs/adr/`.

## Seed
`backend/app/seed/seed.py`. Populates DB with 16 agents, sample projects and tasks on first run.
