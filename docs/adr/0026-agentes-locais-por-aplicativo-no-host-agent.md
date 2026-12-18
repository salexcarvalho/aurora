# ADR 0026 — Agentes locais por aplicativo no host agent

**Status:** Accepted  
**Data:** 2026-11-15  
**Relação:** supersede parcialmente o [ADR 0025](0025-aurora-v5-push-de-branch-aprovado.md) (escopo de branches do push)

## Contexto

A Aurora precisa abrir, ler e agir em aplicativos do desktop do usuário (Chrome, VS Code,
Claude Code, Docker, Git, Obsidian, Teams...). Hoje cada capacidade é uma rota fixa do
host agent (`open-app`, `open-claude`, `screen-capture`, `orca-dispatch`, `git-push`), com
risco em `aurora_policy.HOST_RISK`, uma função em `desktop_host.py` e um intent no
frontend (`voiceIntents.ts`/`Hud.tsx`). Cada app novo toca quatro lugares e a lista de
intents não escala. A automação de navegador atual (`browser_automation.py`, Playwright
headless no container, desligada por padrão) não enxerga o Chrome real do usuário.

Restrições herdadas: o backend roda em Docker e não alcança o desktop; o host agent
(fora do Docker, `127.0.0.1`, WSL2 agindo no Windows) é a única ponte e já tem token
estático, aprovação assinada de uso único (`approval_token`) e política R0-R3; conteúdo
de terceiros é entrada não confiável (`SECURITY.md`); projetos `restricted` não são
tocados. A auditoria da Aurora registrou confirmação falsa ("Abrindo..." sem executar) e
a decisão D1 (ações no host executadas pelo frontend).

Decisões do dono para a feature (fechadas em 2026-11-15): agentes v1 (Chrome, VS Code, Claude Code, Sistema +
Arquivos, Terminal/WSL + Docker, Git/GitHub, Azure DevOps, Obsidian, Diagramas,
Teams/Outlook); Chrome por CDP em perfil dedicado da Aurora; abrir/ler executam direto, ações que
mudam algo pedem aprovação por voz; confirmação só depois de executar com sucesso.

## Decisão

Adotar **agentes locais declarados por manifesto e executados pelo host agent**.
Detalhes e critérios de aceite em `specs/features/agentes-locais.spec.md`.

1. **Manifesto** (`docs/reference/configs/local-agents.json`): cada agente declara app,
   aliases, disponibilidade e capacidades (verbo, parâmetros em JSON Schema, risco R0/R1/R2,
   aprovação, evidência exigida, timeout, `preview_template` em R2). Validado no boot do
   backend e do host agent; o `risk` declarado nunca reduz o que `aurora_policy` determina.
2. **Execução no host agent** por rota genérica `POST /host/local/{agent}/{verb}` com os
   controles existentes (`X-Host-Agent-Token`; `X-Aurora-Approval` em R2, ligada a
   caminho + corpo, TTL 5 min, nonce persistido). Executores em `backend/app/host_local/`,
   sem shell, argv fixo, projetos só do catálogo sob `DESKTOP_ALLOWED_ROOTS`.
3. **Orquestração no backend**: resolvedor determinístico antes do LLM (generaliza
   `direct_action`), ferramenta `agente_local` para o LLM (portão de aprovação em R2, como
   `solicitar_push`), `aurora_policy` com prefixo `host:local.`, `AuditLog` por execução.
4. **Frontend fino**: captura voz, fala resultado/pergunta, botões Aprovar/Negar; sem
   lista de intents por app (fallback de abrir URL só quando o host agent está fora).
   Isto **substitui a D1 da auditoria** para os agentes locais.
5. **Aprovação por voz em duas fases**: `preview` gerado pelo executor (não pelo LLM) ->
   pendência de 60 s -> "confirma" -> aprovação assinada -> execução -> fala de sucesso
   **somente** com `LocalActionResult.status=ok` e evidência verificada. Destrutivos
   (`compose.down`, `git.push`) exigem frase específica.
6. **Chrome por CDP com perfil dedicado da Aurora** (`--user-data-dir` próprio, logins feitos
   uma vez pelo usuário; o Chrome normal fica intocado e abrir URL nele segue R0 sem CDP).
   CDP só em `127.0.0.1` **do Windows**: como o `.wslconfig` não usa
   `networkingMode=mirrored`, o executor do Chrome é um pequeno processo Python/Playwright no
   Windows, iniciado pelo host agent via `powershell.exe`/`python.exe` e falando JSON-lines
   por stdin/stdout, sem porta de rede entre WSL e Windows. Verbos fechados (listar abas,
   ler, clicar, preencher), sem cookies/`Runtime.evaluate` livre; conteúdo lido é
   `untrusted` e passa por `injection_guard`.
7. **Git push em branches de feature.** `git.push` vale para `feat/*`, `fix/*`, `chore/*`,
   `docs/*` e `aurora/*`, com aprovação por voz e frase específica ("confirma push"); nunca
   force, nunca `main`/`master`/`develop` nem a branch padrão. **Supersede parcialmente o
   ADR 0025**, que restringia o push a `aurora/*`: só essa lista de branches muda; o fluxo
   aprovado, a flag `AURORA_GIT_PUSH_ENABLED`, a reverificação do SHA e a proibição de
   delete/tags/force do 0025 continuam valendo e a lista passa a ser uma constante única
   usada pelos dois caminhos.
8. **Azure DevOps somente leitura.** Abre board/US/PR no navegador e lê **título e status**
   (via `az`/MCP azure-devops já autenticado pelo usuário ou API local); nenhum verbo de
   escrita. Título/status podem ir ao LLM da assinatura Claude; descrição, comentários e
   demais campos são restritos: não vão ao LLM, à memória, ao cache nem ao `AuditLog`, e os
   dados não saem do PC.
9. **Faseamento**: F1 Sistema/Chrome-abrir/VS Code/Teams; F2 Chrome CDP + Terminal/Docker +
   Git; F3 Claude Code/Orca, Azure DevOps, Obsidian, Diagramas. Tudo atrás de
   `LOCAL_AGENTS_ENABLED=false` por padrão.

## Alternativas

- **A. Frontend executa (status quo, D1 da auditoria).** Menor mudança no backend, mas o
  navegador não tem como abrir apps arbitrários, ler abas ou rodar Docker/Git; só protocolos
  (`vscode://`) e `window.open`. Sucesso não é verificável, a aprovação ficaria no cliente e
  a lista de intents continua crescendo. Descartada, exceto como fallback de abrir URL.
- **B. Host agent com manifestos (escolhida).** Reusa token, aprovação assinada, política e
  auditoria já provadas na V3/V5; acrescenta app novo sem rota nova; execução e evidência
  no lugar que realmente enxerga o desktop. Custo: nova rota genérica, validação dupla
  (backend e host) e pacote de executores a manter.
- **C. Um servidor MCP por aplicativo.** Ecossistema pronto para alguns apps (browser,
  filesystem, git). Descartada para o v1: cada MCP traz seu modelo de permissão e
  processo, a aprovação por voz e o `aurora_policy` teriam de ser reimplementados em
  cada um, o conteúdo devolvido ao LLM escaparia do `injection_guard` e da auditoria
  única, e vários MCPs rodariam com ambiente herdado (chaves) em vez do ambiente mínimo
  do host agent. Pode voltar como **implementação interna** de um executor específico, atrás
  do mesmo manifesto e das mesmas políticas.
- **D. Terminal livre com allowlist de comandos.** Descartada: a heurística de regex não
  distingue comando seguro de perigoso (mesmo motivo do ADR 0025); só verbos fechados.

## Consequências

- Positivas: um caminho único (manifesto -> policy -> aprovação -> host -> evidência ->
  auditoria) para qualquer app; confirmação falsa deixa de ser possível por construção;
  novo agente = manifesto + executor; permissões legíveis e testáveis.
- Negativas: nova superfície no host agent (CDP, Docker, Git) exige disciplina de revisão;
  duas validações de parâmetro; tabela de pendências (migration); `playwright` entra no venv
  do host; o Chrome com depuração é um alvo de alto valor (mitigado por loopback, perfil
  dedicado e verbos limitados).
- Chrome com perfil dedicado: "abas existentes" vira "abas do Chrome da Aurora"; os logins
  precisam ser feitos uma vez nesse perfil, que guarda credenciais sensíveis (fica fora de
  backup e sincronização da Aurora).
- Risco a validar no spike F2: o executor Windows (Python/Playwright no Windows, stdio via
  interoperabilidade WSL, latência abaixo de 1,5 s no R0, ciclo de vida do processo
  residente). Fallback: spawn por chamada. Descartados por segurança/escopo: CDP no IP do
  host Windows (`0.0.0.0`/`netsh portproxy`) e `networkingMode=mirrored`.
- Push mais amplo que o 0025: mais branches publicáveis por voz; mitigado por frase
  específica, flag desligada por padrão e proibição de force/`main`/`master`/`develop`.
- Fora do escopo: terminal livre, digitação de texto livre, push com force ou para
  `main`/`master`/`develop`, merge, deploy, ler cookies/senhas, qualquer escrita no Azure
  DevOps.

## Verificação

```bash
cd backend && pytest tests/test_local_agents_manifest.py tests/test_host_agent_local_exec.py -v
./scripts/ci-local.sh
```
