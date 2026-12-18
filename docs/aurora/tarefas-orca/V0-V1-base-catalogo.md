Você está no repositório da Aurora, que está evoluindo para o assistente AURORA (assistente operacional do usuário). Responda e commite em PT-BR. Leia CLAUDE.md, AGENTS.md, o plano /home/user/.hermes/plans/2026-11-13-retomada/Aurora-AURORA-PLANO.md (fases V0 e V1) e a auditoria /home/user/.hermes/plans/2026-11-13-retomada/audit-aurora.md. A auditoria lista os problemas com arquivo:linha.

TAREFA V0+V1: BASE SEGURA NO LINUX + CATÁLOGO REAL DE PROJETOS

Arquivos proibidos (tarefas paralelas):
- todo o frontend
- backend/app/routers/aurora.py e services/anthropic_messages.py (só leitura)

V0 — Base
1. Host agent (backend/app/host_agent.py e desktop_host.py) rodando em Linux nativo. A máquina é Ubuntu, não WSL.
   - Remova as dependências de wt.exe, wsl.exe e PowerShell, ou isole-as atrás de detecção de plataforma.
   - Terminal: open_claude_code e launch_agent_terminal devem usar o **Orca CLI** (`orca-ide worktree create ... --agent claude` / `orca-ide agent launch`). Veja `orca-ide --help`. ATENÇÃO: /usr/bin/orca é o leitor de tela do GNOME; use `orca-ide`. Se o Orca não estiver disponível, caia para gnome-terminal/x-terminal-emulator.
2. Unit systemd --user em scripts/systemd/jarvis-host-agent.service:
   - bind 127.0.0.1;
   - o backend no container o acessa via host.docker.internal (extra_hosts host-gateway). Se for preciso bind na bridge docker0, documente a escolha e mantenha o token.
   - Script scripts/install-host-agent.sh que instala, habilita e inicia o serviço sem sudo.
   - Execute o script e prove: systemctl --user status e curl no /health do host agent.
3. Confirmação assinada:
   - O host agent passa a exigir, para ações com confirmation/code_execution, um token de aprovação curto assinado (HMAC com segredo próprio, expiração de 5 min, ação + hash do payload) emitido pelo backend.
   - Assim, quem tiver só o token estático não executa ações de risco.
4. docker-compose.yml:
   - Postgres publicado só em 127.0.0.1:56433.
   - Senha vinda do .env (POSTGRES_PASSWORD), com o default atual mantido só para o dev e um aviso no README. Não troque a senha do banco existente.
   - Backend publicado só em 127.0.0.1.
5. Claude headless com configuração própria (não pode herdar a allowlist global de ~/.claude/settings.json):
   - criar backend/app/resources/claude-aurora-settings.json com permissões mínimas;
   - passar --settings <arquivo> --setting-sources "" (ou o equivalente da versão 2.1.x; confira em `claude --help`), --permission-mode acceptEdits, --allowedTools explícito por perfil, --max-turns;
   - Codex com --sandbox workspace-write.
6. Corrigir _git_branch em project_catalog.py para worktrees (.git como arquivo com gitdir:).

V1 — Catálogo
7. Criar config/projects.yaml (no repo, sem segredos) com os projetos reais.
   - Pessoais em ~/Pessoal: StarLabs, ScoutManager, agentsia (alias Magnetus), postcraft, infravision (alias InfraVision), Financeiro (alias Bússola), aurora (alias Aurora), meeting-bot (alias Meetbot), claude-code-qa-squad-github (alias QA Squad), claude-architecture-framework.
   - Corp: varrer ~/Corp e listar os repositórios, todos com risk: restricted.
   - Campos: id, name, aliases, path, remote, provider (github|azure), default_branch, test_cmd, lint_cmd, risk (normal|restricted), orca_repo (nome no `orca-ide repo list`, se existir).
   - Para descobrir test_cmd/lint_cmd, leia o Makefile, o package.json e o CLAUDE.md de cada projeto. NÃO rode as suítes deles.
8. Migration Alembic: adicionar no modelo Project os campos path, aliases (JSON), remote, provider, default_branch, test_cmd, lint_cmd, risk, orca_repo.
   - ATENÇÃO: o head atual é 20261113_120000; encadeie a partir dele.
   - Outra tarefa paralela também cria uma migration a partir do mesmo head. Use um revision id único (20261113_140000_v1_projects) e não se preocupe com o merge de heads.
   - Seed idempotente a partir do projects.yaml, apagando os projetos fictícios do seed antigo (docs/reference/configs/projects.json).
   - Endpoint GET /api/projects com status git: branch, último commit, ahead/behind e worktrees, lidos pelo host agent ou pelo catálogo.
9. Resolver aliases: "Magnetus" → agentsia, "Bússola" → Financeiro, "Scout" → ScoutManager, "Aurora" → aurora. Teste unitário.

VALIDAÇÃO OBRIGATÓRIA (números reais):
- pytest completo e ruff em app/ e tests/
- alembic upgrade head num banco descartável:
  - docker exec jarvis-db psql -U jarvis -c 'create database aurora_v01_test'
  - rode a migration e depois drop
- instalar o host agent de verdade e provar o /health
- NÃO rode docker compose up/down do stack principal (as mudanças do compose entram na integração)

Commits pequenos nesta branch, sem push. Termine com um resumo de 15 linhas: o que mudou, como reverter, riscos.
