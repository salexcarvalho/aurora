# Sincronizar a agenda sob demanda (Aurora + Hermes) Spec

**Status:** Approved (decisões do usuário, 2026-11-15)
**Created:** 2026-11-15
**Agent roles:** backend-agent, host-agent, qa-agent, security-agent
**Related ADR:** [docs/adr/0026-agentes-locais-por-aplicativo-no-host-agent.md](../../docs/adr/0026-agentes-locais-por-aplicativo-no-host-agent.md)

## Objective

"Aurora, sincroniza a agenda": a Aurora dispara o coletor de agenda que o Hermes já roda no host, espera terminar, recarrega o snapshot no Aurora e responde com a agenda fresca, sem o usuário esperar o ciclo do cron.

## Decisões fechadas

- Executa direto, risco R1, sem confirmação (D1).
- A entrega no Telegram do Hermes continua como está; nenhum job do Hermes é alterado (D2).
- O coletor é o job existente `e70bf027cefe` (07h). Disparo = `hermes cron run <job>`, que só agenda a execução para o próximo tick do gateway; o CLI volta na hora.

## Arquitetura

1. Backend (container) não alcança o Hermes nem escreve em `storage/agenda` (montado read-only). O disparo roda no host pelo host agent: agente local `hermes`, verbo `agenda.sync` (manifesto `docs/reference/configs/local-agents.json`).
2. Executor `backend/app/host_local/executors/hermes.py`: argv fixo (sem shell), job id constante (nunca vem de entrada), confere que o gateway está de pé (`hermes cron status`), dispara, acompanha `executions.db` do perfil (SQLite somente leitura) e o `captured_at` de `storage/agenda/latest.json` até 150 s.
3. Ferramenta Aurora `sincronizar_agenda` (R1): chama o verbo pelo `local_agents.run_action`, relê o snapshot (`agenda_sync.sync_once`) e devolve a agenda de hoje + `captured_at`.

## Requisitos

- RF-1: sucesso só com evidência. `ok` exige job `completed` E `captured_at` maior que o de antes do disparo. Job concluído sem `captured_at` novo = `unverified`.
- RF-2: motivos honestos: flag desligada, host agent fora, gateway parado, job `failed` (provável sessão do Outlook expirada: login no Outlook no perfil Hermes `salex`), timeout, já em andamento.
- RF-3: um sync por vez (lock) e cooldown de 2 min após sucesso; dentro dele devolve o resultado recente em vez de disparar de novo.
- RF-4: Desligado por padrão: `LOCAL_AGENTS_ENABLED` + `LOCAL_AGENT_HERMES_ENABLED`. Caminhos via `HERMES_BIN` e `HERMES_PROFILE_DIR`.
- RF-5: nenhum segredo, saída do Hermes ou conteúdo de agenda em log.

## Fora de escopo

Alterar jobs/Telegram do Hermes; fluxo de login do Outlook; rota de voz do front (ver relatório: `voiceIntents.ts` `REFRESH_CARD_PATTERN` só recarrega o card).

## Testes

Executor (sucesso, job failed, timeout, unverified, lock/cooldown, gateway parado, binário ausente), manifesto/dispatch, ferramenta (caminhos de erro do host e sucesso com recarga).
