# ADR 0001 — Backend em Python (FastAPI)

- **Status:** Aceito
- **Data:** 2026-06-10
- **Decisores:** Usuário

## Contexto

O pacote de especificação original (`docs/reference/IMPLEMENTATION_PLAN.md`, `CLAUDE_CODE_MASTER_PROMPT.md`) sugeria backend em **Node.js (Fastify/Express)**. O usuário definiu explicitamente **Python** como linguagem de backend, mantendo **React** no frontend.

## Decisão

O backend será escrito em **Python 3.12 com FastAPI** (Uvicorn como ASGI server, Pydantic v2 para schemas).

Motivos:

- Alinhamento com o ecossistema de IA/agentes (SDK Anthropic em Python é first-class).
- FastAPI dá tipagem, validação (Pydantic) e suporte nativo a `async` — essencial para chamadas concorrentes ao LLM e Server-Sent Events.
- Suporte simples a SSE para a timeline ao vivo do briefing.

## Consequências

- Desvio consciente da spec original (que dizia Node). Os contratos de API (`docs/specs/02-api-contracts.md`) permanecem os mesmos; apenas a implementação muda de runtime.
- Frontend e backend são processos separados; CORS configurado no FastAPI.
- Stack de testes: `pytest` + `pytest-asyncio` + `httpx`.

## Alternativas consideradas

- **Node.js (original):** rejeitado por preferência do usuário e por integração de IA menos central.
- **Django:** descartado — peso desnecessário para uma API local de uso pessoal.
