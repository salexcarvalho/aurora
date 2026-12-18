# ADR 0028 — Extensão VS Code do Estúdio de Prompt: cliente local, entrega pré-preenchida

**Status:** Accepted  
**Data:** 2026-11-17  
**Relação:** estende o [ADR 0027](0027-estudio-de-prompt-squad-interna.md) (Estúdio de Prompt, decisão 7: o lançamento é outra
decisão do humano) e usa a política R2 do [ADR 0026](0026-agentes-locais-por-aplicativo-no-host-agent.md). Spec:
`specs/features/estudio-extensao-vscode.spec.md` (decisões D-01 a D-07 aceitas em 2026-11-16; Fases 0, 1, 2 e 5 entregues).
Runbook: `docs/runbooks/estudio-extensao-vscode.md`.

## Contexto

O botão "Aprovar e executar" do painel web entrega o prompt aprovado pelo host agent (`vscode/claude.open`): ele abre
`code --reuse-window`, espera 2,5 s e dispara a URI do Claude Code na **janela em primeiro plano**. Foco trocado nesse
intervalo manda o prompt à janela errada, o texto passa pelo `argv` do processo e não há retorno do que aconteceu na IDE.
Uma extensão local roda **dentro** da janela do projeto e resolve os três pontos. A Fase 0 (prova de conceito) leu o
`extension.js` do Claude Code 2.1.325: o comando `claude-vscode.primaryEditor.open(sessionId, prompt)` existe, é um comando
real e só pré-preenche o campo (`setInputText`), sem enviar.

## Decisão

1. **Cliente local, não um segundo cérebro (D-02, D-03).** A extensão vive em `extensions/vscode` (monorepo, PR único com o
   contrato do backend), é instalada por `.vsix` gerado localmente (`scripts/build-vscode-extension.sh`) e **nunca** é
   publicada (sem marketplace, sem telemetria, sem atualização automática). A v1 só entrega: login, lista de sessões do
   Estúdio (somente leitura) e "Entregar no Claude Code". Criar, editar, iterar e aprovar continuam no painel web.
2. **Autenticação (D-01 = A).** Login JWT (e-mail e senha, a senha não é guardada) e refresh de uso único no `SecretStorage`.
   Nenhuma mudança em `auth.py`. A disputa de refresh entre janelas é tratada relendo o segredo e tentando uma vez de novo.
   O token pessoal (opção B) fica como evolução e exigiria ADR, migração e mudança em `auth.py`.
3. **Rede só no extension host (Node), para um único destino.** `aurora.baseUrl` tem escopo `machine` (um
   `.vscode/settings.json` de repositório não a redefine), aceita `https` ou `http` só em loopback, sem credencial, caminho
   ou query. Só passam `/api/auth/{login,refresh,logout,me}` e `/api/aurora/studio/*`; redirect é manual e bloqueado fora da
   mesma origem e da lista. Sem mudança de CORS: a extensão não é uma origem de navegador.
4. **Mecanismo de entrega (D-04): E2 é o primário; E1 fica desligada até o M3.** Ordem: (E2) comando interno
   `claude-vscode.primaryEditor.open`, detectado com `getCommands` (ativando o Claude Code se preciso), sem `argv`, na janela
   do chamador e sem depender de foco; (E1) URI `vscode://anthropic.claude-code/open` **somente** com
   `aurora.delivery.allowUriFallback = true` (padrão `false`, escopo `machine`), porque a URI vai à janela do topo e
   pode passar o texto por `argv`; só se liga depois do teste manual M3 da Fase 0; (E4) painel de texto da própria extensão.
   E3 (terminal com `sendText`) fica fora: quebras de linha do texto viram Enter no shell.
5. **Painel de texto (E4) como último recurso, sem rede.** Webview com CSP `default-src 'none'`, nonce, texto escapado dentro
   de `<pre>` (sem `innerHTML`), e uma única mensagem aceita, exatamente `{type:"copy"}`. O texto só vai para a área de
   transferência pelo botão "Copiar".
6. **Gesto humano na IDE (D-05 = A).** O modal da IDE (projeto, tamanho, hash e proibições) equivale a `confirmed=true`; o
   backend mantém prévia com `launch_hash`, execução ligada, projeto restrito e auditoria. A extensão nunca envia a mensagem,
   nunca simula Enter e nunca grava o prompt em log, `OutputChannel`, `globalState` ou arquivo. Em Workspace Trust restrito,
   login e entrega ficam desabilitados.
7. **Contrato de backend (D-06 = A): `delivery` e `delivery_supported`.** `POST .../launch/vscode` ganhou
   `delivery: "host" | "extension"` (padrão `host`). Com `extension`: mesmas barreiras, sem chamar o host agent, devolve
   `launch_text`, grava `studio.launch_confirmed` e AuditLog (`aurora.studio.launch_vscode`) com `delivery=extension` e
   `prompt_len`, nunca o texto; `new_worktree` é recusado (`extension_worktree_unsupported`, 422) até a Fase 4. A prévia
   devolve `delivery_supported: true`: um backend antigo ignoraria `delivery` e abriria o VS Code pelo host, então a extensão
   recusa a prévia sem esse sinal ("versão incompatível") e **nunca envia `confirmed:true`** a ele. Reentrega
   (`reused=true`) devolve o texto de novo, exige execução ligada e é auditada.
8. **Onde roda (D-07 = A).** Padrão do VS Code, sem `extensionKind`. Em WSL a extensão e o Claude Code rodam no mesmo host
   remoto; `aurora.baseUrl` é lida das configurações remotas. Provisório até o M8 (WSL real).
9. **CI.** A etapa `extension` do `scripts/ci-local.sh` roda em container `node:22` (a extensão exige Node >= 22; o resto do
   script fixa o Node 20): `npm ci`, typecheck, lint com sonarjs, vitest, `npm audit --audit-level=high` e `.vsix`.
   `extensions/vscode/.npmrc` usa `ignore-scripts=true` (os `postinstall` de `esbuild` e `@vscode/vsce-sign` não são
   necessários; build e testes continuam verdes).

## Alternativas

- **Só host agent (opção C da D-06).** Zero código novo, mas mantém janela errada, `argv` e ausência de retorno.
- **Token pessoal de longa duração (D-01 B) ou pareamento (C).** Sem corrida de refresh, mas mexem em `auth.py` (restrito),
  exigem tabela, migração e UI; ficam como evolução se a corrida ou o relogin a cada 14 dias incomodar.
- **Repositório separado ou dentro de `frontend/` (D-02 B e C).** Contrato duplicado e dois CIs, ou dependências do SPA
  misturadas com o bundle da extensão.
- **URI como primária (E1).** Contrato exposto a chamadores externos, destino é a janela do topo, texto pode ir ao `argv`
  e há limite de tamanho da URI (texto codificado chega a ~3x).
- **Terminal integrado (E3).** Quebra de linha vira Enter; descartado do caminho padrão.
- **Endpoint novo para o payload (D-06 B).** Dois caminhos de política e auditoria; o campo `delivery` mantém um só.

## Consequências

- Positivas: entrega na janela certa, sem `argv`, com retorno; um único caminho de política, validação e auditoria no
  backend; superfície mínima (sem LLM, sem chave de API, sem telemetria); sem mudança em `auth.py`, `security_guard.py`,
  CORS nem RBAC.
- Negativas: um componente novo para manter (TypeScript, esbuild, vsce, vitest); dependência de um comando interno do Claude
  Code que **não é contrato estável** (mitigação: detecção por `getCommands`, painel de texto como reserva, versão testada
  registrada no runbook); o evento de lançamento significa "entregue à IDE", não "texto apareceu" (E2 resolve ao criar o
  painel); cada entrega abre um painel novo do Claude Code; o `.vsix` instalado precisa ser reinstalado quando o contrato muda.
- Pendências: validação manual no VS Code real (M0 a M8 da Fase 0 e F1, F2-1 a F2-12; ver
  `results/2026-11-17-estudio-extensao-vscode-fase5-fechamento.md`).
- Fora da v1: Fase 3 (painel completo com SSE: criar, editar, iterar, aprovar, cancelar) e Fase 4 (`handoff_id`, URI handler,
  worktree e janela nova). O host agent segue como fallback e para worktree, sem alteração.

## Verificação

```bash
./scripts/ci-local.sh --only extension
cd backend && pytest tests/test_studio_vscode_extension.py tests/test_studio_vscode.py -q
scripts/build-vscode-extension.sh && code --install-extension extensions/vscode/dist/aurora-studio-0.2.0.vsix
```
