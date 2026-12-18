# Spec 17 — Governança e custo dos agentes

## Fontes de verdade

- Identidade e aliases: `backend/app/services/agent_identity.py` + tabela
  `agents`.
- Papéis e seed: `docs/reference/configs/agents.json`.
- Contrato operacional:
  `docs/reference/configs/agent-manifests.json`.
- Implementação das ferramentas: `backend/app/services/agent_tools.py`.
- Seleção e orçamento: `backend/app/services/chief_agent.py`.
- Contrato de resposta: `AgentOutputPayload` em `agent_registry.py`.
- Gate: `backend/app/services/agent_quality.py`.

O startup/seed deve falhar de forma explícita se o manifesto estiver ausente ou
inválido. Os testes comparam todos os ids e ferramentas.

## Grupos de capacidade

```txt
Aurora (orchestration)
├── strategy: Bússola, Vigia
├── delivery: Atlas, Órbita
├── growth: Farol, Eco, Cume
├── platform: Pilar, Alicerce, Sentinela, Sonda
├── knowledge/experience: Acervo, Lume
└── quality/automation: Crivo, Engrenagem
```

Esses grupos organizam responsabilidade; não criam novos agentes nem uma
hierarquia extra de chamadas.

## Seleção e orçamento

1. Menção explícita e `target_agent_id` têm prioridade.
2. Tarefas com `assignee_agent_id` selecionam o dono.
3. Palavras/frases de capacidade são comparadas com limite de token.
4. No briefing amplo, todos permanecem na resposta, mas cada um recebe
   contexto isolado por vínculo ou capacidade.
5. O Chief calcula relevância determinística e marca cada assignment como
   `llm` ou `deterministic`.
6. O número de assignments `llm` não excede
   `BRIEFING_MAX_LLM_AGENT_CALLS`.
7. A consolidação não chama modelo quando todos os resultados são
   determinísticos.

O orçamento limita turnos de especialista. Retry do runtime, tentativas por
provider, timeout, tokens e orçamento mensal continuam controlados pelas
configurações já existentes.

## Contrato de saída

```json
{
  "status": "OK|Atenção|Crítico|Pendente",
  "summary": "texto não vazio",
  "suggested_actions": ["até o limite do manifesto"]
}
```

Campos extras, status desconhecido, listas acima do limite estrutural ou JSON
inválido são rejeitados. O runtime tenta novamente com instrução corretiva.

## Quality gate

O manifesto marca exatamente um agente como gate. A implementação valida:

- status e resumo;
- tamanho e duplicidade de ações;
- limite específico do agente;
- sobreposição suspeita entre relatórios por similaridade Jaccard.

A revisão é determinística e não executa ferramentas. O gate aponta critérios
falhos; ele não reescreve o resultado de outro especialista.

## Testes

- `test_agent_manifests.py`: completude e coerência de ferramentas;
- `test_agent_tools.py`: papéis corretos e limites de palavra;
- `test_chief_agent.py`: visibilidade, relevância e orçamento;
- `test_agent_registry.py`: contrato estruturado;
- `test_agent_quality.py`: aprovação/rejeição;
- testes de briefing: persistência e retomada da política.
