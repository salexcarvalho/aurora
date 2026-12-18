# Aurora L3 — Clima e alertas em tempo real

Status: implementado (backend). Município padrão: São Paulo/SP, tudo por env.

## Objetivo
Worker sem LLM (startup + a cada 10 min) que mantém previsão do tempo e alertas oficiais do município, e um endpoint de leitura para o cockpit. Alerta novo laranja/vermelho vira uma linha em `storage/alerts/alerts.jsonl` (via `aurora_alerts.emit`), uma única vez por alerta.

## Configuração (env)
`WEATHER_ENABLED=true`, `WEATHER_CITY_NAME="São Paulo"`, `WEATHER_UF=SP`, `WEATHER_IBGE=3550308`, `WEATHER_LAT=-23.55`, `WEATHER_LON=-46.63`, `WEATHER_SYNC_INTERVAL_SECONDS=600`.

## Fontes
| Fonte | URL | Notas |
|---|---|---|
| Open-Meteo | `api.open-meteo.com/v1/forecast` | atual + horário + 3 dias, `timezone=America/Sao_Paulo`; snapshot só em memória |
| INMET | `apiprevmet3.inmet.gov.br/avisos/ativos` | exige `User-Agent: Aurora/0.1`; chaves `hoje` e `futuro`; casa por geocode IBGE ou nome normalizado em `municipios` |
| Defesa Civil/IDAP | `idapfile.mdr.gov.br/idap/api/rss/cap` | Atom/CAP 1.2, ~20 MB, retém ~12h; baixado em streaming para arquivo temporário e lido com `defusedxml` `iterparse` (DTD/entidades proibidos), limpando cada entry |

Cada fonte falha isoladamente (timeout/erro HTTP/XML inválido não derruba as outras). Sem redirects no IDAP; limite de 80 MB.

Filtro do município (IDAP): `areaDesc` contendo o nome (com UF conferida quando há `/UF`), geocode IBGE na `area`, ou polígono CAP contendo lat/lon.

Cor (`color`): INMET "Perigo Potencial"=yellow, "Perigo"=orange, "Grande Perigo"=red. CAP: Moderate=yellow, Severe=orange, Extreme=red, Minor/Unknown=gray.

## Persistência
Tabela `weather_alerts` (migration `20261113_150000`, down `20261113_140000_v1_projects`): `id, source, external_id (único: inmet:<id_aviso> | idap:<identifier>), event, severity, color, starts_at, ends_at, area, description, instruction, url, first_seen_at`. Upsert por `external_id`; `first_seen_at` só na inserção; horários gravados em UTC. Alerta novo orange (`importante`) / red (`urgente`) ainda ativo => 1 linha em `alerts.jsonl`; reprocessar não repete.

## Contrato — `GET /api/aurora/weather` (permissão `integrations.read`)
```json
{
  "location": {"name": "str", "uf": "str", "ibge": "str", "lat": 0.0, "lon": 0.0},
  "updated_at": "iso|null",
  "current": {"time": "iso", "temperature_c": 0.0, "apparent_c": null, "humidity": null,
              "precipitation_mm": null, "wind_kmh": null, "weather_code": null, "description": "PT-BR"} ,
  "hourly": [{"time": "iso", "temperature_c": 0.0, "precipitation_probability": null,
              "precipitation_mm": null, "weather_code": null}],
  "daily": [{"date": "YYYY-MM-DD", "t_min": 0.0, "t_max": 0.0, "precipitation_sum_mm": null,
             "precipitation_probability_max": null, "weather_code": null, "description": "PT-BR"}],
  "alerts": [{"id": 1, "source": "inmet|idap", "event": "str", "severity": "str",
              "color": "yellow|orange|red|gray", "starts_at": "iso|null", "ends_at": "iso|null",
              "area": "str", "description": "str|null", "instruction": "str|null", "url": "str|null"}]
}
```
- `current` pode ser `null` (antes do primeiro sync ou se o Open-Meteo falhar); `hourly`/`daily` ficam `[]`.
- `hourly`: até 12 itens a partir da hora cheia atual (America/Sao_Paulo); `daily`: 3 itens; horários com offset `-03:00`.
- `alerts`: só ativos (`ends_at` nulo ou futuro), do mais grave (red) ao menos grave, depois por início.
- `description`: texto PT-BR do código WMO.

## Testes e checagem
`backend/tests/test_weather_alerts.py`, `backend/tests/test_weather_sync.py` (sem rede; fixtures reais recortadas em `backend/tests/fixtures/weather/`, edições documentadas na docstring). Checagem real: `cd backend && python scripts/check_weather_sources.py` (não grava no banco).

## Limitações
- O link de alerta INMET aponta para o portal (`alertas2.inmet.gov.br`); não há URL por aviso verificada.
- Previsão é snapshot em memória: após reiniciar, `current` fica `null` até o primeiro sync (segundos).
