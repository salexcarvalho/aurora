# ADR 0011 — Integrações pessoais com OAuth oficial

**Status:** Accepted
**Data:** 2026-07-14

## Contexto

O Aurora precisa consolidar Google Agenda, Gmail e e-mail Microsoft sem expor
senhas, copiar sessões do navegador ou acoplar a interface a APIs específicas.
Trechos de mensagens são dados sensíveis e conteúdo externo pode conter instruções
maliciosas contra os agentes.

## Decisão

- Usar Authorization Code + PKCE, estado aleatório de uso único e tokens cifrados.
- Google usa escopos `gmail.readonly` e `calendar.readonly`; Microsoft Graph usa
  `Mail.Read` delegado para contas pessoais e organizacionais.
- Implementar conectores assíncronos e um modelo interno comum de e-mail.
- Armazenar somente metadados e trecho limitado, com retenção de sete dias.
- Triagem por IA é opt-in, em lote, sem ferramentas e sempre pela fachada `llm.py`.
- O callback OAuth público vive sob `/api/auth/` e é autorizado pelo estado ligado
  ao usuário, com expiração e prevenção de replay.

## Consequências

- O proprietário precisa registrar aplicativos Google Cloud e Microsoft Entra.
- Contas Microsoft 365 podem depender de consentimento do administrador do tenant.
- Desconectar apaga tokens e caches locais; revogação remota continua disponível
  nos painéis de segurança dos provedores.
- Microsoft Calendar e operações de escrita exigirão novo ADR e novos escopos.
