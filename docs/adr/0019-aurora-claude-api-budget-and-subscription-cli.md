# ADR 0019 — Aurora usa Claude: API com teto + assinatura via CLI

**Status:** Aceito  
**Data:** 2026-11-13

## Contexto

Na **Aurora**, assistente operacional do usuário, o
cérebro passa a ser o Claude. O wrapper `llm.py` só fazia uma completion simples
na Anthropic (modelos `claude-opus-4-8`/`claude-sonnet-4-6`, desatualizados),
sem prompt caching, sem tool use, sem retry próprio e sem custo: o gasto só era
visto quando o provedor devolvia `usage.cost` (OpenRouter). Não havia teto.
Ao mesmo tempo existe uma assinatura Claude Max logada na máquina, usável pelo
CLI `claude -p` via host agent, sem cobrança por token.

## Decisão

1. **Anthropic é provedor de primeira classe** pela Messages API
   (`services/anthropic_messages.py`): system prompt com `cache_control`
   ephemeral, laço de tool use até `stop_reason != "tool_use"` com teto
   (`ANTHROPIC_TOOL_MAX_ITERATIONS`), retry com backoff exponencial e
   `retry-after` em 408/409/429/5xx/529, timeout por requisição. Entrada
   pública: `llm.complete()` (texto) e `llm.converse()` (tools); a regra
   "toda chamada passa por `llm.py`" continua valendo.
2. **Modelos por papel via env**, defaults atuais da documentação oficial:
   `AURORA_MODEL_CHIEF=claude-sonnet-5-5`, `AURORA_MODEL_AGENT=claude-sonnet-5-5`,
   `AURORA_MODEL_FAST=claude-haiku-5-5`. Opus 5.5 fica opcional para o chief
   (`AURORA_MODEL_CHIEF=claude-opus-5-5`). `CHIEF_MODEL`/`AGENT_MODEL`/
   `CONSOLIDATION_MODEL` ainda vencem quando preenchidos (compatibilidade).
3. **Custo calculado localmente** a partir de `usage` (input, output, leitura e
   escrita de cache) e de `backend/app/resources/llm_prices.yaml`
   (sobrescrevível por `LLM_PRICES_FILE`). Modelo sem preço → custo `null`.
4. **Toda chamada vira linha em `llm_usage`** (provider, model, role, tokens,
   cache, `cost_usd`, `source` api|cli, `ok`). O CLI registra o
   `total_cost_usd` que o `claude -p --output-format json` informa, só para
   referência.
5. **Teto mensal** `ANTHROPIC_MONTHLY_BUDGET_USD` (default 200, mês UTC) soma
   apenas `provider=anthropic` + `source=api`:
   - 50/80/100% disparam alerta **uma vez por mês** (controle em
     `llm_budget_alerts`, único por mês+limiar) com níveis info/importante/
     urgente;
   - ≥ 90%: chief/agent/consolidation degradam para `AURORA_MODEL_FAST`;
   - ≥ 100%: a API não é chamada; a resposta vem do CLI `claude` da assinatura
     (mesmo sem `LLM_CLI_FALLBACK`). Sem CLI disponível, erro claro
     "Orçamento mensal atingido". O bloqueio não abre o circuit breaker.
6. **Alertas** são linhas JSONL em `storage/alerts/alerts.jsonl` (montado no
   compose), no formato do `aurora_alert.sh` do host
   (`{"at","level","title","body"}`). O container não alcança o desktop; o
   cockpit/host consome o arquivo. Fora do container, `AURORA_ALERT_SCRIPT`
   pode apontar para o script, que notifica e grava a mesma linha.
7. **Chave só no `.env`** (`ANTHROPIC_API_KEY`), exige restart do backend. O
   status (`GET /api/aurora/brain/status`, permissão `settings.*`) devolve
   apenas `anthropic_key_configured: bool`.

## Consequências

- Sem chave, nada muda: o roteamento continua no provedor atual (OpenRouter).
- Com `LLM_PROVIDER=anthropic` e chave, briefing/chat usam a Messages API com
  cache e contabilidade; o teto protege contra conta surpresa.
- Contabilidade é best-effort: falha de banco vira log e a chamada segue
  (sem gasto conhecido não há bloqueio).
- Preços mudam: a tabela é versionada e precisa ser revisada quando a Anthropic
  publicar novos modelos/preços.
- Ferramentas reais ainda não estão plugadas; `agora()` existe só para provar o
  laço (`POST /api/aurora/brain/test`).

## Rollback

`alembic downgrade 20260719_120000` remove `llm_usage` e `llm_budget_alerts`.
Voltar `LLM_PROVIDER` para `openrouter` desliga o caminho Anthropic.
