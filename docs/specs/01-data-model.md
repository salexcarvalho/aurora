# Spec 01 — Modelo de Dados (PostgreSQL)

ORM: SQLAlchemy 2.0 async. Migrations: Alembic. Todos os timestamps em UTC.

## Entidades

### agents
| Coluna | Tipo | Notas |
|---|---|---|
| `id` | text (PK) | slug, ex.: `pilar` |
| `name` | text | "Pilar" |
| `role` | text | "Arquitetura de Software" |
| `color` | text | token de cor, ex.: `red-gold` |
| `enabled` | bool | default true |
| `order` | int | ordem no briefing (Aurora=0 … 15) |
| `system_prompt` | text | derivado de `agents/NN-*.md` |

Seed: `docs/reference/configs/agents.json` + corpo dos `docs/reference/agents/*.md`.

### projects
| Coluna | Tipo | Notas |
|---|---|---|
| `id` | uuid (PK) | |
| `name` | text (unique) | "InfraVision" |
| `priority` | enum | `high` / `medium` / `low` |
| `status` | enum | `active` / `planning` / `idea` / `mvp` |
| `next_action` | text | nullable |
| `created_at`, `updated_at` | timestamptz | |

Seed: `docs/reference/configs/projects.json`.

### tasks
| Coluna | Tipo | Notas |
|---|---|---|
| `id` | text (PK) | ex.: `T001`; novas → uuid ou seq |
| `project_id` | uuid (FK projects) | nullable; resolvido por nome no seed |
| `project_name` | text | denormalizado p/ exibição |
| `title` | text | |
| `priority` | enum | `high` / `medium` / `low` |
| `status` | enum | `open` / `done` |
| `created_at`, `updated_at` | timestamptz | |

Seed: `docs/reference/configs/tasks.json`.

### briefings
| Coluna | Tipo | Notas |
|---|---|---|
| `id` | uuid (PK) | |
| `user_command` | text | ex.: "Olá Aurora, o que temos hoje?" |
| `status` | enum | `running` / `completed` / `error` |
| `consolidation` | text | top 3 do Aurora; nullable até concluir |
| `report_id` | uuid (FK reports) | nullable |
| `started_at`, `finished_at` | timestamptz | |

### briefing_messages
| Coluna | Tipo | Notas |
|---|---|---|
| `id` | uuid (PK) | |
| `briefing_id` | uuid (FK) | |
| `agent_id` | text (FK agents) | |
| `order` | int | |
| `status` | enum | `OK` / `Atenção` / `Crítico` / `Pendente` |
| `summary` | text | |
| `suggested_actions` | jsonb | `string[]` |
| `created_at` | timestamptz | |

### reports
| Coluna | Tipo | Notas |
|---|---|---|
| `id` | uuid (PK) | |
| `kind` | enum | `daily` |
| `date` | date | |
| `markdown` | text | conteúdo completo |
| `path` | text | `storage/reports/AAAA-MM-DD.md` |
| `created_at` | timestamptz | |

## Relacionamentos

```txt
projects 1───* tasks
briefings 1───* briefing_messages *───1 agents
briefings 1───1 reports
```

## Regras de seed

- Idempotente: `ON CONFLICT (id/name) DO NOTHING`.
- `agents.order`: Aurora=0; demais seguindo a numeração de `AGENT_ROSTER.md` (Bússola=1 … Engrenagem=15... ajustar conforme a numeração 01–16 dos arquivos).
- Goals de `docs/reference/nucleus/GOALS.json` são lidos como contexto do briefing (não precisam de tabela no MVP; podem ficar em uma tabela `goals` opcional).
