# ADR 0004 — Briefing ao vivo via Server-Sent Events (SSE)

- **Status:** Aceito; persistência e retomada atualizadas pelo ADR 0008
- **Data:** 2026-06-10
- **Decisores:** Usuário

## Contexto

A `docs/reference/UI_CONCEPT.md` pede uma **timeline animada** onde os agentes entram em sequência (estados `running → agent-speaking → completed`). Com LLM real (ADR 0003), cada agente leva alguns segundos; esperar todos para então renderizar destruiria a experiência de "sala de comando".

## Decisão

O briefing é disparado e consumido em dois passos:

1. `POST /api/briefing/run` cria o registro `briefing` em `queued`; o dispatcher
   durável adquire um lease e inicia a orquestração.
2. O frontend abre **`GET /api/briefing/{id}/stream`** (SSE). Cada evento é
   persistido com sequência antes da emissão ao cliente.
3. Reconexões enviam `Last-Event-ID` e recebem apenas eventos posteriores.

Há também `GET /api/briefing/{id}` (snapshot/polling) como fallback se o SSE cair.

## Consequências

- A timeline anima em tempo real (Framer Motion) conforme os eventos chegam.
- Estado do briefing é persistido a cada mensagem — recarregar a página reconstrói o estado via snapshot.
- Reinício do backend retoma leases vencidos e pula agentes já concluídos.
- SSE é unidirecional e simples (vs. WebSocket); suficiente porque o cliente só consome.

## Alternativas consideradas

- **WebSocket:** rejeitado — complexidade desnecessária; não há comunicação cliente→servidor durante o stream.
- **Polling puro:** rejeitado para a experiência ao vivo, mas mantido como fallback.
- **Resposta única (bloqueante):** rejeitado — ruim com latência de 16 chamadas LLM.
