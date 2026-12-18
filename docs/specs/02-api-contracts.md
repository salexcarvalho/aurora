# Spec 02 — Contratos de API (FastAPI)

Base: `/api`. Respostas JSON (exceto SSE). CORS habilitado para a origem do Vite (`http://localhost:5173`).

## Health

`GET /api/health` → `200 {"status":"ok","db":"up","llm":"configured|degraded"}`

## Agents

`GET /api/agents` → `200 Agent[]`

```json
{ "id":"pilar","name":"Pilar","role":"Arquitetura de Software",
  "color":"red-gold","enabled":true,"order":3 }
```
(`system_prompt` não é exposto na listagem.)

## Projects

- `GET /api/projects` → `Project[]`
- `POST /api/projects` `{name, priority, status, next_action?}` → `201 Project`
- `PATCH /api/projects/{id}` `{priority?, status?, next_action?}` → `200 Project`
- `DELETE /api/projects/{id}` → `204`

```json
{ "id":"<uuid>","name":"InfraVision","priority":"high","status":"active",
  "next_action":"Revisar dashboard, logs e métricas" }
```

## Tasks

- `GET /api/tasks?project=&priority=&status=` → `Task[]` (filtros opcionais)
- `POST /api/tasks` `{project_name, title, priority}` → `201 Task` (status default `open`)
- `PATCH /api/tasks/{id}` `{status?, priority?, title?}` → `200 Task`
- `DELETE /api/tasks/{id}` → `204`

```json
{ "id":"T001","project_name":"Aurora Command Center",
  "title":"Criar interface web local","priority":"high","status":"open" }
```

## Briefing

- `POST /api/briefing/run` `{command?}` → `202 {"briefing_id":"<uuid>","status":"running"}`
  Dispara a orquestração em background (ver Spec 04).
- `GET /api/briefing/{id}` → snapshot:

```json
{ "id":"<uuid>","status":"running|completed|error","user_command":"...",
  "consolidation":null,
  "messages":[ {"agent_id":"bussola","order":1,"status":"OK",
    "summary":"...","suggested_actions":["..."]} ],
  "report_id":null }
```

- `GET /api/briefing/{id}/stream` → **SSE**. Eventos:

```txt
event: agent
data: {"agent_id":"bussola","order":1,"status":"OK","summary":"...","suggested_actions":[...]}

event: consolidation
data: {"consolidation":"1. ...\n2. ...\n3. ..."}

event: done
data: {"status":"completed","report_id":"<uuid>"}

event: error
data: {"message":"..."}
```

- `GET /api/briefings` → histórico `BriefingSummary[]` (id, status, started_at, finished_at).

## Reports

- `GET /api/reports/daily?date=YYYY-MM-DD` → `Report` (mais recente do dia se omitido).
- `GET /api/reports/{id}` → `Report` `{id, kind, date, markdown, path}`.

## Prompts

- `POST /api/prompts/codex` e `POST /api/prompts/claude-code`
  Body: `{contexto, objetivo, arquivos?:string[], regras?:string[], plano?, criterios_aceite?, testes?, como_validar?}`
  → `200 {"prompt":"<texto formatado>"}` (formato em Spec 06).

## Erros

Formato padrão: `{"detail":"mensagem"}` com status HTTP apropriado (404, 422 validação Pydantic, 409 conflito de nome, 403 bloqueio do SecurityGuard).
