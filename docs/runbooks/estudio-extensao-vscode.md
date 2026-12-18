# Runbook — Extensão VS Code do Estúdio de Prompt (Aurora Estúdio)

Spec: `specs/features/estudio-extensao-vscode.spec.md`. Decisão: [ADR 0028](../adr/0028-extensao-vscode-do-estudio.md).
Código: `extensions/vscode/`. Validação manual: `results/2026-11-17-estudio-extensao-vscode-fase5-fechamento.md`.

## O que é

Cliente local do Estúdio de Prompt. Mostra as sessões do Estúdio e entrega o **prompt já aprovado** no painel do Claude Code da
janela em que você está, **pré-preenchido e nunca enviado** (você revisa e aperta Enter). Distribuição privada: o `.vsix` é gerado
na sua máquina, não vai ao marketplace, não tem telemetria nem atualização automática. A v1 só entrega; criar, editar, iterar e
aprovar continuam no painel web da Aurora.

## Requisitos

- VS Code `>= 1.146` e a extensão `anthropic.claude-code` (versão testada: 2.1.325; o comando interno que usamos não é contrato
  estável, ver "Troubleshooting").
- Backend da Aurora no ar e atualizado (este repositório, após a Fase 2). Para entregar: `AURORA_SESSION_EXECUTION_ENABLED=true`.
- Para **gerar** o `.vsix`: Node `>= 22` e rede para `npm ci`. Nada é instalado globalmente; o `vsce` é dependência de
  desenvolvimento da própria extensão.
- Linux nativo: `gnome-keyring` (ou equivalente) ativo, que o `SecretStorage` do VS Code usa para guardar o refresh token.

## Build do `.vsix`

```bash
scripts/build-vscode-extension.sh
```

Roda `npm ci`, typecheck, lint (ESLint + sonarjs), vitest, `npm audit --audit-level=high`, bundle (esbuild), `vsce package` e
SHA-256. Saída (ignorada pelo git): `extensions/vscode/dist/aurora-studio-<versão>.vsix` e `.sha256`. `SKIP_AUDIT=1` pula só o
`npm audit` (sem rede). Se o Node do host for menor que 22, use a mesma validação em container pelo CI local:
`./scripts/ci-local.sh --only extension` (copia o `.vsix` para `results/ci-local/latest/`).

## Instalação

```bash
code --install-extension extensions/vscode/dist/aurora-studio-0.2.0.vsix
```

Recarregue a janela (`Developer: Reload Window`). Atualizar é reinstalar um `.vsix` novo (`--force` se a versão for a mesma).
Remover: `code --uninstall-extension aurora-local.aurora-studio`. **Reinstale sempre que o contrato do backend mudar** (o
cabeçalho `X-Aurora-Client: vscode/<versão>` e `delivery_supported` ajudam a detectar a dessincronia).

## Configuração

Ambas em escopo `machine` (um `.vscode/settings.json` de repositório **não** consegue redefini-las):

| Chave | Padrão | Uso |
| --- | --- | --- |
| `aurora.baseUrl` | `http://127.0.0.1:8091` | Só origem (esquema, host e porta). `http` apenas em loopback (`127.0.0.1`, `localhost`, `[::1]`); fora disso, `https`. Sem usuário, caminho, query ou fragmento. |
| `aurora.delivery.allowUriFallback` | `false` | Liga a URI `vscode://anthropic.claude-code/open` como reserva. **Deixe desligada** até validar o M3 (o prompt não pode aparecer no `argv`). |

Alternativa pelo nginx do frontend: `http://localhost:56173`. Em janela WSL, a `aurora.baseUrl` é lida das configurações
**remotas** ("Remote [WSL]"), não das do usuário do Windows.

## Uso

1. Paleta (`Ctrl+Shift+P`) > **Aurora: Entrar**: e-mail e senha da Aurora. A senha não é guardada; só o refresh token fica, no
   `SecretStorage`. A barra de status mostra a conexão. **Aurora: Sair** revoga o refresh no backend e apaga o segredo local.
2. Ícone **Aurora Estúdio** na barra lateral: lista as sessões com estado (rascunho, em andamento, falhou, aprovada, lançada).
   Abrir uma sessão mostra rodadas e aprovação, nunca o texto do prompt.
3. Na sessão aprovada, botão **Entregar no Claude Code** (ou **Aurora: Entregar no Claude Code**). Abra antes a pasta do
   projeto: ela sugere o projeto do catálogo. Projeto Corp pergunta o ID da US e entrega `/corp-work-item <ID>` + contexto.
4. A extensão pede a prévia, mostra um **modal** (projeto, tamanho, hash, proibições) e, só no clique em "Entregar", chama o
   backend com `confirmed=true`. O texto aparece no campo de um **painel novo** do Claude Code desta janela. Revise e envie você.
5. **Aurora: Mostrar log** abre o canal de saída: só códigos de evento, status, tamanhos e mecanismo. Nunca token, e-mail, URL
   com query nem o prompt.

Mecanismos, em ordem (D-04): comando interno `claude-vscode.primaryEditor.open` > URI (só com `allowUriFallback`) > painel da
extensão com o texto (botão "Copiar"; nada vai à área de transferência sem o clique). Worktree nova continua só no painel web
(host agent) até a Fase 4. Em **Restricted Mode** (workspace não confiável) login e entrega ficam desabilitados.

## Troubleshooting

| Sintoma | Causa provável | O que fazer |
| --- | --- | --- |
| "Entre na Aurora" não some / login falha com rede | Backend fora do ar ou `aurora.baseUrl` errada | `curl -s http://127.0.0.1:8091/api/health`; confira `aurora.baseUrl` nas configurações de **usuário** (ou remotas, em WSL). |
| Login recusado (401) | Credencial errada | Use o mesmo e-mail/senha do painel web. |
| Deslogado sozinho depois de usar duas janelas | Refresh de uso único disputado entre janelas | A extensão relê o segredo e tenta uma vez; se persistir, **Aurora: Sair** e **Entrar** de novo e reporte (reabre a D-01, opção B). |
| Fica deslogado após ~14 dias | Refresh expirou | **Aurora: Entrar** de novo. |
| "A execução está desligada no backend" | `AURORA_SESSION_EXECUTION_ENABLED=false` | Ligue no `.env` do backend e reinicie o backend. |
| "Backend em versão incompatível" | Backend sem `delivery_supported` (anterior à Fase 2) | Atualize e reinicie o backend. Nada foi enviado nem confirmado. |
| Aviso de projeto ou "restrito" | Pasta não é um projeto do catálogo, ou projeto restrito | Abra a pasta do projeto certo; projeto restrito não aceita entrega pela extensão. |
| Abre o painel de texto em vez do Claude Code | `anthropic.claude-code` ausente/desativado, ou o comando interno mudou | Instale/ative o Claude Code. Se o comando mudou após uma atualização, use o painel de texto (copie) e reporte a versão; o runbook fixa a faixa testada (2.1.325). |
| Texto no Claude Code sem acentos ou quebras | Problema do painel do Claude Code | Use o painel de texto da extensão e reporte. |
| Entrega foi para a janela errada | Só acontece com a URI (E1): ela vai à janela do topo | Desligue `allowUriFallback` (padrão). O comando interno (E2) usa a janela do chamador. |
| "Entregar" cinza | Workspace não confiável, ou desconectado | Confie na pasta (Workspace Trust) e entre. |
| `npm ci` ou o build falha | Node menor que 22, ou sem rede | `node -v`; use `./scripts/ci-local.sh --only extension` (container Node 22). |
| `vsce` reclama de arquivo/manifesto | `.vscodeignore` ou `package.json` alterado | `npx --no-install @vscode/vsce ls --no-dependencies` em `extensions/vscode` e compare com o esperado (`dist/extension.js`, `media/aurora.svg`, `package.json`, README e LICENSE). |

## Segurança (resumo)

Rede só pelo extension host, só para `aurora.baseUrl` e só nos caminhos `/api/auth/{login,refresh,logout,me}` e
`/api/aurora/studio/*`; redirect entre origens ou para fora da lista é bloqueado. O prompt nunca vai para log, canal de saída,
`globalState`, arquivo nem `argv`. Webview com CSP `default-src 'none'`, nonce e uma única mensagem válida (`{type:"copy"}`).
Revisão de segurança da Fase 5: `results/2026-11-17-estudio-extensao-vscode-fase5-fechamento.md`.
`extensions/vscode/.npmrc` usa `ignore-scripts=true` (nenhum script de instalação roda nas dependências).

## Reverter

Desinstale a extensão (`code --uninstall-extension aurora-local.aurora-studio`). O host agent (`vscode/claude.open`,
`git/worktree.add`) segue funcionando como antes, pelo botão "Aprovar e executar" do painel web.
