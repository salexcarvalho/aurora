# Métricas de negócio (fontes via endpoint)

**Status:** IMPLEMENTED (MVP)
**Created:** 2026-11-15
**Agent roles:** backend-agent, frontend-agent

---

## Objective

Permitir que o Bom dia (e a Aurora) citem números dos produtos de negócio (Magnetus e ScoutManager): assinaturas,
leads, vendas e similares, lidos por **endpoints HTTP somente leitura** que cada produto expõe. O Aurora não acessa
banco nem guarda chave de terceiros.

## User Story

Como Usuário, quero ouvir "ontem, Magnetus IA: vendas de R$ X e Y novas assinaturas" no bom dia, para acompanhar o
negócio sem abrir cada painel. E ser avisado quando o deploy de um projeto está falhando.

## Decisões

- **Fonte via endpoint + token de serviço de leitura.** Cada produto expõe `GET /admin/business-metrics?date=YYYY-MM-DD`
  (contrato v1 abaixo), autenticado por `Authorization: Bearer <token>`. O token é de serviço, só leitura, guardado na
  fonte em `BUSINESS_METRICS_TOKEN` (comparação em tempo constante; env vazia desliga o endpoint com 404).
- **Vendas do Stripe são calculadas NA FONTE.** O Aurora não guarda chave Stripe: `vendas_valor`, `vendas_qtd` e
  `setup_receita` já chegam agregados. Sem PII na resposta (só agregados).
- **Configuração por usuário** em `morning_settings.metrics_sources`: lista `{id, name, base_url, enabled,
  token_ciphertext}`. O token é cifrado com `integration_vault` (contexto `metrics-source:<id>:<user_id>`), é
  write-only e nunca sai por API nem por log (a API só informa `has_token`). Sem `config/metrics_sources.yaml`.
- **Segurança da URL:** só `http`/`https`, sem credenciais, query ou fragmento embutidos, sem redirecionamento.
  Ferramenta pessoal e local: `localhost` e `host.docker.internal` são permitidos (SSRF aceito conscientemente; só o
  dono da agenda configura).
- **Resiliência:** `httpx` async, timeout total de 5 s, resposta limitada a 256 KB, cache de 15 min por
  (usuário, fonte, URL, token), uma fonte que falha vira `error` sem afetar as outras nem o resumo.
- **Frescor:** `as_of` com mais de 36 h (ou ilegível) marca a fonte como `stale`; fonte `stale` ou com erro não é falada.
- **MVP de métricas:** `assinaturas_novas`, `assinaturas_ativas`, `cancelamentos`, `mrr`, `leads_novos`,
  `vendas_valor`, `vendas_qtd`, `setup_receita`. ScoutManager define as suas conforme dados reais (sem inventar
  vendas de Pix mockado).
- **Seção do Bom dia chama `business`.**
- **Deploy/CI com falha na seção `projects`:** para os projetos do top (provider `github`), consulta GitHub Actions
  por REST com um token GitHub somente leitura opcional (fine-grained, Actions: leitura), cifrado no mesmo padrão
  (`github-token:<user_id>`), write-only. Sem token nada é consultado (o container não tem `gh`).

## Contrato da fonte (v1)

`GET <base_url>/admin/business-metrics` -> 200:

```json
{
  "source": "magnetus",
  "name": "Magnetus IA",
  "as_of": "2026-11-15T21:00:00-03:00",
  "period": {"start": "2026-11-14T00:00:00-03:00", "end": "2026-11-15T00:00:00-03:00"},
  "metrics": [
    {"key": "assinaturas_novas", "label": "novas assinaturas", "value": 3, "unit": "count", "delta_pct": 50.0}
  ],
  "warnings": []
}
```

- `unit`: `count` ou `BRL` (reais, 2 casas). `delta_pct`: float ou `null`. Métrica cuja origem falhou é omitida e vira
  texto curto em `warnings` (sem segredo). `date` ausente = ontem (dia civil em America/Sao_Paulo); delta contra o
  dia anterior. 401 token errado, 404 desligado.

## Seção `business` do Bom dia

```text
business: {available, reason?, sources: [{id, name, as_of, stale, metrics[], warnings[], error}]}
```

- `reason = "not_configured"`: nenhuma fonte ativa (`available` segue `true`; a seção não conta como indisponível).
- `reason = "all_unavailable"`: todas com erro, velhas ou sem métricas.
- `available: false`: falha inesperada da seção (isolada por `_safe`).
- **Fala:** no máximo 2 números, em pt-BR, BRL formatado (`R$ 1.234,50`): `vendas_valor` primeiro se > 0, depois a maior
  `|delta_pct|`. Ex.: "Ontem, Magnetus IA: vendas: R$ 1.234,50 e novas assinaturas: 3."
- **Projetos:** `projects.top[].ci_alerts = [{kind: "deploy"|"ci", workflow, failures, url}]`. Alerta quando as
  últimas 2 ou mais execuções concluídas do workflow (de deploy ou CI, pelo nome/arquivo) falharam e a última falha
  tem até 7 dias; cancelada/pulada é ignorada. Fala: "Atenção: o deploy do X falhou nas N últimas execuções."

## API

- `GET/PUT /api/aurora/morning/settings`: acrescenta `metrics.sources[]` (`{id, name, base_url, enabled, has_token}`)
  e `github.has_token`; o PUT aceita `metrics_sources[]` (substitui a lista; `token` ausente mantém, `""` limpa) e
  `github_token` (`""` limpa).
- `POST /api/aurora/morning/metrics/test` (`{source_id?, base_url?, token?}`): testa a fonte com os valores do
  formulário; devolve só contagem, frescor e erro curto (nunca os valores).
- `POST /api/aurora/morning/github/test` (`{token?}`): valida o token (`GET /user`) e devolve o login.
- Permissões e restrição ao dono da agenda iguais às do Azure.

## Dados

- Migration `20261115_140000_morning_metrics`: `morning_settings.metrics_sources` (JSON, default `[]`) e
  `morning_settings.github_token_ciphertext` (Text, nulo). Rollback remove as duas colunas.

## Acceptance Criteria

- [x] AC1: registrar uma fonte nova exige só configuração na tela (nome, URL, token), sem código.
- [x] AC2: somente leitura: HTTP só `GET`; token de serviço de leitura; GitHub só `GET`.
- [x] AC3: falha de uma fonte é isolada e visível (`error`), sem afetar o briefing.
- [x] AC4: valores monetários e contagens com unidade explícita; token e métricas nunca em log nem em resposta de teste.
- [x] AC5: a fala cita no máximo 2 métricas e fonte velha (> 36 h) não é falada.
- [x] AC6: deploy/CI com 2+ falhas seguidas aparece na seção `projects` e na fala.

## Questões em aberto

- Aurora: ferramenta de leitura `metricas_negocio` (R0, `untrusted`, padrão `azure_atividades`) fica para uma spec própria.
- Granularidade além do dia anterior (semana/mês) e histórico.

## Out of Scope

- NOT: escrever nos produtos, acessar banco dos produtos, guardar chave Stripe, alertas de negócio proativos,
  previsões, gráficos no cockpit (spec própria).

## Dependencies

- `bom-dia-aurora.spec.md` (seções isoladas, `speech`).
- Endpoints `GET /admin/business-metrics` nos produtos (agentsia/Magnetus e ScoutManager), feitos em paralelo.
