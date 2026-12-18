# Revisão da arquitetura de agentes e compatibilidade com Squads100

## Diagnóstico executivo

O Aurora tem três conceitos distintos que não devem ser misturados:

1. **16 agentes de domínio em runtime**: registros do banco, identidades,
   manifestos, ferramentas de leitura e turnos de briefing.
2. **12 papéis operacionais em `agents/`**: instruções para uma pessoa ou CLI
   trabalhar no repositório. Eles não são seed, não participam do briefing e
   não consomem tokens do produto.
3. **squads temporários**: workflows persistentes, sequenciais e limitados que
   reutilizam os agentes de domínio sem criar novas identidades permanentes.

A estrutura atual já possui o padrão correto de orquestrador central. Agentes
não chamam outros agentes. O Chief seleciona, o dispatcher executa e o Crivo
aplica o gate lógico de qualidade. O runtime limita tentativas e registra
falhas; squads possuem lease, heartbeat, checkpoints e estados terminais.

No briefing amplo os 15 especialistas continuam visíveis, mas apenas os mais
relevantes podem usar LLM, até `BRIEFING_MAX_LLM_AGENT_CALLS` (oito por padrão).
Os demais geram resposta determinística. A consolidação pode acrescentar uma
chamada. Isso impede explosão de custo, embora ainda exista custo de I/O e
poluição visual por preparar todos os especialistas.

## Avaliação dos 16 agentes

| Agente | Responsabilidade efetiva | Sobreposição controlada | Recomendação |
|---|---|---|---|
| Aurora | objetivo, roteamento, conflitos e top 3 | Bússola em prioridades | manter como único orquestrador; nunca executar ferramentas de domínio diretamente |
| Bússola | estratégia, portfólio e trade-offs | Atlas em projetos; Vigia em cenários | manter no núcleo; exigir decisão executiva, não plano operacional |
| Atlas | entrega, prazos, responsáveis e bloqueios | Órbita em follow-up | manter no núcleo como dono do estado de execução |
| Pilar | arquitetura, contratos e dívida técnica | Alicerce, Sonda e Lume | manter no núcleo; excluir operação, debug e UX conforme manifesto |
| Crivo | critérios de aceite, regressão e gate | Renatas/revisores do Squads100 | manter como único gate global; revisores de squad viram etapas, não agentes permanentes |
| Farol | posicionamento, aquisição e campanha | Eco e Cume | manter sob demanda no grupo Growth |
| Eco | conteúdo, calendário e distribuição social | Farol | manter sob demanda; nenhuma publicação automática |
| Cume | carreira e entregas (PRs, reviews, marcos) | Bússola em KPI; Atlas em prazos | reposicionado: usa tarefas, Orca, sinais Azure/GitHub e projetos ativos; sem dado, diz "sem dados" |
| Alicerce | infraestrutura, containers e disponibilidade | Sonda em logs; Pilar em plataforma | manter sob demanda e somente leitura por padrão |
| Sentinela | auth, segredos, RBAC e risco | Crivo em validação; Alicerce em operação | manter no núcleo de mudanças sensíveis |
| Vigia | pesquisa, tendências e cenários | Bússola em estratégia | manter sob demanda; toda fonte externa precisa de conector autorizado |
| Acervo | memória, decisões e documentação | Órbita em registro | manter no núcleo de recuperação; Obsidian externo somente leitura |
| Lume | UX, acessibilidade, inovação e DX | Pilar no frontend | manter sob demanda como especialista de experiência |
| Sonda | reprodução, causa raiz e recuperação | Alicerce em logs; Pilar em código | manter sob demanda; diagnóstico não implica correção automática |
| Órbita | comunicação, responsáveis e follow-up | Atlas em entrega | candidato a capacidade do grupo Delivery; preservar como identidade enquanto voz/tarefas ainda o referenciam |
| Engrenagem | automações pequenas e reversíveis | todos podem sugerir automação | candidato a capacidade/ferramenta; execução continua no catálogo central auditado |

### Organização recomendada

- **Núcleo permanente**: Aurora, Bússola, Atlas, Pilar,
  Crivo, Sentinela e Acervo.
- **Especialistas sob demanda**: Growth (Farol, Eco, Cume),
  Alicerce, Vigia, Lume, Sonda, Órbita e Engrenagem.
- **Quality gate único**: Crivo. Um workflow pode ter uma etapa de revisão, mas
  ela não deve criar um segundo ciclo recursivo de aprovação.
- **Ferramentas centrais**: automação, browser, desktop e conectores pertencem
  ao catálogo auditado. O agente recebe permissão de uso; não possui um
  executor particular.

Nenhum agente deve ser removido agora. IDs aparecem em tarefas, memórias,
aliases de voz, URLs e artefatos. A transição segura é medir uso e custo por 30
dias, ocultar especialistas inativos no briefing amplo e só depois considerar
uma migração de identidade com compatibilidade retroativa.

## Comunicação, loops e consumo

O fluxo permitido é unidirecional:

```text
usuário → Aurora/Chief → plano limitado → especialistas independentes
        → quality gate determinístico → consolidação → relatório
```

Para squads:

```text
usuário → definição versionada → passo → artefato → checkpoint humano
        → próximo passo → estado terminal
```

Controles já presentes:

- no máximo duas tentativas por turno/etapa;
- timeout por agente;
- orçamento de chamadas e de tokens;
- turnos paralelos somente sem dependências;
- lease/heartbeat e retomada de jobs;
- agentes não recebem ferramenta nos squads atuais;
- nenhuma chamada direta entre agentes;
- saída estruturada, quality gate e fallback determinístico.

Melhoria futura, dependente de revisão do `chief_agent.py`: no briefing diário,
preparar apenas especialistas com tarefa, menção ou relevância positiva e
representar os demais como “não acionados”. Isso reduz I/O e ruído sem mudar o
orçamento de LLM.

## Compatibilidade com o Squads100

Foram identificados 12 squads no diretório fornecido. Os prompts, executores,
`state.json`, sessões e dependências externas não foram importados. Três
conceitos compatíveis já foram reimplementados em
`docs/reference/configs/squads.json`:

- **Conselho de Marketing**: posicionamento → distribuição → métricas → risco
  → recomendação executiva;
- **Estúdio de Conteúdo**: pesquisa → editorial → experiência → qualidade;
- **Conselho Web/UX**: UX → arquitetura de interface → quality gate.

| Fonte Squads100 | Conceito aproveitável | Situação no Aurora |
|---|---|---|
| `conselho-marketing` | checkpoint inicial e parecer multiárea | aproveitado no Conselho de Marketing |
| `webdesigner` | brief → conversão → design → implementação → revisão | parcialmente aproveitado no Conselho Web/UX; Firebase/Stitch não entram |
| `conteudo-ia-wil` | pauta, pesquisa, hooks, revisão e aprovação | núcleo conceitual aproveitado; publicação excluída |
| `ebook-ia-wil` | curadoria, estrutura, redação e revisão longa | futuro squad de conteúdo longo, sem geração automática de HTML inicialmente |
| `estrategia-ads` | audiência, criativo, funil, concorrência e orçamento | futuro conselho analítico somente leitura |
| `meta-ads-analyst` | métricas → dados → criativo → estratégia → veredito | futuro; exige contrato normalizado de métricas e API oficial |
| `espiao-meta-ads` | pesquisa competitiva e veredito | não importar browser/session; reavaliar somente com fontes autorizadas |
| `google-ads-manager` | relatório e gestão de campanha | incompatível agora: inclui mutação de campanha e Telegram |
| `meta-criativos-massa` | brief, hooks, variações e revisão | futuro após existir storage de artefatos e gerador de imagem governado |
| `video-wil` | roteiro, mídia, edição, legendas, dublagem e checkpoints | futuro; dependências pesadas, arquivos grandes e múltiplos executores |
| `videos-animados-2` | sessão retomável, polling e aprovação de mídia | aproveitar depois o conceito de resume; browser e sessão não são compatíveis |
| `dark-mystery-youtube` | roteiro, cenas, TTS, imagens, composição e copy | futuro; exige proveniência, licenças de mídia e pipeline isolado |

## Gates para novos squads

Antes de adicionar qualquer fluxo do Squads100:

1. converter YAML/prompt para a definição declarativa limitada do Aurora;
2. mapear papéis para agentes existentes, sem criar identidade permanente por
   etapa;
3. declarar entradas, artefatos, limite de passos, tentativas e tokens;
4. substituir browser/session scraping por API oficial ou fonte autorizada;
5. isolar arquivos grandes fora do banco e registrar proveniência/licença;
6. inserir checkpoint antes de publicação, gastos, mensagens ou mutações;
7. criar testes de retomada, replay, cancelamento e idempotência;
8. revisar segurança e direitos sobre conteúdo antes de habilitar ferramentas.

## Conclusão

Os 16 agentes não precisam ser multiplicados pelos papéis do Squads100. A
arquitetura sustentável é manter identidades estáveis, ativar especialistas sob
demanda e expressar produção complexa como squads temporários. O próximo ganho
real não vem de novos personagens, mas de melhor roteamento, métricas de uso e
catálogos de ferramentas com escopo, confirmação e auditoria.
