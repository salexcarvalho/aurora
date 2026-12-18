# Personal Integrations Spec

**Status:** Implemented
**Created:** 2026-07-14
**Agent roles:** backend-agent, frontend-agent, security-agent, qa-agent

## Objective

Conectar Google Agenda, Gmail e e-mail Microsoft ao Aurora com OAuth oficial,
normalizar os dados e compor notícias, clima e um digest diário falável.

## User Story

Como proprietário do Aurora, quero conectar várias contas pessoais e de trabalho
para consultar meu dia em um único cockpit sem compartilhar senhas ou conceder
permissões de escrita.

## Acceptance Criteria

- [x] Google usa OAuth com PKCE e escopos somente leitura para Gmail/Agenda.
- [x] Microsoft aceita contas pessoais e Microsoft 365 via Graph `Mail.Read`.
- [x] Tokens ficam cifrados no backend e nunca retornam à interface ou aos logs.
- [x] E-mails de todas as contas usam o contrato normalizado AÇÃO/INFO/RUÍDO.
- [x] Triagem por IA é opt-in por conta e tem fallback local determinístico.
- [x] Agenda, notícias, clima e digest continuam úteis sem um LLM configurado.
- [x] Voz e cliques oferecem os mesmos comandos pessoais.

## Out of Scope

- Enviar, responder, apagar, mover ou marcar e-mails.
- Microsoft Calendar, anexos e armazenamento do corpo integral das mensagens.
- Reutilização de cookies/sessões ChatGPT, Google ou Microsoft.

## Technical Notes

- `httpx` assíncrono, Authorization Code + PKCE e estado de uso único por 10 minutos.
- Retenção de trechos de e-mail por sete dias; 20 mensagens recentes por conta.
- Sincronização padrão: agenda 10 min, e-mail 15 min, notícias 30 min.
- Toda chamada de IA passa por `backend/app/services/llm.py`.
- Nova variável obrigatória para conexão: `INTEGRATION_CREDENTIAL_MASTER_KEY`.

## Affected Systems

| System | Impact |
|---|---|
| `backend/app/` | Modelos, OAuth, conectores, sincronização, APIs e RBAC |
| `frontend/src/` | Integrações, módulos pessoais, cockpit e voz |
| `backend/migrations/` | Tabelas reversíveis de integrações e caches |
| `.env.example` | Credenciais OAuth e políticas operacionais |

## Dependencies

- Blocked by: configuração de aplicativos Google Cloud e Microsoft Entra pelo usuário.
- Related ADR: `docs/adr/0011-personal-integrations-oauth.md`.

## Validation

```bash
cd backend && pytest
cd frontend && npm run test && npm run build
cd backend && alembic upgrade head && alembic downgrade -1 && alembic upgrade head
```

Resultado final: 306 testes Python e 107 testes Vitest aprovados, build TypeScript
aprovado, migração reversível validada em PostgreSQL, auditorias de dependências
sem vulnerabilidades conhecidas e smoke test Docker saudável. O teste contra
contas OAuth reais depende do cadastro externo descrito no runbook.
