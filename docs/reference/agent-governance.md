# Governança dos agentes

## Diagnóstico

Antes do ADR 0009, as personas de referência eram genéricas e repetiam as
mesmas responsabilidades. O mapa de ferramentas também havia deslocado quatro
papéis de negócio para áreas técnicas. Isso explicava sobreposição,
roteamento incorreto e consumo de tokens sem contexto.

## Matriz vigente

| Agente | Função exclusiva | Não substitui | Grupo |
|---|---|---|---|
| Aurora | objetivo, delegação, conflitos, top 3 | especialistas | orchestration |
| Bússola | estratégia e portfólio | gestão diária de tarefas | strategy |
| Atlas | projetos, prazos e responsáveis | estratégia | delivery |
| Pilar | arquitetura e dívida técnica | infraestrutura/QA | platform |
| Crivo | testes, aceitação e quality gate | autor da análise | quality |
| Farol | marketing e campanhas | segurança | growth |
| Eco | redes sociais e editorial | frontend | growth |
| Cume | carreira e entregas (PRs, reviews, marcos) | vendas, funil e observabilidade técnica | growth |
| Alicerce | infraestrutura, deploy e containers | arquitetura de aplicação | platform |
| Sentinela | segurança, acesso e segredos | marketing | platform |
| Vigia | pesquisa, tendências e cenários | decisão estratégica final | strategy |
| Acervo | memória e documentação | priorização | knowledge |
| Lume | inovação, UX e acessibilidade | arquitetura de backend | experience |
| Sonda | reprodução e causa raiz | mudanças destrutivas | platform |
| Órbita | comunicação e follow-up | decisão de domínio | delivery |
| Engrenagem | pequenas automações idempotentes | grandes workflows | automation |

## Fluxo

```txt
pedido/contexto
  → Aurora identifica objetivo
  → seleção determinística + relevância
  → isolamento de contexto por domínio
  → fan-out (LLM até o orçamento; restante determinístico)
  → quality gate estrutural do QA
  → SecurityGuard das ações
  → persistência/checkpoint
  → consolidação quando necessária
```

Não há necessidade atual de novos agentes permanentes de custo ou saúde. Essas
funções são serviços determinísticos (`performance`, provider router,
dispatcher e quality gate), evitando loops e chamadas recursivas.

## Baseline e metas

Baseline anterior: briefing diário podia disparar 15 turnos LLM mais 1
consolidação, e cada turno podia repetir conforme runtime/provider. O bundle
do frontend media aproximadamente 628 kB antes do code splitting.

Metas desta etapa:

- até 8 turnos LLM de especialista por briefing amplo;
- 0 turno LLM sem fato relevante;
- 1 consolidação no máximo e somente após uso de LLM;
- nenhum agente chamando outro agente diretamente;
- no máximo 3 ações por saída atual;
- toda falha explícita, limitada e recuperável.
