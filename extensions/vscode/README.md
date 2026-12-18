# Aurora Estúdio (extensão VS Code)

Cliente local do Estúdio de Prompt Spec da Aurora. Esta versão (Fase 2) traz login, logout, a barra de status, a lista de sessões do Estúdio e a entrega do prompt aprovado no Claude Code.
Distribuição privada: o `.vsix` é gerado localmente e nunca publicado no marketplace.

## Comandos

- `Aurora: Entrar`: pede e-mail e senha (a senha não é guardada). Só o refresh token fica, no `SecretStorage`.
- `Aurora: Sair`: revoga o refresh no backend e apaga o segredo local.
- `Aurora: Mostrar log`: abre o canal de saída (só ids, status e tamanhos; nunca conteúdo nem token).
- `Aurora: Entregar no Claude Code`: (botão na sessão aprovada da view "Aurora Estúdio" ou paleta) escolhe o projeto (sugerido pela pasta aberta), pede a prévia, mostra um **modal** com o resumo e, só após "Entregar", deixa o prompt **pré-preenchido** no Claude Code desta janela. Nada é enviado: você revisa e aperta Enter. Projeto Corp pergunta o ID da US e entrega `/corp-work-item <ID>` + contexto.
- `Aurora: Atualizar sessões`: recarrega a view.

## Como a entrega funciona (D-04)

1. Comando interno do Claude Code `claude-vscode.primaryEditor.open` (sem `argv`, na janela do chamador).
2. Só se `aurora.delivery.allowUriFallback` estiver ligada: URI `vscode://anthropic.claude-code/open` (vai à janela em primeiro plano).
3. Painel da extensão com o texto (sem rede); o botão "Copiar" é a única forma de copiar.

Cada entrega abre um painel novo do Claude Code. Worktree nova continua só no painel web (Fase 4).

## Configuração

- `aurora.baseUrl` (escopo `machine`, padrão `http://127.0.0.1:8091`): `http` só em loopback; fora disso, `https`.
- `aurora.delivery.allowUriFallback` (escopo `machine`, padrão `false`): habilita a URI como reserva. Ligue só depois de validar que o prompt não aparece no `argv` (checklist M3 da Fase 0).

## Segurança

- Toda chamada sai do extension host (Node), só para `aurora.baseUrl`, só em `/api/auth/{login,refresh,logout,me}` e `/api/aurora/studio/*`.
- Redirect para outra origem ou para caminho fora da lista é bloqueado.
- Em workspace não confiável (Restricted Mode) o login e a entrega ficam desabilitados.
- A entrega exige o clique no modal; só então o backend recebe `confirmed=true`. O prompt nunca vai para log, canal de saída, `globalState` ou arquivo.

## Desenvolvimento

```bash
cd extensions/vscode
npm ci
npm run typecheck && npm run lint && npm test
../../scripts/build-vscode-extension.sh   # gera dist/aurora-studio-<versão>.vsix
code --install-extension dist/aurora-studio-0.2.0.vsix
```
