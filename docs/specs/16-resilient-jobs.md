# Jobs resilientes, briefing retomável e automações idempotentes

## Objetivo

Permitir que o Aurora sobreviva a reinícios do backend sem perder briefings
parciais e forneça evidência durável das ferramentas operacionais.

## Contratos

### Briefing

- `POST /api/briefing/run` cria estado `queued` e retorna `202`.
- O dispatcher muda `queued -> running` apenas após adquirir o lease.
- `GET /api/briefing/{id}/stream` reenvia eventos persistidos em ordem.
- `Last-Event-ID` e `?after=N` retomam a partir da sequência confirmada.
- `POST /api/briefing/{id}/retry` recoloca jobs em `error` na fila.
- Estados terminais: `completed` e `error`.

### Automações

- `POST /api/automations/tools/execute` aceita `idempotency_key` opcional.
- Repetir a mesma chave e o mesmo fingerprint retorna o resultado persistido.
- Reutilizar a chave para outra operação retorna `409`.
- `GET /api/automations/executions` e `/{id}` expõem somente metadados e
  evidência sanitizados.
- Execuções encontradas em `running` durante startup tornam-se `interrupted`;
  nenhum efeito externo é repetido automaticamente.

## Segurança

- Consultas de briefing e execução são limitadas ao usuário autenticado.
- O payload persistido usa a mesma sanitização de auditoria.
- Imagens, OCR, texto digitado, prompts e conteúdo exportado não entram no
  ledger.
- Mensagens de erro persistidas contêm classe/código, não payload externo.

## Critérios de aceite

- Eventos anteriores são reemitidos depois de reconexão.
- Um briefing parcial pula agentes já persistidos.
- Lease expirado pode ser reivindicado por outro worker.
- Retry explícito preserva mensagens concluídas.
- Chave de idempotência impede execução duplicada.
- Upgrade, downgrade e novo upgrade da migração funcionam no PostgreSQL.
