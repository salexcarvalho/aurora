# Runbook — Google, Gmail, Microsoft Mail e Calendar

As integrações usam OAuth oficial, permissões delegadas e acesso somente leitura.
O Aurora nunca solicita senha, cookie ou sessão existente do navegador.

## 1. Chave de cifra

Gere uma chave exclusiva e coloque no `.env` real, nunca no repositório:

```bash
openssl rand -base64 48
```

Use o resultado em `INTEGRATION_CREDENTIAL_MASTER_KEY`. Trocar essa chave invalida
os tokens já cifrados; nesse caso, desconecte e conecte as contas novamente.

## 2. Google Cloud

1. Crie ou selecione um projeto no Google Cloud Console.
2. Ative Gmail API e Google Calendar API.
3. Configure a tela de consentimento OAuth; em modo de teste, adicione sua conta
   como usuário de teste.
4. Crie uma credencial **OAuth Client ID — Web application**.
5. Cadastre exatamente o redirect configurado em `GOOGLE_REDIRECT_URI`, por padrão:
   `http://localhost:56173/api/auth/integrations/google/oauth/callback`.
6. Preencha `GOOGLE_CLIENT_ID` e `GOOGLE_CLIENT_SECRET` no `.env`.

O botão Gmail pede `gmail.readonly`; o botão Agenda pede `calendar.readonly`.
Conectar a mesma conta duas vezes soma as capacidades consentidas.

## 3. Microsoft Entra

1. Em Microsoft Entra → App registrations, registre um aplicativo.
2. Selecione **Accounts in any organizational directory and personal Microsoft
   accounts**.
3. Em Authentication, adicione uma plataforma Web com o redirect definido em
   `MICROSOFT_REDIRECT_URI`.
4. Crie um client secret e copie seu valor imediatamente.
5. Em API permissions, adicione permissões delegadas `User.Read`, `Mail.Read` e
   `Calendars.Read`.
6. Preencha `MICROSOFT_CLIENT_ID`, `MICROSOFT_CLIENT_SECRET` e mantenha
   `MICROSOFT_TENANT=common`.

Contas corporativas podem exibir `consent_required` quando a política do tenant
exigir aprovação do administrador. O Aurora não tenta contornar essa política.
Os botões Microsoft Mail e Microsoft Agenda pedem as permissões separadamente;
conectar a mesma conta novamente soma as capacidades consentidas.

## 4. Ativação

```bash
docker compose up -d --build
docker compose logs -f backend
```

Abra **Segurança → Integrações pessoais**, conecte as contas e use o botão de
sincronização. Agenda atualiza a cada 10 minutos, e-mail a cada 15 e notícias a
cada 30. Quando a mesma conta Google reúne agenda e e-mail, prevalece o menor
intervalo para não atrasar compromissos. Isso vale para contas Google e
Microsoft. Triagem por IA começa desligada em cada conta.

O `FRONTEND_ORIGIN` deve apontar para a URL realmente aberta no navegador:
`http://localhost:56173` no Docker Compose ou `http://localhost:5173` no Vite.

## 5. Erros e revogação

| Estado | Ação |
|---|---|
| `reauth_required` | Conecte a conta novamente. |
| `consent_required` | Revise consentimento ou solicite aprovação ao administrador. |
| `rate_limited` | Aguarde; o sincronizador tenta novamente. |
| `configuration` | Confira client ID, secret, redirect e chave-mestra. |

Desconectar apaga tokens e caches locais. Para revogação remota, remova o acesso
do aplicativo na página de segurança da conta Google ou Microsoft.

## 6. Passo a passo para ler e-mail (Gmail e Outlook, somente leitura)

O Aurora só lê. Ele nunca envia, responde, arquiva nem apaga e-mail, e não pede
senha. A Aurora e o Órbita passam a ver assunto, remetente e um trecho curto
dos e-mails sincronizados (nunca o corpo completo).

### 6.1 Gmail
1. No Google Cloud Console, crie um projeto e ative a **Gmail API**.
2. Em **Google Auth Platform → Público-alvo**, deixe o app em modo de teste e
   adicione seu Gmail em **Usuários de teste**.
3. Em **Acesso a dados**, adicione somente o escopo `.../auth/gmail.readonly`
   (os escopos `openid`, `email` e `profile` já vêm junto).
4. Em **Clientes**, crie um **ID do cliente OAuth → Aplicativo da Web** com a URI
   de redirecionamento autorizada exatamente igual a:
   `http://localhost:56173/api/auth/integrations/google/oauth/callback`
5. No `.env` real (nunca no git), preencha `GOOGLE_CLIENT_ID`,
   `GOOGLE_CLIENT_SECRET` e `GOOGLE_REDIRECT_URI` com a mesma URL do passo 4.

### 6.2 Outlook / Microsoft 365
1. No portal Azure, **Microsoft Entra ID → Registros de aplicativo → Novo**.
2. Tipos de conta: **Qualquer diretório organizacional e contas Microsoft
   pessoais**.
3. **Autenticação → Adicionar plataforma → Web** com a URI:
   `http://localhost:56173/api/auth/integrations/microsoft/oauth/callback`
4. **Certificados e segredos → Novo segredo do cliente**; copie o **Valor** na hora.
5. **Permissões de API → Microsoft Graph → Delegadas**: `User.Read` e `Mail.Read`
   (acrescente `Calendars.Read` só se também quiser a agenda). Não adicione
   `Mail.ReadWrite` nem `Mail.Send`.
6. No `.env` real, preencha `MICROSOFT_CLIENT_ID` (ID do aplicativo),
   `MICROSOFT_CLIENT_SECRET`, `MICROSOFT_TENANT=common` e `MICROSOFT_REDIRECT_URI`.
   Conta corporativa pode pedir aprovação do administrador (`consent_required`).

### 6.3 Subir e conectar
1. Confira que `INTEGRATION_CREDENTIAL_MASTER_KEY` está preenchida (seção 1).
2. `docker compose up -d --build backend` para ler o `.env` novo.
3. No cockpit: **Segurança → Integrações pessoais → Conectar Gmail** (ou
   **Conectar Microsoft Mail**), faça o login e aceite a permissão de leitura.
   O botão só habilita depois que o `.env` tem as credenciais.
4. Clique em sincronizar uma vez; depois o e-mail atualiza sozinho a cada 15
   minutos (`INTEGRATION_EMAIL_SYNC_MINUTES`), guardando as 20 mais recentes da
   caixa de entrada por 7 dias (`INTEGRATION_EMAIL_LIMIT`, `INTEGRATION_EMAIL_RETENTION_DAYS`).
5. Opcional: marque **Triagem por IA nesta conta** (por padrão a triagem é local,
   sem enviar nada a LLM).
6. Teste perguntando à Aurora: "tenho e-mail não lido?", "e-mails importantes" ou
   "e-mail do fulano". O Órbita usa os pendentes de ação nos briefings.

### 6.4 Conta `outlook-web` (agenda)
A conta `outlook-web` é a agenda do Outlook coletada por arquivo local; não é
OAuth e não lê e-mail. Ela não tem botão de sincronizar. Se aparecer em erro
`credential_vault`, o dispatcher a devolve para `local_file` sozinho no próximo ciclo.

### 6.5 Sincronizar a agenda sob demanda ("Aurora, sincroniza a agenda")
A Aurora dispara o coletor de agenda que o Hermes já roda (job `e70bf027cefe`, o das 07h), espera terminar
(cerca de 1 minuto), recarrega o snapshot e responde com a agenda de hoje. Os jobs e a entrega no Telegram do
Hermes não mudam. O disparo roda no host (o container só lê `storage/agenda`), pelo host agent.

1. No `.env`: `LOCAL_AGENTS_ENABLED=true` e `LOCAL_AGENT_HERMES_ENABLED=true`. Opcionais, para caminhos
   diferentes do padrão: `HERMES_BIN` (`~/.local/bin/hermes`) e `HERMES_PROFILE_DIR` (`~/.hermes/profiles/salex`).
2. Reinicie o host agent (ele lê o `.env` no boot) e suba o backend de novo (`docker compose up -d backend`).
3. Confira `hermes cron status`: o gateway (`hermes-gateway`) precisa estar rodando, senão o job não executa.
4. Teste: "Aurora, sincroniza a agenda". A resposta só diz que sincronizou com `captured_at` novo no snapshot.

Falhas que a Aurora informa: flag desligada (ela diz qual), host agent fora, gateway do Hermes parado, job em
falha ou sem snapshot novo (provável sessão do Outlook expirada: faça login no Outlook no perfil Hermes
`salex`), tempo esgotado (150 s) e "já em andamento". Um sync por vez; depois de um sucesso há 2 minutos de
cooldown em que a Aurora reaproveita o resultado.

### 6.6 Agentes locais por voz: VS Code e Orca ("Aurora, abre o projeto X no VS Code / no Orca")
Os dois rodam no host agent (fora do Docker) e só agem em projetos do catálogo (`DESKTOP_ALLOWED_ROOTS`); projeto
restrito (grupo `corp`) é recusado. Tudo vem desligado.

1. No `.env`: `LOCAL_AGENTS_ENABLED=true`, `DESKTOP_HOST_CONTROL_ENABLED=true` e a flag de cada agente:
   `LOCAL_AGENT_VSCODE_ENABLED=true` e/ou `LOCAL_AGENT_ORCA_ENABLED=true`.
2. Reinicie o host agent (`systemctl --user restart jarvis-host-agent`; ele lê o `.env` no boot) e recrie o backend
   (`docker compose up -d backend`), porque o backend também confere a flag.
3. VS Code: o `code` precisa estar no PATH do host agent (`/snap/bin` já é incluído). Frases: "abre o projeto X no
   VS Code", "abre o X no vscode", "abre o arquivo README.md do projeto X".
4. Orca: o app precisa estar instalado com o CLI `~/.local/bin/orca-ide` (o mesmo usado pelo dispatch da Aurora).

Verbos do agente `orca` (R1 e o status em R0, sem aprovação, via `orca_host.run_orca_json`, argv em lista, sem shell):

| Verbo | Frase | O que faz |
|---|---|---|
| `app.open` | "abre o Orca" | `orca-ide open`; só diz que abriu se o runtime responde `ready` |
| `project.open` | "abre o X no Orca" | `worktree activate` na worktree principal do projeto (caminho vindo do `worktree ps` do Orca); projeto fora do Orca = "não está registrado no Orca" |
| `worktree.list` | "quais as worktrees do X" | lê `worktree ps` e fala as worktrees do repositório (sem arquivadas) |
| `sessions.status` (R0) | "o que está rodando no Orca", "quais projetos estão rodando no Orca" | lê `worktree ps` + `terminal list` e fala as worktrees com agente ou terminal ativo, por projeto, com branch e estado. A Aurora também chama pela ferramenta `sessoes_orca` antes de responder qualquer pergunta sobre o que roda no Orca |

Falha do CLI nunca vira "nenhum projeto": launcher ausente/quebrado, timeout, Orca fechado ou resposta ilegível voltam
como `unavailable`/`timeout`/`error` com o motivo na fala. Se `~/.local/bin/orca-ide` não serve, o host agent tenta
`ORCA_CLI_COMMAND` (caminho absoluto, fora de `/usr/bin` e afins) e depois o shim `~/.config/orca/linux-orca-cli-shim/orca`.
`GET /host/health` traz `orca_cli.status` (`ok`, `fallback` ou `broken` = "orca cli quebrado") e `GET /host/local/agents`
mostra o agente `orca` como `unavailable` quando quebrado. Depois de mudar o código, reinicie o host agent
(`systemctl --user restart jarvis-host-agent`) e recrie o backend.

Verbo do agente `vscode` para o Estúdio de Prompt (R2, aprovação assinada, sem frase de voz: só o botão "Aprovar e executar"
do Estúdio o aciona, ver `specs/features/estudio-prompt.spec.md`, fase 4):

| Verbo | Quem aciona | O que faz |
|---|---|---|
| `claude.open` | Estúdio de Prompt (`POST /api/aurora/studio/sessions/{id}/launch/vscode`) | `code --reuse-window <.code-workspace ou pasta>` e `code --open-url vscode://anthropic.claude-code/open?prompt=...`: abre o projeto e **pré-preenche** o painel do Claude Code (não envia; você aperta Enter). Prompt de até 7000 caracteres, sem segredo, vai no `argv` por alguns segundos. O `.code-workspace` é detectado só na raiz do projeto, sem subir ancestrais (dentro de `DESKTOP_ALLOWED_ROOTS`); sem ele abre a pasta; dois no mesmo nível = recusa (desmarque o workspace). **Override (v2):** a chave `workspace` do projeto em `config/projects.yaml` (caminho relativo à pasta do projeto, ex.: `../Produto.code-workspace`) vence a detecção; o host exige arquivo regular `.code-workspace`, sem symlink, dentro da raiz de `DESKTOP_ALLOWED_ROOTS` do projeto, no próprio projeto ou num ancestral dele (workspace de projeto irmão é recusado; nome sensível também é checado no caminho resolvido), e recusa (sem cair na detecção) se não achar; reinicie o backend para o seed gravar a coluna |

Verbo do agente `git` para o Estúdio de Prompt (v3, R2, aprovação assinada, sem frase de voz: só o botão "Aprovar e executar" o aciona; nova flag `LOCAL_AGENT_GIT_ENABLED=true`, também no `.env` do host agent):

| Verbo | Quem aciona | O que faz |
|---|---|---|
| `worktree.add` | Estúdio de Prompt, quando a opção "Criar worktree nova e abrir o VS Code nela" está marcada em projeto **pessoal** | `git -C <repo> -c core.hooksPath=/dev/null worktree add --no-track -b aurora/estudio-<resumo>-<id8> <repo>/.claude/worktrees/<resumo>-<id8> origin/<branch padrão>` e, em seguida, `vscode.claude.open` com `worktree=<pasta>`. **Sem push, fetch nem hooks.** O host só aceita projeto do catálogo (`config/projects.yaml`) que não seja restrito/Corp; catálogo ilegível recusa. Acrescenta `/.claude/worktrees/` a `.git/info/exclude` do repositório (local). Idempotente: repetir reaproveita a worktree. Para remover: `git worktree remove .claude/worktrees/<pasta>` e `git branch -D aurora/estudio-...` (manual) |

**Deploy da v3 do Estúdio:** adicione `LOCAL_AGENT_GIT_ENABLED=true` ao `.env` (ao lado de `LOCAL_AGENTS_ENABLED`, `LOCAL_AGENT_VSCODE_ENABLED` e `DESKTOP_HOST_CONTROL_ENABLED`), **reinicie o host agent** (`systemctl --user restart jarvis-host-agent`: o manifesto novo, com o agente `git` e o parâmetro `worktree`, é lido no boot) e recrie o backend (`docker compose up -d backend`). Sem o restart do host agent o `git.worktree.add` responde "Agente ou verbo local desconhecido" (404). O host agent também lê `config/projects.yaml` do repositório da Aurora para saber se o projeto é restrito (mantenha-o atualizado; `PROJECTS_CATALOG_FILE` do `.env` não é repassado ao host agent). Sem migração. Streaming parcial do Opus: `STUDIO_STREAM_PARTIAL_ENABLED` (padrão `true`; `false` desliga o texto parcial); não exige restart do host agent.

**Limites do Estúdio (concorrência):** `STUDIO_SSE_MAX_STREAMS_PER_USER` (padrão `3`, de 1 a 50; no compose `${STUDIO_SSE_MAX_STREAMS_PER_USER:-3}`) limita os acompanhamentos SSE (`GET /api/aurora/studio/sessions/{id}/events`) abertos ao mesmo tempo por usuário; acima disso a rota responde 429 `too_many_streams` (com `Retry-After`) e a vaga volta quando o stream termina ou o cliente desconecta. O contador é em memória, por processo do backend. Os lançamentos (`launch/orca` e `launch/vscode`) da mesma sessão são serializados por lock em memória: dois POSTs simultâneos criam uma só tarefa (o segundo recebe `reused=true`). Sem migração; recrie o backend (`docker compose up -d backend`) ao mudar a env.

Retenção do Estúdio (v2): `STUDIO_ROUNDS_RETENTION_DAYS` (padrão 90; `0` desliga) apaga o texto das rodadas e a descrição original das sessões antigas (ids, hashes e a trilha de eventos ficam). A rotina roda no backend, 60 s após o boot e a cada 6 h; no compose a variável é repassada com `${STUDIO_ROUNDS_RETENTION_DAYS:-90}`. Deploy da v2: `alembic upgrade head` (coluna `projects.workspace`; `alembic downgrade -1` desfaz).

Requisitos: as três flags (`LOCAL_AGENTS_ENABLED`, `LOCAL_AGENT_VSCODE_ENABLED`, `DESKTOP_HOST_CONTROL_ENABLED`),
`HOST_AGENT_APPROVAL_SECRET` (distinto do token do host agent), `AURORA_SESSION_EXECUTION_ENABLED=true` e o projeto sob
`DESKTOP_ALLOWED_ROOTS`. O host agent precisa ser reiniciado depois do deploy (o manifesto novo é lido no boot) e o backend
recriado. Projeto Corp funciona aqui (a recusa por grupo vale só para a fala); a extensão `anthropic.claude-code` deve
estar instalada no VS Code. Teste manual: `code --open-url 'vscode://anthropic.claude-code/open?prompt=teste'` (deve abrir o painel
do Claude Code com "teste" no campo, sem enviar).

Criar worktree e rodar claude/codex NÃO é verbo do agente local: continua só pelo fluxo aprovado do Chat/Sessão
Orquestradora (`orca_runs.dispatch_prepared`, R2 com token de uso único). Falhas informadas: flag desligada (diz
qual), host agent fora, Orca fechado ("peça para abrir o Orca primeiro"), projeto não registrado no Orca.
