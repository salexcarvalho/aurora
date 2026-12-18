# Descoberta de projetos pelo disco (varredura + sincronização com o banco)

**Status:** Concluída em 2026-11-18 (Fases 0 a 6; aceite manual por voz em `results/2026-11-18-descoberta-projetos-fase6.md`). Aprovada (decisões D-U1 a D-U4 e D-01 a D-08 aceitas em 2026-11-18). **Fase 0 (medição) concluída em 2026-11-18**: ver "Resultados da Fase 0" e `results/2026-11-18-descoberta-projetos-fase0.md`. **Fase 1 (scanner no host) concluída em 2026-11-18**: ver "Checklist da Fase 1" e `results/2026-11-18-descoberta-projetos-fase1.md`. **Fase 2 (banco e sync) implementada em 2026-11-18**: ver "Checklist da Fase 2" e `results/2026-11-18-descoberta-projetos-fase2.md`; a migration só é aplicada com confirmação do usuário. **Fase 3 (disparo automático, abertura e correção do seed do YAML) implementada em 2026-11-18**: ver "Checklist da Fase 3" e `results/2026-11-18-descoberta-projetos-fase3.md`. **Fase 4 (Aurora: listar e resolver) implementada em 2026-11-18**: ver "Checklist da Fase 4" e `results/2026-11-18-descoberta-projetos-fase4.md`. **Fase 5 (voz/texto e Orca) implementada em 2026-11-18**: ver "Checklist da Fase 5" e `results/2026-11-18-descoberta-projetos-fase5.md`. **Fase 6 (fechamento) concluída em 2026-11-18**: ver `results/2026-11-18-descoberta-projetos-fase6.md` e `docs/runbooks/descoberta-projetos.md`.
**Created:** 2026-11-18
**Agent roles:** backend-agent, host-agent, qa-agent, security-agent, frontend-agent (só a Fase 5)
**Related ADR:** [ADR 0026](../../docs/adr/0026-agentes-locais-por-aplicativo-no-host-agent.md) (agentes locais, política R0-R3). Como D-05 ficou como recomendado (rota dedicada), o ADR 0029 na Fase 6 é opcional; basta a entrada em `.ai/decisions.md`
**Specs relacionadas:** `specs/features/aurora-v3-execucao-orca.spec.md` (Orca), `specs/features/estudio-extensao-vscode.spec.md` (formato e host agent), `specs/features/cli-host-isolado.spec.md`
**Dependência de merge:** PR #95 (`fix/aurora-orca-roteamento`) **já mergeado na `main` (`76a33bb`)**; a Fase 5 não está mais bloqueada. Antes de começar, rebasear sobre a `main` e reler os arquivos dele (ver "Integração com o PR #95")

---

## Objective

A Aurora hoje só conhece os projetos que estão no catálogo `config/projects.yaml` (semeado no banco no boot). Projetos reais em `~/Pessoal` e `~/Corp` que não foram cadastrados à mão (ex.: `infravision`, `StarLabs`, `ScoutManager`, `obraia`, `postcraft`, `taskflow`, `Financeiro`, `Plugin_CLI`) não aparecem em "quais projetos eu tenho" e falham em "abre o projeto X".

Esta feature faz a Aurora **ler o disco**: o host agent lista os repositórios git nas raízes configuradas (somente leitura, sem ler conteúdo de arquivos), o backend sincroniza essa lista com a tabela `projects` (novos entram; os que sumiram ficam marcados `nao_encontrado`, nunca apagados) e a Aurora passa a listar, resolver nomes (inclusive com erro de STT) e juntar o resultado com as sessões do Orca.

## Decisões fixas (do usuário, 2026-11-18)

| ID | Decisão |
|---|---|
| D-U1 | Varredura **e** sincronização com o banco. O host agent lista repositórios git (pasta com `.git`, inclusive worktrees, onde `.git` é arquivo) até **2 níveis** de profundidade. Novos entram no banco; os que sumiram ficam `nao_encontrado` (sem apagar, mantém histórico). |
| D-U2 | Gatilhos: no **boot**, a cada **30 min** e **sob demanda** por voz/texto ("atualiza meus projetos"). |
| D-U3 | Raízes: `~/Pessoal` e `~/Corp`, **configuráveis por env var do host agent** (lista). |
| D-U4 | Ignorar `node_modules`, `.venv`, caches, `.claude/worktrees` e `orca/workspaces`. Worktrees são **associadas ao projeto pai**, não viram projeto novo (tratamento detalhado em "Worktrees"). |

## Personas

- **Usuário** (único usuário): fala ou digita "abre o projeto X", "quais projetos eu tenho", "atualiza meus projetos".
- **Aurora (backend)**: dona do estado (banco), da política R0-R3 e da auditoria.
- **Host agent** (`jarvis-host-agent`, systemd, `localhost:8092`): única parte que enxerga o disco do host (o backend roda no container).

---

## Estado atual (investigação, sem alterar código)

Base: `origin/main` em `7e01e55`. Linhas citadas são desse commit.

### Onde o banco é populado hoje

| Fato | Evidência |
|---|---|
| Tabela `projects`: `id` (slug), `name` **único**, `status` (`active`, `mvp`... é status de **negócio**, não de disco), `path`, `aliases`, `remote`, `provider`, `default_branch`, `risk`, `orca_repo`, `project_group`, `workspace` | `backend/app/models/__init__.py:52-77` |
| O banco só recebe projetos do YAML, no boot, por upsert por `id` (slug do YAML). Projeto legado é adotado; fictícios do seed antigo são apagados; YAML ausente = nenhuma alteração | `backend/app/seed/projects.py:1-14`, `:126`; chamada em `backend/app/seed/seed.py:133-134` |
| Único jeito de entrar sem YAML: `POST /api/projects` manual | `backend/app/routers/projects.py:27-44` |
| O YAML já declara que worktrees ficam de fora ("pertencem ao repo principal") | `config/projects.yaml:10` |
| `CatalogEntry` (contrato do YAML), `expand_path` (usa `PROJECTS_HOME` no container), `normalize` (casefold + sem acento) e `resolve_project` (id > nome > alias, **só igualdade exata**) | `backend/app/services/project_aliases.py:37`, `:85`, `:79`, `:151` |

### Como a Aurora lista e abre projetos hoje

| Fato | Evidência |
|---|---|
| `listar_projetos` lê o **YAML primeiro** e só cai no banco se o YAML estiver vazio; corta em 60 itens; não devolve caminho | `backend/app/services/aurora_tools.py:504-520` |
| `_lookup` / `_require_project` (status, pendências, tarefas) casam por igualdade exata no YAML e no banco | `aurora_tools.py:454-475` |
| "Abre o projeto X": a ferramenta `agente_local` vira `project_id` em `local_agent_resolver.lookup_project`: checa restrição no YAML e procura **igualdade exata de nome** na lista do host (`/host/projects`, cache de 60 s); sem fuzzy | `local_agent_resolver.py:56`, `:210-241` (`_host_projects`), `:244-260` (`lookup_project`) |
| Existe uma descoberta **no host**, mas só em memória: `discover_projects` (BFS, `max_depth=3`, `max_projects=250`, considera projeto qualquer pasta com `.git` **ou** marcador de tecnologia como `package.json`; não desce em projeto achado; ignora symlink e pasta oculta) | `backend/app/services/project_catalog.py:21-39` (ignorados), `:146-149`, `:291-324` |
| O `project_id` do host é `sha256(caminho canônico)[:24]`; `resolve_project(project_id)` re-varre o disco para achar o caminho | `project_catalog.py:113-115`, `:327-349` |
| Rotas do host (token, R0): `GET /host/projects`, `POST /host/projects/git-status` (máx. 200 caminhos), `/{id}/summary`, `/{id}/open-claude` | `backend/app/host_agent.py:302-335`; cliente em `backend/app/services/desktop_host.py:938-955`, `:995-1013` |
| Raízes autorizadas: `DESKTOP_ALLOWED_ROOTS` (`os.pathsep`); `.env.example:222` já sugere `~/Pessoal:~/Corp` | `project_catalog.py:85-97`, `desktop_host.py:267`, `.env.example:222` |
| O runner do host **só repassa chaves da allowlist** do `.env` (qualquer env var nova do host precisa entrar nela) | `backend/app/host_agent_runner.py:39-65` |
| Projeto restrito (`risk: restricted` ou grupo `corp`) nunca chega ao host por `agente_local` | `local_agent_resolver.py:58`, `:244-248`; `orca_runs.is_restricted_group` em `backend/app/services/orca_runs.py:95` |

Conclusão da investigação: **o gargalo é o YAML**. O banco não tem caminho de entrada automático; a lista do host existe, mas é efêmera, não é persistida, não é fuzzy e usa um critério de "projeto" diferente do pedido (inclui pastas sem git).

### Orca

- `orca_status.consult` chama o verbo `orca/sessions.status` (R0) e devolve `sessoes` com repo/worktree/branch/estado: `backend/app/services/orca_status.py:73-95`; executor em `backend/app/host_local/executors/orca.py:190-204`; `orca_exec.active_sessions` em `backend/app/services/orca_exec.py:399-421`.
- A ligação sessão -> projeto é `orca_host.project_for_row`, que casa o campo `repo` da linha do Orca com `id`, `name` ou `orca_repo` do catálogo: `backend/app/services/orca_host.py:268-277`. Projeto sem `orca_repo` e fora do YAML não se liga.

### Consumidores de `select(Project)` sem filtro (risco de inchaço quando entrarem ~120 projetos)

`backend/app/services/briefing.py:125` (contexto do briefing), `squad_runtime.py:24`, `aurora_endofday.py:114` e `:133` (todos com `path`), `studio_launch.py:256` (catálogo do Estúdio), `routers/projects.py:21-32` (`GET /api/projects` calcula status git de **cada** projeto com caminho). `morning_projects.py:127` já filtra por `status IN ("active","mvp")` e não é afetado.

### Medição no disco real (somente nomes de pastas e contagem; sem ler arquivos)

Nível 1 = filho direto da raiz.

| Raiz | Repos no nível 1 | Nível 2 | Nível 3 | Nível 4 |
|---|---|---|---|---|
| `~/Pessoal` | 23 | 2 | 1 | 0 |
| `~/Corp` | 14 | 83 | 3 | 0 |

- Limite de 2 níveis acha **122** repositórios e deixa **4** de fora. O caso citado pelo usuário, `~/Pessoal/Suite_Certo/PRAZO_CERTO_HABILITACAO/habilitacao`, está no nível 3. Em `~/Corp`, os 3 do nível 3 são worktrees em `ProdutoExemplo/worktrees/*` (pais conhecidos).
- Worktrees na própria raiz (`.git` é arquivo `gitdir: <pai>/.git/worktrees/<nome>`): `Corp/wt-infra-23950`, `wt-infra-23950-pgc`, `example-corp-infraestrutura-wt-stg` (pai `example-corp-infraestrutura`) e `Plugin_CLI-main` (pai `Plugin_CLI`). Sem tratamento, virariam "projetos" duplicados.
- `~/Corp` já tem ~100 repositórios: o teto de repositórios precisa ter folga (padrão 400).
- Worktrees do Orca ficam em `~/orca/workspaces/<projeto>/<nome>` (fora das raízes) e em `<repo>/.claude/worktrees/<nome>`. Ambas ficam fora da varredura por construção.

---

## Escopo

**Dentro:**
1. Verbo novo do host agent, R0, que lista repositórios (e worktrees) nas raízes.
2. Sincronização no backend: upsert por caminho canônico, `disk_status`, `last_seen_at`, migration Alembic.
3. Disparo: boot, a cada 30 min, `POST /api/projects/sync`, ferramenta da Aurora `atualizar_projetos`.
4. Aurora: `listar_projetos` a partir do banco, resolução fuzzy ("SculptMainers" -> ScoutManager), junção com sessões do Orca.
5. Segurança, testes e documentação.

**Fora (ver "Out of Scope"):** ler conteúdo de arquivos, clonar/baixar/atualizar repositório, escrever em qualquer repositório, abrir projeto Corp por voz (política atual mantida), UI nova no Cockpit, varredura fora das raízes.

## User Stories e fluxos

### US-1. Listar o que existe
- **Given** a última sincronização concluída, **When** digo "quais projetos eu tenho", **Then** a Aurora responde com contagem por grupo (Pessoal/Corp), os mais recentes por último commit (máx. 10 falados) e oferece "quer ver os do Corp?". Nunca lê caminhos absolutos nem despeja 120 nomes.

### US-2. Abrir pelo nome
- **Given** `ScoutManager` no banco com `disk_status=ativo`, **When** digo "abre o projeto ScoutManager" **ou** o STT escreve "SculptMainers", **Then** a Aurora resolve para ScoutManager e segue o fluxo atual de abertura (`vscode/project.open`, R0), avisando "Abrindo ScoutManager (entendi 'SculptMainers')". Confiança média: pergunta "Você quis dizer ScoutManager?". Sem candidato: diz que não achou e sugere atualizar a lista.
- **Given** nome ambíguo (ex.: "examplelegis", que casa vários repositórios), **Then** a Aurora lista até 3 opções e pergunta qual.
- **Given** projeto restrito (Corp), **Then** continua recusado como hoje (política inalterada), mas a Aurora o **reconhece** e explica o motivo em vez de dizer "não existe".

### US-3. Atualizar sob demanda
- **When** digo "atualiza meus projetos", **Then** o backend dispara a sincronização (R1: grava dado interno) e a Aurora fala o resultado: "Achei 3 novos: A, B, C. 1 não está mais no disco: D. Total 126." (máx. 3 nomes falados).
- **Given** host agent fora do ar, **Then** diz que não conseguiu varrer e mantém a lista anterior (sem marcar nada como sumido).

### US-4. Projeto que sumiu
- **Given** repositório movido/apagado, **When** pedido "abre X", **Then** a Aurora diz que X não está mais no disco desde `<data de last_seen_at>` e oferece atualizar (a linha continua no banco).

### US-5. Sessões do Orca por projeto
- **When** pergunto "o que está rodando no Orca", **Then** cada sessão aparece com o projeto correto, inclusive projetos descobertos pelo disco (sem `orca_repo` no YAML) e sessões em worktrees associadas ao pai (Fase 5).

---

## Requisitos funcionais

### RF-1. Verbo do host agent: `projects.scan` (R0)

**Forma (D-05):** rota dedicada `POST /host/projects/scan`, no mesmo padrão de `GET /host/projects` e `POST /host/projects/git-status` (`host_agent.py:302-320`): `_check_token`, `ensure_host_control_enabled`, R0, sem aprovação assinada. Motivo: um verbo no manifesto (`local-agents.json`) entraria no enum da ferramenta `agente_local` (`aurora_tools.py:1081-1100`) e o resultado completo (até 400 repositórios com caminhos absolutos) iria para o contexto do modelo (`aurora_tools.py:1167-1200` devolve a `evidencia` inteira). Só o backend chama esta rota.

**Entrada (JSON, `extra=forbid`):**

| Campo | Tipo | Regra |
|---|---|---|
| `max_depth` | int, opcional | 1 a 4; padrão `PROJECT_SCAN_MAX_DEPTH` (2) |
| `known_paths` | lista de str, opcional | até 300; caminhos que o banco já conhece (YAML/banco). O host resolve cada um (symlink), valida contra a allowlist e responde presença **independente da profundidade** |

**Saída:**

```json
{
  "status": "ok",
  "scanned_at": "2026-11-18T12:00:00Z",
  "elapsed_ms": 1800,
  "max_depth": 2,
  "truncated": false,
  "roots": [
    {"label": "pessoal", "name": "Pessoal", "ok": true, "truncated": false, "dirs_visited": 412, "repos": 26}
  ],
  "repos": [
    {
      "project_id": "<24 hex>",
      "name": "ScoutManager",
      "path": "<caminho canônico>",
      "root": "pessoal",
      "depth": 1,
      "branch": "main",
      "last_commit_at": "2026-11-17T21:04:11-03:00",
      "last_commit_sha": "a1b2c3d",
      "remote": "https://github.com/<org>/<repo>",
      "is_worktree": false,
      "parent_path": null
    }
  ],
  "known": [{"path": "<como enviado>", "canonical": "<ou null>", "present": true, "is_repo": true}]
}
```

- `project_id` = o mesmo `sha256(caminho canônico)[:24]` de `project_catalog._public_id` (`:113`), para os verbos atuais de abertura continuarem aceitando o id (ver Fase 3).
- `branch`: lida de `HEAD` sem executar git (`project_catalog._git_branch`, `:172`). HEAD destacado devolve os 12 primeiros caracteres, como hoje.
- `last_commit_*`: um único `git log -1` endurecido (ver "Segurança"). **Sem assunto de commit** (texto de terceiros; superfície de prompt injection e sem uso aqui).
- `remote`: `git config --file <gitdir>/config --get remote.origin.url` (sem includes), depois **sanitizado** (abaixo). Sem `origin`, usa o primeiro remote; sem remote, `null`.
- `is_worktree` / `parent_path`: `.git` é arquivo com `gitdir:` terminando em `.git/worktrees/<nome>`; `parent_path` = o prefixo antes de `/.git/worktrees/`, **só** se existir como pasta com `.git` pasta e estiver dentro de uma raiz permitida; senão `null` (worktree órfã). `.git` arquivo apontando para `.git/modules/...` (submódulo) ou para outro `gitdir` sem `/worktrees/` (clone com `--separate-git-dir`) é tratado como repositório normal / ignorado, respectivamente.
- Ordenação estável (`root`, `name`, `path`), para diffs previsíveis e testes.

**Algoritmo da varredura:**

1. Raízes de `PROJECT_SCAN_ROOTS` (abaixo). Cada raiz: `resolve()` uma vez; precisa existir, ser pasta e estar **dentro** de `DESKTOP_ALLOWED_ROOTS`; senão vira `ok=false` (rótulo e nome base, sem caminho).
2. BFS com `os.scandir`, profundidade do filho direto da raiz = 1. Em cada pasta: se `.git` existe (pasta **ou** arquivo regular, nunca symlink), registra o repositório e **não desce** nele (um repositório é a unidade; monorepo e submódulos não são indexados por dentro, igual a `project_catalog.discover_projects`).
3. Não desce em: symlink de diretório, pasta oculta (`.cache`, `.claude`, `.vscode`...), nome em `IGNORED_DIRECTORIES` (`project_catalog.py:21-39`: `node_modules`, `.venv`, `__pycache__`, `dist`, `build`, `target`, `vendor`...), mais `venv`, `site-packages`, `.gradle` e `PROJECT_SCAN_EXTRA_IGNORE`; e **nunca** em `.claude/worktrees` nem `orca/workspaces` (D-U4; ver "Worktrees").
4. Não atravessa sistema de arquivos: se `st_dev` da subpasta difere da raiz (ex.: `/mnt/c`, volume desmontado), pula.
5. Para cada candidato, valida que `Path.resolve()` continua dentro da raiz resolvida (`is_relative_to`); senão descarta sem registrar.
6. Coleta metadados com no máx. 8 chamadas git em paralelo, 5 s por chamada (`GIT_TIMEOUT_SECONDS`, `project_catalog.py:187`); falha de um repositório gera linha com campos `null`, não aborta a varredura.

**Limites (todos configuráveis, com teto fixo no código):**

| Limite | Padrão | Teto |
|---|---|---|
| Profundidade | 2 | 4 |
| Repositórios | 400 | 1000 |
| Pastas visitadas por raiz | 20 000 | 50 000 |
| Tempo total | 45 s (o verbo devolve o que tiver, `truncated=true`) | 90 s |
| Tamanho da resposta | ~350 a 400 B por repositório (medido na Fase 0: 43 KB para 122 repositórios; ~160 KB no teto de 400) | 1 MB |

`truncated=true` (por raiz ou global) **impede** marcar qualquer coisa como `nao_encontrado` no backend (ver RF-3).

**Sanitização do `remote`:** aceita só `https://`, `http://`, `ssh://`, `git://` e forma scp (`usuario@host:caminho`). Remove `userinfo` (usuário:senha ou token) de URLs; em forma scp mantém só se o usuário for `git`, senão remove o usuário. Descarta query e fragmento. Qualquer outro esquema (`file://`, `ext::`, caminho local) vira `null`. Máx. 300 caracteres. A função é pura e testada com URLs com credenciais.

**Env vars do host agent** (entram na allowlist de `host_agent_runner.py:39-65` e em `.env.example`, só nomes):

| Variável | Padrão | Significado |
|---|---|---|
| `PROJECT_SCAN_ROOTS` | `pessoal=~/Pessoal:corp=~/Corp` | Lista `grupo=caminho` separada por `os.pathsep`. O rótulo vira `project_group`. Rótulo `corp` (ou desconhecido, ver D-02) => restrito |
| `PROJECT_SCAN_MAX_DEPTH` | `2` | 1 a 4 |
| `PROJECT_SCAN_MAX_REPOS` | `400` | teto de repositórios |
| `PROJECT_SCAN_EXTRA_IGNORE` | vazio | nomes de pasta extras, separados por vírgula |

Variáveis do **backend**: `PROJECT_SYNC_ENABLED` (padrão `true`; só tem efeito com `DESKTOP_HOST_CONTROL_ENABLED` e `DESKTOP_HOST_AGENT_URL`), `PROJECT_SYNC_INTERVAL_SECONDS` (1800, mínimo 300), `PROJECT_SYNC_BOOT_DELAY_SECONDS` (20), `PROJECT_SYNC_MISS_THRESHOLD` (2).

**Garantias de leitura:** nenhum arquivo de código, `.env`, README ou credencial é aberto. As únicas leituras são: nomes de diretório; o arquivo `.git` (se arquivo, ≤1 KB); `HEAD` (≤1 KB); e o que o `git` imprime (`log -1`, `config --get`). Mesma disciplina de `project_catalog._marker_names`, que ignora `SENSITIVE_NAMES` (`:41-50`).

### RF-2. Modelo de dados e migration

Migration nova **a ser aplicada só com confirmação do usuário** (regra do repo para migrations; ela só é escrita na Fase 2). Revisão proposta `20261118_100000_proj_discovery`, `down_revision = "20261116_100000_proj_workspace"` (reconfirmar o head antes de escrever; outro PR pode ter criado um mais novo).

`projects` (colunas aditivas, todas anuláveis ou com default; nada existente muda):

| Coluna | Tipo | Uso |
|---|---|---|
| `path_canonical` | `String(1024)`, único, nulo permitido | Chave do upsert (caminho resolvido pelo host) |
| `host_project_id` | `String(24)`, nulo | `project_id` do host (hash do caminho) |
| `disk_status` | `String(20)`, nulo | `ativo` / `nao_encontrado`; **nulo = não rastreado** (cadastro manual sem caminho). Não confundir com `status`, que é de negócio (`projects.status`, `models/__init__.py:57`) |
| `discovered_source` | `String(10)`, nulo | `yaml`, `disco` ou `manual` |
| `first_seen_at`, `last_seen_at` | `DateTime(tz)`, nulos | Histórico de presença |
| `missing_scans` | `Integer`, default 0 | Varreduras completas consecutivas sem ver o projeto |
| `git_branch`, `last_commit_at` | `String(200)`, `DateTime(tz)`, nulos | Para listar "mais recentes" sem chamar o host |

Tabela nova `project_worktrees`: `id` (PK), `project_id` (FK `projects.id`, `ON DELETE CASCADE`), `path_canonical` (único), `branch`, `disk_status`, `last_seen_at`. Só worktrees cujo pai foi identificado e existe no banco (D-07).

Índices: `ix_projects_disk_status`, `ix_projects_last_commit_at`. Sem backfill pesado: o primeiro sync preenche.

**Rollback** (`alembic downgrade -1`): remove `project_worktrees` e as colunas novas; antes, apaga as linhas com `discovered_source='disco'` (as FKs de `tasks.project_id` e `agent_memories.project_id` são `SET NULL`, e `tasks.project_name` é texto, então nada de negócio se perde). Linhas vindas do YAML nunca são removidas.

### RF-3. Sincronização no backend

Novo serviço `backend/app/services/project_sync.py` (síncrono por chamada, protegido por um `asyncio.Lock` para execução única).

**Contrato:** `async def sync_projects(session, *, trigger: str, actor_id: str | None) -> SyncSummary`, com `trigger` em `boot | timer | voz | api`.

**Passos:**

1. Monta `known_paths` com os `path` do YAML/banco (strings já expandidas por `expand_path`) e chama `POST /host/projects/scan` por `desktop_host` (novo `scan_projects`, mesmo padrão de `list_local_projects`, `desktop_host.py:938`).
2. **Casamento** de cada repositório do host com uma linha existente, nesta ordem: (a) `path_canonical` igual; (b) item de `known` cujo `canonical` iguala `repo.path` e cujo `path` iguala `projects.path` (cobre YAML com `~` ou symlink); (c) nenhum => cria.
3. **Existente:** atualiza só campos de descoberta (`disk_status='ativo'`, `last_seen_at`, `missing_scans=0`, `path_canonical`, `host_project_id`, `git_branch`, `last_commit_at`). `remote`, `provider`, `project_group` só se estiverem nulos. **Nunca** altera `name`, `aliases`, `priority`, `status`, `next_action`, `risk`, `test_cmd`, `lint_cmd`, `orca_repo`, `workspace` (curadoria do YAML/Usuário).
4. **Novo:** cria com `discovered_source='disco'`, `disk_status='ativo'`, `first_seen_at=now`, `status='descoberto'` (valor fora de `IN_PROGRESS = ("active","mvp")`, `morning_projects.py:28`; D-03), `priority='medium'`, `project_group` = rótulo da raiz, `risk='restricted'` quando o grupo é restrito (e, por fail-closed, quando o rótulo é desconhecido), `provider` inferido do host do remote (`github.com` => `github`, `dev.azure.com`/`visualstudio.com` => `azure`).
   - `name` = nome da pasta. `projects.name` é **único** (`models/__init__.py:55`): em colisão com outro caminho, usa `"<grupo>/<pasta>"`; persistindo, `"<grupo>/<pasta>-<hash4>"`. A pasta sempre entra em `aliases`, e o nome sem prefixo `example-corp-` entra como alias extra (ajuda a fala "examplelegis api").
   - `id` = slug do nome (mesma regra dos ids do YAML); colisão => sufixo `-<hash6 do caminho>`.
5. **Ausentes:** para cada linha com `disk_status IS NOT NULL` não vista: só incrementa `missing_scans` se (i) a raiz que a contém veio com `ok=true` **e** `truncated=false`, (ii) a varredura global não estourou limite e (iii) `known` diz `present=false` para o caminho dela (isto protege projetos fora da profundidade, como o `habilitacao`, do falso "sumiu"). Ao atingir `PROJECT_SYNC_MISS_THRESHOLD` (2), vira `nao_encontrado`. Linha não é apagada. Reaparecendo, volta a `ativo`, `missing_scans=0`.
6. **Worktrees:** `is_worktree=true` com `parent_path` conhecido => upsert em `project_worktrees` do pai; sem pai => conta em `orphan_worktrees` no resumo e não cria projeto.
7. **Falha do host** (indisponível, timeout, 5xx): nenhuma alteração no banco, resumo `status="host_indisponivel"`.
8. Uma transação, `commit` no fim; auditoria `projects.sync` com `trigger`, contagens (`novos`, `atualizados`, `ausentes`, `voltaram`, `worktrees`, `orfas`, `repos_total`), `roots` por rótulo, `elapsed_ms`. **Sem caminhos nem nomes de projeto** (ver Segurança).

**Resumo (`SyncSummary`):** contagens + `novos` (lista de nomes, máx. 10, só no retorno ao chamador, nunca no log) + `ausentes` (idem). É o que a Aurora fala.

**Gatilhos:**

| Gatilho | Mecanismo |
|---|---|
| Boot | `ProjectSyncDispatcher` em `lifespan` (`main.py:99-145`), seguindo `WeatherDispatcher` (`weather_sync.py:373-413`): espera `PROJECT_SYNC_BOOT_DELAY_SECONDS` (host agent costuma subir junto), não bloqueia o boot, `retry` com backoff curto se o host estiver fora |
| A cada 30 min | Mesmo laço (`wait_for(stop, timeout=interval)`); `max(300, interval)` |
| Sob demanda (API) | `POST /api/projects/sync` -> resumo |
| Sob demanda (voz/texto) | Ferramenta `atualizar_projetos` (R1) |
| Resolução sem resultado | "Refresh on miss": nome não encontrado dispara no máx. **1** sync a cada 5 min e tenta de novo (cobre projeto criado há minutos) |

### RF-4. API

| Rota | Permissão | Notas |
|---|---|---|
| `POST /api/projects/sync` | `automations.*` (além do `projects.*` do router) | Dispara a sincronização; 503 se host fora; 409 se já houver uma em andamento. Mesmo critério de `local_projects` (`main.py:165-168`), pois dispara varredura no host. **Não** reutilizar só `projects.*`: `viewer` tem `projects.*` (`auth.py:88-100`) |
| `GET /api/projects` | `projects.*` (inalterada) | Novos campos aditivos em `ProjectOut` (`schemas/__init__.py:72-91`): `disk_status`, `discovered_source`, `last_seen_at`, `git_branch`, `last_commit_at`. Filtro novo `?disk_status=ativo|nao_encontrado` e `?status=` ; o cálculo de status git (`collect_git_status`) passa a rodar só para o recorte pedido, com teto (hoje seria 120+ chamadas por listagem) |

Sem mudança em `auth.py` (arquivo restrito) nem em `ROLE_PERMISSIONS`.

### RF-5. Como a Aurora usa isso

**Ferramentas (`aurora_tools.py`, `aurora_policy.py`):**

- `listar_projetos` (R0): passa a ler o **banco** (que contém YAML + descobertos). Args opcionais `grupo`, `busca`, `incluir_ausentes` (padrão falso). Ordena por `last_commit_at` desc. Devolve `total`, `por_grupo`, `mostrando` (máx. 30) e, por item: `id`, `nome`, `grupo`, `restrito`, `disk_status`, `ultimo_commit` (data). **Nunca caminho.** Fallback para o YAML se o banco estiver vazio (comportamento atual).
- `atualizar_projetos` (nova, **R1**: grava dado interno; entra em `aurora_policy.py` junto de `sincronizar_agenda`, linha ~102): chama `project_sync.sync_projects(trigger="voz")`. Retorna o resumo. Sem confirmação (D-08), pois só escreve a lista interna.

**Resolução por nome (`backend/app/services/project_matcher.py`, funções puras):**

1. Normaliza com `project_aliases.normalize` (`:79`) e remove separadores (`-_. `), quebra camelCase em tokens.
2. Camadas, na ordem: **exato** (id, nome, alias, slug) -> **prefixo/subconjunto de tokens** -> **fuzzy**.
3. Fuzzy: `score = max(difflib.SequenceMatcher(norm).ratio(), SequenceMatcher(fonético).ratio())`, onde "fonético" é uma tabela determinística de substituições (`ph->f`, `ou->u`, `ck->k`, `sc->s`, `ch/sh->x`, consoantes dobradas, colapso de vogais). Só biblioteca padrão, sem dependência nova.
4. Decisão (ajuste da Fase 0: a camada de prefixo/subconjunto com **uma única palavra** na frase **nunca resolve sozinha**, só pergunta "Você quis dizer X?"; palavras genéricas como "plano" ou "mapa" resolviam um projeto sem querer): `score >= 0.75` **e** margem >= 0.15 sobre o 2º => resolve (R0, com aviso "entendi X"); `0.60-0.75` ou margem curta => pergunta "Você quis dizer X?" (até 3 opções); `< 0.60` => não achou. Em empate de camada exata/prefixo (vários repositórios), pergunta.
5. `disk_status='nao_encontrado'` é candidato válido, mas a resposta é "sumiu do disco desde `<data>`" (US-4).
6. Referência medida em protótipo descartável (fora do repo), com `difflib` e o conjunto de nomes reais: `SculptMainers` -> `ScoutManager` 0,72 (direto) / **0,80** (fonético), 2º colocado 0,56; `obra i` -> `obraia` 0,91; `estar labs` -> `StarLabs` 0,94; `infra` ficaria em `infravision` 0,67, mas existe projeto exato `infra`, então o exato vence. **Os limiares acima são ponto de partida e devem ser calibrados na Fase 4 com um corpus de testes** (frases reais de STT).

`local_agent_resolver.lookup_project` (`:244`) passa a consultar o matcher sobre o banco, mantendo o contrato `ProjectMatch` (`found`/`ambiguous`/`not_found`/`restricted`/`unavailable`). Para abrir, devolve o `host_project_id` já salvo. Se o banco estiver sem dados de descoberta, cai no caminho atual (`/host/projects`, exato) para não regredir. A checagem de restrição passa a olhar também `risk`/`project_group` da linha do banco, não só o YAML (`:58`, `:244-248`).

**Abertura de repositório fora do critério antigo:** `project_catalog.resolve_project` (`:327`) hoje só acha o id dentro do que `discover_projects` (profundidade 3, sem git obrigatório) enxerga. Na Fase 3 ele ganha um fallback para o índice do novo scanner (mesmas raízes, mesma allowlist), para que todo repositório listado possa ser aberto. Mudança aditiva, sem alterar o resultado dos ids atuais.

**Orca (Fase 5):** `orca_host.project_for_row` (`:268`) ganha mais duas chaves, nesta ordem: `orca_repo`/`id`/`name` (atual) -> nome da pasta do `repo` do Orca contra `aliases` do banco -> caminho da worktree contra `project_worktrees`. Worktrees do Orca em `~/orca/workspaces/...` e `.claude/worktrees/...` **não** são varridas; a ligação ao pai vem do campo `repo` que o próprio Orca informa. `orca_status`/`acompanhar` passam a exibir o nome do projeto do banco.

### Worktrees (D-U4)

| Situação | Tratamento |
|---|---|
| `.git` arquivo `gitdir: <pai>/.git/worktrees/<nome>` na raiz ou a até 2 níveis (ex.: `Corp/wt-infra-23950`, `Plugin_CLI-main`) | `is_worktree=true`, associada ao pai em `project_worktrees`; **não** vira linha em `projects` |
| Pai fora das raízes ou inexistente | Órfã: contada no resumo, não criada |
| `<repo>/.claude/worktrees/*` e `~/orca/workspaces/*` | Nunca percorridas (D-U4). Se alguém colocar `~/orca` como raiz, o nome `workspaces` sob `orca` e `.claude/worktrees` continuam ignorados por regra de caminho |
| Submódulo (`.git` arquivo para `.git/modules/...`) | Não é worktree; só aparece se estiver no nível varrido e fora de um repositório (na prática nunca, pois não se desce em repositório) |

### Profundidade (documentação do caso `habilitacao`)

`~/Pessoal/Suite_Certo/PRAZO_CERTO_HABILITACAO/habilitacao` está no nível 3 e **não** é achado com o padrão 2. Decisão D-01 (B): padrão 2, configurável por `PROJECT_SCAN_MAX_DEPTH` (1 a 4). Em qualquer configuração, qualquer projeto que já esteja em `projects.path` (YAML ou banco) é verificado por `known_paths`, então um projeto cadastrado a 3 níveis **não** vira `nao_encontrado` por estar fora da profundidade: ele só deixa de ser *descoberto* sozinho.

---

## Segurança

### Allowlist e caminhos

- Toda raiz de `PROJECT_SCAN_ROOTS` precisa estar dentro de `DESKTOP_ALLOWED_ROOTS` (o host reaproveita `_allowed_desktop_roots`, `desktop_host.py:267`). Raiz fora é ignorada com aviso que traz só o rótulo.
- Resolução com `Path.resolve()` e `is_relative_to(raiz_resolvida)` para cada candidato e para cada `known_path`; symlink de diretório nunca é seguido; `.git` symlink é ignorado (`project_catalog._resolve_git_dir`, `:152-170`, já faz isso).
- `known_paths` fora das raízes responde `present=false` **sem eco do caminho resolvido** e sem distinguir "não existe" de "fora da raiz" (sem oráculo de existência; mesmo critério de `_git_status_path`, `desktop_host.py:966-982`).
- `parent_path` de worktree só é aceito se, resolvido, estiver dentro de uma raiz permitida (impede um `.git` malicioso de "apontar" para um repositório alheio).

### Git em repositório não confiável

Qualquer comando git em um repositório hostil pode executar programa por configuração local (`core.fsmonitor`, `core.sshCommand`, hooks, `diff.external`). Mitigação, no mesmo padrão de `executors/git.py:12-14`, `:55-58`:

- argv em lista, sem shell; `-c core.fsmonitor=false -c core.hooksPath=/dev/null`; ambiente mínimo (`PATH`, `HOME`, `LANG`; `GIT_CONFIG_NOSYSTEM=1`, `GIT_TERMINAL_PROMPT=0`, `GIT_OPTIONAL_LOCKS=0`, `LC_ALL=C`; **nenhum** `GIT_*` herdado);
- só dois comandos: `git --git-dir=<gitdir> log -1 --format=%h%x1f%cI HEAD` e `git config --file <gitdir>/config --get remote.origin.url` (sem includes, sem executar nada);
- nunca `fetch`, `status`, `diff` ou qualquer coisa que toque o índice/rede; timeout de 5 s por chamada; saída truncada.
- "Dubious ownership" do git vira linha com campos `null`, não é contornado (`safe.directory` não é alterado).

### Dados, logs e RBAC

- **Sem caminho absoluto em log**: logs do host e do backend levam só contagens, rótulo de raiz, `elapsed_ms` e tipo de erro (padrão de `orca_status`, `executors/git.py:19`). O caminho existe no banco (`projects.path` já existe e já é exposto por `GET /api/projects`) e na resposta host->backend, mas **não** vai ao LLM (`listar_projetos` e a resolução não o devolvem) nem ao `AuditLog` (`_audit_metadata` grava só tamanhos, `local_agents.py:172-182`).
- `remote` sempre sanitizado (RF-1) antes de sair do host; o backend revalida (defesa em profundidade) e descarta o que tiver `@` com `:` antes do host.
- RBAC: `POST /api/projects/sync` exige `automations.*` (`require_permission`), como `local_projects` (`main.py:165-168`); a ferramenta `atualizar_projetos` é R1 e respeita turno rebaixado por injeção (`downgraded` nega R1+, `aurora_policy.py:22`). A rota do host exige o token do host agent (`_check_token`). Sem alteração de `auth.py`.
- Projetos de grupo restrito descobertos nascem `risk='restricted'`; a política "restrito nunca chega ao host" (`local_agent_resolver.py:244-248`) continua valendo.

### Threat model (STRIDE resumido)

| Ameaça | Cenário | Controle |
|---|---|---|
| Spoofing | Processo local chama `/host/projects/scan` | Token do host (`_check_token`) e bind restrito (`HOST_AGENT_BIND`), já existentes |
| Tampering | Repositório hostil com `.git/config` executável ou `.git` arquivo apontando para fora | Git endurecido, só 2 comandos, `--file` sem includes, `parent_path` validado contra raízes |
| Tampering | Nome de pasta/remote com texto de injeção para o LLM | Aurora não recebe `remote` nem assunto de commit; nome de pasta passa por `injection_guard` ao ser falado/recebido como `untrusted` na ferramenta |
| Repudiation | Quem disparou o sync | `AuditLog` `projects.sync` com `trigger` e ator |
| Information disclosure | Caminho absoluto, token na URL do remote, `.env` | Sem leitura de arquivo; remote sanitizado; sem caminho em log/LLM |
| Denial of service | Árvore enorme, loop de symlink, volume lento | Tetos de profundidade/repos/pastas/tempo, sem symlink, `st_dev`, lock de execução única, `truncated` impede marcar ausentes |
| Elevation of privilege | Raiz configurada fora da allowlist; descoberta torna projeto Corp "aberto" | Raiz precisa estar em `DESKTOP_ALLOWED_ROOTS`; grupo restrito fail-closed; abrir continua passando pela política atual |

---

## Acceptance Criteria

Cada item tem um teste (ver "Plano de testes").

- [x] AC1: Com `tmp_path` contendo repositórios git reais nos níveis 1 e 2 (um deles com `.git` arquivo de worktree), a rota `POST /host/projects/scan` os lista com `name`, `path`, `branch`, `last_commit_at`, `remote`, `is_worktree` e `parent_path`; um repositório no nível 3 **não** aparece com `max_depth=2` e **aparece** com `max_depth=3`.
- [x] AC2: `node_modules`, `.venv`, pastas ocultas, `.claude/worktrees`, `orca/workspaces`, symlinks de diretório e outro sistema de arquivos não são percorridos nem listados.
- [x] AC3: Um symlink dentro da raiz apontando para fora dela nunca entra no resultado; `known_paths` fora das raízes responde `present=false` sem eco do caminho.
- [x] AC4: `remote` com `https://usuario:token@host/x`, `https://token@host/x`, `ssh://u:p@host/x`, `file:///x` e caminho local sai sanitizado (sem credencial) ou `null`; `git@github.com:o/r.git` é preservado.
- [x] AC5: O scanner só executa os dois comandos git previstos, com `core.fsmonitor=false`, `core.hooksPath=/dev/null` e ambiente sem `GIT_*`; um repositório com `core.fsmonitor` apontando para um script marcador **não** executa o script.
- [x] AC6 (lado do host na Fase 1; lado do backend, "não marca ausentes", na Fase 2): Respeita `max_repos`, tempo e pastas visitadas: devolve `truncated=true` em vez de erro, e o backend não marca ausentes nesse caso.
- [x] AC7: O primeiro sync cria projetos novos (`discovered_source='disco'`, `disk_status='ativo'`, `status='descoberto'`) e o segundo, sem mudança no disco, não cria nada (idempotência, mesma contagem de linhas).
- [x] AC8: Projeto do YAML cujo caminho coincide com um repositório achado **não** é duplicado e **não** tem `name`, `aliases`, `risk`, `orca_repo`, `test_cmd` alterados; casamento funciona com `~` e com symlink (via `known`).
- [x] AC9: Repositório removido do disco vira `nao_encontrado` só após `PROJECT_SYNC_MISS_THRESHOLD` varreduras completas; a linha **não** é apagada; ao voltar, retorna a `ativo` e `missing_scans=0`.
- [x] AC10: Host indisponível, raiz `ok=false` ou `truncated=true` => nenhum projeto é marcado como ausente e o resumo indica o motivo.
- [x] AC11: Projeto cadastrado em nível 3 (fora da profundidade) com `known_path` presente **não** vira `nao_encontrado`.
- [x] AC12: Worktree na raiz (`wt-infra-*`, `Plugin_CLI-main`) vira linha em `project_worktrees` do pai e **não** vira projeto; worktree órfã é só contada.
- [x] AC13: Colisão de nome (`infra` em duas raízes) não viola a unicidade de `projects.name` nem derruba a sincronização; os dois ficam resolvíveis.
- [x] AC14: Grupo `corp` (e rótulo desconhecido) => `risk='restricted'`; um projeto restrito descoberto continua recusado por `lookup_project` (`restricted`).
- [x] AC15: `POST /api/projects/sync` responde 403 sem `automations.*` (inclusive para `viewer`), 401 sem token, 503 com host fora, 409 com sync em andamento, 200 com resumo.
- [x] AC16: Nenhum log nem `AuditLog` do host/sync contém caminho absoluto, nome de projeto ou URL de remote; `listar_projetos` e `lookup_project` não devolvem caminho.
- [x] AC17: `listar_projetos` devolve contagem por grupo, no máx. 30 itens, ordem por último commit, sem ausentes por padrão.
- [x] AC18: `lookup_project("SculptMainers")` resolve `ScoutManager`; `"scout manager"`, `"obra i"`, `"estar labs"` resolvem; `"infra"` resolve o projeto exato `infra` e não `infravision`; `"examplelegis"` devolve `ambiguous` com até 3 opções; frase sem relação (`"banana"`) devolve `not_found`.
- [x] AC19: Pedido de projeto `nao_encontrado` responde "sumiu do disco desde `<data>`", sem tentar abrir.
- [x] AC20: O dispatcher roda o primeiro sync após o atraso de boot sem bloquear a subida, repete no intervalo e para limpo no shutdown; com `PROJECT_SYNC_ENABLED=false` não faz nada.
- [x] AC21: Projetos `descoberto`/`nao_encontrado` **não** entram no contexto de `briefing.py`, `squad_runtime.py`, `aurora_endofday.py` nem no briefing da manhã (um teste por consumidor).
- [x] AC22: `alembic upgrade head` e `alembic downgrade -1` funcionam em banco com dados; o downgrade remove só linhas `discovered_source='disco'`.
- [x] AC23 (Fase 5): `sessoes_orca` mostra o projeto certo para sessões de projetos descobertos e de worktrees associadas ao pai.
- [x] AC24 (Fase 5): "atualiza meus projetos" e "quais projetos eu tenho" são roteados para a Aurora antes do casamento de agente (não caem em "Projetos e entregas"), e "projetos rodando no Orca" continua indo ao Orca.

## Plano de testes (pytest, sem LLM, sem rede)

Padrão de `backend/tests/test_host_local_git.py` (repositórios reais e temporários, `GIT_*` de autor/committer, catálogo em arquivo temporário via `PROJECTS_CATALOG_FILE`).

| Arquivo (novo) | Cobre |
|---|---|
| `backend/tests/test_repo_scan.py` | AC1 a AC6: profundidade, ignorados, symlink, `st_dev` (monkeypatch), worktree/submódulo/órfã, limites e `truncated`, sanitização do remote (tabela de casos), git endurecido (inclui repositório com `core.fsmonitor` armadilha), ausência de leitura de `.env` (arquivo-isca que falha o teste se aberto) |
| `backend/tests/test_host_projects_scan_route.py` | Token, `ensure_host_control_enabled`, validação `extra=forbid`, tetos de `max_depth`/`known_paths` |
| `backend/tests/test_project_sync.py` (SQLite como nos demais testes de serviço) | AC7 a AC14, AC16: upsert, idempotência, YAML preservado, ausência com limiar, host fora/`truncated`, `known_paths`, colisão de nome, grupo restrito, worktrees, auditoria sem dados sensíveis |
| `backend/tests/test_project_sync_router.py` | AC15 (RBAC por papel: owner, manager, agent, viewer) |
| `backend/tests/test_project_sync_dispatcher.py` | AC20 (relógio e `Event` simulados; sem `sleep` real) |
| `backend/tests/test_project_matcher.py` | AC18/AC19: corpus de STT (tabela com os 8+ nomes reais citados, variações de caixa/acento/espaço, ambíguos do Corp, falsos positivos), propriedade "exato sempre vence fuzzy" |
| `backend/tests/test_aurora_projects_tools.py` | AC17, `atualizar_projetos` (R1, nega com turno rebaixado), `listar_projetos` sem caminho |
| `backend/tests/test_project_consumers_exclude_discovered.py` | AC21 |
| `backend/tests/test_migrations_proj_discovery.py` | AC22 (reaproveitar o padrão dos testes de migration existentes) |
| `backend/tests/test_aurora_sessoes_orca.py` (estender; #95 já na `main`) | AC23 |
| `frontend/src/lib/projectsIntent.test.ts` (Fase 5; #95 já na `main`) | AC24 |

Meta de cobertura: >= 85% nos módulos novos (`repo_scan`, `project_sync`, `project_matcher`); `pytest` completo verde antes de cada PR de fase. Sonar do repo (complexidade cognitiva <= 15, regex sem backtracking, sem `console.log`, sem literal repetido >= 3x, sem segredo) conferido por fase.

## Plano em fases (cada fase = 1 PR pequeno)

| Fase | Entrega | Toca em | Depende de |
|---|---|---|---|
| **0. Medir** (sem código de produto) **[CONCLUÍDA 2026-11-18]** | Rodar um protótipo descartável (script fora do repo) para medir tempo e tamanho de resposta em ~130 repos, calibrar teto e limiares do matcher com frases reais; registrar em `results/` | nada (só spec e `results/`) | esta spec aprovada |
| **1. Scanner no host** **[CONCLUÍDA 2026-11-18]** | `backend/app/services/repo_scan.py` (puro e testável), rota `POST /host/projects/scan`, cliente `desktop_host.scan_projects`, env vars (`host_agent_runner.py`, `.env.example`), testes AC1-AC6 | `host_agent.py`, `host_agent_runner.py`, `desktop_host.py`, `.env.example` | 0 |
| **2. Banco e sync [IMPLEMENTADA 2026-11-18; migration pendente de confirmação]** | Migration + modelos + `project_sync.py` + `POST /api/projects/sync` + campos novos em `ProjectOut` + filtro dos 5 consumidores + testes AC7-AC15, AC21, AC22. **Migration só roda com confirmação do usuário** | `models/__init__.py`, `migrations/versions/`, `routers/projects.py`, `schemas/__init__.py`, `briefing.py`, `squad_runtime.py`, `aurora_endofday.py`, `studio_launch.py` | 1 |
| **3. Disparo automático e abertura [IMPLEMENTADA 2026-11-18]** | `ProjectSyncDispatcher` + `lifespan`, fallback de `project_catalog.resolve_project` para o índice do scanner, refresh-on-miss, testes AC20 | `main.py`, `project_catalog.py`, novo dispatcher | 2 |
| **4. Aurora: listar e resolver [IMPLEMENTADA 2026-11-18]** | `project_matcher.py`, `listar_projetos` no banco, `atualizar_projetos`, `lookup_project` com fuzzy e restrição pelo banco, política R1, testes AC17-AC19 | `aurora_tools.py`, `aurora_policy.py`, `local_agent_resolver.py` | 2 (3 recomendada) |
| **5. Voz/texto e Orca [IMPLEMENTADA 2026-11-18]** | Roteamento de intenção ("atualiza meus projetos", "quais projetos eu tenho") antes do casamento de agente; ligação sessão Orca -> projeto/worktree; testes AC23-AC24 | `aurora_chat.py`, `orca_status.py`, `orca_host.py`, `orca_intent.py`/novo `projects_intent.py`, `voiceIntents.ts`, novo `projectsIntent.ts` | 4 (PR #95 já mergeado na `main`, `76a33bb`) |
| **6. Fechamento [CONCLUÍDA 2026-11-18]** | Runbook (`docs/runbooks/descoberta-projetos.md`), entrada em `.ai/decisions.md`, ADR 0029 só se D-05 mudar, `.ai/context.md`, `results/` | docs | 5 |

### Integração com o PR #95

O PR #95, **mergeado na `main` em `76a33bb`**, alterou `backend/app/services/aurora_chat.py`, `orca_status.py`, `orca_intent.py` (novo), `frontend/src/lib/voiceIntents.ts` e `orcaIntent.ts` (novo): ele roteia perguntas do Orca para a Aurora **antes** de `matchAgent` e pré-consulta `sessoes_orca` no backend. A causa raiz que ele corrige (o agente "Projetos" casando dentro de "meus projetos") **também** atingiria "quais projetos eu tenho", então a Fase 5 deve seguir o mesmo padrão em arquivos novos (`projects_intent.py`, `projectsIntent.ts`) com um gancho mínimo nos arquivos do #95.

Regras:
1. Fases 1 a 4 não editam nenhum dos arquivos do #95 (verificado na época da revisão: `aurora_tools.py`, `aurora_policy.py`, `local_agent_resolver.py`, `desktop_host.py`, `host_agent.py` não estão no diff). Podem seguir sem esperar nada.
2. Antes da Fase 5: `git fetch` e rebase sobre a `main` (que já tem o #95); reler `orca_intent.py`/`orcaIntent.ts` e reaproveitar a mesma estrutura (detector puro + gancho antes do LLM).
3. Precedência quando ambos casam ("projetos rodando no Orca"): a intenção do Orca vence; "projetos" sozinho ou com "tenho/atualiza/lista" vai para a descoberta.
4. `orca_status.py`: a Fase 5 só adiciona o nome do projeto do banco ao resultado; não muda o contrato `consultado/motivo/total/sessoes` (o #95 depende dele).

## Resultados da Fase 0 (medição, 2026-11-18)

Protótipo descartável fora do repositório (somente leitura: nomes de pasta, `.git`, `git log -1` e `git config --file`). Detalhes e metodologia em `results/2026-11-18-descoberta-projetos-fase0.md`. Nenhum caminho absoluto nem nome de projeto do Corp foi registrado.

| Medida | Resultado | Efeito na spec |
|---|---|---|
| Repositórios achados (profundidade 1 / 2 / 3 / 4) | 37 / 122 / 126 / 126 (Pessoal 23 / 25 / 26 / 26; Corp 14 / 97 / 100 / 100) | Confirma D-01: profundidade 2 deixa 4 de fora; nível 4 não acrescenta nada |
| Worktrees entre os 122 (profundidade 2) | **22** (todas no Corp; 4 no nível 1 e 18 no nível 2), 22 com pai dentro das raízes, 0 órfãs | O "projeto" real são **100** (25 Pessoal + 75 Corp); a spec citava só 4 worktrees na raiz. RF-2/AC12 passam a ser exercitados em escala |
| Pastas visitadas (profundidade 2 / 3 / 4, as duas raízes) | 205 / 333 / 539 | Teto de 20 000 por raiz tem folga de ~100x |
| Tempo da varredura de pastas (as duas raízes) | 2 a 7 ms (profundidade 2 a 3) | Desprezível |
| Tempo com metadados (`git log -1`, 8 em paralelo) | 40 a 90 ms morno; 235 ms na primeira execução | Teto de 45 s tem folga de ~200x; sem necessidade de cache |
| Latência de `git log -1` por repositório | p50 2,2 ms, p95 3,1 ms, máx 6,6 ms; `git config --file` dos 122 em 38 ms | Timeout de 5 s por chamada é folgado |
| Tamanho da resposta | 43 KB (122 repos), ~352 B por repositório; ~160 KB com 400 | A estimativa de 600 B estava alta; teto de 1 MB intocado |
| Remotes (100 repos) | 86 `git@host:...` (scp), 10 `https` sem credencial, 4 sem remote; 0 com credencial embutida | Sanitização continua obrigatória (teste com tabela), mas hoje nada precisa ser removido |
| Repositório com `git log -1` falho | 1 de 122 (sem commits) | Confirma a regra "campos `null`, não aborta" |
| Colisão de nome (profundidade 2) | 0; no nível 3 há um par que difere só por caixa de letra (Pessoal) | AC13 segue necessário (comparação por `casefold`) |
| Cadastrados no YAML versionado | 84 de 100 projetos (todos achados pelo scanner; 0 ausentes) | **Só ~16 entram como `descoberto`** (15 Pessoal, 1 Corp), não ~120: risco de inchaço dos consumidores é bem menor que o estimado, mas AC21 continua valendo |
| Sistema de arquivos | Mesmo `st_dev` nas duas raízes (ext4) | A regra de `st_dev` não corta nada hoje; segue como proteção |

**Matcher (corpus de 65 frases de STT + 534 perturbações automáticas de todos os 100 nomes + 165 palavras sem relação; difflib + tabela fonética da spec):**

- Limiares 0,75 / 0,60 / margem 0,15: 0 resoluções erradas em 599 consultas de projeto; 60 de 65 frases resolvem direto e 5 caem em "Você quis dizer?" com o alvo na lista. `SculptMainers` -> `ScoutManager` = 0,76 (fonético) contra 0,56 do 2º.
- Variar os limiares não ajudou: 0,80 só troca resolução por pergunta; 0,70/0,10 resolve mais, mas com mais falsos positivos nas palavras sem relação (5 contra 3 de 165, antes da regra de uma palavra). **Mantidos 0,75 / 0,60 / 0,15** como padrão da Fase 4.
- Margem 0,10 reduz as perguntas nas perturbações automáticas de 28% para 7% sem erro no corpus; fica como alternativa a reavaliar na Fase 4 com frases reais.
- **Achado:** 66 dos 100 nomes começam com o mesmo token (prefixo da organização do Corp). Ele precisa pesar pouco: o casamento por subconjunto de tokens e a pergunta "qual deles?" (até 3) fazem o trabalho; `score` sobre o nome inteiro não discrimina entre eles.
- **Achado:** palavras genéricas de uma só palavra ("plano", "mapa", "medico") resolviam um projeto pela camada de prefixo/subconjunto (3 falsos positivos em 165). Regra adicionada em RF-5 item 4: uma palavra só nessa camada pergunta, não resolve (0 falsos positivos; 1 pergunta a mais no corpus de STT).
- Custo do matcher: ~6 ms por consulta com 100 nomes (caminho fuzzy completo), sem dependência nova. Damerau-Levenshtein próprio **não** é necessário.

**Checklist da Fase 0**

- [x] Medir tempo e tamanho de resposta em ~130 repositórios reais
- [x] Calibrar teto de repositórios, pastas e tempo (padrões de RF-1 confirmados; 400 repos tem folga de 4x sobre os 100 projetos reais)
- [x] Calibrar limiares do matcher com frases reais de STT (padrões confirmados; regra de uma palavra adicionada)
- [x] Registrar em `results/2026-11-18-descoberta-projetos-fase0.md`
- [x] Zero alteração de código de produto, migration, `.env` ou banco

**Checklist da Fase 1**

- [x] `backend/app/services/repo_scan.py` (puro, sem import de `desktop_host`): BFS com `os.scandir`, tetos de profundidade/repositórios/pastas/tempo, `st_dev`, symlink nunca seguido, worktree/submódulo/órfã, `known_paths`, `sanitize_remote`, git endurecido (só `log -1` e `config --get`)
- [x] Rota `POST /host/projects/scan` (R0, `_check_token`, corpo `extra=forbid`, `max_depth` 1 a 4, `known_paths` até 300) e cliente `desktop_host.scan_projects` (serializa varreduras simultâneas no host)
- [x] Env vars do host (`PROJECT_SCAN_ROOTS`, `PROJECT_SCAN_MAX_DEPTH`, `PROJECT_SCAN_MAX_REPOS`, `PROJECT_SCAN_EXTRA_IGNORE`) na allowlist de `host_agent_runner.py` e documentadas em `.env.example`
- [x] Testes AC1 a AC5 e o lado do host de AC6 (`tests/test_repo_scan.py`, `tests/test_host_projects_scan_route.py`)
- [x] Conferência em disco real, só leitura, sem registrar caminho nem nome: 122 repositórios (22 worktrees) a profundidade 2 e 126 a 3, 215 ms, 50 KB, sem `truncated`; igual à Fase 0
- [x] Zero migration, banco, `.env` real, `auth.py` ou `security_guard.py`
- Decisão de implementação: `remote` acima de 300 caracteres vira `null` (não é cortado); `user:senha@host:caminho` na forma scp vira `null`; em URL, o usuário é sempre removido (inclusive `ssh://git@`), na forma scp só `git` é mantido
- Ativação no host: reiniciar `jarvis-host-agent` (rota nova); as 4 variáveis são opcionais (os padrões equivalem ao `.env.example`)

**Checklist da Fase 2**

- [x] Migration `20261118_100000_proj_discovery` (encadeada em `20261116_100000_proj_workspace`): 9 colunas aditivas em `projects`, tabela `project_worktrees`, índices e unicidade de `path_canonical`; downgrade apaga só `discovered_source='disco'` e zera os vínculos de `tasks`/`agent_memories`. Testada em Postgres 16 descartável (upgrade, downgrade -1, upgrade) e em SQLite com dados
- [x] Modelos `Project` (campos novos) e `ProjectWorktree`; `ProjectOut` com `disk_status`, `discovered_source`, `last_seen_at`, `git_branch`, `last_commit_at`
- [x] `backend/app/services/project_sync.py`: upsert por caminho canônico, `known_paths` (com a volta do caminho do container para `~/...`), ausência só com varredura completa, raiz íntegra e `known` confirmando (limiar `PROJECT_SYNC_MISS_THRESHOLD`, padrão 2), worktrees em `project_worktrees`, grupo restrito fail-closed, colisão de nome/id, execução única, auditoria `projects.sync` sem caminho nem nome
- [x] `POST /api/projects/sync` (`automations.*`; 401/403/409/503/200) e filtros `?status=` e `?disk_status=` em `GET /api/projects`; status git só no recorte, curados primeiro, teto de 100, sem ausentes
- [x] `descoberto` e `nao_encontrado` fora de `briefing.py`, `squad_runtime.py`, `aurora_endofday.py`, `morning_projects.py` e do catálogo/sugestões do Estúdio (`studio_launch.py`), via `project_visibility.py`
- [x] Testes: `test_project_sync.py`, `test_project_sync_router.py`, `test_project_consumers_exclude_discovered.py`, `test_migration_proj_discovery.py`
- [ ] Fora desta fase (Fase 3): `ProjectSyncDispatcher` (boot e 30 min, AC20), `PROJECT_SYNC_ENABLED`/`INTERVAL`/`BOOT_DELAY`, refresh-on-miss. Fase 4: `atualizar_projetos`, `listar_projetos` no banco, matcher e restrição pelo banco em `lookup_project`
- Decisão de implementação: `novos`/`ausentes` devolvem só nomes de projetos livres (máx. 10); os restritos vêm só em contagem (`novos_restritos`, `ausentes_restritos`), para a fala da Aurora não citar nomes do Corp
- Decisão de implementação: o catálogo é expandido no container (`expand_path`), então o sync envia ao host `~/...` quando o caminho começa no home do container; sem isso os projetos do YAML nunca casariam e seriam duplicados como descobertos
- Ativação: aplicar a migration (com confirmação) e reconstruir o backend; o sync só roda por `POST /api/projects/sync` até a Fase 3

**Checklist da Fase 3**

- [x] Causa do banco vazio: o seed procurava `config/projects.yaml` em `PROJECT_ROOT`, que no container é `/` (o código vive em `/app/app/`), enquanto o compose monta `./config` em `/app/config`; sem `PROJECTS_CATALOG_FILE` o seed logava "Catálogo de projetos não encontrado" e seguia sem nada. Corrigido em `catalog_path()` (segundo candidato: `config/` do diretório de trabalho), no compose (`PROJECTS_CATALOG_FILE` com default `/app/config/projects.yaml` e `PROJECTS_HOME` com o `$HOME` do host) e coberto por teste
- [x] Seed ciente da descoberta: linha `discovered_source='disco'` no mesmo caminho do YAML é promovida (`status='active'`, `discovered_source='yaml'`), adotando o id do YAML quando difere (tasks, memórias e worktrees reapontadas, campos de descoberta preservados); descoberto fora do YAML nunca é tocado nem apagado como "fictício"; nome em conflito cede a vez; `remote`/`provider`/grupo nulos no YAML não apagam o que o sync preencheu
- [x] `ProjectSyncDispatcher` no `lifespan` (`main.py`): atraso de boot, retry com backoff curto (30 s, 60 s) se o host estiver fora, intervalo `max(300, PROJECT_SYNC_INTERVAL_SECONDS)`, parada limpa; `PROJECT_SYNC_ENABLED=false` (ou `DESKTOP_HOST_CONTROL_ENABLED` desligado) não faz nada. Testes AC20 sem `sleep` real
- [x] `project_catalog.resolve_project`: o índice do scanner (`repo_scan.repo_paths`: mesmas raízes e allowlist, sem rodar git) passa a ser consultado primeiro; a descoberta antiga (marcadores sem git, profundidade 3) fica de fallback. O id é o mesmo hash do caminho, então o resultado dos ids atuais não muda
- [x] `project_sync.refresh_on_miss()` (no máximo 1 sync por `PROJECT_SYNC_REFRESH_COOLDOWN_SECONDS`, padrão 300; nunca levanta)
- [x] Gancho do `refresh_on_miss` dentro do novo `lookup_project`: feito na Fase 4 (o `lookup_project` agora lê o banco, então sincronizar muda o resultado)
- Decisão de implementação: o host agent não acessa o banco; por isso a abertura continua por `project_id` (hash do caminho) resolvido no próprio host, e o `host_project_id` gravado no banco (Fase 2) é o que a Fase 4 passará adiante
- Ativação: reconstruir o backend (`docker compose up -d --build backend`); o seed promove os projetos do YAML no start e o sync de boot atualiza a descoberta. Sem migration nova

**Checklist da Fase 4**

- [x] `backend/app/services/project_matcher.py` (funções puras, só stdlib): camadas exato -> tokens -> fuzzy (`difflib` + tabela fonética), limiares 0,75 / 0,60 / margem 0,15; palavra solta na camada de tokens nunca resolve (pergunta); tokens que aparecem em mais de 25% dos nomes (prefixo de organização) pesam pouco e são tirados dos dois lados na comparação fuzzy
- [x] `local_agent_resolver.lookup_project(name, *, session=None)` resolve pelo banco (todos os projetos, inclusive `descoberto` e `nao_encontrado`) e devolve o `host_project_id` já salvo, nunca caminho; sem sessão ou sem descoberta no banco, mantém o caminho anterior (igualdade exata contra a lista do host); linha sem `host_project_id` cai nesse mesmo caminho. Novos estados em `ProjectMatch`: `confirm` ("Você quis dizer X?") e `missing` ("X não está mais no disco desde dd/mm/aaaa", AC19, sem tentar abrir); `heard` avisa o que foi entendido ("ScoutManager (entendi 'sculptmainers')"). `resolve()` e `params_from_args()` ganham `session` (o `handle_text` e a ferramenta `agente_local` passam a sessão)
- [x] Restrição pelo banco (D-04, AC14): `risk='restricted'` ou grupo `corp` na linha recusa abrir (além do YAML). Todos os candidatos restritos => `restricted` (reconhece e explica, sem citar nome); mistura => só os abríveis viram opções
- [x] Gancho do `refresh_on_miss`: nome sem resultado dispara no máx. 1 sync por janela e tenta de novo uma vez
- [x] `listar_projetos` lê o banco (`project_listing.py`): `total`, `por_grupo`, até 30 itens por último commit, sem ausentes por padrão, sem caminho; args `grupo`, `busca`, `incluir_ausentes`; restritos só em contagem (`restritos_nao_listados`) e listados apenas quando o `grupo` é pedido (US-1: "quer ver os do Corp?"); fallback para o YAML se o banco estiver vazio; marcada `untrusted` (nomes vêm do disco). O check-in da Aurora ignora `descoberto` (D-03)
- [x] `atualizar_projetos` (R1, `aurora_policy.py`, D-08 sem confirmação): chama `sync_projects(trigger="voz")`; devolve contagens e no máx. 3 nomes livres de cada lado (restritos só em contagem); host fora => `atualizado=false` com a lista anterior mantida; nega com turno rebaixado
- [x] Testes: `test_project_matcher.py` (corpus de fala, camadas, 66 nomes com o mesmo prefixo, perturbações sem resolução errada), `test_local_agent_resolver_db.py` (AC14, AC18, AC19, refresh), `test_aurora_projects_tools.py` (AC16, AC17, `atualizar_projetos`)
- [x] Conferência em disco real, só leitura do banco real (sem registrar nomes): `SculptMainers` resolve `ScoutManager` (0,76, 2º colocado abaixo da margem), "scout manager"/"obra i"/"estar labs" resolvem, `infra` resolve o exato, `banana` não acha, 778 perturbações de nomes reais sem nenhuma resolução errada
- [x] Zero migration, banco real, `.env`, `auth.py`, `security_guard.py` ou `config/projects.yaml`
- Decisão de implementação: AC18 "examplelegis devolve `ambiguous` com até 3 opções" vale quando os candidatos são abríveis; no catálogo real todos os "examplelegis" são do Corp (restritos), então a resposta é `restricted` (reconhece, não abre e não cita nomes) em vez de uma pergunta cujas opções seriam todas recusadas
- Ativação: reconstruir o backend (`docker compose up -d --build backend`); sem migration nova e sem reiniciar o host agent

**Checklist da Fase 5**

- [x] `frontend/src/lib/projectsIntent.ts` (`isProjectsQuery`, texto normalizado, janelas de palavras limitadas): "quais projetos eu tenho", "quantos projetos eu tenho", "quais são os meus projetos", "lista/mostra meus projetos", "atualiza/sincroniza/escaneia meus projetos". "Projetos" sozinho não casa (continua sendo a chamada ao especialista). Se a frase também fala do Orca ("projetos rodando no Orca"), o detector devolve falso e a intenção do Orca vence (precedência do #95)
- [x] Gancho em `voiceIntents.ts` logo depois do desvio do Orca e antes do app local e do casamento de agente: devolve `kind: "none"` (a Aurora responde com `listar_projetos`/`atualizar_projetos`, Fase 4)
- [x] `orca_host.project_for_row(row, projects, worktrees=None)`: 1) `repo` contra `orca_repo`/`id`/`name`; 2) pasta do `repo` contra `aliases` (alias que casa com mais de um projeto não resolve); 3) caminho da worktree contra `project_worktrees`
- [x] O host manda por sessão só a `path_key` (impressão digital de 16 hex do caminho real), nunca o caminho; o backend calcula a mesma chave sobre `projects.path_canonical` e `project_worktrees.path_canonical` (`orca_projects.py`)
- [x] `orca_status.consult` troca o nome do Orca pelo do banco (inclusive descobertos e worktrees do pai, marcadas `worktree_associada`), mantém o contrato `consultado/motivo/total/sessoes` e retira `path_key` antes do LLM. Falha de banco mantém a resposta do Orca
- [x] Visibilidade: sessão de projeto restrito (`risk='restricted'` ou grupo `corp`) sai de `sessoes` e vira só `restritos_ocultos` (contagem); a fala é refeita sem nome, branch nem worktree. `total` continua sendo o que o Orca confirmou
- [x] Testes: `projectsIntent.test.ts` (AC24), `test_orca_projects.py` e `test_aurora_sessoes_orca.py` (AC23)
- [x] Zero migration, banco real, `.env`, `auth.py`, `security_guard.py` ou `config/projects.yaml`
- Decisão de implementação: não há `projects_intent.py` no backend; o roteamento "antes do casamento de agente" acontece no frontend (`matchAgent` só existe lá) e a Aurora do backend já tem as duas ferramentas. Sem pré-consulta no backend, para não duplicar o `listar_projetos`
- Ativação: reconstruir backend e frontend e reiniciar o host agent (o `sessions.status` passa a devolver `path_key`); sem o restart do host o mapeamento por caminho não funciona, mas o por nome continua

---

## Riscos

| Risco | Impacto | Mitigação |
|---|---|---|
| ~120 projetos novos entram nos briefings, squads e fim do dia | Custo de LLM e ruído; `aurora_endofday` consulta git de todos com `path` | `status='descoberto'` fora de `IN_PROGRESS`; filtro nos 5 consumidores; AC21; teto em `collect_git_status` |
| Falso "sumiu" (HD externo/WSL desmontado, varredura truncada, projeto a 3 níveis) | Projeto marcado ausente por engano | `ok`/`truncated` por raiz, `known_paths`, limiar de 2 varreduras, nada é apagado |
| `projects.name` único + nomes repetidos entre `Pessoal` e `Corp` | Quebra do sync | Regra de desambiguação (RF-3.4), AC13 |
| Heurística fuzzy abre o projeto errado | Abre VS Code no projeto errado (R0, reversível) | Margem mínima sobre o 2º, pergunta na faixa média, aviso falado "entendi X", exato sempre vence |
| Repositório hostil explora o git | Execução de código no host | Git endurecido e restrito a 2 comandos (AC5); nenhum `status`/`diff` |
| `agente_local` vazar a lista completa para o LLM | Contexto grande e caminhos expostos | Rota dedicada fora do manifesto (D-05); `listar_projetos` sem caminho |
| `GET /api/projects` lento com 120+ projetos | UI e Aurora lentas | Status git só no recorte pedido; filtro por padrão |
| Corp tem ~100 repositórios de trabalho; expor nomes na fala | Ruído e vazamento de contexto corporativo na voz | Fala resume por contagem; nomes só sob pedido ("os do Corp"); grupo restrito |
| Dois critérios de "projeto" (antigo `discover_projects` com marcadores sem git x novo só git) | Listas divergentes | Fase 3 mantém o antigo só como fallback de abertura; decisão de aposentá-lo fica para depois (fora do escopo) |
| `main` mudou (head de migration, arquivos do #95) | Conflito | Reconfirmar head antes da migration; #95 já está na `main`; reconfirmar o head ao escrever a migration |
| Primeiro boot: host agent ainda não subiu | Sync falha | Atraso de boot + retry com backoff; falha não altera o banco |

## Out of Scope

- NOT: ler conteúdo de arquivos (README, código, `.env`, `package.json`), inferir tecnologia ou resumir projeto (isso continua em `summarize_project`).
- NOT: clonar, `fetch`, `pull`, criar branch ou qualquer escrita em repositório; descobrir remotes na rede.
- NOT: varrer fora das raízes; indexar monorepos/submódulos por dentro.
- NOT: liberar abertura de projeto Corp por voz (a política de restrição fica como está).
- NOT: UI nova no Cockpit (apenas campos aditivos na API).
- NOT: apagar projetos do banco, em nenhuma circunstância.
- NOT: alterar `auth.py`, `security_guard.py`, `llm.py`, `chief_agent.py`, `docker-compose.yml`.
- NOT: aposentar `project_catalog.discover_projects`.

## Technical Notes

- O host agent é o mesmo pacote `app` rodando fora do Docker (`scripts/run-host-agent.sh`); `repo_scan.py` fica em `backend/app/services/` ao lado de `project_catalog.py` e é importado pelo `host_agent.py`. Reiniciar o host agent depois de cada fase que muda a rota (ver `cli-host-isolado.spec.md`, "Operação").
- `PROJECTS_HOME` (`project_aliases.expand_path`) existe porque o container não conhece o `$HOME` do host; o backend compara **strings** de caminho vindas do host, nunca resolve caminho do host dentro do container (por isso `known_paths`).
- Dispatcher: seguir `WeatherDispatcher` (`weather_sync.py:373-413`): `start/stop/is_alive`, `asyncio.Event` de parada, exceção por tick registrada sem derrubar o laço.
- `status` de negócio (`projects.status`) e `disk_status` são ortogonais. `IN_PROGRESS` (`morning_projects.py:28`) só enxerga `active`/`mvp`.
- Auditoria no padrão `auth.audit(...)` (`routers/local_projects.py:28-37`): metadados só com contagens e rótulos.
- Fuzzy com `difflib` da biblioteca padrão: sem dependência nova (`pyproject.toml`/locks intactos). Se a calibração da Fase 0 mostrar que não basta, a alternativa é uma distância de Damerau-Levenshtein própria (pura, ~30 linhas), ainda sem dependência.
- Valores numéricos desta spec marcados como "estimativa" ou "referência" foram medidos na Fase 0 (ver "Resultados da Fase 0"); o que ainda é "referência" do matcher é calibrado de novo na Fase 4 com o corpus de testes.

## Affected Systems

| Sistema | Impacto |
|---|---|
| `backend/app/services/repo_scan.py` (novo) | Scanner puro |
| `backend/app/host_agent.py`, `host_agent_runner.py`, `services/desktop_host.py` | Rota `POST /host/projects/scan`, allowlist de env, cliente |
| `backend/app/services/project_sync.py` (novo), `project_matcher.py` (novo), dispatcher (novo) | Sincronização, resolução fuzzy, gatilhos |
| `backend/app/models/__init__.py`, `migrations/versions/` | Colunas e tabela novas (migration sob confirmação) |
| `backend/app/routers/projects.py`, `schemas/__init__.py` | `POST /projects/sync`, campos e filtros aditivos |
| `backend/app/services/aurora_tools.py`, `aurora_policy.py`, `local_agent_resolver.py` | `listar_projetos`, `atualizar_projetos`, `lookup_project` |
| `backend/app/services/project_catalog.py` | Fallback de `resolve_project` |
| `backend/app/services/briefing.py`, `squad_runtime.py`, `aurora_endofday.py`, `studio_launch.py` | Filtro de projetos descobertos |
| `backend/app/services/orca_host.py`, `orca_status.py`, `aurora_chat.py`, `orca_intent.py` e `frontend/src/lib/voiceIntents.ts`, `orcaIntent.ts` | Fase 5 (PR #95 já mergeado na `main`) |
| `backend/app/main.py` | Registro do dispatcher no `lifespan` |
| `.env.example`, `docs/runbooks/`, `.ai/decisions.md`, `.ai/context.md` | Documentação e variáveis (só nomes) |

## Dependencies

- Blocked by: nada. Decisões D-01 a D-08 aceitas e PR #95 já mergeado (`76a33bb`); as fases podem seguir em ordem.
- Depende de: host agent no ar com `DESKTOP_HOST_CONTROL_ENABLED=true`, `DESKTOP_ALLOWED_ROOTS` cobrindo as raízes, `git` no PATH do host agent.
- Relacionado: ADR 0026 (política R0-R3 e agentes locais), `specs/features/aurora-v3-execucao-orca.spec.md`.

## Validation

```bash
# Backend (cada fase)
cd backend && pytest tests/test_repo_scan.py tests/test_project_sync.py tests/test_project_matcher.py
cd backend && pytest                       # completo, sem LLM

# Migration (somente com confirmação do usuário)
cd backend && alembic upgrade head && alembic downgrade -1 && alembic upgrade head

# Manual (host agent reiniciado; token do .env)
curl -s -X POST http://localhost:8092/host/projects/scan \
  -H "X-Host-Agent-Token: $DESKTOP_HOST_AGENT_TOKEN" -H "Content-Type: application/json" \
  -d '{"max_depth":2}' | jq '{status, truncated, roots, total: (.repos|length)}'

# Frontend (Fase 5)
cd frontend && npm run test
```

Aceite manual (Fase 3 em diante): falar "atualiza meus projetos" e conferir o resumo; "abre o projeto SculptMainers" abre o ScoutManager; "quais projetos eu tenho" responde por grupo sem ler caminhos.

---

## Decisões tomadas (2026-11-18, decisão do usuário)

O Usuário aceitou todas as recomendações das perguntas levantadas na revisão da spec.

| ID | Decisão | Efeito na spec |
|---|---|---|
| **D-01** (era Q-01) | **B**: profundidade padrão 2, configurável por `PROJECT_SCAN_MAX_DEPTH` (1 a 4); projetos já cadastrados são verificados por `known_paths`. O caso `Suite_Certo/.../habilitacao` (nível 3) se resolve cadastrando-o uma vez ou subindo a profundidade | RF-1 (env vars, limites), "Profundidade" |
| **D-02** (era Q-02) | **A**: `PROJECT_SCAN_ROOTS` com sintaxe `grupo=caminho`; rótulo `corp` ou desconhecido vira restrito (fail-closed) | RF-1 (env vars), RF-3.4, AC14 |
| **D-03** (era Q-03) | **A**: projetos descobertos entram com `status='descoberto'`, fora de briefings, squads e fim do dia até o usuário promover | RF-3.4, AC21 |
| **D-04** (era Q-04) | **A**: Corp descoberto é listado e reconhecido, mas abrir por voz segue recusado (política atual inalterada) | US-2, RF-5, AC14 |
| **D-05** (era Q-05) | **A**: rota dedicada `POST /host/projects/scan`, só o backend chama; fora do manifesto `local-agents.json` e do enum de `agente_local` | RF-1 |
| **D-06** (era Q-06) | **A**: `nao_encontrado` só após 2 varreduras completas consecutivas (`PROJECT_SYNC_MISS_THRESHOLD=2`) | RF-3.5, AC9 |
| **D-07** (era Q-07) | **A**: worktrees na tabela `project_worktrees` ligada ao pai; não viram projeto | RF-2, "Worktrees", AC12 |
| **D-08** (era Q-08) | **A**: "atualiza meus projetos" não pede confirmação (R1, só grava a lista interna) | RF-5 (`atualizar_projetos`) |

Sem perguntas em aberto. Pendência operacional apenas: a migration só é aplicada com confirmação do usuário na Fase 2.
