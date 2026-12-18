# Auditoria técnica — Aurora (Personal Command Center)

Data: 2026-11-13 · Repo: `/home/user/Pessoal/aurora` · HEAD `80b72be` (2026-08-24)
Escopo: análise do código somente leitura. A única ação executada foi `docker compose up -d --build`. Nada foi commitado, descartado ou enviado.

---

## (a) Arquitetura atual, em 10 linhas

1. Três containers: Postgres 16 (`56433`), backend FastAPI + SQLAlchemy async (`8091`) e frontend React/Vite servido por nginx (`56173`).
2. Um **host agent** separado (`backend/app/host_agent.py`, porta 8092, token) roda fora do Docker e é o único que executa coisas no host: CLIs, OCR, abrir apps. Foi escrito para **WSL/Windows** (`wt.exe`, `wsl.exe`, `powershell.exe`).
3. "Orquestrador" = `chief_agent.py`: roteia por **palavra-chave** e regex (`agent_tools.route_by_capability`) para 15 personas; o classificador semântico entra só como fallback.
4. Cada persona faz **uma única chamada LLM** que devolve JSON `{status, summary, suggested_actions}` (`seed/seed.py:79-81`, `agent_registry.py:339-356`). Não há loop de ferramentas.
5. As "ferramentas" das personas (`agent_tools.AGENT_TOOL_MAP`) são, na maioria, só **descrições e keywords**. Poucas têm `fetch`, e essas são somente leitura (docker ps, tarefas, memória).
6. As ferramentas reais ficam em `operational_tools.py` (browser, desktop, `code.run_headless`, export), mas **só são chamadas por endpoints REST** (`routers/automations.py`). O LLM nunca as chama.
7. Execução de código: `desktop_host.run_agent_headless` roda `claude -p … --output-format json` ou `codex exec`, de forma síncrona, com timeout de 900 s, no `cwd` do projeto resolvido por ID opaco.
8. O LLM principal é o OpenRouter. O papel `chief` pode desviar para `claude -p --tools ""` (conversa sem ferramentas) via host agent (`llm.py:858-865`).
9. Contexto do dia = tabelas `projects`/`tasks` populadas por seed estático (`docs/reference/configs/projects.json`). Há também memória ("Memory Conclave") e Obsidian.
10. Workers internos: `briefing_jobs`, `integration_sync` (Google/Microsoft OAuth) e `squad_jobs` (squads sequenciais sem ferramenta). O frontend tem Voz/HUD/Cockpit, com intents por regex em `frontend/src/lib/voiceIntents.ts` (905 linhas).

---

## (b) Estado de execução

| Item | Resultado |
|---|---|
| `docker compose up -d --build` | **EXIT=0** (log: `cache/scratch/aurora-compose.log`) |
| `jarvis-db` | Up (healthy) |
| `jarvis-backend` | Up; `GET /api/health` → `{"status":"ok","db":"up","llm":"configured"}`; sem erros no log |
| `jarvis-frontend` | Up; `GET :56173/` → 200 |
| Host agent `:8092` | **DOWN** (curl 000). A unit `scripts/systemd/jarvis-host-agent.service` existe, mas não está instalada nem ativa. |
| `which claude codex` | `~/.local/bin/claude` (2.1.323) e `~/.local/bin/codex` (0.147.0) |
| Kernel | `7.0.0-43-generic`, **Linux nativo, não WSL** (`/proc/version` sem "microsoft") |

**Os containers ficaram rodando.** Como o host agent está fora do ar e o `.env` tem `LLM_CLI_ROLES=chief` com `CLI_CHAT_ENABLED=true`, toda conversa direta com o Aurora (papel chief) cai em `LLMUnavailable` → "Falha ao consultar o agente". Isso vale enquanto o host agent não subir, a menos que o fallback para OpenRouter entre. `code.run_headless`, `list_projects` e `open_claude` também retornam 503.

### Git status: 34 entradas não commitadas, todas **staged** exceto uma

- 10 arquivos `.claude/skills/speckit-*/SKILL.md` + `.claude/settings.json` → instalação do **Spec Kit** (GitHub spec-kit) para o Claude Code.
- 21 arquivos `.specify/**` (constitution, scripts bash, templates, workflow, manifests) → scaffolding do Spec Kit.
- `CLAUDE.md` (M): acrescenta uma seção `## graphify` (regras de uso do grafo de conhecimento `graphify-out/`).
- `.gitignore` (M): `+*.graphify-bak`.
- `.gitattributes` (untracked): `graphify-out/graph.json merge=graphify`.

Total staged: 33 arquivos, +5090 linhas. Isso é tooling de desenvolvimento (Spec Kit + graphify), **sem mudança de código da aplicação**. Não foi commitado nem descartado.

---

## (c) Top 8 problemas concretos (o "genérico, engessado e tosco")

1. **O LLM não age: agentes são relatórios, não executores.**
   - `seed/seed.py:79-81` obriga toda persona a responder só com o JSON `{status, summary, suggested_actions}`.
   - `agent_registry.py:339` limita a 500/800 tokens.
   - `agent_registry.py:356` faz parse do JSON e acaba ali. Não existe tool-calling (nenhum `tools=`/`tool_use` no backend).
   - Resultado: o Aurora só "sugere ações" genéricas e nunca as executa.

2. **15 personas temáticas com "ferramentas" de fachada.**
   - Em `agent_tools.py:264-649`, a maioria dos `DomainTool` não tem `fetch`. Exemplos: `marketing_strategy`, `architecture_review`, `code_quality`, `test_quality`, `vulnerability_scan`, `status_report`, `small_automation`. Viram só uma linha de texto no prompt (`_tool_manifest`, `:732-738`).
   - O roteamento é por keyword (`capability_score`, `:674-686`; `chief_agent.py:267-281`). "Teste", por exemplo, vai para o "Crivo", que não roda teste nenhum.

3. **Catálogo de projetos de negócio estático e desatualizado.**
   - `docs/reference/configs/projects.json` tem ARS Digital, Magnet AI, Magnet Dental, Planivus e "Aurora…criar interface web local".
   - **Faltam StarLabs, ScoutManager, postcraft, Financeiro/Bússola.**
   - O modelo `Project` (`models/__init__.py:49-60`) não tem `path`, `repo_url`, `test_cmd`, `default_branch` nem `aliases`. O contexto do dia (`briefing.py:97-132`) lê só essas tabelas.
   - Já o `project_catalog.py` descobre 125 repositórios reais (36 em Pessoal, 89 em Corp), mas os dois mundos **não se conectam**. Também faltam aliases ("Magnetus"→`agentsia`, "Bússola"→`Financeiro`), e worktrees aparecem com `branch=None` (`_git_branch`, `:151-160`, não segue `.git` arquivo).

4. **Delegação ao Claude Code / Codex existe, mas está desconectada e limitada.**
   - `code.run_headless` só é chamado via `POST /automations/tools/execute`.
   - O intent de voz `runCodeAgent` (`voiceIntents.ts:432-479`) manda para o Cockpit (`Hud.tsx:893-905`), mas o **Cockpit não trata `runCodeAgent`**: `CockpitCommandField.tsx:120-284` não tem esse branch e cai em "Comando não suportado com segurança". **O fluxo voz→execução está quebrado.**
   - A invocação (`desktop_host.py:908-923`) é `claude -p <prompt> --output-format json`, sem `--permission-mode`, `--allowedTools`, `--max-turns`, `--add-dir` ou `--session-id/--resume`. O headless herda as permissões globais de `~/.claude/settings.json`, o que é imprevisível: pode negar Edit/Bash ou liberar demais.
   - O Codex usa `exec --skip-git-repo-check` sem `--sandbox` explícito (`:920`) e depende do default/config.
   - Não há streaming, fila, cancelamento, diff ou captura de `git status` depois da execução, nem persistência do resultado como tarefa.

5. **Execução síncrona e sem loop de tarefas.**
   - `run_agent_headless` (`desktop_host.py:940-1037`) segura a requisição HTTP por até 900 s (até 3600 s no host agent, `host_agent.py:72,78`).
   - Não existe entidade `Job/Run` de código, retry, "próximo passo" nem verificação ("rodou os testes? passaram?").
   - O `agent_runtime.py` (cabeçalho: "objetivo → planejamento → execução → validação…") só re-tenta o **mesmo prompt LLM**: "o runtime não executa ferramentas" (linhas 1-5).
   - `squad_runtime.py` é sequencial e sem ferramentas, como o próprio `results/2026-08-23-…md:80-83` admite.

6. **Stack de host acoplada ao WSL numa máquina que hoje é Linux nativo.**
   - `open_claude_code` (`desktop_host.py:734-812`) e `launch_agent_terminal` (`:1185-1299`) dependem de `wt.exe`/`wsl.exe` e lançam erro fora de WSL (`:740-741`, `:1224-1227`).
   - `.env` ainda tem `DESKTOP_WSL_DISTRO=Ubuntu`.
   - OCR e screenshot dependem de PowerShell (`_capture_via_powershell`, `:402`).
   - O host agent não está instalado como serviço. Sem ele, nada do host funciona, e o chief (via CLI) também cai.

7. **Nenhuma captura autônoma da operação.**
   - Não há integração git, GitHub (`gh`) nem Azure DevOps no backend: grep por `git log|azure|devops|gh pr|worktree` → zero ocorrências em `backend/app`.
   - Os dispatchers (`main.py:73-75`) sincronizam só e-mail/calendário/notícias (`integration_sync`).
   - Commits, PRs, pipelines e work items (org `example-org`, projeto Corp) nunca entram no contexto. O "status" é o que alguém digitou na tabela `tasks`.

8. **Sem canal fora do navegador e com excesso de superfície.**
   - Telegram existe só como `telegram-proxy.js` (alerta do painel de tokens, CORS `*`, sem bot de comando).
   - O produto investe em voz/HUD/palmas/TTS/STT, Instagram analytics (`instagram_analytics.py`, 654 linhas; `routers/instagram.py`, 453), squads e briefing com 15 vozes. Isso exige o usuário **no computador**, o oposto do objetivo.
   - São 31 mil linhas de Python no backend e cerca de 20 mil de TS no frontend para um produto que ainda não executa uma tarefa ponta a ponta.

---

## (d) O que já existe e pode ser reaproveitado

| Peça | Arquivo | Valor |
|---|---|---|
| Descoberta de projetos com raízes autorizadas + ID opaco por hash | `services/project_catalog.py` | Base do catálogo. Falta enriquecer (aliases, remotes, test cmd, worktrees). |
| Runner headless com argv sem shell, timeout+kill, sanitização de stderr e logs só com tamanho | `desktop_host.py:899-1037`, `1144-1182` | Núcleo do executor. Faltam flags de permissão, worktree, streaming e job. |
| `_validated_work_dir` + `DESKTOP_ALLOWED_ROOTS` | `desktop_host.py:209-225` | Fronteira de filesystem. |
| Política de risco/confirmação por ferramenta (`risk`, `confirmation`, `code_execution`) | `operational_tools.py:22-183` | Embrião da allowlist/aprovação. |
| Auditoria (`AuditLog` + `audit_metadata` sem conteúdo sensível) | `models:176`, `operational_tools.py:340-367`, `routers/automations.py:62` | Trilha de auditoria pronta. |
| Jobs com lease/heartbeat/dispatcher (briefing/squad) | `briefing_jobs.py`, `squad_jobs.py` | Padrão para uma fila `code_runs`. |
| Host agent com token constant-time | `host_agent.py:81-89` | Sidecar de execução no host. Só precisa trocar bind e virar o executor principal. |
| Cliente LLM multi-provider com circuit breaker/cache/fallback | `llm.py`, `llm_runtime.py` | Reaproveitável para o "planner". |
| Memória (Memory Conclave) e Obsidian KB | `memory_conclave.py`, `obsidian_kb.py` | Memória de decisões por projeto. |
| Integrações OAuth (Google/MS) e cofre de credenciais | `integration_*.py`, `credential_vault.py` | Agenda/e-mail no digest. |
| Suite de testes (464 pytest, cerca de 82% de cobertura; 177 vitest) | `backend/tests`, `frontend` | Rede de segurança para a refatoração. |
| Ambiente do usuário já preparado | `~/.codex/config.toml` (projetos *trusted*), MCP `azure-devops` no Claude Code, uso intenso de worktrees (`ScoutManager-wt-*`, `Radar/wt-*`) | O executor pode **delegar ao Claude Code com o MCP azure-devops e o `gh`** em vez de reimplementar integrações. |

---

## (e) Arquitetura-alvo enxuta

**Princípio:** o Aurora vira um **despachante de tarefas com estado**, não um painel de personas. Quem raciocina e executa sobre código é o Claude Code ou o Codex. O Aurora cuida de: entender o pedido → resolver projeto → pedir aprovação quando necessário → rodar isolado → verificar → reportar → registrar.

```
Telegram bot (canal principal) ─┐
Web (Cockpit simples) ──────────┼─► API Aurora (FastAPI)
                                │     ├─ Planner LLM (1 agente, tool-calling: list_projects, project_status,
                                │     │   create_task, run_code_task, approve, digest)
                                │     ├─ Policy engine (allowlist por projeto/ação, níveis R0-R3, aprovação)
                                │     ├─ Fila code_runs (lease/heartbeat, reaproveita briefing_jobs)
                                │     └─ Collectors (git/gh/az) → tabela events → digest
                                └──► Executor no host (host agent, systemd --user, 127.0.0.1)
                                      ├─ git worktree add ~/.aurora/wt/<proj>/<run> -b aurora/<run>
                                      ├─ claude -p … --output-format stream-json --permission-mode acceptEdits
                                      │    --allowedTools <perfil do projeto> --max-turns N  (ou codex exec --sandbox workspace-write)
                                      ├─ verificação: test_cmd do projeto, git diff --stat, exit codes
                                      └─ resultado → run (logs, diff, custo) → Telegram
```

**Cortar ou congelar** (feature flag off; não deletar já):
- 15 personas e roteamento por keyword (`agent_tools.AGENT_TOOL_MAP`, `chief_agent.select_agents`, briefing multi-voz).
- Squads.
- Instagram analytics (projeto à parte).
- HUD/palmas/voice identity.
- Caminhos WSL (`wt.exe`, PowerShell OCR).
- `telegram-proxy.js`.

O briefing vira **um** digest determinístico com uma passada de LLM.

**Construir:**

| Fase | Entrega | Esforço |
|---|---|---|
| **F0 – Higiene (0,5–1 dia)** | Host agent como `systemd --user` em Linux nativo, bind `127.0.0.1` ou docker bridge; remover dependência WSL; `LLM_CLI_ROLES` vazio até o host agent estar estável; corrigir `_git_branch` para worktrees; commitar/decidir o Spec Kit. | S |
| **F1 – Catálogo de projetos real (1–2 dias)** | Tabela `projects` com `path`, `aliases`, `remote`, `provider` (github/azdo), `default_branch`, `test_cmd`, `lint_cmd`, `risk_profile`. Seed a partir do `project_catalog` + arquivo `projects.yaml` curado (StarLabs, ScoutManager, agentsia=Magnetus, postcraft, infravision, Financeiro=Bússola, repositórios Corp). Apagar o `projects.json` legado. | S/M |
| **F2 – Executor de tarefas de código (3–5 dias)** | Entidade `code_runs` (estado, projeto, agente, prompt, worktree, branch, log, diff, exit, custo). Execução assíncrona em **git worktree dedicado**, streaming via `stream-json`, `--permission-mode` e `--allowedTools` explícitos por perfil, `--max-turns`, timeout, cancelamento, verificação pós-run (`test_cmd` + `git diff --stat`) e relatório "o que mudou / testes passaram? / próximos passos". Abrir PR (`gh pr create` / `az repos pr create` ou MCP azure-devops) **só com aprovação**. | M/L |
| **F3 – Telegram como canal (2–3 dias)** | Bot com long polling (sem porta exposta), allowlist de `chat_id`, comandos `/projetos`, `/status <proj>`, `/run <proj> <tarefa>`, `/runs`, botões inline **Aprovar/Negar** para ações R2/R3, notificações de fim de run. Reutiliza a política e a auditoria existentes. | M |
| **F4 – Captura autônoma (2–4 dias)** | Collectors agendados: `git log/status` dos projetos do catálogo, `gh pr list/checks`, Azure DevOps (work items/PRs/pipelines do `example-org/Corp` via PAT em cofre ou `az`). Grava em `events` e gera digest diário/por demanda no Telegram (PRs parados, CI vermelho, branches sem push, tarefas atrasadas). | M |
| **F5 – Iniciativa supervisionada (3–5 dias)** | Planner LLM único com tool-calling sobre as ferramentas acima. Regras de iniciativa: CI falhou → propõe run de correção; PR com review pendente → lembra. Propostas sempre como *draft* para aprovação. Orçamento diário de runs e tokens. | M/L |

Total estimado: **cerca de 3 a 4 semanas** de trabalho focado (F0–F3, o núcleo útil, em 1,5–2 semanas).

---

## (f) Riscos de segurança

1. **Allowlist global do Claude Code é enorme e é herdada pelo headless.** `~/.claude/settings.json` permite, entre outros, `Bash(sudo bash)`, `Bash(docker *)`, `Bash(curl *)`, `Bash(cat > *)`, `Read(//home/user/**)`, `Read(//root/**)` e linhas com credenciais de banco embutidas em comandos. Um `claude -p` disparado pelo Aurora (`desktop_host.py:914`) **roda com tudo isso**. Ação: perfil dedicado (`--settings` próprio/`--permission-mode` + `--allowedTools` mínimo por projeto) e limpar a allowlist global (rotacionar as senhas que aparecem nela).
2. **Host agent em `HOST_AGENT_BIND=0.0.0.0`** (`.env`) expõe `/host/run-agent` à LAN. A proteção é só um token estático. **A confirmação (`confirmed=true`) é checada apenas no backend** (`operational_tools.permission_check`): quem tiver o token chama o host agent direto e roda o agente sem aprovação. Ação: bind em `127.0.0.1`/bridge do Docker, checagem de aprovação **assinada** no próprio executor, rotação do token.
3. **Escrita direta na working copy.** O headless roda no diretório real do repositório, na branch atual (às vezes `staging`/`main`), sem worktree e sem backup. Ação: worktree + branch `aurora/*` obrigatórias; push/PR/merge sempre em R3 com aprovação.
4. **Codex sem sandbox explícito** (`desktop_host.py:920`) depende do config global; vários repositórios estão `trust_level="trusted"`. Ação: sempre `--sandbox workspace-write` e, quando possível, `--ask-for-approval never` com escopo restrito.
5. **Raízes amplas:** `DESKTOP_ALLOWED_ROOTS=~/Pessoal:~/Corp` cobre 125 repositórios, inclusive de cliente público (Cliente Exemplo). Ação: allowlist explícita por projeto no catálogo (F1), com nível de risco por projeto. Corp = somente leitura + PR, nunca push direto.
6. **Injeção de prompt via conteúdo de repositório/issue/e-mail.** Quando a captura autônoma (F4) alimentar o planner, o texto externo pode induzir ações. Ação: o planner só **propõe**, a política decide, e as ações R2+ exigem aprovação humana via Telegram.
7. **Telegram:** o bot precisa de allowlist de `chat_id`, sem webhook público (long polling), token no cofre e auditoria de cada comando/aprovação, com expiração de aprovações.
8. **Segredos:** o `.env` contém API keys e master keys em claro (correto não commitar; `AUTH_BOOTSTRAP_PASSWORD` já foi removida). Hoje o prompt e o resultado do headless não são logados (bom). Manter isso nos novos logs de run e mascarar segredos no diff antes de enviar ao Telegram.
9. **Docker:** o compose usa senha fixa `aurora` no Postgres exposto em `56433` em todas as interfaces. Ação: bind `127.0.0.1:56433`.
