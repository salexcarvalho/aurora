# Aurora V3 — Execução real via Orca IDE

Status: implementado (backend + frontend), em PR. Ver [ADR 0021](../../docs/adr/0021-aurora-v3-execucao-via-orca.md).

## Objetivo
Plano aprovado com passo executável vira uma worktree nova no Orca, com agente Claude rodando o prompt de execução; a Aurora acompanha o estado e avisa pelo sino quando houver pergunta, erro ou conclusão.

## Configuração (env)
`AURORA_RUNS_ENABLED=true`, `AURORA_RUNS_POLL_SECONDS=120`, `AURORA_RUNS_MODEL=sonnet`, `AURORA_RUNS_EFFORT=medium` (`backend/app/config.py`, `.env.example`).

## Fluxo
1. `POST /api/aurora/plans/{id}/decision` com `approve`.
2. Critério de passo executável: projeto do catálogo com `path` e `default_branch`, não restricted, ao menos um passo `analysis`/`architecture` com `squad`. Senão, nada é despachado.
3. Backend monta o prompt de execução e chama o host agent `POST /host/orca/dispatch` (token estático + aprovação HMAC `orca-dispatch`, 5 min).
4. Host: `orca-ide worktree create --repo path:<repo> --name <n> --base-branch <b> --branch aurora/... --agent claude --model <m> --effort <e> --surface terminal --prompt <texto> --json`.
5. Backend grava `orca_run` (`dispatched`).
6. Worker a cada `AURORA_RUNS_POLL_SECONDS`: `POST /host/orca/status` (só token estático) para runs ativos.
7. Transição de estado grava alerta em `storage/alerts/alerts.jsonl`.
8. Página `/execucoes` (link a partir de Squads) lista os runs.

## Contrato
### Host — `POST /host/orca/dispatch`
Body: `{repo_path, name, base_branch, branch, prompt, model, effort}`. 200: `{ok, worktree_path, branch, name, terminal_handle|null}`.
Erros: 400 validação, 403 restricted/fora do catálogo, 409 nome/branch duplicado, 502 falha do CLI, 503 Orca indisponível.

### Host — `POST /host/orca/status`
Body: `{worktree_path}`. 200: `{worktree_path, branch, base_branch, ahead, dirty_count, dirty_files (máx 20), tail (~30 linhas), state, agent_state, terminal_handle, pr_url, checked_at}`.
`state`: `running | idle_done | asking | error | unknown`. 404 se a worktree não existir.

### Backend — `GET /api/aurora/runs`, `GET /api/aurora/runs/{id}` (permissão `squads.read`)
`RunOut = {id, plan_id, project_id, project_name, worktree_path, branch, state, last_snapshot: {tail, ahead, dirty_count, checked_at, agent_state}|null, pr_url, created_at, finished_at}`. Lista: `{"items": [...]}`, mais recentes primeiro. Runs escopados ao solicitante do plano.

### Estados do run
`dispatched` (Despachado), `running` (Rodando), `asking` (Perguntando), `done` (Concluído), `error` (Erro). Mapa do host: running→running, idle_done→done, asking→asking, error→error, unknown→mantém. `done` e `error` são terminais.

## Persistência
Tabela `orca_runs` (migration `20261114_110000_orca_runs`, down `20261113_170000`): `id, plan_id (FK), project_id, worktree_path, branch, state, last_snapshot (JSON), pr_url, alerted_state, created_at, finished_at`.

## Alertas
`importante` para `asking`/`error`, `info` para `done`. Dedupe por `alerted_state`; voltar a `running` zera o campo (asking → running → asking alerta de novo). Erro do host no polling é só log. Corpo do alerta nunca contém conteúdo do terminal.

## Guardrails
- Só projetos de `config/projects.yaml`; restricted (Corp/Cliente) recusado.
- Branch com prefixo `aurora/`; nome/branch duplicado => 409.
- Binário `~/.local/bin/orca-ide` (nunca `/usr/bin/orca`); argv sem shell.
- Conteúdo do terminal fora de log e de alerta.
- PROIBIDO nesta fase: `terminal send`, `worktree rm`, push, merge.

## Testes
`backend/tests/test_orca_host.py`, `backend/tests/test_orca_runs.py` (sem Orca real; fixtures neutras em `backend/tests/fixtures/orca/`, só a estrutura da TUI), `frontend/src/pages/Execucoes.test.tsx`.

## Limitações
- Host agent em systemd roda o código de outra worktree: atualizar e reiniciar após o merge para ter `/host/orca/*`.
- Estado do terminal inferido por heurística da TUI do Claude Code (frágil a mudanças de versão).
- Fica para V5: enviar resposta ao terminal, remover worktree, push/merge. Ferramenta de chat `executar_no_orca` entra após o merge da V2.
