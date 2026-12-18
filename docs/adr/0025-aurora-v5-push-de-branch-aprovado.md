# ADR 0025 — Aurora V5: push de branch aprovado (R2)

**Status:** Proposto  
**Data:** 2026-11-14

> **Atualização:** o escopo de rotas do host agent foi ampliado pelo [ADR 0026 (agentes locais por aplicativo)](0026-agentes-locais-por-aplicativo-no-host-agent.md).

## Contexto

A V3 (ADR 0021) despacha o agente no Orca e proíbe qualquer escrita em git remoto pela
Aurora: `git push` era R3 (`deny` sempre), então a branch `aurora/*` com o trabalho
pronto dependia de o usuário publicá-la à mão. A política R0–R3 (`aurora_policy`) e a
aprovação assinada (`approval_token`, nonce de uso único persistido) já existem.

Decisão do dono: implementar **somente** o push de branch executado pela Aurora, com
aprovação humana. Merge, `worktree rm` e `terminal send` continuam proibidos.

## Decisão

Nova ação de host `git-push`, classificada **R2**, mais a ferramenta de chat
`solicitar_push` (R2 com `approval_gate`: só registra o pedido). O push genérico
(`git.push`, `git push` em texto de comando) continua **R3**.

Fluxo:

1. `solicitar_push(run_id)` confere flag, run do usuário, projeto não restrito e as regras
   da branch; pede ao host o SHA da ponta (`POST /host/git/push-preview`, só leitura) e grava
   um plano `pending_approval` (catálogo `git-push`) com `{run_id, worktree_path, branch, sha}`
   em `selection_json["push"]`. O cartão mostra branch e commit.
2. O Usuário decide no cockpit ou no Telegram, pelo mesmo `aurora_plan_decision.decide` dos
   planos (reuso total: sem tabela nova, sem migration, sem UI nova).
3. Aprovado, o backend emite o token `git-push` (TTL 5 min, nonce de uso único, hash de
   caminho + corpo `{worktree_path, branch, sha}`) e chama `POST /host/git/push`.
4. O host (`git_push.execute`) reverifica as regras duras e roda
   `git -C <path> push origin <branch>` (argv em lista, sem shell).
5. Resultado em `AuditLog` (`aurora.push.executed`), alerta e `selection_json["push_result"]`.

Regras duras, no executor (valem com ou sem aprovação):

- flag `AURORA_GIT_PUSH_ENABLED` ligada (padrão `false`; a variável de ambiente vence a
  configuração, porque o host agent carrega o `.env` depois do `Settings`);
- branch `aurora/*` com nome seguro: nunca `main`/`master`/branch padrão do projeto;
  refspec (`:`, `+`), `refs/...` e flags não passam; sem force/delete/mirror/tags (o corpo
  da rota é fechado, `extra=forbid`, e o ambiente do git força `push.followTags=false`);
- remote fixo `origin`;
- projeto do catálogo, não restrito (`risk=restricted` ou grupo `corp`); caminho = projeto
  cadastrado ou worktree do Orca dele (`worktree ps`);
- a branch existe local e `HEAD` == SHA aprovado (commit novo depois da aprovação exige novo pedido).

A saída do git é não confiável: sem controle/ANSI, sem credencial em URL, segredos
redigidos, truncada em 1500 caracteres, só em `push_result` (nunca log/alerta/AuditLog).

## Alternativas

- **Tabela própria de pedidos de push + endpoint de decisão novo.** Mais isolado, mas
  duplicaria cartão, Telegram, expiração e auditoria. Descartado; o plano já é o veículo
  de aprovação humana e `catalog_version="git-push"` o distingue.
- **Liberar push com a flag via `code.exec`/`classify_command`.** Descartado: obrigaria a
  heurística de regex a distinguir push seguro de perigoso. O push livre segue R3.
- **Aceitar qualquer branch não padrão.** Descartado nesta fase: `aurora/*` limita o estrago
  ao que a própria Aurora cria.

## Consequências

- A Aurora pode publicar a branch do run depois do "sim" do usuário; abrir o PR continua com ele.
- Dois processos precisam da flag: backend e host agent (`AURORA_GIT_PUSH_ENABLED` no `.env`;
  a chave já está na lista permitida do `host_agent_runner`).
- Credenciais git são as do host (SSH agent/credential helper do usuário); o código nunca as vê.
- Riscos residuais (reduzidos pelo adendo "Endurecimento"): o host ainda confia no `origin` do
  repositório, agora só se for GitHub limpo e igual ao remote do catálogo.
- Fora de escopo e **proibido**: merge, `worktree rm`, `terminal send`, force, delete, tags.

## Endurecimento (revisão de segurança)

Dois achados da revisão corrigidos em `git_push.py`/`git_push_rules.py`:

1. **TOCTOU.** O push passou de `git push origin <branch>` (publica a ponta atual, que pode ter
   mudado depois da checagem) para `git -C <path> push --no-verify <url> <sha>:refs/heads/<branch>`:
   sobe exatamente o commit aprovado. O SHA é hex minúsculo de 40 (ou 64) caracteres e continua
   exigido igual à ponta local; a branch segue só `aurora/*`. Sem force, delete ou tags.
2. **Config de repositório não confiável.** Todo `git` do executor roda com `GIT_CONFIG_NOSYSTEM=1` e,
   por `GIT_CONFIG_COUNT/KEY_n/VALUE_n` (vence a config do repo), `core.hooksPath=/dev/null`,
   `push.followTags=false`, `core.sshCommand=ssh`, `protocol.ext.allow=never`,
   `protocol.file.allow=never`. Antes do push: nega se existir `url.*.insteadOf`/`pushInsteadOf` em
   qualquer escopo ou qualquer chave fora da allowlist em escopo não confiável (ver adendo); resolve `git remote get-url --push origin`
   e só aceita `https://github.com/<o>/<r>` ou `git@github.com:<o>/<r>` sem credencial embutida, igual
   ao `remote` do catálogo quando há. O push vai para essa URL explícita, não para o nome `origin`.

Decisão sobre `credential.helper`: **não é sobrescrito**. Esvaziá-lo quebraria o push por HTTPS (que
depende do helper global do dono). O vetor (helper executável no config do repo) é coberto negando o
push quando há `credential.*` no config local (agora coberto pela allowlist). Efeito colateral aceito: `core.sshCommand` do usuário
(ex.: `-i chave`) é ignorado; chaves via ssh-agent e `~/.ssh/config` seguem valendo.

### Adendo: allowlist de config (substitui a denylist de `credential.*`)

Denylist era incompleta (core.askPass, http.proxy/extraHeader/sslVerify, include.path, core.fsmonitor,
`remote.<url>.*`...). Agora `git config --show-scope --list -z` (ambiente endurecido) é lido inteiro e, para
todo escopo fora de `system|global|command` (isto é, local, worktree e arquivos incluídos por eles, que herdam o
escopo de quem inclui), cada chave precisa casar a allowlist: `core.{repositoryformatversion,filemode,bare,
logallrefupdates,ignorecase,precomposeunicode,symlinks,autocrlf}`, `extensions.{worktreeconfig,objectformat}`,
`remote.origin.{url,fetch,pushurl}`, `branch.<n>.{remote,merge,base,vscode-merge-base}`, `user.{name,email}`,
`push.autosetupremote`, `merge.<driver>.{name,driver}` (o `merge.graphify.*` dos repos reais; merge driver só roda
em merge, nunca no push). `include.*`/`includeif.*` locais e qualquer `remote.<outro>.*` caem fora e recusam o push.
A resposta traz só a contagem de chaves rejeitadas (a chave pode conter URL com segredo). Overrides extras no ambiente:
`core.askPass=`, `http.proxy=`, `http.sslVerify=true`, `http.extraHeader=` (vazio zera a lista, conforme a doc do
git) e `core.fsmonitor=false`; `credential.helper` segue intocado. `insteadOf` continua negado em qualquer escopo.

## Verificação

`backend/tests/test_git_push.py` (host), `test_aurora_push.py` (fluxo e decisão),
`tests/redteam/test_redteam_push.py` (injeção pedindo push forçado). Nenhum push real: o
`git` é simulado.
