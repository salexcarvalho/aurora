# Runbook — Descoberta de projetos pelo disco

Spec: `specs/features/descoberta-projetos-disco.spec.md`. Decisões: `.ai/decisions.md` (2026-11-18, descoberta de projetos). Política dos verbos: ADR 0026.

## Como funciona

- O host agent (`jarvis-host-agent`, systemd, porta 8092) é o único que enxerga o disco. O verbo `POST /host/projects/scan` (R0, somente leitura) lista repositórios git (pasta com `.git`, inclusive worktrees) nas raízes configuradas, sem ler conteúdo de arquivos.
- O backend (`project_sync.py`) faz upsert em `projects` por caminho canônico. Projeto novo entra com `status='descoberto'` e `discovered_source='disco'`; o que sumiu vira `disk_status='nao_encontrado'` após `PROJECT_SYNC_MISS_THRESHOLD` varreduras completas seguidas. Linhas nunca são apagadas.
- Worktrees ficam em `project_worktrees`, ligadas ao projeto pai (não viram projeto).
- Projetos `descoberto` e `nao_encontrado` não entram em briefings, squads, fim do dia nem no catálogo do Estúdio até serem promovidos.
- Grupo `corp` (ou rótulo desconhecido) vira `risk='restricted'`: a Aurora reconhece, conta e explica, mas não abre por voz.

## Gatilhos

| Gatilho | Detalhe |
|---|---|
| Boot | `ProjectSyncDispatcher` roda o primeiro sync depois de `PROJECT_SYNC_BOOT_DELAY_SECONDS` (padrão 20 s), sem bloquear a subida |
| Intervalo | a cada `PROJECT_SYNC_INTERVAL_SECONDS` (padrão 1800 s, mínimo 300) |
| Nome não encontrado | um sync extra, no máximo uma vez por `PROJECT_SYNC_REFRESH_COOLDOWN_SECONDS` (padrão 300) |
| Sob demanda | `POST /api/projects/sync` (permissão `automations.*`) ou a Aurora: "atualiza meus projetos" |

## Configuração

Variáveis documentadas em `.env.example`. As `PROJECT_SCAN_*` são lidas pelo **host agent** (reinicie-o após alterar); as `PROJECT_SYNC_*`, `PROJECTS_HOME` e `PROJECTS_CATALOG_FILE`, pelo backend.

| Variável | Padrão | Efeito |
|---|---|---|
| `PROJECT_SCAN_ROOTS` | `pessoal=~/Pessoal:corp=~/Corp` | raízes `grupo=caminho` (cada uma dentro de `DESKTOP_ALLOWED_ROOTS`) |
| `PROJECT_SCAN_MAX_DEPTH` | 2 | profundidade, de 1 a 4 |
| `PROJECT_SCAN_MAX_REPOS` | 400 | teto por varredura (máximo 1000); passou, vem `truncated` e nada é marcado ausente |
| `PROJECT_SCAN_EXTRA_IGNORE` | vazio | nomes de pasta extras a ignorar |
| `PROJECT_SYNC_ENABLED` | true | desliga os gatilhos automáticos |
| `PROJECT_SYNC_MISS_THRESHOLD` | 2 | varreduras completas até `nao_encontrado` |
| `PROJECTS_HOME` | `$HOME` do compose | expande o `~` do `config/projects.yaml` dentro do container |
| `PROJECTS_CATALOG_FILE` | vazio | catálogo alternativo de aliases de voz |

Pré-requisitos: `DESKTOP_HOST_CONTROL_ENABLED=true`, host agent no ar e `git` no PATH dele.

## Operação

1. Atualizar agora: dizer "atualiza meus projetos" ou `POST /api/projects/sync` com token de usuário com permissão. Respostas: 401 sem token, 403 sem permissão, 503 host fora, 409 sync em andamento.
2. Conferir o banco: `select status, discovered_source, disk_status, count(*) from projects group by 1,2,3`.
3. Promover um descoberto (entra nos briefings): `PATCH /api/projects/{id}` com `{"status":"active"}`.
4. Projeto fora da profundidade (nível 3 ou mais): cadastre-o uma vez em `config/projects.yaml` (o scanner o verifica por `known_paths`) ou aumente `PROJECT_SCAN_MAX_DEPTH`.

## Troubleshooting

| Sintoma | Causa provável | Ação |
|---|---|---|
| "não consegui varrer" | host agent fora do ar ou controle desligado | `systemctl --user status jarvis-host-agent`; conferir `DESKTOP_HOST_CONTROL_ENABLED` |
| Lista não muda após criar pasta | raiz fora de `DESKTOP_ALLOWED_ROOTS` ou profundidade insuficiente | ajustar a env e reiniciar o host agent |
| `truncated=true` no resumo | mais repositórios que `PROJECT_SCAN_MAX_REPOS` | subir o teto; enquanto isso nenhum projeto é marcado ausente |
| Projeto do YAML duplicado como descoberto | `PROJECTS_HOME` divergente do HOME do host | definir `PROJECTS_HOME` no `.env` |
| Sessão do Orca sem o projeto certo | host agent sem reiniciar (falta `path_key`) | reiniciar o host agent |
| Projeto sumiu mas ainda aparece | `PROJECT_SYNC_MISS_THRESHOLD` ainda não atingido | rodar o sync mais uma vez |

## Segurança

- Somente leitura; só executa dois comandos git, com `core.fsmonitor=false`, `core.hooksPath=/dev/null` e ambiente sem `GIT_*`.
- Symlinks e outros sistemas de arquivos não são percorridos; `known_paths` fora das raízes respondem `present=false` sem eco do caminho.
- `remote` é sanitizado (sem credenciais) antes de sair do host.
- Logs e `AuditLog` levam só contagens e rótulos de raiz; nunca caminho absoluto, nome de projeto ou URL de remote.

## Rollback

Sem apagar dados: `PROJECT_SYNC_ENABLED=false` para os gatilhos automáticos. A migration `proj_discovery` tem `downgrade()` que remove só as linhas `discovered_source='disco'` (fazer backup antes: `./scripts/backup.sh`).
