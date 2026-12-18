# ADR 0003 — Agentes com LLM real (OpenRouter/GPT-5) + modo degradado

- **Status:** Aceito
- **Data:** 2026-06-10
- **Decisores:** Usuário

## Contexto

A spec sugeria respostas mockadas/template no MVP (`docs/reference/TOOL_USE_ENGINE.md`: "primeira versão pode ser mockada"). O usuário decidiu por **LLM real desde o MVP**: cada agente gera respostas reais pelo provider LLM ativo, usando seu próprio system prompt.

## Decisão

- Usar um wrapper de LLM configurável com **OpenRouter como padrão** e Anthropic mantido como compatibilidade.
- **Modelos padrão:** Chief Agent `openai/gpt-5`, agentes especialistas `openai/gpt-5-mini` e consolidação `openai/gpt-5`.
- Cada agente recebe um **system prompt** derivado de `docs/reference/agents/NN-*.md` (papel, responsabilidades, formato de resposta fixo, limites).
- O LLM é instruído a responder em **JSON estruturado**: `{status, summary, suggested_actions[]}`.
- **Modo degradado:** se a chave do provider ativo estiver ausente, a engine cai para respostas template derivadas dos dados (projetos/tarefas). Mantém o app utilizável offline e torna os testes determinísticos.

## Consequências

- Requer `OPENROUTER_API_KEY` no `.env` para o modo completo padrão.
- Custo por briefing depende dos agentes selecionados e da consolidação. Mitigado usando GPT-5 Mini nos especialistas.
- Chamadas aos agentes rodam de forma assíncrona; falha de um agente vira status `Pendente` e **não** derruba o briefing (resiliência).
- Testes da engine usam o modo degradado para determinismo; testes de integração com LLM ficam atrás de um marcador `@pytest.mark.llm` (não rodam por padrão).

## Alternativas consideradas

- **Mock/template primeiro (original):** rejeitado — usuário quer poder real desde já. Mantido apenas como fallback.
