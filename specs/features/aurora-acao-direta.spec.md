# Aurora — Ação direta e delegação por capacidade

Status: implementado (backend + voz). Base: ADR 0018 (roteamento híbrido) — sem novo registro nem mudança de contrato.

## Problema
"Abre o navegador" foi delegado a um especialista de arquitetura/código, que não tem como abrir nada. Causa:
- `frontend/src/lib/voiceIntents.ts` só reconhecia "abre/abrir/acessa..."; "inicia/liga/lança/executa o navegador" caíam em `none` e iam como conversa livre ao backend (`Hud.tsx` `case "none"` -> `startBriefing`).
- `backend/app/services/chief_agent.py` (`plan` -> `semantic_router.classify` e `select_agents` -> `route_by_capability`/`semantic_fallback`) escolhia o especialista por palavra-chave/LLM sem verificar se ele tem ferramenta que execute a ação (`youtube` ia para o Eco; sem match, o LLM escolhia qualquer um).

## Política de 3 níveis
1. **Ação direta** — comando simples com ferramenta própria da Aurora (abrir navegador/site/app, ler tela, perguntas gerais, agenda/lembretes): ela executa via tool/intent, sem handoff. Abertura de app/site = allowlist `/api/automations/apps/open`; navegador visível = host agent; `browser.act` é headless e só quando o usuário pede automação.
2. **Delegação por capacidade** — só quando a tarefa pede especialidade. O especialista precisa cobrir a ação: o requisito do comando (`direct_action.required_capability`, ex.: `host_open`) é comparado ao `DomainTool.side_effect` das ferramentas do agente (`direct_action.can_execute`). Sem executor, a Aurora responde ela mesma (`chief_direct`) ou diz com honestidade que não consegue — nunca delega a quem não tem a ferramenta. Roteador semântico (LLM) não roda para ação direta e seu resultado é validado por capacidade.
3. **Pedido explícito** ("aciona o agente X", "pede pro X") — sempre respeitado (`explicit_mention`/`target_agent_id`), antes de qualquer regra acima.

## Implementação
- `backend/app/services/direct_action.py` (novo, determinístico, sem LLM): verbo de abrir/iniciar + alvo (navegador, site, URL, app conhecido); verbo de análise ("revisa", "analisa"...) anula.
- `chief_agent.py`: `select_agents` filtra `capability_match` e `semantic_fallback` por `direct_action`; `plan` pula o roteador semântico em ação direta.
- `voiceIntents.ts`: `APP_LAUNCH_PATTERN` (inicia/liga/lança/executa) -> `openApp`.

## Critérios de aceite (testados)
- "abre o navegador", "abre o youtube", "abre o vscode" -> ação direta (frontend: openApp/openUrl; backend: `chief_direct`, sem semântico).
- "revisa a arquitetura do projeto X" -> Pilar (`capability_match`).
- Handoff a agente sem a ferramenta exigida -> bloqueado/redirecionado à Aurora; com `side_effect` declarado -> permitido.
- "aciona o agente pilar ..." -> respeitado.

Testes: `backend/tests/test_direct_action.py`, `frontend/src/lib/voiceIntents.test.ts`.

## Fora de escopo
Novo registro de capacidades por LLM, mudança do contrato de handoff, `aurora_chat` (já não delega). Apps além de `vscode`/`browser` exigem ampliar a allowlist; hoje "abre o spotify" é respondido pela Aurora sem delegar.
