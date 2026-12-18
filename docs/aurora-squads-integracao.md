# Aurora — squads animados (prévia experimental)

Protótipo visual isolado em `frontend/src/features/aurora-squads/`, acessível em `/experimental/squads` (autenticado, dentro do mesmo `RequireAuth` das demais rotas). Usa só dados fictícios, não chama o backend e não executa tarefas. Não há item no menu lateral: a rota é experimental e não faz parte do fluxo principal; o cockpit (`/cockpit`) e a rota padrão (`/cockpit/immersive`) ficam intactos.

## Estrutura
- `types.ts`: modelo (`Squad`, `SquadAgent`, `Handoff`, `Activity`, `Artifact`), `SquadEvent` (union tipado) e `SquadEventSource` (`subscribe`/`close`).
- `reducer.ts`: `applySquadEvent(state, event)`, puro; evento para squad inexistente devolve o mesmo estado.
- `eventSources.ts`: `MockSquadEventSource` (determinística; `emitNext`/`emitAll`, `play` opcional com timer) e stubs `createSseEventSource`/`createWebSocketEventSource`, que não abrem conexão e lançam "não implementado".
- `components/`: `SquadCard`, `AgentStatus`, `ActivityTimeline`, `ArtifactsPanel`, `SquadAvatar` (SVG próprio, respeita `prefers-reduced-motion`).
- `statusMeta.ts`: rótulo PT-BR, ícone e estilo por estado. O estado sempre aparece como texto, nunca só por cor.

## Estados
`idle` (parado), `analyzing` (analisando), `executing` (executando), `awaiting_approval` (aguardando aprovação), `done` (concluído), `failed` (falha). O squad mostra o estado mais urgente: falha > aguardando aprovação > executando > analisando; todos concluídos = concluído; senão parado.

## Trocar o mock por SSE ou WebSocket
1. Implementar `createSseEventSource(url)`: abrir `EventSource` no endpoint do backend (sse-starlette, mesmo padrão do briefing), converter cada mensagem em `SquadEvent` validando o `type` e o formato, e devolver `{ subscribe, close }` (`close` chama `EventSource.close()`).
2. Para WebSocket, mesma ideia com `WebSocket`, incluindo política de reconexão.
3. Em `AuroraSquadsPage`, trocar `new MockSquadEventSource(...)` pela fonte real; o reducer e os componentes não mudam.

## Mapeamento para o núcleo de orquestração
- `briefing.py` dispara a execução: abre/fecha o ciclo de um squad (`squad_added`).
- `chief_agent.py` consolida e distribui: gera `handoff_recorded` e `artifact_added` (consolidação das prioridades).
- `agent_runtime.py` (agentes em paralelo, tentativas): `agent_status_changed` por tentativa/resultado (falha após `AGENT_RUNTIME_MAX_ATTEMPTS` = `failed`) e `activity_logged`.
- `awaiting_approval` não tem equivalente hoje: depende de definir um passo de aprovação humana.

## Auth/RBAC
O endpoint de eventos deve ficar atrás de `require_permission()` (JWT; `EventSource` não envia header `Authorization`, então usar o cookie HTTP-only ou um token de curta duração). Eventos não podem expor conteúdo sensível (só ids, estados e nomes de artefatos); validar entrada com `security_guard.py`.

## O que falta
Contrato de eventos no backend (schema versionado), endpoint SSE autenticado e permissão RBAC dedicada, reconexão e retomada (`Last-Event-ID`), passo de aprovação humana, persistência do histórico, ação real nos botões (hoje só simulação) e decisão de promover ou remover a rota experimental.
