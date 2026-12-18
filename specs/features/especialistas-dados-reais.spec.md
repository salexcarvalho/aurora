# Especialistas com dados reais e agenda no contexto do Aurora

Status: implementado (backend). Sem migration, sem mudança de contrato de API, `chief_agent.py` intocado.

## Problema
- Ferramentas que nunca tinham dado: Alicerce (`infra_status`, `log_triage`) e Sonda (`tracing`) chamavam `docker`, que não existe na imagem do backend; `vulnerability_scan` (Sentinela) não tinha fetch; `access_control` descrevia auditoria de RBAC mas só varria segredos; Atlas (`task_tracking`) dizia "prazos" mas buscava só `blocked` (igual ao Bússola).
- Dados existentes sem consumidor entre os especialistas: Radar IA, análise de Instagram, atalhos/execuções de automação e a agenda interna (`storage/agenda`).
- O contexto do dia do Aurora (`briefing._gather_context`) não tinha agenda, então briefing e conselho diziam "sem acesso".
- O `system_prompt` gravado pelo seed trazia "Limites (obrigatórios)" com as exclusões de escopo do manifesto, anulando o `chat_contract()`.

## Fontes agora (todas leitura, sem LLM extra, sem docker)
| Agente | Ferramenta | Fonte |
|---|---|---|
| Alicerce | `infra_status` | `uptime_checks`/`uptime_incidents` via `uptime_check.build_overview` (alvos de `config/monitors.yaml`) |
| Alicerce | `failure_triage` (ex-`log_triage`) | falhas de LLM/ferramentas em `performance_metrics` (24h) |
| Alicerce | `system_load` | `/proc` (inalterado) |
| Sonda | `latency_trace` (ex-`tracing`) | p95/máx por operação em `performance_metrics` (24h) |
| Sentinela | `secret_scan` (ex-`access_control`) | varredura de segredos literais em `backend/app` (vazio se não há código-fonte, em vez de "nenhum segredo") |
| Sentinela | `dependency_inventory` (ex-`vulnerability_scan`) | `importlib.metadata` das dependências de `jarvis-backend` + `frontend/package.json` se existir; sem base de CVE, e diz isso |
| Atlas | `task_tracking` | tarefas `open` por prazo, com atraso/vencimento (Bússola segue com `blocked`) |
| Atlas, Órbita | `agenda_overview` (novo) | agenda interna hoje/amanhã com conflitos e janelas livres (`agenda_sync` + `agenda_view`) |
| Vigia | `trend_research` | relatório mais recente do Radar IA (`radar_ia.latest_report`) |
| Eco | `social_planning` | última `InstagramAnalysisRun` (relatório já calculado por `instagram_analytics`) |
| Engrenagem | `small_automation` / `workflow_simplification` | `user_tool_shortcuts` (sem o destino) / `automation_executions` (7 dias, por ferramenta e status) |

Implementação: `services/agent_sources.py` (fetchers), `services/agenda_digest.py` (resumo da agenda), ligação em `services/agent_tools.py`, manifests em `docs/reference/configs/agent-manifests.json` (`tool_ids` sincronizados; a validação de `tools_for_agent` exige igualdade).

## Agenda no contexto do Aurora
`briefing.BriefingContext` (subclasse de `DayContext`, sem tocar `agent_registry.py`) acrescenta `agenda`: texto de hoje e amanhã, delimitado como dado não confiável (`injection_guard.wrap_untrusted`) e com segredos redigidos. Só entra para o dono da agenda (ou rotina sem usuário). Falha de leitura é logada e o briefing segue sem agenda. `_filter_context_for_agent` preserva o campo. A ferramenta `agenda_overview` só devolve dado quando o contexto já passou por esse filtro de dono.

## System prompt (seed)
`seed._build_system_prompt` passa a gravar apenas limites de segurança (sem push/merge/deploy/envio externo sem aprovação; sem expor segredos; sem inventar dados). As exclusões de escopo continuam no manifesto e chegam por `prompt_contract()` no briefing; a conversa usa `chat_contract()`. `docker-entrypoint.sh` roda `python -m app.seed.seed` a cada boot e o seed faz `existing.system_prompt = ...`, então basta reiniciar/rebuildar o backend: não há migração de dados.

## Decisão
- IDs de ferramenta renomeados onde o nome prometia o que não existia (`log_triage`, `tracing`, `access_control`, `vulnerability_scan`); nenhum outro código/frontend os referenciava.
- Fontes ficam em módulo próprio (`agent_sources.py`) para não inflar `agent_tools.py`; fetchers não têm `except` genérico, pois `build_tool_context` já isola e registra falhas.
- Chaves de roteamento por capacidade das novas ferramentas de agenda são frases específicas ("agenda interna"), para não desviar para Atlas/Órbita perguntas de agenda que a Aurora responde; `chief_agent.py` não foi alterado.
- Cume foi reposicionado depois como radar de carreira e entregas (`weekly_deliveries`, `review_pending`, `project_milestones`, `career_visibility`), sem funil de vendas.
- ADR em `.ai/decisions.md`: não editado (a pedido); registrar depois, se desejado.

## Testes
`backend/tests/test_agent_sources.py`, `test_agenda_digest.py`, `test_seed_system_prompt.py`, `test_agent_tools.py`, `test_agent_manifests.py`.
