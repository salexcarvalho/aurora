# Spec: Voz unificada na Aurora (frontend)

## Objetivo

Toda conversa por voz/texto do HUD passa pela Aurora (chat V2 com agenda, tarefas, memórias e
ferramentas). Ações locais (abrir navegador/app/URL, tarefas, navegação) executam no despachante do
frontend antes de qualquer chamada ao LLM. Aurora fica só com briefing e conselho diário.

## Requisitos

1. Painel/pill e microfone da Aurora: `classifyVoiceCommand` roda primeiro. Ação local executa e responde
   na hora, sem `auroraChat.send`. Só `none`/`briefing` vão ao chat (`routesPanelToAurora`).
2. Voz global: `none` e conversa com o Aurora (`briefing` com `flavor: "chat"` sem especialista) usam o
   chat da Aurora (`routesVoiceToAurora`, canal `voz`). Conselho/briefing explícito e chamada direta a
   especialista seguem no `startBriefing`.
3. Agenda: `calendar_today`/`calendar_week` só casam sem referência a outra data (`mentionsOtherDate`:
   dia da semana, amanhã, dd/mm, "dia N", "N de mês", semana que vem). Pedido datado cai na Aurora, cujo
   backend resolve a data e injeta a agenda. "Agenda de hoje" continua local.
4. Timeout: `useAuroraChat.send` usa `AbortController` (35 s, `AURORA_CHAT_TIMEOUT_MS`). Ao estourar, a
   requisição é abortada, a Aurora mostra e fala "Demorei demais, tente de novo." e `pending` volta a
   `false` (esfera sai de "thinking").

## Arquivos

- `frontend/src/lib/auroraRouting.ts` — regras de roteamento (funções puras).
- `frontend/src/lib/voiceIntents.ts` — guarda de data na agenda.
- `frontend/src/lib/useAuroraChat.ts`, `auroraApi.ts` — timeout/abort (`chat(body, signal?)`).
- `frontend/src/pages/Hud.tsx` — `routeAuroraInput` (painel/pill), `sendToAurora` (voz global).

## Testes

- `voiceIntents.test.ts`: agenda datada vs. hoje; roteamento painel/voz.
- `useAuroraChat.test.tsx`: timeout aborta e libera estado; resposta no prazo não dispara timeout.
- `Hud.test.tsx`: ação local no painel/mic não chama `send`; voz global não-local chama a Aurora e não o
  briefing; "agenda de segunda" vai à Aurora; "agenda de hoje" fica local; conselho segue no Aurora.

## Decisão

**Contexto.** O painel/mic da Aurora enviava tudo ao LLM, sem executar ações locais ("abrir o navegador"
só era confirmado em texto). A voz global caía em briefing modo chat com o Aurora para qualquer frase sem
padrão. A agenda local tratava como "hoje" pedidos de outras datas, e o `send` não tinha limite de tempo
(UI presa em "pensando").

**Decisão.** (a) Ação local primeiro, LLM depois, nos dois caminhos; (b) conversa livre por voz vai para a
Aurora só briefing/conselho e chamada explícita a especialista; (c) a agenda local atende só
"hoje", datas vão para a Aurora; (d) timeout de 35 s com abort e mensagem curta falada. Ações no host
continuam executadas pelo frontend (sem nova ferramenta host no backend).

**Consequências.** Frases sem padrão local deixam de acionar o Aurora e passam a custar uma rodada do chat
da Aurora (com ferramentas). Chamar um especialista pelo nome, ou pedir briefing/conselho, mantém o fluxo
anterior. Pedidos de agenda com data dependem do backend da Aurora para resolver a data. Falha por
timeout não gera banner de erro: vira uma mensagem curta da Aurora, falada.
