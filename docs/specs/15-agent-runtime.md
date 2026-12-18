# Spec 15 — Agent Runtime Semi-Autônomo

Objetivo: elevar o Aurora de executor simples para runtime semi-autônomo com ciclo de validação e reexecução controlada.

## Ciclo

```txt
Objetivo
  → Planejamento pelo Chief Agent
  → Preparação de contexto e memória
  → Execução do agente
  → Validação do resultado
  → Correção automática quando retryable
  → Reexecução até o limite configurado
  → Conclusão
  → Registro em Memory Conclave + Obsidian
```

## Implementação

Arquivo principal: `backend/app/services/agent_runtime.py`.

O runtime envolve cada turno de agente executado pelo briefing:

- valida `status`, `summary` e `error_type`;
- considera retryable respostas `Pendente`, erro técnico, resumo vazio ou JSON não interpretável;
- gera comando de correção com escopo menor e exigência de JSON válido;
- reexecuta até `AGENT_RUNTIME_MAX_ATTEMPTS`;
- retorna o resultado final para persistência normal do briefing.

## Integração

O Chief Agent continua sendo a entrada:

1. `chief_agent.plan` seleciona agentes e define consolidação.
2. `briefing._prepare_agent_turns` recupera memória antes da execução.
3. `briefing._run_agent_turns` executa turnos independentes em paralelo quando permitido.
4. Cada turno chama `agent_runtime.run_cycle`.
5. `agent_runtime.record_outcome` registra resultado, falhas, correções e aprendizado em `AgentMemory` e exporta para Obsidian.

## Configuração

```bash
AGENT_RUNTIME_MAX_ATTEMPTS=2
```

O valor padrão significa: tentativa inicial + 1 reexecução corretiva.

## Segurança

- O runtime não executa ações destrutivas.
- Correção automática só reexecuta o mesmo agente com escopo menor.
- Ferramentas continuam passando pelas políticas existentes de confirmação.
- O conteúdo registrado resume falhas/correções, sem gravar dados sensíveis de tela ou comandos privados além do objetivo textual do briefing.

## Testes

- `test_agent_runtime.py`: sucesso direto, falha corrigida, falha após limite e registro em memória/Obsidian.
- `test_parallel_briefing.py`: política de independência, execução concorrente, fallback sequencial e timeout.
