# ADR 0024 — Sessão persistente orquestrada pelo Opus (registra e despacha pacotes; execução opt-in e aprovada)

**Status:** Aceito  
**Data:** 2026-11-14  
**Relacionados:** [ADR 0021](0021-aurora-v3-execucao-via-orca.md) (execução no Orca), [ADR 0022](0022-cerebro-por-assinatura.md)
(cérebro por assinatura), contrato em [`docs/aurora-sessao-orquestradora.md`](../aurora-sessao-orquestradora.md)

## Contexto

O núcleo orquestrador (`aurora-orquestrador.md`) planeja uma solicitação e para: cada plano é isolado, sem memória do
que foi decidido antes. Para trabalho longo (uma entrega em várias etapas, com vários subagentes) falta um lugar
persistente onde o orquestrador (Opus) guarde objetivo, restrições, decisões, tarefas, retornos (handoffs) e artefatos,
e consiga **retomar** depois de uma pausa sem reler tudo. A política de modelos já existente (Opus orquestra, Sonnet
executa, Haiku só no mecânico) precisa valer também aqui, e o backend não pode virar um executor escondido.

## Decisão

1. **Sessão persistente** (`aurora_sessions` + contexto, decisões, tarefas, artefatos, handoffs, eventos), isolada por
   dono: sessão ou item de outro usuário responde 404. Sessão `closed` é congelada (mutações respondem 409).
2. **Política de modelo** aplicada na camada de serviço (`resolve_executor`), não só no schema:
   - orquestrador fixo `claude-opus-5-5`; **Opus nunca é executor** (422 `opus_not_executor`);
   - executor padrão `claude-sonnet-5-5`;
   - `claude-haiku-5-5` só se `risk == "low"`, `mechanical == true` e **sem** ação sensível (422 `haiku_restricted`);
   - qualquer outro id é recusado (422 `unknown_executor`).
3. **Cliente por assinatura.** A única chamada de modelo do módulo é a sugestão de próximos passos em
   `POST /{id}/resume` com `suggest=true`, feita pelo Opus via `claude_cli` (ADR 0022). Não há chave nem credencial de
   API no módulo; o cliente é injetável (`get_suggest_client`) e os testes usam um fake. Falha do CLI degrada para
   `suggestion.error` com o tipo do erro (`quota`, `auth`, `timeout`...), sem vazar detalhe, e o resume continua 200.
4. **Dispatch só monta e registra.** `POST /tasks/{id}/dispatch` exige tarefa `ready`, move para `in_progress`, grava o
   pacote no evento `task.dispatched` e o devolve. Não inicia subagente, processo, git nem chamada externa. O pacote
   carrega `executes_automatically: false`, `forbidden_actions` (`push`, `merge`, `deploy`, `delete`), regras textuais e
   `packet_hash` (sha256 do JSON canônico). Quem executa de fato (Sonnet numa worktree Orca) é outra camada, fora deste ADR.
5. **Ações sensíveis exigem decisão humana.** `push`, `merge`, `deploy`, `delete`, `open_pr` e `external` fazem a tarefa
   nascer `pending_approval`. O dono autenticado (`squads.manage`) decide em `POST /tasks/{id}/decision`
   (`approved` -> `ready`; `rejected` -> `blocked`, terminal). É o mesmo padrão de `aurora_plan_decision`: a decisão só
   muda status e trilha; **aprovar não executa** (o evento grava `executed: false` e o `contract_hash` do contrato
   aprovado).
6. **Fechamento do ciclo.** `POST /tasks/{id}/complete` (`squads.manage`, body `{outcome, note?}`) encerra a tarefa:
   `handed_off -> done|failed` e `in_progress -> failed|blocked`; qualquer outro estado ou desfecho dá 409. Só registra
   (evento `task.completed` com `executed: false`).
7. **Eventos append-only.** Toda mutação gera linha em `aurora_session_events`; `UPDATE`/`DELETE` via ORM levantam
   `RuntimeError` (listeners `before_update`/`before_delete`) e, em Postgres, o próprio banco rejeita `UPDATE`/`DELETE`
   (por linha) e `TRUNCATE` (por statement) via função plpgsql + triggers (migração `20261114_200000_events_append`).
   Consequência: apagar uma `aurora_sessions` (cascata) também é bloqueado; hoje nenhum fluxo do app apaga sessões. A trilha é a fonte para reconstruir a sessão e auditar
   decisões. Criação de sessão, decisão e fechamento de tarefa também geram `AuditLog` (`aurora.session.create`,
   `aurora.session.task.approved|rejected|completed`).

### Por que decisão humana no padrão `aurora_plan_decision` e não `approval_token`

O `approval_token` (HMAC com `HOST_AGENT_APPROVAL_SECRET`, TTL, nonce de uso único) existe para proteger **chamadas ao
host agent**: o backend o emite depois da confirmação e o host o exige antes de executar algo (ver docstring de
`approval_token.py` e o uso em `orca_runs`, dentro de `user_confirmed("orca-dispatch")`). Este módulo **não chama o host
agent nem executa nada**; não há rota de risco a proteger, então emitir token seria cerimônia sem destino (e criaria nonce
consumido por uma ação que não ocorre). O que cabe aqui é o que `aurora_plan_decision` já faz para planos: uma decisão
explícita, autenticada, de uma só vez, registrada com origem e auditoria. O módulo reaproveita apenas
`approval_token.payload_hash` para calcular o hash do contrato. Quando uma camada de execução real consumir estes
pacotes, ela deve emitir o `approval_token` próprio no momento de chamar o host, como já faz o ADR 0021.

## Execução (adendo)

O `dispatch` continua só registrando o pacote. A execução real é um passo explícito e opt-in
(`POST /tasks/{id}/execute`, flag `AURORA_SESSION_EXECUTION_ENABLED`, padrão desligada), que **reusa o caminho Orca do
Chat→Orca** (`orca_runs.dispatch_prepared` -> `desktop_host.orca_dispatch` -> host agent) em vez de criar outro
subprocesso. Decisões:

- **Aprovação = token assinado de uso único** (`approval_token`), emitido por um gesto humano separado
  (`execute-approval`), preso a `{task_id, packet_hash}` (pacote alterado invalida), nonce persistido, 30 min, enviado em
  `X-Aurora-Approval`. Política R2 (`host:orca-dispatch`). Projeto restrito nunca executa; tarefa sensível segue
  bloqueada até `decision=approved`. Por que token e não só a decisão em banco (ver seção acima): aqui há execução de
  código, e o token dá expiração, uso único e amarra a aprovação ao conteúdo exato do pacote.
- **Run no mesmo modelo de dados**: `orca_runs` ganha `session_task_id` e `plan_id` passa a ser nulável (migração
  `20261114_190000_session_exec`), para o worker de polling existente acompanhar o run sem tabela nova.
- **Retorno só por resumo**: run `done` gera handoff automático determinístico (sem texto do terminal); fechar a tarefa
  continua humano.
- Rejeitado: plano sintético em `aurora_plans` para encaixar o run (polui o fluxo do chat); executar direto no `dispatch`
  (tornaria o registro um executor escondido).

## Alternativas consideradas

- **Emitir `approval_token` na aprovação da tarefa.** Rejeitada: token curto (5-30 min) venceria antes do despacho e
  não há consumidor; mistura autorização de status com autorização de execução.
- **Dispatch já executando o subagente no Orca.** Rejeitada: amplia a superfície (processo, git, worktree) numa fase
  cujo objetivo é memória e contrato; a V3 já cobre execução com guardrails próprios.
- **Guardar a memória só em planos (`aurora_plans`).** Rejeitada: plano é uma seleção de squad com ciclo curto, sem
  contexto, decisões nem handoffs.
- **Auditar só via `AuditLog`.** Rejeitada: o log é por ação genérica; o evento tem payload estruturado por sessão e
  ordem total (id incremental), necessário para retomar.
- **Deixar Haiku livre para tarefas simples.** Rejeitada: o julgamento de "simples" é do cliente; exigir
  `risk=low` + `mechanical` + sem ação sensível torna a regra verificável.

## Consequências

- Sem custo por token no uso normal (sugestão pela assinatura); o limite é a cota do plano.
- Sessões sobrevivem a reinício e podem ser retomadas por snapshot (contexto ativo, tarefas por status, decisões, 5
  últimos handoffs, artefatos), com sugestão opcional do Opus.
- Sem a flag de execução (padrão), o backend continua incapaz de agir no mundo por este módulo: o risco de uma sessão
  comprometida é registrar dados falsos, não executar comandos. Com a flag, executar exige token humano de uso único.
- A tabela de eventos cresce sem poda; sem rotação nesta fase.
- Migração `20261114_180000_aurora_session` cria 7 tabelas novas e não altera existentes; rollback com
  `alembic downgrade -1`.

## Riscos

- **Pacote não é vinculante para o executor.** `forbidden_actions` e `rules` são texto no prompt do subagente: o Orca
  não impede push/PR. Mitigação: aprovação amarrada ao `packet_hash`, branch `aurora/session-*`, revisão humana do diff.
- **Mesmo cliente emite e usa o token.** Quem tem `squads.manage` autenticado consegue os dois passos; o ganho é expirar,
  ser de uso único, preso ao pacote e auditado, não separar pessoas.
- **`artifacts[].uri` é texto livre** (até 1000 caracteres): não é validada nem acessada; não deve conter segredo.
- **Append-only garantido no banco só em Postgres** (triggers da `20261114_200000_events_append`); em SQLite (só testes)
  vale apenas o guarda do ORM. Superusuário/dono da tabela ainda pode `DISABLE TRIGGER` ou `DROP TABLE`: não há `REVOKE`
  nem separação de papéis. Expurgo/retenção futuros exigirão decisão explícita (os triggers bloqueiam também a cascata).
- **Migrações validadas só offline e em SQLite**, ainda não aplicadas em Postgres real. A `20261114_190000` altera
  `orca_runs.plan_id` para nulável; o downgrade exige remover antes os runs de sessão (plan_id nulo).
- **Sem tela**: só API; operação depende de cliente HTTP até existir frontend.

## Rollback

Remover o `include_router` de `aurora_session` em `main.py` e `alembic downgrade -1` (remove as 7 tabelas
`aurora_session*`; nenhuma existente é alterada). Para desligar só a execução: `AURORA_SESSION_EXECUTION_ENABLED=false`.
