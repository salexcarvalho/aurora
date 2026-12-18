# ADR 0009 — Governança de agentes, quality gate e orçamento de chamadas

- **Status:** Aceito
- **Data:** 2026-07-13
- **Decisores:** proprietário do projeto / Codex

## Contexto

Os 16 agentes existiam no banco, em documentos de persona e em um mapa de
ferramentas separado. Essas fontes divergiram: agentes de Marketing, Social,
Métricas e QA passaram a receber ferramentas de Segurança, Frontend,
Observabilidade e Performance. Além disso, o briefing diário amplo executava
todos os especialistas com LLM mesmo quando não havia fato do domínio.

A auditoria do repositório Squads100 encontrou conceitos úteis de manifesto,
fan-out, checkpoints e revisão separada. Não foi encontrada licença declarada,
e alguns fluxos contêm sessões persistentes, identificadores pessoais e ações
externas. Por isso não há importação de código, prompt ou configuração.

## Decisão

- Adotar `agent-manifests.json` como contrato operacional versionado, ligado à
  identidade canônica do agente pelo `agent_id`.
- Cada manifesto declara grupo, responsabilidades, exclusões, ferramentas,
  contrato de saída e limites.
- Corrigir `agent_tools.py` para refletir os papéis oficiais e usar comparação
  por limite de palavra/frase no roteamento.
- Manter todos os especialistas visíveis no briefing amplo, mas permitir LLM
  somente aos relevantes até `BRIEFING_MAX_LLM_AGENT_CALLS`.
- Agentes fora do orçamento respondem de forma determinística usando apenas
  fatos do contexto isolado e não geram memória operacional redundante.
- Validar a saída com contrato Pydantic estrito.
- O agente marcado como `quality_gate` no manifesto (QA) é o responsável
  lógico pela revisão. O gate é determinístico e não cria uma chamada LLM
  adicional.
- A consolidação usa LLM somente se ao menos um especialista usou LLM.

## Metas e guardrails

- máximo padrão: 8 turnos LLM de especialistas por briefing amplo;
- zero chamadas de especialista quando não há contexto relevante;
- no máximo 3 ações por agente conforme manifesto;
- nenhuma ferramenta fora do manifesto;
- falha estrutural é retryable até o limite do runtime e depois fica explícita;
- configuração anterior pode ser restaurada elevando o orçamento para 15 e
  desabilitando o quality gate.

## Consequências

- Menor custo e menor risco de respostas genéricas/duplicadas.
- Mudanças de papel passam a exigir atualização coerente de manifesto e
  ferramenta, coberta por teste.
- Briefings antigos retomados preservam a política persistida no `plan_json`.
- O gate não substitui avaliação humana de conteúdo de alto impacto.

## Rollback

Reverter o serviço de manifestos, restaurar o mapa anterior e definir o Chief
como contexto amplo. Não há mudança de schema. Planos já persistidos têm
defaults compatíveis no restore.
