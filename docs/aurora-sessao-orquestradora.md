# Sessão orquestradora Aurora (Opus): registrar, despachar pacotes, retomar

Sessão persistente em que o **Opus orquestra** e **Sonnet/Haiku executam** tarefas. O backend **só registra**: tarefas,
pacotes de despacho, decisões humanas, handoffs e artefatos. **`dispatch` não executa nada.** A execução real é um passo
separado e opt-in (ver [Execução](#execução-no-orca-opt-in-r2)), que reusa o caminho Orca do Chat→Orca. Decisão e justificativas: [ADR 0024](adr/0024-sessao-orquestradora-opus.md). Código:
`app/services/aurora_session.py`, `app/services/aurora_session_exec.py`, `app/routers/aurora_session.py`,
`app/schemas/aurora_session.py`.

## Política de modelos

| Papel | Modelo | Regra |
|---|---|---|
| Orquestrador | `claude-opus-5-5` | Fixo na sessão. Nunca executor (422 `opus_not_executor`). |
| Executor padrão | `claude-sonnet-5-5` | Usado quando `executor_model` é omitido. |
| Mecânico | `claude-haiku-5-5` | Só com `risk=low`, `mechanical=true` e sem `sensitive_actions` (senão 422 `haiku_restricted`). |

Outro id: 422 `unknown_executor`. A única chamada de modelo é a sugestão do `resume` (Opus pelo CLI `claude`, assinatura;
sem chave de API).

## Tabelas (migração `20261114_180000_aurora_session`, 7 tabelas novas)

| Tabela | Conteúdo |
|---|---|
| `aurora_sessions` | `title`, `project_id`, `orchestrator_model`, `status` (`active`/`paused`/`closed`), `owner_user_id`, timestamps. |
| `aurora_session_contexts` | `kind` (`goal`/`fact`/`constraint`/`note`), `content`, `active` (desativar não apaga). |
| `aurora_session_decisions` | `title`, `rationale`, `alternatives[]`, `status` (`proposed`/`accepted`/`rejected`/`superseded`). |
| `aurora_session_tasks` | contrato da tarefa (campos do pacote abaixo), `executor_model`, `risk`, `mechanical`, `sensitive_actions[]`, `status`. |
| `aurora_session_artifacts` | `task_id?`, `kind` (`commit`/`file`/`pr_draft`/`report`/`link`), `label`, `uri` (texto livre). |
| `aurora_session_handoffs` | `task_id`, `from_role`, `to_role`, `summary`, `artifacts[]` (cópia), `next_steps[]`. |
| `aurora_session_events` | Trilha **append-only** (ORM + triggers Postgres da migração `20261114_200000_events_append`: `UPDATE`/`DELETE`/`TRUNCATE` falham no banco): `id` incremental, `type`, `payload`, `actor` (id do usuário), `created_at`. |

Todas apontam para `aurora_sessions` com `ON DELETE CASCADE`. Isolamento: cada usuário só vê as próprias sessões (404 nas demais).
Rollback: `alembic downgrade -1`.

## Máquina de estados da tarefa

```
criação ──(sem ação sensível)──────────────► ready ──dispatch──► in_progress ──handoff──► handed_off
   │                                           ▲                      │                       │
   └─(push|merge|deploy|delete|open_pr|        │ decision=approved    ├─ complete: failed|blocked   ├─ complete: done|failed
      external)──► pending_approval ───────────┘                      ▼                       ▼
                         │ decision=rejected                      failed | blocked        done | failed
                         ▼
                      blocked
```

| De | Ação | Para | Outras origens |
|---|---|---|---|
| (nova) | `POST /sessions/{id}/tasks` | `ready` ou `pending_approval` | Não existe estado `draft`: a tarefa nasce já `ready` ou `pending_approval`. |
| `pending_approval` | `decision` `approved` / `rejected` | `ready` / `blocked` | Decisão fora de `pending_approval`: 409. |
| `ready` | `dispatch` | `in_progress` | Qualquer outro estado: 409. |
| `in_progress` | `handoff` | `handed_off` | Qualquer outro estado: 409. |
| `handed_off` | `complete` `done` / `failed` | `done` / `failed` | `blocked` aqui: 409. |
| `in_progress` | `complete` `failed` / `blocked` | `failed` / `blocked` | `done` aqui: 409 (precisa de handoff antes). |

`done`, `failed` e `blocked` são terminais. Em sessão `closed`, toda mutação responde 409.

## Pacote de despacho (resposta de `dispatch`)

| Campo | Origem / valor |
|---|---|
| `task_id`, `session_id` | ids |
| `orchestrator_model` | `claude-opus-5-5` |
| `executor_model` | modelo validado da tarefa |
| `objective`, `minimal_context` | da tarefa |
| `limits[]`, `acceptance_criteria[]` | da tarefa (critério: mínimo 1) |
| `worktree` | caminho informado (sem `..` nem byte nulo) ou `null` |
| `risk`, `sensitive_actions[]` | da tarefa |
| `approval` | `approved` se a tarefa tinha ação sensível; `not_required` caso contrário |
| `forbidden_actions[]` | `push`, `merge`, `deploy`, `delete` |
| `rules[]` | 4 regras fixas: só worktree/limites; sem push/merge/deploy/exclusão; sensível só com aprovação registrada; devolver handoff |
| `executes_automatically` | sempre `false` |
| `packet_hash` | sha256 do JSON canônico dos demais campos; o mesmo hash vai em `contract_hash` no evento `task.approved`/`task.rejected` |

O pacote fica no evento `task.dispatched`. O executor (Sonnet na worktree Orca) é responsabilidade de outra camada.

## Endpoints (prefixo `/api/aurora/sessions`)

Permissões reaproveitadas: `squads.read` (leitura) e `squads.manage` (escrita). Sem token: 401; sem permissão: 403.

| Método | Path | Permissão | O que faz |
|---|---|---|---|
| POST | `` | `squads.manage` | Cria sessão (`title`, `project_id?`) com Opus como orquestrador. 201. |
| GET | `` | `squads.read` | Lista as sessões do usuário. |
| GET | `/{id}` | `squads.read` | Detalhe: contexto, decisões, tarefas, handoffs, artefatos. |
| POST | `/{id}/status` | `squads.manage` | `active`/`paused`/`closed`. Sessão fechada: 409. |
| POST | `/{id}/resume` | `squads.manage` | Snapshot; `paused` volta a `active`; `{"suggest": true}` pede próximos passos ao Opus. Grava `session.resumed`. |
| POST | `/{id}/context` | `squads.manage` | Adiciona contexto. 201. |
| POST | `/{id}/context/{context_id}/deactivate` | `squads.manage` | Desativa item de contexto. |
| POST | `/{id}/decisions` | `squads.manage` | Registra decisão da sessão. 201. |
| POST | `/{id}/tasks` | `squads.manage` | Cria tarefa (valida política de modelo). 201. |
| POST | `/{id}/artifacts` | `squads.manage` | Anexa artefato (`task_id?` da mesma sessão). 201. |
| GET | `/{id}/events` | `squads.read` | Eventos em ordem de `id` (`limit` 1 a 1000, padrão 200). |
| POST | `/tasks/{task_id}/decision` | `squads.manage` | Decisão humana `approved`/`rejected` sobre tarefa sensível. Não executa. |
| POST | `/tasks/{task_id}/dispatch` | `squads.manage` | Gera e registra o pacote. Não executa. |
| POST | `/tasks/{task_id}/execute-approval` | `squads.manage` | Gesto humano: emite o token de aprovação (uso único, 30 min) amarrado ao pacote da tarefa. Exige a flag ligada. |
| POST | `/tasks/{task_id}/execute` | `squads.manage` | Executa o pacote num subagente do Orca. Exige o token em `X-Aurora-Approval`. 201 com `{task, run}`. |
| POST | `/tasks/{task_id}/handoff` | `squads.manage` | Retorno do executor (`summary`, `next_steps[]`, `artifacts[]`). 201. |
| POST | `/tasks/{task_id}/complete` | `squads.manage` | Fecha a tarefa: body `{outcome: done\|failed\|blocked, note?}`. Transições na tabela de estados; outras: 409. Evento `task.completed` e `AuditLog`. |

Erros de domínio: 404 (inexistente ou de outro usuário), 409 (`InvalidState`), 422 `{code, message}` (`PolicyViolation`
ou validação Pydantic).

## Eventos (`aurora_session_events.type`)

`session.created`, `session.status_changed`, `session.resumed`, `context.added`, `context.deactivated`, `decision.added`,
`task.created`, `task.approved`, `task.rejected`, `task.dispatched`, `task.handed_off`, `task.completed`, `artifact.added`,
`task.execute_approval_issued`, `task.executed`, `task.execute_denied`, `task.run_updated`.
`task.approved|rejected|completed` trazem `executed: false`. Atualizar ou apagar um evento levanta `RuntimeError`.
Além dos eventos, criação de sessão, decisão de tarefa e fechamento de tarefa geram `AuditLog` (`aurora.session.create`, `aurora.session.task.approved|rejected|completed`).

## Exemplo de fluxo (JSON abreviado)

1. Criar sessão: `POST /api/aurora/sessions`

```json
{ "title": "Entrega V6 — sessão orquestradora" }
```
```json
{ "id": "S1", "orchestrator_model": "claude-opus-5-5", "status": "active" }
```

2. Criar tarefa com ação sensível: `POST /api/aurora/sessions/S1/tasks`

```json
{
  "objective": "Implementar endpoint de handoff",
  "minimal_context": "Só routers/aurora_session.py",
  "limits": ["não tocar em config.py"],
  "acceptance_criteria": ["testes verdes", "ruff limpo"],
  "worktree": "orca/workspaces/aurora/Aurora-G-Sessao-Orquestradora",
  "sensitive_actions": ["open_pr"]
}
```
```json
{ "id": "T1", "executor_model": "claude-sonnet-5-5", "risk": "medium", "status": "pending_approval" }
```

3. Decisão humana: `POST /tasks/T1/decision` com `{"decision": "approved", "note": "ok"}` -> tarefa `ready`.

4. Dispatch: `POST /tasks/T1/dispatch` -> tarefa `in_progress`

```json
{
  "task_id": "T1", "session_id": "S1", "orchestrator_model": "claude-opus-5-5",
  "executor_model": "claude-sonnet-5-5", "approval": "approved",
  "forbidden_actions": ["push", "merge", "deploy", "delete"],
  "executes_automatically": false, "packet_hash": "<sha256>"
}
```

5. Handoff (devolvido pelo executor): `POST /tasks/T1/handoff` -> tarefa `handed_off`

```json
{
  "summary": "Endpoint implementado; testes verdes.",
  "next_steps": ["Revisar diff", "Aprovar abertura de PR"],
  "artifacts": [{ "kind": "commit", "label": "feat: handoff", "uri": "git:deadbee" }]
}
```

6. Fechar: `POST /tasks/T1/complete`

```json
{ "outcome": "done", "note": "revisado e aceito" }
```
```json
{ "id": "T1", "status": "done" }
```

7. Retomar com sugestão: `POST /sessions/S1/resume` com `{"suggest": true}`

```json
{
  "session": { "id": "S1", "status": "active" },
  "tasks_by_status": { "done": ["..."] },
  "recent_handoffs": ["... até 5 ..."],
  "suggestion": { "requested": true, "model": "claude-opus-5-5", "text": "1. Revisar ...", "error": null }
}
```

Se o CLI falhar, o resume continua 200 com `suggestion.error` (`quota`, `auth`, `timeout`, `unavailable`...) e `text: null`.

## Execução no Orca (opt-in, R2)

Liga o pacote de despacho a um subagente (`claude-sonnet-5-5`, ou `claude-haiku-5-5` quando a política da tarefa permitiu)
numa worktree do Orca. **Não há subprocesso novo**: `aurora_session_exec.execute_task` chama `orca_runs.dispatch_prepared`
(o mesmo núcleo que `dispatch_on_approval` do Chat→Orca usa) -> `desktop_host.orca_dispatch` -> host agent.

Fluxo (nunca automático; `dispatch` continua só registrando o pacote):

1. `POST /tasks/{id}/dispatch` (tarefa `ready` -> `in_progress`). Tarefa com `sensitive_actions` só chega aqui depois do `decision=approved`.
2. `POST /tasks/{id}/execute-approval`: o humano autoriza **este** pacote. Devolve `approval_token`, `header`
   (`X-Aurora-Approval`) e `expires_at`. Token assinado (HMAC, `HOST_AGENT_APPROVAL_SECRET`), ação
   `plan.session-task-execute`, preso a `{task_id, packet_hash}`, uso único (nonce persistido), 30 min.
3. `POST /tasks/{id}/execute` com o token no cabeçalho. Retorna 201 `{task, run}`; a tarefa segue `in_progress`.

| Situação | Resposta |
|---|---|
| `AURORA_SESSION_EXECUTION_ENABLED=false` (padrão) | 403 `execution_disabled` (nos dois endpoints) |
| Sem cabeçalho de aprovação | 403 `approval_required` + evento `task.execute_denied` |
| Token inválido, expirado, reutilizado, de outra tarefa/pacote | 403 `approval_<motivo>` (`expired`, `replayed`, `wrong_payload`...) |
| Segredo de aprovação não configurado | 503 `approval_not_configured` (falha fechada) |
| Projeto restrito (`risk=restricted` ou grupo `corp`) | 403 `project_restricted` (política R3: nem com aprovação; o deny é checado antes de consumir o token) + evento `task.execute_denied` + `AuditLog` `aurora.session.task.execute_denied` (`denied`) |
| Sessão sem projeto do catálogo com path/branch base | 409 `project_not_executable` |
| Tarefa `pending_approval`/`blocked` | 409 `task_not_approved` |
| Tarefa fora de `in_progress` | 409 `task_not_dispatched` |
| Já existe run ativo ou concluído da tarefa | 409 `already_executed` (run em `error` permite nova tentativa, com nova aprovação) |
| Outro usuário | 404 |

Política: ação `host:orca-dispatch` (R2) em `aurora_policy.check`, com `approval_valid` só após o token ser consumido.

**Prompt** = o pacote: objetivo, contexto mínimo, limites, critérios de aceite, worktree/branch/base, modelo, regras e
proibição de push, merge, deploy, exclusão (e de ler `.env`/segredos). O modelo vai como `model` do dispatch.

**Run**: `OrcaRun` com `session_task_id` e `plan_id` nulo (migração `20261114_190000_session_exec`); branch
`aurora/session-<slug>-<id8>`. O mesmo worker de polling o acompanha. Estado do run aparece em `runs[]` do `resume` e do
detalhe da sessão. Quando o run chega a `done`/`asking`/`error`, grava `task.run_updated`; em `done` de tarefa
`in_progress`, gera **handoff automático só com resumo** (texto determinístico, link do PR se válido; nada do terminal)
e a tarefa vai a `handed_off`. Fechar (`complete` done/failed) continua decisão humana. Runs da sessão não aparecem em
`/api/aurora/runs` nem no chat.

## Tela (`/sessoes`)

`frontend/src/pages/Sessoes.tsx` + `frontend/src/features/aurora-sessions/`. Lista de sessões, contexto ativo, tarefas por
status, decisões, handoffs e artefatos. **Nada executa sozinho**: cada ação é um clique humano, e o backend continua sendo a
fonte da verdade (estado, política, 403/409 são exibidos como vieram, traduzindo os códigos de política).

Destaque "Aprovações pendentes" no topo do detalhe lista as tarefas `pending_approval` (com as ações sensíveis) e leva o foco ao card da tarefa.

Permissão: toda ação de escrita exige `squads.manage` (`useCanManageSessions`). Sem ela a tela fica só leitura: botões e
formulários somem, cada tarefa mostra "Somente leitura" e "Retomar sessão" fica desabilitado.

| Ação na tela | Quando aparece | Endpoint |
|---|---|---|
| **Aprovar tarefa** (confirmação inline + motivo obrigatório, até 2000 caracteres, vai em `note`) / Rejeitar | `pending_approval` | `POST /tasks/{id}/decision` |
| Despachar | `ready` | `POST /tasks/{id}/dispatch` |
| **Aprovar execução** (confirmação explícita; emite o token de uso único) | `ready` (desabilitado: "despache antes") e `in_progress` | `POST /tasks/{id}/execute-approval` |
| **Executar** (só habilitado com aprovação emitida e não expirada; token no cabeçalho `X-Aurora-Approval`) | idem | `POST /tasks/{id}/execute` |
| Registrar handoff (De/Para ≤60, resumo ≤8000, próximos passos ≤30 linhas de ≤1000) | `in_progress` | `POST /tasks/{id}/handoff` |
| Registrar artefato (tipo, rótulo ≤200, endereço ≤1000, tarefa opcional) | sempre (sessão aberta) | `POST /{session_id}/artifacts` |
| Desativar contexto (confirmação inline) | item de contexto ativo | `POST /{session_id}/context/{context_id}/deactivate` |
| Ver timeline de eventos (somente leitura; tipo, autor e horário, sem payload) | sempre | `GET /{session_id}/events` |

Detalhes de segurança da execução na tela:

- O `approval_token` fica só em memória do componente: não é exibido, gravado nem enviado a lugar nenhum além do cabeçalho de
  `execute`. É descartado após qualquer tentativa de executar (sucesso ou erro; uma nova tentativa exige nova aprovação).
- "Aprovar execução" não executa; "Executar" só habilita depois dela. Run ativo/concluído em `runs[]` substitui os botões
  pelo estado do run (run em `error` libera nova tentativa).
- Mensagens: 403 `execution_disabled`, `approval_required`, `project_restricted`, `policy_denied`; 409 `task_not_dispatched`,
  `task_not_approved`, `already_executed`, `project_not_executable` têm texto próprio; demais 403/409 aparecem com o prefixo
  "Ação recusada (403)" / "Conflito de estado (409)" e a mensagem do backend (região `role="alert"`).
- Formulários de handoff e artefato validam em código (sem `required` nativo) com os limites dos schemas Pydantic; erros por
  campo via `aria-describedby`/`aria-invalid` e resumo em `aria-live`.
- `POST /tasks/{id}/execute-approval` não aceita corpo: o "motivo" é registrado apenas na decisão de aprovação da tarefa.

## Limites e pendências

- A tela `/sessoes` consome esta API (seção abaixo). O subagente roda no Orca (host agent); o backend nunca executa código por conta própria.
- O prompt proíbe push/PR/merge, mas a obediência é do agente: a revisão humana do diff da branch continua necessária.
- Migração não aplicada em Postgres real (validada em SQL offline Postgres e upgrade/downgrade SQLite).
- `uri` de artefato é texto livre e não é lida pelo backend; não colocar segredo.
- Eventos sem poda/rotação: os triggers Postgres bloqueiam UPDATE/DELETE/TRUNCATE (inclusive a cascata de `aurora_sessions`), então expurgo exige `DISABLE TRIGGER` manual.

## Testes

`backend/tests/test_aurora_session.py` (política de modelo, aprovação, dispatch, handoff, complete, resume, isolamento,
RBAC, eventos append-only), `test_aurora_session_demo.py` (fluxo completo) e `test_aurora_session_exec.py` (execução:
flag, aprovação, política, projeto restrito, vínculo do run, retorno), todos com o dispatch do Orca mockado.
Rodar: `cd backend && pytest tests/test_aurora_session*.py`.

Tela: `frontend/src/pages/Sessoes.test.tsx` (leitura e ações básicas), `Sessoes.acoes.test.tsx` (aprovar/executar, handoff, artefato,
desativar contexto, permissão) e `frontend/src/lib/auroraSessionsApi.test.ts` (endpoints e cabeçalho). Rodar: `cd frontend && npm run test`.
