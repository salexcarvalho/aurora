# ADR 0008 — Jobs locais duráveis e SSE retomável

- **Status:** Aceito
- **Data:** 2026-07-13
- **Decisores:** Usuário / Codex

## Contexto

O briefing era iniciado por `BackgroundTasks` e publicava eventos em uma fila
somente em memória. Reiniciar o backend interrompia o trabalho e impedia o
cliente de recuperar eventos emitidos. As ferramentas operacionais também não
possuíam um registro de execução idempotente.

O Aurora é uma aplicação local, com um backend e PostgreSQL já obrigatório.
Adicionar Redis, Celery ou outro broker aumentaria a operação sem benefício
proporcional neste estágio.

## Decisão

- PostgreSQL será a fonte de verdade para estado, checkpoint e eventos.
- Um dispatcher assíncrono no processo reivindica briefings com lease curto e
  renova o lease por heartbeat.
- Briefings interrompidos voltam a ser elegíveis quando o lease expira; agentes
  com mensagem persistida não são executados novamente.
- Eventos SSE recebem sequência monotônica e podem ser reemitidos usando
  `Last-Event-ID` ou `after`.
- Falhas funcionais ficam em `error` e exigem retry explícito, evitando custos
  LLM ou efeitos colaterais duplicados.
- A rota unificada de ferramentas recebe chave de idempotência e grava um
  ledger sanitizado. Conteúdo de tela, texto digitado e documentos não são
  persistidos no ledger.

## Consequências

- Reinícios deixam de perder o briefing e o navegador pode reconstruir a
  timeline.
- O desenho continua simples e adequado a uma instância local.
- O dispatcher não substitui uma fila distribuída para múltiplos hosts; essa
  evolução exigirá outro ADR.
- Automações com efeitos externos não são repetidas automaticamente.

## Rollback

A migração possui `downgrade()` que remove as tabelas de eventos/execuções e
as colunas de job. O contrato anterior pode voltar a usar `BackgroundTasks`,
mas briefings criados durante a nova versão perderiam os metadados de retomada.
