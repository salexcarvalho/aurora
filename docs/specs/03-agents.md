# Spec 03 — Os 16 Agentes

Fonte: `docs/reference/AGENT_ROSTER.md`, `docs/reference/agents/*.md`, `docs/reference/configs/agents.json`.

## Roster

| # | id | Nome | Papel | Cor |
|---|---|---|---|---|
| 0 | `aurora` | Aurora | Orquestrador Central | blue |
| 1 | `bussola` | Bússola | Estratégia | slate |
| 2 | `atlas` | Atlas | Projetos | blue-red |
| 3 | `pilar` | Pilar | Arquitetura de Software | red-gold |
| 4 | `crivo` | Crivo | Testes e QA | green |
| 5 | `farol` | Farol | Marketing | black-red |
| 6 | `eco` | Eco | Redes Sociais | red-blue |
| 7 | `cume` | Cume | Carreira e Entregas | purple |
| 8 | `alicerce` | Alicerce | Infraestrutura e DevOps | electric-blue |
| 9 | `sentinela` | Sentinela | Segurança (veto) | black-violet |
| 10 | `vigia` | Vigia | Pesquisa e Tendências | orange |
| 11 | `acervo` | Acervo | Memória e Documentação | green-yellow |
| 12 | `lume` | Lume | Inovação Técnica e UX | violet |
| 13 | `sonda` | Sonda | Debug e Troubleshooting | orange-brown |
| 14 | `orbita` | Órbita | Comunicação e Follow-up | red-gray |
| 15 | `engrenagem` | Engrenagem | Automações Pequenas | red-black |

> Aurora é o **Chief Agent** e único ponto de entrada do usuário. Ele orquestra, roteia, consolida quando necessário e atualiza memória; não entra como um "card de relatório" no meio da timeline.

## Chief Agent

O serviço `backend/app/services/chief_agent.py` executa antes de qualquer especialista:

1. recupera memória do Aurora/usuário;
2. identifica o objetivo (`daily_briefing`, `task_feedback`, `task_status`, `targeted_agent_status`, `targeted_agent_chat`, `direct_chat`);
3. seleciona agentes por menção explícita, tarefa atribuída, prioridade e disponibilidade;
4. resolve conflitos de roteamento, como múltiplos agentes citados;
5. define política de contexto (`scoped` por agente ou amplo);
6. registra a decisão como memória `chief_plan`.

Regras de roteamento:

- agente citado explicitamente vence o fluxo amplo;
- `Eco`, `Pilar` e `Engrenagem` são resolvidos por aliases específicos, nunca por `Homem` isolado;
- rodadas de feedback com tarefas atribuídas chamam apenas os agentes donos das tarefas abertas;
- briefing diário amplo continua chamando todos os especialistas habilitados (`order > 0`) e permite consolidação final do Aurora;
- agentes desabilitados ou inexistentes não são executados.

## System prompt (montagem)

Cada agente (exceto a consolidação) recebe um system prompt construído a partir do seu `agents/NN-*.md`:

```txt
Você é {Nome}, agente "{Papel}" do Aurora Command Center pessoal do usuário.

Responsabilidades:
{responsabilidades do .md}

Limites (obrigatórios):
- Não executar ações críticas sem confirmação.
- Não inventar dados — use apenas o contexto fornecido.
- Não expor informações sensíveis (tokens, senhas, .env, dados de clientes).

Você receberá o contexto do dia (projetos, tarefas abertas, metas).
Responda SOMENTE com JSON válido no formato:
{ "status": "OK|Atenção|Crítico|Pendente",
  "summary": "<2–4 frases objetivas, em português>",
  "suggested_actions": ["<ação 1>", "<ação 2>", "<ação 3>"] }
```

## Mensagem do usuário (por agente)

Inclui: data atual, lista de projetos, tarefas abertas, metas de `nucleus/GOALS.json` e memórias da Memory Conclave. Em fluxos direcionados/feedback, o contexto é filtrado pelo Chief/Briefing para conter apenas tarefas, projetos e metas do agente.

## Saída normalizada

A engine valida o JSON; se inválido, tenta 1 reparo, senão registra `status: Pendente` com `summary` de erro. Cada saída vira um `briefing_message` (Spec 01) e um evento SSE (Spec 02).

## Consolidação (Aurora)

Modelo padrão `openai/gpt-5` via OpenRouter. Recebe todos os `summary`/`suggested_actions` e produz **top 3 prioridades** do dia (formato de `docs/reference/examples/briefing-output-example.md`). Os agentes especialistas usam `openai/gpt-5-mini`; overrides por env continuam disponíveis.
