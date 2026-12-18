# ADR 0007 — Roteador de IA multi-provider

**Status:** Accepted  
**Data:** 2026-07-13

## Contexto

O módulo LLM original selecionava apenas OpenRouter ou Anthropic por variável de
ambiente. Retry, parsing e erros estavam acoplados ao provider, sem fallback,
circuit breaker, uso real de tokens ou troca de modelos pela interface.

## Decisão

- Manter `services/llm.py` como fachada única para todos os agentes.
- Normalizar resultado, uso e erros em `llm_contracts.py`.
- Centralizar retry seletivo, fallback e circuit breaker em `llm_runtime.py`.
- Usar Responses API para OpenAI e Chat Completions para OpenRouter, NVIDIA e
  endpoints compatíveis; manter o SDK Anthropic.
- Persistir configurações em `ai_provider_configs`. Credenciais são cifradas por
  AES-GCM com `AI_CREDENTIAL_MASTER_KEY`, que permanece fora do banco.
- Não reutilizar nem ler credenciais internas do ChatGPT/Codex. A sessão Codex
  só pode ser usada pela interface oficial `codex exec`/SDK em tarefas de código.
- Restringir endpoints oficiais a seus hosts conhecidos; endpoints genéricos
  exigem allowlist explícita.

## Consequências

- A interface pode selecionar modelos e fallback sem mudança de código.
- Erros de autenticação, cota, rate limit, conexão e timeout ficam distinguíveis.
- Custos são calculados com tokens reais quando o provider os informa e preços
  configurados pelo usuário; o orçamento bloqueia novas chamadas após o limite.
- A rotação da chave-mestra exige recadastrar as credenciais cifradas.
