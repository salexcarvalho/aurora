# Aurora L2 — Agenda do Outlook

## Objetivo
Trazer a agenda do Outlook (coletada fora do Aurora) para dentro da Aurora: sync para o banco e visão do dia com conflitos, janelas livres e horas ocupadas.

## Fonte
JSONs em `storage/agenda/` (`AGENDA_DIR`, somente leitura no Docker; fora do git):
- `latest.json`: `{schema_version, captured_at, source:"outlook-web", days[], events[]}`
- `YYYY-MM-DD.json`: um dia (mesmo formato, com `date` no lugar de `days`)
- Evento: `title, start, end` (ISO `-03:00`), `all_day, organizer, status` (Busy/Tentative/Free...), `recurring, teams, canceled`.

## Sync (`services/agenda_sync.py`)
- Worker no lifespan (`dispatcher.start()/stop()`): roda no startup e a cada `AGENDA_SYNC_INTERVAL_MINUTES` (padrão 15; 0 desliga).
- Conta própria `IntegrationAccount(provider="outlook-web", status="local_file")` do usuário owner; fora do polling OAuth.
- Upsert em `calendar_events` com `provider_event_id = sha256("{title}|{start}")` (respeita `uq_calendar_account_event`); idempotente.
- Eventos `canceled` gravados com `status="cancelled"`.
- Eventos da conta que sumiram do arquivo DENTRO da janela coberta (`days[]` ou min/max das datas) são REMOVIDOS; fora da janela nada é tocado.
- Arquivo ausente/JSON inválido: aviso no log, sem crash.

## API
`GET /api/aurora/agenda/today?date=YYYY-MM-DD` (default: hoje em America/Sao_Paulo). Permissão `integrations.read`. Sem arquivo: 200 com listas vazias e `captured_at: null`.

```
{
 "date": "YYYY-MM-DD", "captured_at": str|null,
 "events": [{"id","title","start","end","all_day","organizer","status","recurring","teams","conflict"}],
 "conflicts": [{"a_id","b_id","a_title","b_title","overlap_minutes"}],
 "free_blocks": [{"start","end","minutes"}],
 "busy_hours": float,
 "next_event": <event>|null
}
```
Regras (`services/agenda_view.py`, função pura `build_day_view`):
- `events`: do dia, sem `Free` e sem cancelados, ordenados por início. `id` = o sha256 acima.
- `conflicts`: pares sobrepostos (>= 1 min); `all_day` não conta.
- `busy_hours`: união dos intervalos ocupados (sem dupla contagem), 2 casas.
- `free_blocks`: janelas >= 60 min entre 08:00 e 18:00 locais.
- `next_event`: se `date` é hoje, primeiro com `start > agora`; senão, primeiro do dia.

## Testes
`backend/tests/test_agenda.py` + `backend/tests/fixtures/agenda/latest.json` (dados sintéticos).
