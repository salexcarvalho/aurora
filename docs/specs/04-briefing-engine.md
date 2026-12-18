# Spec 04 — Briefing Engine

Implementa o fluxo de `docs/reference/TOOL_USE_ENGINE.md`:
`observar → analisar → sugerir → confirmar → executar → registrar`.

Local: `backend/app/services/briefing.py` (+ `chief_agent.py`, `agent_runtime.py`, `agent_identity.py`, `llm.py`, `agent_registry.py`, `security_guard.py`, `report_generator.py`).

## Sequência

```txt
POST /api/briefing/run
  → cria briefing (status=queued)
  → dispatcher adquire lease e inicia run_briefing(briefing_id)
GET /api/briefing/{id}/stream (SSE) ← cliente conecta/reconecta

run_briefing:
  1. Coletar contexto (projetos, tarefas abertas, goals) do DB.
  2. Chief Agent:
       a. recuperar memória do Aurora/usuário
       b. identificar objetivo do comando
       c. selecionar agentes
       d. priorizar tarefas/agentes
       e. registrar plano em Memory Conclave + Obsidian
  3. Preparar turnos dos agentes selecionados pelo Chief:
       a. montar contexto por agente + Memory Conclave (Spec 11)
       b. manter recuperação de memória serializada na sessão do briefing
  4. Executar turnos independentes em paralelo:
       a. chamar LLM async com timeout por agente [modo degradado → template]
       b. validar/normalizar JSON
       c. aplicar Agent Runtime (Spec 15): validar, corrigir e reexecutar se retryable
       d. persistir cada conclusão via SecurityGuard.review(suggested_actions)
       e. gravar briefing_message e briefing_event na mesma transação
       f. emitir evento SSE "agent" com id monotônico
       g. reordenar resultados por ordem oficial do agente antes de relatório/consolidação
  5. Consolidação Aurora quando o plano permitir (briefing diário amplo)
       → emitir evento "consolidation"
  6. ReportGenerator → Markdown → tabela reports + storage/reports/AAAA-MM-DD.md
       → vincular report_id, status=completed, finished_at
       → emitir evento "done"
  (qualquer exceção fatal → status=error, evento "error")
```

## Resiliência

- O Chief Agent é o único ponto de entrada para especialistas: o endpoint aceita comando/mode/target, mas `run_briefing` sempre pede um plano antes de executar turnos.
- O plano selecionado é persistido. Em retomada, mensagens existentes são
  checkpoints e seus agentes não são executados novamente.
- Lease e heartbeat impedem dois workers de executar o mesmo briefing; um lease
  vencido volta a ser elegível pelo dispatcher.
- Eventos SSE são retomados por `Last-Event-ID`/`after`, e o frontend reconecta
  automaticamente após interrupção de rede ou reinício do backend.
- Rodadas de feedback com tarefas atribuídas chamam apenas agentes com tarefas abertas; agentes sem tarefa ficam silenciosos.
- Briefing amplo sem alvo chama todos os especialistas habilitados e consolida.
- Turnos de especialistas rodam em paralelo somente quando o Chief Agent não declara dependência entre eles (`AgentAssignment.depends_on` vazio). A consolidação continua sendo a barreira posterior.
- A sessão SQLAlchemy não é compartilhada dentro das chamadas LLM paralelas: contexto/memória são preparados antes, e persistência acontece em callback serializado conforme os turnos terminam.
- Cada turno passa pelo Agent Runtime semi-autônomo: falhas retryable geram correção automática e reexecução até `AGENT_RUNTIME_MAX_ATTEMPTS`.
- Falha de **um** agente (timeout/erro de rede/JSON inválido após reparo) **não** aborta o briefing: vira `briefing_message` com `status=Pendente` e `summary` explicando.
- Cada turno usa `AGENT_TURN_TIMEOUT_SECONDS` para impedir que um agente trave o briefing inteiro.
- Memórias usam `AGENT_CONTEXT_MEMORY_LIMIT` para limitar contexto por agente após ranking do Conclave.
- Prompt context usa budgets configuráveis (`PROMPT_CONTEXT_*`) e preserva itens de maior prioridade antes de truncar.
- Chamadas LLM são instrumentadas por modelo, tokens estimados, cache hit/miss e tempo.
- O cache LLM é exato: apenas prompts idênticos no mesmo modelo e `max_tokens` são reutilizados.
- Ao persistir uma resposta útil do agente, o briefing forma memória `agent` e, para status `Atenção`/`Crítico`, também memória `long_term`.
- Apenas erros estruturais (DB indisponível) marcam o briefing como `error`.

## LLM wrapper (`llm.py`)

- `async def complete(system, messages, model)` usando Anthropic ou OpenRouter.
- Timeout configurável (default 60s), 1 retry com backoff.
- Lê `LLM_PROVIDER`, `ANTHROPIC_API_KEY`, `OPENROUTER_API_KEY` e modelos de `config.py`. Se ausente → `degraded=True`.

## Modo degradado

Sem API key, cada agente retorna um template determinístico derivado do contexto, por exemplo:

```json
{ "status":"OK",
  "summary":"{Papel}: {N} projetos ativos, {M} tarefas abertas. Foco sugerido: {projeto de maior prioridade}.",
  "suggested_actions":["Revisar {projeto}", "Priorizar tarefas high", "Atualizar próxima ação"] }
```

A consolidação degradada lista as 3 tarefas/projetos de maior prioridade. Garante app utilizável offline e **testes determinísticos**.

## Persistência do relatório

Markdown segue o formato do exemplo (`docs/reference/examples/briefing-output-example.md`): seção por agente + "Aurora — Consolidação" com top 3. Gravado no DB e em `storage/reports/`.

## Testes (alvo ≥80%)

- Engine em modo degradado: ordem dos agentes, normalização de JSON, geração de relatório.
- SecurityGuard: bloqueio de ações destrutivas.
- Resiliência: um agente falhando não derruba o briefing.
- Memory Conclave: recuperação contextual, compressão e deduplicação.
- Chief Agent: aliases, task routing, priority management e decisão de consolidação.
- Performance: cache exato de LLM, orçamento de contexto e relatório `/api/performance/report`.
- Paralelismo: política de independência, concorrência real dos turnos, fallback sequencial e timeout por agente.
- Durabilidade: claim de lease vencido, sequência de eventos, checkpoint por
  agente, retry explícito e replay SSE.
- Testes que tocam o LLM real ficam atrás de `@pytest.mark.llm` (opt-in).
