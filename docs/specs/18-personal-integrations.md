# Spec 18 — Integrações pessoais

## Capacidades

- Google Agenda e Gmail por OAuth oficial, com múltiplas contas.
- Outlook/Hotmail/Live e Microsoft 365 Mail/Calendar pelo Microsoft Graph.
- Caixa normalizada AÇÃO/INFO/RUÍDO, radar RSS, Open-Meteo e digest diário.
- Comandos de voz locais para consultas e atualização, sem chamada de IA.

## Segurança

- Authorization Code + PKCE; estado de uso único com expiração de 10 minutos.
- Tokens cifrados com AES-GCM e `INTEGRATION_CREDENTIAL_MASTER_KEY`.
- Escopos de leitura, triagem por IA opt-in e nenhum corpo integral persistido.
- Callback OAuth é a única rota pública do módulo e depende do estado vinculado
  ao usuário; demais rotas exigem `integrations.read` ou `integrations.manage`.

## Contratos

- `/api/integrations`: disponibilidade, início OAuth, contas, sync e disconnect.
- `/api/auth/integrations/{provider}/oauth/callback`: conclusão OAuth e redirect.
- `/api/personal`: e-mails, agenda, notícias, preferências, resumo e digest.

## Sincronização e retenção

- Conta falha de forma isolada; status distinguem reautorização, consentimento,
  limite temporário e erro interno.
- Agenda: 10 minutos; e-mail: 15; notícias: 30.
- Até 20 e-mails recentes por conta, trecho de 500 caracteres e retenção de 7 dias.
- Digest automático uma vez ao dia no navegador; clique e voz podem forçar nova versão.
