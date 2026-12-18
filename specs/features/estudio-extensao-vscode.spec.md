# Extensão VS Code do Estúdio de Prompt Spec

**Status:** Aprovada (decisões D-01 a D-07 aceitas em 2026-11-16). **v1 concluída em 2026-11-17** (Fases 0, 1, 2 e 5 implementadas; falta só a validação manual no VS Code real, ver `results/2026-11-17-estudio-extensao-vscode-fase5-fechamento.md`). **Fases 3 (painel completo com SSE) e 4 (worktree, `handoff_id`, URI handler) estão FORA da v1** e seguem como evolução futura, sem data
**Created:** 2026-11-16
**Agent roles:** backend-agent, frontend-agent (extensão), host-agent, qa-agent, security-agent
**Related ADR:** [ADR 0028](../../docs/adr/0028-extensao-vscode-do-estudio.md) (esta extensão) e [ADR 0027](../../docs/adr/0027-estudio-de-prompt-squad-interna.md) (Estúdio de Prompt) e [ADR 0026](../../docs/adr/0026-agentes-locais-por-aplicativo-no-host-agent.md) (agentes locais, política R2). A ADR 0028 foi escrita na Fase 5 (D-01 permaneceu A, sem mudança em `auth.py`)
**Spec pai:** `specs/features/estudio-prompt.spec.md` (opção 4 de "VS Code: opções técnicas levantadas"; pendência da v3)

---

## Objective

Levar o Estúdio de Prompt para **dentro do VS Code**: uma extensão local, instalada por `.vsix`, que fala com o backend da Aurora já existente, mostra as sessões do Estúdio e **entrega o prompt aprovado no Claude Code da janela em que o usuário já está**, sempre pré-preenchido e nunca enviado.

Hoje a integração é feita só pelo host agent (`backend/app/host_local/executors/vscode.py`, verbos `vscode/claude.open` e `git/worktree.add`), acionado pelo botão "Aprovar e executar" do painel web. Ele funciona, mas tem limites que só uma extensão resolve:

| Limite do host agent | O que a extensão faz |
|---|---|
| Não enxerga o VS Code por dentro: abre `code --reuse-window` e, depois de `SETTLE_SECONDS = 2.5`, dispara `code --open-url`. A URI vai para a **janela ativa**, então foco trocado nesse intervalo entrega o prompt na janela errada. | Roda **na janela do projeto**: entrega no próprio painel do Claude Code daquela janela, sem espera e sem depender de foco. |
| O prompt (até 7000 caracteres) trafega no `argv` do processo `code` por alguns segundos. | A entrega acontece **dentro do processo do VS Code** (comando ou URI interna, a validar na Fase 0); o prompt sai do `argv` quando a prova confirmar. |
| Sem retorno: o backend só sabe que o comando foi disparado. | A extensão sabe se o painel abriu e confirma a entrega ao backend (evento de lançamento mais fiel). |
| O gesto humano está só no painel web da Aurora; quem trabalha no editor precisa sair dele. | Lista as sessões, mostra o estado e permite "Entregar no Claude Code" com confirmação **na própria IDE**. |
| Não conhece o contexto do editor (workspace aberto, pasta, seleção). | Infere o projeto pelo workspace aberto; opcionalmente anexa a seleção (fase posterior, com consentimento). |

O host agent **continua existindo**: segue como caminho principal para abrir uma janela nova, criar worktree (`git.worktree.add`) e como fallback quando a extensão não está instalada. A extensão **não** substitui R2 do host agent nem a política do backend.

### Princípios (herdados da spec pai)

Nada executa sozinho; o gesto humano de enviar (Enter) é sempre do usuário; projeto Corp só pré-preenche `/corp-work-item <ID>`; logs sem conteúdo; a extensão não é um provedor de LLM e não chama nenhum modelo.

## Personas

- **Usuário** (único usuário): trabalha no VS Code com o Claude Code, aprova o prompt no Estúdio e quer receber o prompt pronto na janela certa, sem trocar de aplicativo.
- **Aurora (backend)**: continua dona do estado, da política R2, da auditoria e do SSE.

## Escopo

**Dentro (candidato; a primeira versão é definida em D-03):**
- Entrar na Aurora (D-01) e guardar a credencial no `SecretStorage`.
- Listar sessões do Estúdio com prompt aprovado, ver status e o resumo do lançamento.
- Entregar o prompt aprovado no Claude Code da janela atual, com confirmação modal na IDE.
- Painel de progresso por SSE (rodadas, revisores, texto parcial do Opus) e, depois, criar sessão, editar e aprovar dentro do editor.
- Modo Corp respeitado (prompt = `/corp-work-item <ID>` + contexto; sem worktree).

**Fora (ver "Out of Scope"):** marketplace, enviar a mensagem, escrever em repositório Corp ou no Azure, chamar LLM, multiusuário, VS Code Web/Codespaces, alterar RBAC.

## User Stories e fluxos de uso

### US-1. Entrar e sair
- **Given** a extensão instalada e o backend no ar,
  **When** executo "Aurora: Entrar",
  **Then** informo a URL (padrão local) e as credenciais numa caixa de entrada mascarada, a extensão guarda só o necessário no `SecretStorage` e mostra "conectado como <nome>" na barra de status.
- **When** executo "Aurora: Sair", **Then** o refresh token é revogado no backend e apagado do `SecretStorage`.

### US-2. Ver sessões do Estúdio
- **Given** conectado, **When** abro a view "Aurora Estúdio" na barra lateral,
  **Then** vejo as sessões recentes (`GET /sessions`) com estado (rascunho, aprovada, lançada) e, ao abrir uma, o resumo sem o texto do prompt na lista.

### US-3. Entregar o prompt aprovado na janela atual (fluxo principal)
- **Given** uma sessão com prompt aprovado e um workspace aberto,
  **When** escolho "Entregar no Claude Code",
  **Then** a extensão sugere o projeto do catálogo pelo workspace (ou pergunta), pede a prévia (`launch/preview`), mostra num **modal da IDE** o resumo (projeto, destino, hash, nº de caracteres, proibições) e, só após "Entregar", o painel do Claude Code abre **com o prompt pré-preenchido**.
- **And** nada é enviado: o usuário revisa e aperta Enter.
- Erros herdados: `execution_disabled`, `approval_required`, `project_restricted`, `host_unavailable` viram mensagem em pt-BR sem expor conteúdo.

### US-4. Projeto Corp
- **Given** projeto do grupo `corp`, **Then** a prévia exige o ID da US; o texto entregue é a entrada da esteira (`/corp-work-item <ID>` + contexto); a opção de worktree não aparece.

### US-5. Acompanhar a rodada (fase de painel completo)
- **Given** uma rodada em andamento, **When** abro a sessão, **Then** vejo o progresso em tempo real (reaproveita `GET /sessions/{id}/events`, com `Last-Event-ID`), inclusive `studio.partial_text`, e posso cancelar.

### US-6. Criar, editar e aprovar no editor (fase de painel completo)
- **Given** conectado, **When** descrevo a atividade (texto) **Then** a rodada inicia; ao concluir, edito o prompt num editor da IDE, itero (`rounds`) e aprovo (`approve`), com os mesmos bloqueios do backend (`secret_detected`, `prompt_too_long`).

### US-7. Worktree nova (fase posterior)
- **Given** projeto pessoal e opção "worktree nova", **Then** o host agent cria a worktree (R2, existente) e a extensão da **janela nova** conclui a entrega a partir de um identificador opaco (sem o prompt na URI), ver Fase 4.

### US-8. Falhas
- Backend fora, token expirado e sem refresh, cota esgotada, SSE caído: mensagens acionáveis; a extensão nunca perde o prompt já aprovado (ele continua no backend) e nunca o grava em disco.

## Acceptance Criteria

- [ ] AC1: Entrar/sair funciona; a credencial só existe no `SecretStorage` (nunca em `settings.json`, `globalState`, `workspaceState`, arquivo ou log).
- [ ] AC2: A extensão só chama o host configurado e só os caminhos da lista permitida (ver "Contrato com o backend"); URL fora de loopback exige `https`.
- [ ] AC3: O prompt nunca é entregue sem confirmação modal na IDE e nunca é enviado (sem `sendText(..., true)`, sem Enter simulado).
- [ ] AC4: Entrega no painel do Claude Code da **janela atual**, pré-preenchida; se o Claude Code não estiver instalado/ativo, mensagem clara e fallback "mostrar texto" no painel da extensão (sem copiar para a área de transferência sem pedido).
- [ ] AC5: Projeto Corp: texto = esteira Corp; nenhuma worktree; sem escrita no repositório.
- [ ] AC6: Nenhum log, `OutputChannel`, telemetria, erro ou nome de arquivo contém o texto do prompt (só ids, hashes, tamanhos, status).
- [ ] AC7: A webview não faz rede (CSP `default-src 'none'`), não usa `innerHTML` com dado do backend e valida cada mensagem recebida.
- [ ] AC8: SSE com reconexão e `Last-Event-ID`, sem perder nem duplicar eventos duráveis; `studio.partial_text` não avança o cursor (mesmo comportamento do frontend).
- [ ] AC9: Em workspace não confiável (Workspace Trust restrito), os comandos de entrega ficam desabilitados.
- [ ] AC10: `.vsix` gerado localmente por script, instalável com `code --install-extension`, sem publicar no marketplace e sem atualização automática.
- [ ] AC11: Testes automatizados (unidade do cliente HTTP/SSE/validação de URI e do fluxo de refresh) passam no CI local; `npm audit` sem vulnerabilidade alta.
- [ ] AC12: Backend: auditoria da entrega via extensão (`aurora.studio.launch_vscode` com `delivery=extension`, só ids/tamanhos) e testes pytest dos novos caminhos.
- [ ] AC13: Runbook e `.ai/decisions.md` atualizados; host agent continua funcionando como fallback sem alteração de comportamento.

## Contrato com o backend

Prefixo existente `/api`. A extensão é **cliente**: nenhum endpoint novo é necessário para a Fase 1 e para a leitura. A única mudança de backend prevista é em D-06 (entrega "extension").

### Autenticação (D-01)

O backend hoje usa JWT de acesso (`auth_access_token_minutes = 30`, bearer via `HTTPBearer`) e refresh token **opaco, de uso único** (rotacionado a cada `/auth/refresh`), entregue em cookie HTTP-only `aurora.refresh_token` (`path=/api/auth`, `SameSite=Strict`, 14 dias). Não existe token pessoal de longa duração.

Com a alternativa recomendada (A, login JWT), sem mudar `auth.py`:

| Passo | Chamada | Detalhe |
|---|---|---|
| Entrar | `POST /api/auth/login` `{email, password}` | Resposta `{access_token, expires_in, user}`; o refresh vem em `Set-Cookie`. O `fetch` do Node (extension host) lê o cabeçalho e a extensão guarda **só o valor do refresh** no `SecretStorage` |
| Renovar | `POST /api/auth/refresh` com `Cookie: aurora.refresh_token=<valor>` | Devolve novo access e **novo** refresh (o antigo é revogado). A extensão grava o novo valor imediatamente |
| Sair | `POST /api/auth/logout` | Revoga o refresh; apaga o segredo |
| Quem sou eu | `GET /api/auth/me` | Nome e permissões para a barra de status |

A senha nunca é guardada. O access token vive só em memória do extension host (30 min). Concorrência: refresh de uso único com duas janelas do VS Code compartilhando o mesmo segredo pode falhar; mitigação em "Riscos".

### Endpoints do Estúdio reaproveitados (todos existentes)

| Uso na extensão | Endpoint | Permissão |
|---|---|---|
| Listar sessões | `GET /api/aurora/studio/sessions` | `squads.read` |
| Detalhe da sessão | `GET /api/aurora/studio/sessions/{id}` | `squads.read` |
| Rodada (texto, apontamentos) | `GET /api/aurora/studio/sessions/{id}/rounds/{rid}` | `squads.read` |
| Progresso | `GET /api/aurora/studio/sessions/{id}/events` (**SSE**, `Last-Event-ID`/`?after=`) | `squads.read` |
| Opções e prévia de lançamento | `GET .../launch-options`, `POST .../launch/preview` | `squads.read`, `squads.manage` |
| Entrega | `POST .../launch/vscode` `{launch_hash, confirmed}` (ver D-06) | `squads.manage` |
| Criar/iterar/aprovar/cancelar (painel completo) | `POST /sessions`, `POST .../rounds`, `POST .../approve`, `POST .../rounds/{rid}/cancel` | `squads.manage` |

**SSE.** O `EventSource` do navegador não aceita cabeçalho `Authorization`; o frontend usa um parser próprio sobre `fetch` (`frontend/src/lib/sseClient.ts`). A extensão faz o mesmo no Node (o extension host do VS Code tem `fetch` com corpo em *stream*), com `Authorization: Bearer`, reconexão com backoff e `Last-Event-ID`. O SSE do backend usa `ping=15`; por nginx (`56173`) o proxy já tem `proxy_buffering off` e `proxy_read_timeout 300s`, então a extensão deve reconectar após ~5 min de silêncio. Eventos e payloads: tabela em `estudio-prompt.spec.md` ("SSE de progresso"), sem conteúdo; o texto vem do `GET` da rodada.

**URL base.** Configurável (`aurora.baseUrl`), padrão `http://127.0.0.1:8091` (publicado só em loopback no compose) ou `http://localhost:56173` pelo nginx. Sem proxy/CDN.

### Mudança de backend proposta (D-06)

`POST .../launch/vscode` ganha o campo opcional `delivery: "host" | "extension"` (padrão `host`, comportamento atual intacto).
- `delivery="host"`: exatamente o fluxo de hoje (host agent abre e pré-preenche).
- `delivery="extension"`: o backend valida tudo igual (prévia, `launch_hash`, `confirmed`, `execution_enabled`, projeto restrito), **não chama o host agent para abrir**, grava o evento `studio.launch_confirmed` e o `AuditLog`, e responde com o texto final da mensagem (`launch_text`, já composto pelo modo Corp, no máximo 7000 caracteres) para a extensão entregar. Com worktree, o host agent segue criando a worktree (R2) e a resposta traz um `handoff_id` opaco em vez do texto (Fase 4).
- O texto sai do backend para um cliente autenticado com a mesma permissão que já lê o prompt (`GET` da rodada), então não amplia a superfície; fica fora de log, evento e AuditLog.

### Cabeçalho de cliente

A extensão envia `X-Aurora-Client: vscode/<versão>` (informativo; o backend ignora hoje; ajuda a diagnosticar incompatibilidade de contrato).

## Segurança

### Token e armazenamento

- **Onde fica:** `context.secrets` (`SecretStorage`). Segundo a documentação da API do VS Code, o armazenamento é criptografado, **não** sincroniza entre máquinas e, no desktop, usa o `safeStorage` do Electron. Chave única: `aurora.studio.refreshToken`. API: `store`, `get`, `delete`, `onDidChange`.
- **Proibido:** `settings.json`, `globalState`, `workspaceState`, `globalStorageUri`, arquivo temporário, variável de ambiente, log, `OutputChannel`, mensagem de erro, URL de webview.
- O access token (30 min) fica só em memória; ao desativar a extensão, é descartado.
- Sair apaga o segredo e revoga o refresh no backend; falha de revogação não impede apagar localmente.

### Rede, CORS e origem

- **Toda chamada de rede acontece no extension host (Node), nunca na webview.** Assim o CORS do backend (`allow_origins=[FRONTEND_ORIGIN]`, `allow_credentials=True`) **não muda** e nenhuma origem nova é liberada: o CORS é regra de navegador e não se aplica ao Node.
- O `fetch` do Node não envia `Origin`; `auth.validate_browser_origin` retorna sem bloquear quando o cabeçalho não existe (ele é uma defesa anti-CSRF para cookie de navegador, não autenticação). Se a extensão chamasse `/auth/login` ou `/auth/refresh` de uma webview, o `Origin` seria `vscode-webview://...` e o backend responderia 403 "Origem não autorizada". Por isso a webview não tem rede.
- A defesa real continua sendo bearer + RBAC (`require_permission`); a extensão não depende da ausência de `Origin`.
- `aurora.baseUrl` com `scope: "machine"` (ou `application`), de modo que um `.vscode/settings.json` de repositório não consiga apontar a extensão (e o token) para outro servidor; o escopo `machine` só é definível em configurações de usuário ou remotas. A extensão ainda recusa `http` fora de loopback (`127.0.0.1`, `localhost`, `[::1]`) e redireciona nunca para outro host (sem seguir redirect cross-origin com `Authorization`).
- Lista permitida de caminhos no cliente: `/api/auth/{login,refresh,logout,me}` e `/api/aurora/studio/*`. Qualquer outro caminho é recusado antes de sair.

### Escopo mínimo

- Sem token novo no backend (se D-01 = A): a extensão herda as permissões do usuário; usa só `squads.read`/`squads.manage`. Se D-01 = B, o token pessoal nasce com escopo restrito ao prefixo `/api/aurora/studio` e é revogável (ver D-01).
- Nenhuma ação sem confirmação; nada de execução de shell com o prompt (jamais interpolar texto em linha de comando); sem `terminal.sendText(prompt, true)`.
- `capabilities.untrustedWorkspaces.supported = "limited"` e uso de `vscode.workspace.isTrusted`: em workspace restrito, entrega e login ficam desabilitados.
- A extensão não lê arquivos do projeto, não escreve no workspace e não executa o `claude`.

### Webview

CSP com `default-src 'none'`, scripts e estilos só de `webview.cspSource` (com nonce), `localResourceRoots` limitado a `media/` da extensão e `asWebviewUri` para os recursos. Texto do backend entra por `textContent`, nunca `innerHTML`. Toda mensagem `postMessage` é validada por tipo e tamanho dos dois lados.

### URI handler inbound (se usado na Fase 4)

`vscode://<publisher>.<nome>/deliver?...` pode ser acionado por qualquer página ou aplicativo do sistema. Por isso o handler aceita **apenas identificadores opacos** (`handoff_id`), nunca texto de prompt ou caminho, exige a sessão autenticada e **sempre abre o modal de confirmação**.

### Privacidade e supply chain

- Sem telemetria. `OutputChannel` só com ids, hashes, tamanhos, códigos de status e duração.
- Dependências mínimas (bundle com esbuild; sem framework na webview), `package-lock.json` versionado, `npm audit` no CI local, `vsce package` com bundle (sem `node_modules` no `.vsix`).
- O `.vsix` não é publicado; sem auto-update; versão e hash registrados no runbook.

## Entrega no Claude Code: mecanismos a provar (Fase 0)

A spec pai já leu no código da extensão `anthropic.claude-code` (2.1.323) que o handler de URI `/open` chama `claude-vscode.primaryEditor.open(session, prompt)` e só pré-preenche. Para uma extensão chamadora, as opções são:

| # | Mecanismo | Observação |
|---|---|---|
| E1 | `vscode.env.openExternal(vscode://anthropic.claude-code/open?prompt=<codificado>)` | Contrato exposto a chamadores externos. A prova deve dizer se o VS Code resolve a URI internamente (sem `argv`) e para qual janela |
| E2 | `vscode.commands.executeCommand("claude-vscode.primaryEditor.open", undefined, prompt)` | Comando interno do outro plugin, **não documentado**: pode mudar sem aviso. Verificar existência com `vscode.commands.getCommands()` antes de chamar |
| E3 | `vscode.window.createTerminal` + `terminal.sendText(texto, false)` | `sendText` aceita `shouldExecute` e, com `false`, só insere o texto sem Enter. Mas a TUI do `claude` pode tratar quebras de linha do texto colado como Enter: só serve se a prova mostrar inserção segura (ex.: colagem com *bracketed paste*). **Experimental**; nunca montar o prompt dentro de um comando de shell |
| E4 | Mostrar o texto no painel da extensão com botão "Copiar" | Fallback final; copia só por ação explícita |

Ordem de tentativa proposta: E2 se existir (sem `argv`), senão E1, senão E4. A decisão final é D-04, após a prova.

## Empacotamento

- Código em TypeScript estrito, bundle com esbuild (um arquivo `dist/extension.js`), alvo `engines.vscode` fixado na versão instalada no host (verificar na Fase 0).
- `npx @vscode/vsce package` gera `aurora-studio-<versão>.vsix` (comando oficial para teste, distribuição privada e instalação sem marketplace). Instalação: `code --install-extension aurora-studio-<versão>.vsix`; remoção: `code --uninstall-extension <publisher>.aurora-studio`.
- Script `scripts/build-vscode-extension.sh` (build, testes, empacotamento e cálculo do SHA-256), saída em `extensions/vscode/dist/` (ignorada pelo Git; `*.vsix` e `node_modules` no `.gitignore`).
- Instalação documentada em `docs/runbooks/estudio-extensao-vscode.md` (a escrever na Fase 5), incluindo Linux nativo e WSL.
- Onde roda a extensão (UI local ou remota/WSL) é decidido na Fase 0 (D-07). `vscode.env.remoteName` e `extension.extensionKind` permitem detectar o ambiente; a URL base precisa alcançar o backend a partir de onde a extensão roda.
- Sem marketplace, sem publisher público, sem telemetria, sem atualização automática.

## Plano em fases e tasks

| Fase | Entrega | Saída verificável |
|---|---|---|
| **0. Prova de conceito** (sem código de produto, scripts em `scripts/poc/estudio-ext/`) | Provar E1/E2/E3, cookie de refresh no Node, SSE por `fetch`, escopo de configuração, Workspace Trust e `extensionKind` em Linux e WSL | Relatório curto em `results/`; decide D-04, D-07 e confirma D-01 |
| **1. Esqueleto, login e status** | Projeto `extensions/vscode`, build, `.vsix`, comandos Entrar/Sair, `SecretStorage`, cliente HTTP com refresh, barra de status | AC1, AC2, AC9, AC10, AC11 (parcial) |
| **2. Entrega do prompt aprovado (candidato a v1)** | View de sessões (somente leitura), prévia, modal, entrega no Claude Code da janela atual; backend `delivery=extension` (D-06) e testes | AC3 a AC6, AC12 |
| **3. Painel completo (fora da v1)** | Webview com SSE (progresso, texto parcial), criar sessão, editar, iterar, aprovar, cancelar | AC7, AC8 |
| **4. Worktree e janela nova (fora da v1)** | `handoff_id` opaco, URI handler, entrega na janela da worktree | US-7, AC (URI handler) |
| **5. Endurecimento e docs (feita)** | Runbook, ADR 0028 (se aplicável), `.ai/decisions.md`, etapa `extension` no `scripts/ci-local.sh`, revisão de segurança | AC13 |

### Tasks

**Fase 0**
- T0.1 Provar E1, E2 e E3 numa extensão descartável: pré-preenche sem enviar? vai para a janela certa? o prompt aparece no `argv`? quebras de linha em E3?
- T0.2 Provar login e refresh via `fetch` do Node: ler `Set-Cookie`, reenviar `Cookie`, rotação de uso único, e duas janelas disputando o mesmo segredo.
- T0.3 Provar SSE por `fetch` em stream em `127.0.0.1:8091` e em `localhost:56173` (nginx), com `Last-Event-ID` e reconexão.
- T0.4 Confirmar `scope: "machine"` e `capabilities.untrustedWorkspaces: limited` no VS Code instalado; registrar a versão de `engines.vscode`.
- T0.5 Verificar o ambiente de execução (UI local x remoto/WSL) e alcance de `localhost`.

**Fase 1**
- T1.1 Criar `extensions/vscode` (`package.json`, `tsconfig` estrito, esbuild, `.vscodeignore`, ESLint/sonarjs conforme regras do repositório).
- T1.2 Módulo `auth` (login, refresh com trava por segredo, logout) com testes (vitest, Node, `fetch` simulado).
- T1.3 Módulo `http` (lista permitida de caminhos, validação de `baseUrl`, sem redirect cross-origin, cabeçalho de cliente).
- T1.4 Comandos Entrar/Sair, barra de status, configuração `aurora.baseUrl` (`machine`), `OutputChannel` sem conteúdo.
- T1.5 `scripts/build-vscode-extension.sh` e entradas no `.gitignore`.

**Fase 2**
- T2.1 View de sessões (TreeView) com `GET /sessions` e detalhe.
- T2.2 Fluxo prévia → modal → entrega (mecanismo escolhido em D-04), com tratamento dos erros herdados e do modo Corp (pergunta do ID da US).
- T2.3 Backend: `delivery` em `LaunchVscodeRequest`/`LaunchVscodeOut`, `launch_text` para `extension`, auditoria `delivery=extension`, sem chamar o host agent; testes pytest (feliz, `approval_required`, `execution_disabled`, projeto restrito, idempotência).
- T2.4 Testes do fluxo da extensão (unidade) e um teste de integração manual documentado.

**Fase 3**
- T3.1 Parser SSE e reconexão (reaproveitar a lógica de `sseClient.ts`, copiada com teste; não compartilhar pacote na v1).
- T3.2 Webview de progresso com CSP estrita e mensagens validadas.
- T3.3 Criar sessão, editar (editor da IDE), iterar, aprovar, cancelar; reflexo de `secret_detected`/`prompt_too_long`.

**Fase 4**
- T4.1 Backend: `handoff_id` de uso único e TTL curto na resposta com worktree.
- T4.2 URI handler com id opaco e modal; entrega na janela da worktree.

**Fase 5**
- [x] T5.1 Runbook (`docs/runbooks/estudio-extensao-vscode.md`), `.ai/decisions.md`, ADR 0028 e status da spec pai.
- [x] T5.2 Etapa `extension` no `scripts/ci-local.sh` (`--only`/`--skip-extension`), Node 22 em container.
- [x] T5.3 Revisão de segurança (checklist de AC1 a AC9) e checklist Sonar; resultado em `results/2026-11-17-estudio-extensao-vscode-fase5-fechamento.md`.

## Out of Scope

- NOT: publicar no Visual Studio Marketplace ou Open VSX; atualização automática.
- NOT: enviar a mensagem ao Claude Code, simular Enter ou executar o `claude` por conta própria.
- NOT: escrever em repositório ou no Azure DevOps de projeto Corp; criar worktree em projeto restrito.
- NOT: chamar LLM, usar chave de API ou duplicar a squad dentro da extensão.
- NOT: alterar `security_guard.py`, `chief_agent.py` ou o catálogo de RBAC; alterar `auth.py` só se D-01 = B (e então com ADR e confirmação).
- NOT: suportar VS Code Web/Codespaces, multiusuário ou outros editores (Cursor, JetBrains).
- NOT: remover ou degradar o host agent (`vscode/claude.open`, `git/worktree.add`), que segue como fallback.
- NOT: enviar telemetria, trechos de código ou arquivos do workspace ao backend na v1 (anexar seleção é fase futura e opt-in).

## Riscos

| Risco | Impacto | Mitigação |
|---|---|---|
| **Comando/URI interno do Claude Code muda** (E1/E2 não são contrato estável) | Entrega quebra após atualizar o plugin | Detectar com `getCommands()`, ordem E2 → E1 → E4, teste de fumaça na Fase 0 e no runbook, fixar versão testada |
| **Refresh de uso único e duas janelas** | Uma janela invalida o segredo da outra e o usuário é deslogado | Reler o segredo antes de renovar, retry uma vez após `onDidChange`, trava em memória por janela; se persistir, migrar para D-01 = B |
| **Prompt vaza** (log, erro, `OutputChannel`, área de transferência, `argv`) | Quebra de privacidade | AC6, revisão, só ids/hashes/tamanhos, E4 só por ação explícita, E2/E1 sem `argv` quando provado |
| **Extensão comprometida ou workspace malicioso redireciona token** | Roubo de credencial | `baseUrl` em escopo `machine`, loopback/`https`, sem redirect cross-origin, lista permitida de caminhos, Workspace Trust |
| **URI handler inbound abusado** por página/app externo | Entrega indesejada | Só id opaco, sessão autenticada, modal obrigatório, sem texto na URI |
| **Gesto humano deslocado para a IDE** enfraquece R2 | Aprovação fraca | D-05: modal com resumo completo + `confirmed=true` só após clique; auditoria `delivery=extension`; backend mantém todas as validações |
| **Dessincronia de contrato** entre extensão (`.vsix` instalado) e backend | Falha após deploy do backend | Cabeçalho de cliente, mensagens de versão incompatível, runbook de reinstalação |
| **TUI do `claude` trata quebra de linha como Enter** (E3) | Envio acidental | E3 só após prova; nunca `shouldExecute=true`; padrão fica em E2/E1 |
| **Ambiente remoto (WSL) altera onde a extensão roda** | `localhost` não alcança o backend ou o painel do Claude não responde | T0.5, URL base configurável, documentação por ambiente |
| **Custo de manutenção** de um componente novo (TypeScript, build, vsce) | Atraso e dívida | Escopo mínimo da v1, dependências mínimas, CI local, monorepo (D-02) |
| **`auth.py` é arquivo restrito** | Revisão extra se D-01 = B | Recomendação A evita a mudança; B só com ADR e confirmação |

## Technical Notes

- API de extensões verificada (documentação oficial do VS Code, via context7): `ExtensionContext.secrets` (`store`, `get`, `delete`, `onDidChange`, criptografado, sem sincronização); `window.createWebviewPanel`/`WebviewViewProvider` com `asWebviewUri`, `localResourceRoots`, CSP e `postMessage`; `commands.registerCommand` com `contributes.commands` (ativação implícita desde o VS Code 1.74); `window.registerUriHandler`; `Terminal.sendText(text, shouldExecute?)`; `window.showWarningMessage` com itens; `window.withProgress`; `contributes.configuration` com `scope` (`application`, `machine`, ...); `capabilities.untrustedWorkspaces`; `ExtensionKind` e `env.remoteName`; `vsce package` e `code --install-extension`. Nada além disso é afirmado como contrato.
- Detalhes de E1/E2/E3 (comportamento do painel do Claude Code) vêm da leitura de `extension.js` registrada na spec pai e **não** são garantidos: a Fase 0 prova.
- Reuso: `frontend/src/lib/sseClient.ts` (parser SSE), contrato `aurora_studio` em `backend/app/schemas/aurora_studio.py`, `studio_launch.launch_vscode`.
- Local do código proposto: `extensions/vscode/` (D-02).

## Affected Systems

| Sistema | Impacto |
|---|---|
| `extensions/vscode/` (novo) | Extensão, testes, empacotamento |
| `backend/app/routers/aurora_studio.py`, `backend/app/services/studio_launch.py`, `backend/app/schemas/aurora_studio.py` | `delivery` e `launch_text` em `launch/vscode` (D-06); `handoff_id` na Fase 4 |
| `backend/app/services/auth.py` | **Sem mudança** se D-01 = A; mudança restrita e com ADR se D-01 = B |
| `backend/app/main.py` (CORS) | Sem mudança |
| `backend/app/host_local/executors/vscode.py` | Sem mudança (fallback); pode ganhar hint de detecção da extensão (futuro) |
| `scripts/ci-local.sh`, `.gitignore`, `scripts/build-vscode-extension.sh` | Etapa `extension`, ignora `*.vsix` e `node_modules` |
| `docs/runbooks/estudio-extensao-vscode.md`, `.ai/decisions.md`, `docs/adr/0028-*` | Documentação |
| `specs/features/estudio-prompt.spec.md` | Referência cruzada e status da pendência |

## Dependencies

- Blocked by: Fase 0 (decide D-04).
- Depende de: Estúdio v3 entregue (SSE durável, `launch/vscode`, `git.worktree.add`), extensão `anthropic.claude-code` instalada no VS Code do host.
- Related: ADR 0026 (R2), ADR 0027, runbook `docs/runbooks/personal-integrations.md` (host agent).

## Validation

```bash
# Fase 1+ (a partir de extensions/vscode)
cd extensions/vscode && npm ci && npm run lint && npm test && npm audit --audit-level=high
./scripts/build-vscode-extension.sh          # gera o .vsix e o SHA-256
code --install-extension extensions/vscode/dist/aurora-studio-<versão>.vsix
# Backend (Fase 2)
cd backend && pytest tests/test_studio_launch.py tests/test_studio_vscode.py -q
./scripts/ci-local.sh --only backend,frontend
```

Teste manual de aceite: entrar, abrir sessão aprovada, entregar com o modal, confirmar que o painel do Claude Code recebeu o texto **sem envio**, que o projeto Corp não oferece worktree e que nenhum log contém o prompt.

---

## Decisões (aceitas em 2026-11-16)

As alternativas abaixo foram mantidas como registro; cada item termina com a **Decisão aceita**.

- **D-01. Como a extensão se autentica.**
  - **A. Login JWT (e-mail e senha) + refresh em `SecretStorage`.** Reaproveita `/auth/login` e `/auth/refresh` sem mudar `auth.py`; o refresh dura 14 dias e é de uso único (rotaciona), o que exige tratar a corrida entre janelas.
  - **B. Token pessoal de longa duração**, criado no painel web, revogável, com escopo restrito a `/api/aurora/studio`. Mais simples para o cliente e sem corrida, mas exige tabela, migração, mudança em `auth.py` (arquivo restrito), UI de gestão e ADR.
  - **C. Pareamento (device code)**: a extensão abre o painel web, o usuário aprova e a extensão recebe o token. Melhor experiência, maior custo (fluxo e tela novos).
  - **Recomendação: A na v1** (zero mudança em área restrita, entrega rápida); migrar para B só se a corrida de refresh ou o relogin a cada 14 dias incomodar.
  **Decisão aceita: A (login JWT com refresh no `SecretStorage`).** `auth.py` não muda; B fica como evolução.

- **D-02. Onde fica o código.**
  - **A. Monorepo, pasta `extensions/vscode`.** O contrato muda junto com o backend, CI local único, PR único.
  - **B. Repositório separado.** Ciclo de versão independente, mas contrato duplicado e dois CIs.
  - **C. Dentro de `frontend/`.** Compartilha TS, mas mistura build e dependências do SPA.
  - **Recomendação: A.** Gerar o `.vsix` por script e nunca versioná-lo (`*.vsix` e `node_modules` no `.gitignore`).
  **Decisão aceita: A (monorepo, `extensions/vscode`).**

- **D-03. Escopo da primeira versão.**
  - **A. Entrega apenas:** login, lista de sessões aprovadas (somente leitura) e "Entregar no Claude Code" com modal. Criar, editar e aprovar continuam no painel web.
  - **B. Painel completo** (criar, SSE, editar, iterar, aprovar, entregar) desde o início.
  - **C. B + contexto do editor** (anexar seleção/arquivo à descrição).
  - **Recomendação: A como v1** (entrega o ganho que o host agent não dá, com menor superfície); B em v2 (Fase 3); C só depois, com opt-in e revisão de privacidade. Worktree/janela nova (Fase 4) fica depois de B.
  **Decisão aceita: A (v1 só entrega).** Painel completo (Fase 3) e worktree (Fase 4) ficam para versões seguintes.

- **D-04. Mecanismo de entrega do prompt no Claude Code.**
  - **A. Comando interno** `claude-vscode.primaryEditor.open` (E2): sem `argv`, mas não documentado.
  - **B. URI** `vscode://anthropic.claude-code/open` por `env.openExternal` (E1): contrato exposto a chamadores externos; a prova diz se evita `argv`.
  - **C. Terminal integrado** com `sendText(texto, false)` (E3): é o "terminal integrado literal" da D-03 da spec pai, mas arriscado com texto multilinha.
  - **Recomendação: decidir após a Fase 0; ordem padrão E2 (se o comando existir) → E1 → E4 (mostrar texto), com E3 apenas experimental e desligado por padrão.**
  **Decisão aceita: decidir após a Fase 0, na ordem A (comando interno, se existir) → B (URI) → fallback (mostrar o texto);** E3 (terminal) fora do caminho padrão.

- **D-05. Onde fica o gesto humano de aprovar o lançamento (R2).**
  - **A. Modal da própria IDE** com o resumo completo mapeia para `confirmed=true`.
  - **B. O gesto continua só no painel web**; a extensão apenas entrega o que já foi pré-visualizado e confirmado lá.
  - **C. Os dois** (confirmação no web e modal na IDE).
  - **Recomendação: A**, pois é o ponto de uso, é um clique humano e o backend mantém prévia, hash, `execution_enabled`, projeto restrito e auditoria; C só se você quiser o rigor extra.
  **Decisão aceita: A (o modal da IDE equivale a `confirmed=true`).**

- **D-06. Como o backend atende a entrega pela extensão.**
  - **A. Campo `delivery: "host" | "extension"`** em `launch/vscode` (padrão `host`), devolvendo `launch_text`.
  - **B. Endpoint novo** (ex.: `GET .../launch/payload`) separado do lançamento.
  - **C. Sem mudança no backend:** a extensão só orquestra a UI e o host agent continua entregando.
  - **Recomendação: A.** Mantém um único caminho de política, validação e auditoria. C é o mais barato, mas perde o ganho de janela correta e de retorno; só serve se você quiser a extensão apenas como painel de leitura.
  **Decisão aceita: A (campo `delivery` em `launch/vscode`).**

- **D-07. Onde a extensão roda (local/UI x remoto/WSL).**
  - **A. Padrão do VS Code** (extensão de workspace), `baseUrl` configurável.
  - **B. Forçar UI local** (`extensionKind: ["ui"]`).
  - **C. Forçar workspace/remoto** (`["workspace"]`).
  - **Recomendação: A, validar na Fase 0 em Linux nativo e WSL e só então fixar `extensionKind` se algum ambiente falhar.**
  **Decisão aceita: A (padrão do VS Code), validada na Fase 0.**
