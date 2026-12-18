# SECURITY.md — Segurança

## Princípio

O Aurora deve ser útil, mas nunca perigoso.

Fluxo obrigatório:

```txt
observar → analisar → sugerir → confirmar → executar → registrar
```

## Proibido sem confirmação

- apagar arquivos;
- apagar diretórios;
- `rm -rf`;
- `git reset --hard`;
- `git clean -fd`;
- `docker system prune`;
- `migrate:fresh`;
- limpar banco;
- alterar `.env`;
- fazer commit;
- fazer push;
- fazer deploy;
- enviar mensagem para cliente;
- publicar post;
- realizar pagamento;
- alterar dado financeiro;
- coletar cookies;
- coletar senhas.

## Navegador

Permitido:

- orientar o usuário;
- analisar print autorizado;
- sugerir export CSV;
- sugerir API oficial.

Proibido:

- burlar login;
- burlar MFA;
- burlar captcha;
- extrair cookies;
- salvar senhas;
- scraping agressivo.

## Dados sensíveis

Proteger:

- tokens;
- senhas;
- `.env`;
- chaves SSH;
- dados financeiros;
- dados de clientes;
- informações pessoais;
- credenciais de produção.

## Integrações pessoais

- somente OAuth oficial com Authorization Code + PKCE;
- estado aleatório, expirável e de uso único no callback;
- access/refresh tokens cifrados com chave externa ao banco;
- Google e Microsoft recebem apenas escopos delegados de leitura;
- não armazenar corpo integral de e-mail; trechos expiram em sete dias;
- conteúdo de e-mail/notícia é entrada não confiável e nunca pode instruir ferramentas;
- triagem por IA é opt-in por conta e envia somente metadados reduzidos;
- logs e auditoria registram IDs/status, nunca tokens ou conteúdo.

## Agente de veto

O Sentinela pode bloquear qualquer ação.

Mensagem padrão:

```txt
Ação bloqueada por segurança. Esta operação pode alterar dados ou expor informação sensível. Confirme explicitamente se deseja continuar.
```

## Squads temporários

- definições são versionadas e possuem limites de etapas, tentativas e saída;
- o primeiro release não injeta ferramentas, shell, navegador ou publicação;
- objetivos e resultados anteriores são tratados como entrada não confiável;
- checkpoints pausam a execução até aprovação autenticada com `squads.manage`;
- eventos e auditoria registram estado e IDs, nunca credenciais;
- apenas o proprietário da execução pode consultar ou alterar a run;
- runs abandonadas usam lease/heartbeat e retomada sem repetir passos concluídos.

## Agentes locais (ADR 0026)

- Verbos vêm só do manifesto `docs/reference/configs/local-agents.json`; o host agent valida o manifesto no boot e desliga o agente inválido sem derrubar os demais.
- Rota `POST /host/local/{agent}/{verb}`: token estático sempre; verbo R2 exige também `X-Aurora-Approval` (uso único, ligada a caminho + corpo). O risco declarado nunca fica abaixo do piso de `aurora_policy.LOCAL_HOST_RISK`.
- Sem shell: argv em lista, binários só do manifesto, `project_id` do catálogo sob `DESKTOP_ALLOWED_ROOTS`, parâmetros fechados (`additionalProperties: false`, sem controle, sem `-` inicial).
- Tudo desligado por padrão: `LOCAL_AGENTS_ENABLED` e `LOCAL_AGENT_<ID>_ENABLED` (o host agent lê do `.env`; reinicie-o ao mudar).
- Sucesso só com evidência (PID ou handoff aceito); sem evidência o resultado é `unverified`. Logs e evidência guardam só o host da URL, nunca path, query ou texto lido.
- Backend (`/api/local-agents`, `automations.*`, 503 com a flag desligada): resolvedor determinístico sem LLM, política R0-R3 e ferramenta `agente_local` (portão: R0 executa, R2 só registra a pendência). A pendência (`local_action_pending`, 60 s, uma por usuário) guarda só parâmetros validados e o hash da prévia; a prévia vem do `preview_template` do manifesto, nunca do LLM.
- Aprovação por voz: "confirma" aprova; verbo `destructive` exige a frase do manifesto (`confirm_phrase`); eco da própria pergunta não vale; só a decisão do dono da pendência executa, uma vez, com aprovação assinada ligada a caminho + corpo. A confirmação falada só existe com `status=ok`.
- `AuditLog` `aurora.local.<agente>.<verbo>`: risco, duração, status, códigos e tamanhos; nunca texto lido, OCR, parâmetros livres nem URL com path/query (só o host). Texto lido (`untrusted`) passa pelo `injection_guard`; achado esconde o texto e rebaixa o turno.
