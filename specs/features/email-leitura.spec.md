# Leitura de e-mail (Gmail e Outlook) para Aurora e Órbita

Status: implementado. Sem migration. Sem credencial no repositório. Somente leitura.

## Problema
- Aurora e Órbita diziam "integração de e-mail não está conectada" de forma incondicional, mesmo havendo código de OAuth/sync pronto.
- `email_messages` ficava vazia: Google/Microsoft nunca foram configurados (`GOOGLE_CLIENT_ID`/`MICROSOFT_CLIENT_ID` vazios) e ninguém conectou conta.
- A única conta em `integration_accounts` era `outlook-web` (agenda por arquivo local, `token_ciphertext="local-file"`) em `error`/`credential_vault`.

## Diagnóstico do `outlook-web`
`agenda_sync` cria a conta com `status="local_file"` para ficar fora do polling. O cockpit lista todas as contas e oferece o botão de sincronizar; ele chama `integration_sync.sync_account`, que tenta decifrar `local-file` no cofre AES-GCM, falha com `IntegrationVaultError` e grava `status="error"`, `error_code="credential_vault"`. Com `error` a conta passava a entrar no polling do dispatcher e repetia a falha. Evidência: `audit_logs` com `integrations.account.sync` em `error` e `error_message = "Não foi possível decifrar a credencial da integração."`. Não é problema de chave mestra nem de OAuth.

## Escopo
1. Correção do `outlook-web`: `POST /integrations/accounts/{id}/sync` recusa provedor fora de `google`/`microsoft` (422); o dispatcher só pega `OAUTH_PROVIDERS`; `restore_local_accounts` (a cada tick) devolve a `local_file` as contas não OAuth marcadas por esse erro; o front não mostra o botão de sync nelas.
2. Caminho de leitura (já existente, validado): OAuth PKCE (`gmail.readonly`, `Mail.Read`), `integration_sync` periódico (15 min, 20 mensagens da caixa de entrada, retenção 7 dias), gravação em `email_messages`, triagem `acao|info|ruido` (heurística local; IA só opt-in por conta).
3. `services/email_reader.py`: consulta somente leitura ao cache local (`mail_status`, `query_messages`, `inbox_summary`). Devolve assunto, remetente, trecho curto (160), balde e resumo; nunca corpo; segredos redigidos; sempre filtrado por `user_id`.
4. Ferramenta Aurora `emails` (R0, `untrusted`): `modo` (`nao_lidos` padrão, `recentes`, `importantes`), `remetente`, `assunto`, `dias` (1-30), `limite` (1-20). Sem conta: `conectado:false` + aviso. Saída entre `<<<DADOS_NAO_CONFIAVEIS fonte=emails>>>`; achado de injeção rebaixa o turno (V5). Registrada em `aurora_policy.TOOL_RISK`.
5. Identidade: `aurora_identity` e `CHAT_RULE` só afirmam "não conectada" quando a ferramenta/contexto disser isso; com conta conectada nunca. Nenhuma capacidade de enviar/responder/arquivar/apagar.
6. Órbita: `DomainTool` `email_inbox` (read) → `agent_sources.fetch_emails`; manifesto `docs/reference/configs/agent-manifests.json` sincronizado (tool_ids, responsabilidade, exclusão). `BriefingContext.user_id` leva o usuário até o fetcher.

## Fora de escopo
Enviar, responder, arquivar, apagar, marcar como lido; corpo completo do e-mail; busca no servidor do provedor (a busca é sobre o cache local: as últimas 20 mensagens da caixa de entrada por sync, 7 dias); `aurora_context.py` (agenda_guidance ainda cita "Gmail/Google Calendar não estão conectadas": ajuste fica com quem mantém esse arquivo).

## Decisão
Reaproveitar a infraestrutura OAuth/sync/triagem existente em vez de criar uma nova (ADR 0011), com escopos exclusivamente de leitura e `httpx` (sem SDK nem pacote novo). O LLM só recebe metadados e trecho curto, em delimitadores de dado não confiável, e a ferramenta é por usuário (`actor_id`), não só do dono. O estado "conectado" vem da tabela, não de texto fixo no prompt. O `outlook-web` continua sendo conta de agenda por arquivo, fora do OAuth; a correção é impedir que o sync OAuth a toque, sem apagar dados.

## Testes
`backend/tests/test_email_reading.py` (serviço, ferramenta, injeção, isolamento por usuário, Órbita, escopos read-only, conectores só GET, `outlook-web`) + `test_aurora_tools.py` (R0 inclui `emails`) + `IntegrationSettings.test.tsx`.

## Ação do usuário
Ver `docs/runbooks/personal-integrations.md`, seção "Passo a passo para ler e-mail".
