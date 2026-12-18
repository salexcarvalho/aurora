# Aurora — Central de Comando Pessoal

**Aurora** é uma central de comando **web local e pessoal**, baseada no modelo Jarvis, com 16 agentes especializados para projetos, tarefas, vendas, marketing, código, infraestrutura e segurança. O orquestrador consolida as **três prioridades** do dia e a operação pode ser feita por voz.

O perfil padrão (`aurora`) usa codinomes originais para os agentes; o perfil `neutral` usa nomes puramente funcionais. Defina `BRAND_PROFILE` antes do primeiro build; a mudança posterior exige executar o seed e reconstruir o frontend. Veja [direitos autorais, marca e estratégia de nome](docs/legal-and-branding.md).

> Projeto local, não é SaaS. Tem autenticação local com RBAC, auditoria e não executa ações destrutivas sem confirmação. Ver [docs/specs/05-security.md](docs/specs/05-security.md).

**Stack:** React + Vite + Tailwind + Framer Motion (frontend) · Python + FastAPI + SQLAlchemy async (backend) · PostgreSQL · roteador LLM com **OpenAI, OpenRouter, NVIDIA, Anthropic e endpoints OpenAI-compatible** · **voz** via Piper, faster-whisper local e fallback Web Speech. Tudo roda em **Docker**. Decisões em [docs/adr/](docs/adr/), specs em [docs/specs/](docs/specs/).

[![Licença: MIT](https://img.shields.io/badge/licen%C3%A7a-MIT-blue.svg)](LICENSE)

Licenciamento: o material original está sob a [Licença MIT](LICENSE); dependências, fontes e modelos mantêm suas próprias licenças. Consulte [NOTICE](NOTICE) e [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) antes de distribuir.

---

## Rodar com Docker (recomendado)

Pré-requisito: **Docker** (com Compose).

```bash
# 1. configurar variáveis (LLM, etc.)
cp .env.example .env
#   edite .env: escolha o provider e a chave (veja "LLM" abaixo)

# 2. subir tudo (db + backend + frontend)
docker compose up -d --build
```

Acesse: **http://localhost:56173**

Portas (host):

| Serviço | Porta | Observação |
|---|---|---|
| Frontend (nginx) | **56173** | abre o app; faz proxy de `/api` → backend |
| Backend (FastAPI) | **8091** | API + docs em `http://localhost:8091/docs` |
| PostgreSQL | **56433** | banco |

Backend e PostgreSQL são publicados apenas em `127.0.0.1` (não ficam expostos na rede local).

> **Aviso: senha padrão do banco.** O Postgres do compose usa a senha `jarvis` por padrão, **só para desenvolvimento local**. Para trocar, defina `POSTGRES_PASSWORD` no `.env` (use caracteres seguros para URL, sem `@ : / ? # %`); o compose repassa o valor ao banco e ao `DATABASE_URL` do backend. Atenção: a senha só é aplicada na **criação** do volume `jarvis_pgdata`. Em um volume já existente, trocar a variável não altera o banco — é preciso rodar manualmente `docker compose exec db psql -U jarvis -d aurora -c "ALTER USER aurora PASSWORD 'nova-senha';"` e só então definir o mesmo valor no `.env`.

O backend, ao subir, **espera o banco, aplica as migrations e roda o seed** automaticamente (16 agentes, projetos e tarefas). Relatórios gerados são persistidos em `storage/reports/` no host.

### Login local

Defina um segredo JWT em `.env` antes de usar em ambiente persistente:

```bash
AUTH_JWT_SECRET=gere-um-segredo-forte
AUTH_BOOTSTRAP_EMAIL=owner@aurora.local
AUTH_BOOTSTRAP_PASSWORD=troque-esta-senha
AUTH_BOOTSTRAP_NAME=Owner
```

Se `AUTH_BOOTSTRAP_EMAIL` e `AUTH_BOOTSTRAP_PASSWORD` estiverem definidos, o seed garante um usuário `owner`. O frontend redireciona para `/login` e usa refresh token HTTP-only.

Comandos úteis:

```bash
docker compose logs -f backend     # ver o briefing/engine
docker compose ps                  # status
docker compose down                # parar
docker compose up -d --build frontend   # rebuild só do front
docker compose exec backend alembic current
```

---

## IA: múltiplos provedores e fallback

A estratégia padrão do orquestrador é:

| Papel | Modelo |
|---|---|
| Chief Agent | `openai/gpt-5` |
| Agentes especialistas | `openai/gpt-5-mini` |
| Consolidação | `openai/gpt-5` |

O OpenRouter continua sendo o padrão compatível. Também é possível configurar
OpenAI Platform (Responses API), NVIDIA NIM, Anthropic ou um endpoint local
compatível com Chat Completions.

Configuração mínima por ambiente:

```bash
LLM_PROVIDER=openrouter
OPENROUTER_API_KEY=sk-or-...
LLM_FALLBACK_PROVIDERS=openai,nvidia
```

Na tela **Segurança**, os provedores podem ser configurados sem editar código:
modelos por função, prioridade, principal/fallback, timeout, tentativas, tokens,
preços e orçamento mensal. Chaves cadastradas pela interface são cifradas no
banco; configure uma chave-mestra externa antes de salvar:

```bash
AI_CREDENTIAL_MASTER_KEY=<valor-aleatório-com-32-ou-mais-caracteres>
```

O backend nunca devolve a chave à interface, apenas uma dica com os quatro
últimos caracteres. O endpoint genérico aceita somente hosts declarados em
`COMPATIBLE_ALLOWED_HOSTS`.

A sessão do ChatGPT/Codex **não é transformada em chave da API OpenAI**. Para
chamadas gerais do sistema, use uma chave oficial da OpenAI Platform. Para tarefas
de código, o host agent pode usar a sessão já autenticada exclusivamente pela
interface oficial `codex exec`; ele apenas consulta `codex login status` e nunca
lê `~/.codex/auth.json`.

Sem chave válida do provider escolhido, a engine roda em **modo degradado**: respostas template determinísticas a partir dos seus dados. Tudo funciona offline. Ver [ADR 0003](docs/adr/0003-agents-real-llm.md).

> ⚠️ O `.env` contém segredos e está no `.gitignore` — não comite. Se uma chave vazar, rotacione.

---

## Modo voz 🎙️

Na tela **Briefing**, clique em **"Ativar modo voz"** e fale:

> "Olá Central, bom dia, quais as ações de hoje?"

O orquestrador detecta a wake word do perfil ativo, dispara o briefing e **os agentes respondem em voz**, com um orb animado reagindo aos estados (ouvindo / processando / falando). Funciona melhor no **Chrome** para reconhecimento de fala.

### Voz local (Kokoro) com reserva edge-tts

A voz principal é o **Kokoro-82M**, local e offline (serviço `kokoro` do docker-compose, imagem CPU com tag fixa; voz `pf_dora`, pt-BR). Se ele falhar, o backend cai automaticamente no **edge-tts** (Microsoft, online: o texto falado sai da máquina); com `AURORA_TTS_ENGINE=edge` os papéis se invertem. Só se os dois falharem `/api/tts/synthesize` responde 503. Os cabeçalhos `X-Jarvis-TTS-Provider` e `X-Jarvis-TTS-Voice` informam o motor e a voz realmente usados. Passo a passo de deploy e diagnóstico: [docs/runbooks/voz-kokoro.md](docs/runbooks/voz-kokoro.md).

| Agente | Kokoro (principal) | edge-tts (reserva) |
| --- | --- | --- |
| Aurora (orquestradora) | `pf_dora` (`AURORA_TTS_KOKORO_VOICE`) | `pt-BR-ThalitaMultilingualNeural` (`AURORA_TTS_VOICE`) |
| Farol, Lume | `pf_dora` (ritmo do perfil vira `speed`) | `pt-BR-FranciscaNeural` |
| Demais agentes | `pm_alex` (ritmo do perfil vira `speed`; tom ignorado) | `pt-BR-AntonioNeural` |

Configuração opcional no `.env`:

```bash
AURORA_TTS_ENGINE=kokoro                  # kokoro (padrão) ou edge; o outro vira reserva
AURORA_TTS_KOKORO_URL=http://kokoro:8880  # servidor Kokoro-FastAPI (API compatível com OpenAI)
AURORA_TTS_KOKORO_VOICE=pf_dora           # pf_dora, pm_alex ou pm_santa
AURORA_TTS_KOKORO_TIMEOUT_SECONDS=20      # teto do timeout no Kokoro; o real escala com o texto (2 s + 0,15 s/char)
AURORA_TTS_VOICE=pt-BR-ThalitaMultilingualNeural   # voz edge; precisa terminar em "Neural"
AURORA_TTS_TIMEOUT_SECONDS=18             # orçamento do edge por frase (retries rápidos em falha de conexão)
AURORA_TTS_CACHE_MAX_ENTRIES=64           # cache em memória de frases repetidas (por motor)
```

Se os dois motores falharem, o frontend usa o Web Speech API **somente** se o navegador tiver voz natural (nome com `Natural`, `Neural`, `Online` ou `Google`); caso contrário a resposta fica só em texto (no Telegram, também só texto). O endpoint `/api/tts/status` informa o motor principal, se está saudável e a reserva, além do mapa de vozes. Ver [docs/specs/08-voice.md](docs/specs/08-voice.md).

### STT local progressivo

O reconhecimento local usa `faster-whisper` opcional. Ative
`INSTALL_LOCAL_STT=true` e `LOCAL_STT_ENABLED=true`, reconstrua o backend e
permita o microfone no navegador. Blocos curtos são enviados ao endpoint
autenticado `/api/stt/transcribe`, processados em arquivo temporário e apagados.
Se o extra, modelo ou microfone falhar, o hook usa Web Speech automaticamente.
O primeiro uso pode baixar o modelo configurado para `storage/whisper`.

### Host agent para Windows/WSL

VS Code, Windows Terminal e Claude Code são abertos por um sidecar no WSL, fora
do container. Depois de configurar `DESKTOP_HOST_AGENT_TOKEN`, raízes permitidas
e `DESKTOP_WSL_DISTRO`, instale a unidade versionada do projeto:

```bash
systemctl --user link "$PWD/scripts/systemd/jarvis-host-agent.service"
systemctl --user daemon-reload
systemctl --user enable --now jarvis-host-agent.service
systemctl --user status jarvis-host-agent.service
```

O runner carrega somente as variáveis do host agent e monta um PATH controlado
para WSL/Windows, NVM, Claude e VS Code remoto. “Cloud Code” é interpretado como
o CLI oficial Claude Code da Anthropic; a extensão Google Cloud Code não faz
parte deste fluxo.

## Memória dos agentes

A tela **Memórias** agora opera uma **Memory Conclave** com seis camadas:

- `short_term`: histórico recente da conversa, virtual e não persistido.
- `working`: foco operacional atual, derivado de tarefas/projetos abertos.
- `long_term`: aprendizados e eventos consolidados.
- `project`: estado e decisões por projeto.
- `user`: preferências e fatos do usuário.
- `agent`: compromissos e contexto específico de cada agente.

O briefing recupera memória por agente usando metadados, tipo, importância, recência, acesso e similaridade textual leve, respeitando `AGENT_CONTEXT_MEMORY_LIMIT`. Tarefas, projetos e mensagens úteis de briefing atualizam memória automaticamente; `/api/memories/conclave/compress` comprime e deduplica registros.

Exemplos:

- global: "O usuário prefere respostas curtas e orientadas a ação."
- Bússola: "Priorizar tarefas críticas do dia e não narrar processos internos."
- Eco: "Responder apenas quando for o agente solicitado ou houver tarefa atribuída."

Knobs principais:

```bash
AGENT_CONTEXT_MEMORY_LIMIT=8
MEMORY_WORKING_LIMIT=5
MEMORY_SHORT_TERM_LIMIT=6
MEMORY_SUMMARY_MAX_CHARS=520
MEMORY_RETRIEVAL_POOL=160
PROMPT_CONTEXT_PROJECT_LIMIT=8
PROMPT_CONTEXT_TASK_LIMIT=12
PROMPT_CONTEXT_GOAL_LIMIT=6
PROMPT_CONTEXT_MEMORY_LIMIT=8
PROMPT_CONTEXT_MAX_CHARS=9000
LLM_CACHE_ENABLED=true
LLM_CACHE_TTL_SECONDS=600
LLM_CACHE_MAX_ENTRIES=512
```

## Performance de LLM

A Aurora registra métricas em memória para reduzir latência sem reduzir qualidade:

- tempo por agente (`briefing_messages.duration_ms`);
- tempo por modelo e operação (`complete`, `describe_image`);
- tokens estimados de entrada/saída;
- tamanho de contexto enviado;
- cache hit/miss por prompt idêntico;
- tempo por ferramenta operacional.

Relatório:

```bash
curl http://localhost:8091/api/performance/report
```

O cache é exato: só reutiliza resposta quando modelo, system prompt, user prompt e `max_tokens` são idênticos. O contexto é reduzido por orçamento preservando primeiro itens de maior prioridade.

## Obsidian como cérebro permanente

A Aurora sincroniza a Memory Conclave com um vault Markdown local em `storage/obsidian`, preservando conhecimento legível por humanos e evitando duplicação por `jarvis_id` no frontmatter.

Estrutura criada automaticamente:

```text
Projects/ Clients/ Meetings/ Knowledge/ Automations/
Prompts/ Reports/ Agents/ Memories/
```

Endpoints principais:

- `GET /api/knowledge/vault/status`
- `POST /api/knowledge/vault/sync`
- `GET|POST /api/knowledge/notes`
- `GET|PATCH /api/knowledge/notes/{path}`
- `POST /api/knowledge/notes/{path}/backlinks`
- `POST /api/knowledge/notes/{path}/summary`

Tarefas, projetos, mensagens úteis de briefing e memórias são exportados automaticamente para o vault. Notas em `Memories/` com `jarvis_type: memory` podem ser importadas para a Memory Conclave durante o sync. Ver [docs/specs/12-obsidian-knowledge-base.md](docs/specs/12-obsidian-knowledge-base.md).

## Automações

O backend expõe ações auditadas para abrir URLs, abrir apps por protocolo, descrever captura de tela com LLM de visão e controlar um browser Playwright opcional.

Flags principais:

```bash
INSTALL_BROWSER_AUTOMATION=false
BROWSER_AUTOMATION_ENABLED=false
BROWSER_AUTOMATION_HEADLESS=true
DESKTOP_AUTOMATION_ENABLED=false
```

Com `BROWSER_AUTOMATION_ENABLED=false`, `/api/automations/browser/act` responde com erro 503 explícito e orienta como habilitar. A camada `/api/automations/tools/*` centraliza browser, OCR visual, contexto de tela e inventário de janelas. Abrir URL externa, acessar desktop visual e ações potencialmente destrutivas exigem confirmação. `tools/execute` usa chave de idempotência e ledger persistente; conteúdo de tela, documentos e textos digitados não são armazenados no ledger.

Briefings usam jobs persistidos no PostgreSQL, lease com heartbeat e eventos SSE
numerados. Se o backend reiniciar, o dispatcher retoma o job e pula agentes que
já possuem mensagem salva. O frontend reconecta usando `Last-Event-ID`.

---

## Desenvolvimento (sem Docker)

<details>
<summary>Rodar backend e frontend localmente</summary>

**Backend** (Python 3.12):

```bash
docker compose up -d db            # só o Postgres
cd backend
python3 -m venv .venv && . .venv/bin/activate
pip install --require-hashes -r requirements-dev.lock
pip install --no-deps -e .
cp ../.env.example ../.env
alembic upgrade head && python -m app.seed.seed
uvicorn app.main:app --reload --port 8091
```

**Frontend** (Node 20):

```bash
cd frontend
npm ci
npm run dev        # http://localhost:5173 (proxy /api → 8091)
```
</details>

## Testes

```bash
cd backend && . .venv/bin/activate && pytest
cd frontend && npm test
cd frontend && npm run build
```

Testes que chamam o LLM real ficam atrás do marcador `@pytest.mark.llm` e não rodam por padrão.

Não há CI no GitHub Actions: a validação completa roda localmente com um único comando, `scripts/ci-local.sh` (lint, testes, auditorias, migrations `upgrade → downgrade → upgrade`, build do frontend e compose isolado). A auditoria de dependências é bloqueante e não pode ser pulada. Detalhes (pré-requisitos, rollback) em [docs/ci-local.md](docs/ci-local.md).

Auditoria Python e SBOM CycloneDX podem ser reproduzidos localmente com:

```bash
scripts/python-supply-chain.sh all
```

## Estrutura

```txt
<raiz-do-repositório>/
  docker-compose.yml        # db + backend + frontend
  backend/                  # FastAPI + engine + Dockerfile + entrypoint
    app/{models,schemas,routers,services,seed}
    migrations/  tests/
  frontend/                 # React + Vite + Dockerfile + nginx.conf
    src/{pages,components,lib,data,types}
  storage/reports/          # relatórios .md gerados
  storage/obsidian/         # vault Markdown local da Aurora
  docs/                     # SDD: adr/, specs/, diagrams/, reference/
```

## Próximas evoluções

- medir custo, latência e qualidade por agente em uso real para recalibrar o limite de chamadas;
- anexar os SBOMs CycloneDX gerados pela CI e textos integrais de licenças a cada release;
- concluir busca e registro de uma marca definitiva;
- avaliar STT local/streaming e vozes adicionais com licenças verificadas;
- ampliar a matriz de smoke tests do host agent para outras distribuições WSL e
  versões de VS Code, Windows Terminal, Claude Code e Codex CLI.

O plano está em [plano de estabilização](docs/specs/aurora-stabilization-plan.md)
e o fechamento completo em
[results/2026-07-14-final-plan-execution.md](results/2026-07-14-final-plan-execution.md).
