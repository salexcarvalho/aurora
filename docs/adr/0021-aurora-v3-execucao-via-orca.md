# ADR 0021 — Aurora V3: execução real de planos aprovados via Orca IDE

**Status:** Aceito  
**Data:** 2026-11-14

## Contexto

A Aurora (ADR 0019, ADR 0020) já monta e submete planos a aprovação humana, mas
um plano aprovado não executava nada. O PLANO previa a V3 como "Orca como camada
de execução", em vez de construir um runner próprio: o Orca IDE já gerencia
worktrees, terminais e agentes que o usuário usa no dia a dia.

Restrições: o backend roda em container e não enxerga o Orca nem os repositórios;
o host agent (processo no host, `127.0.0.1`) é a única ponte. Projetos Corp/Cliente
(`risk: restricted`) não podem ser tocados pela Aurora.

## Decisão

Plano aprovado (`POST /plans/{id}/decision`, `approve`) com passo executável
despacha uma worktree nova no Orca e passa a ser acompanhado.

1. **Critério de passo executável** (`orca_runs.blocked_reason`): plano aprovado,
   sem fallback humano; projeto do catálogo com `path` e `default_branch`; projeto
   não restrito (risk restricted, grupo corp ou plano marcado restrito); ao menos
   um passo `analysis`/`architecture` com `squad_id`.
2. **Despacho:** o backend monta o prompt de execução e chama o host agent
   `POST /host/orca/dispatch`, protegido por token estático **e** aprovação HMAC
   `orca-dispatch` (TTL 5 min). A aprovação humana do plano é a confirmação
   (`approval_token.user_confirmed`). O host executa
   `orca-ide worktree create --agent claude --surface terminal --prompt ...` e o
   backend grava um `orca_run`. Falha do host vira run `error`; a aprovação do plano
   nunca é desfeita.
3. **Acompanhamento:** worker a cada 2 min (`AURORA_RUNS_POLL_SECONDS`) consulta
   `POST /host/orca/status` (só token estático, somente leitura) e atualiza estado,
   snapshot e PR. Estado do terminal é inferido por heurística (`orca_exec.infer_state`).
4. **Alertas** em `storage/alerts/alerts.jsonl`: `importante` para pergunta/erro,
   `info` para concluído. Dedupe por `alerted_state`; voltar a `running` zera o campo.
5. **UI:** página `/execucoes` (link a partir de Squads) e API `GET /api/aurora/runs`
   (+ `/{id}`), escopada ao solicitante do plano, permissão `squads.read`.

### Guardrails

- Só projetos de `config/projects.yaml`; `restricted` (Corp/Cliente) recusado (403).
- Branch obrigatoriamente com prefixo `aurora/`; nome ou branch duplicado em
  `worktree ps` => 409. Sempre worktree nova, nunca a pasta principal.
- Binário fixo `~/.local/bin/orca-ide` (nunca `/usr/bin/orca`, que é leitor de
  tela, nem o PATH). Subprocess com argv, sem shell.
- Conteúdo do terminal não vai para log nem para alerta (só tamanhos/estado).

### Proibido nesta fase (V5)

`terminal send`, `worktree rm`, push e merge: não há função nem endpoint. A
ferramenta de chat `executar_no_orca` só entra após o merge da V2.

## Consequências

- Execução real de ponta a ponta com humano no controle (aprovação do plano + HMAC curto).
- Nada é enviado de volta ao agente: se ele perguntar, o usuário responde no Orca.
- O estado vem de heurística da TUI do Claude Code: frágil a mudanças de versão
  (mitigado por fixtures e estado `unknown` que mantém o anterior).
- O host agent em systemd roda código de outra worktree: após o merge precisa ser
  atualizado e reiniciado para expor `/host/orca/*`.
- Rollback: `alembic downgrade 20261113_170000` remove `orca_runs`; `AURORA_RUNS_ENABLED=false` desliga o worker.
- Configuração: `AURORA_RUNS_ENABLED`, `AURORA_RUNS_POLL_SECONDS` (120), `AURORA_RUNS_MODEL` (sonnet), `AURORA_RUNS_EFFORT` (medium).

Spec: [specs/features/aurora-v3-execucao-orca.spec.md](../../specs/features/aurora-v3-execucao-orca.spec.md).
