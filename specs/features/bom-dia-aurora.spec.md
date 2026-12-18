# Aurora, bom dia / boa tarde / boa noite

**Status:** In Progress (backend)
**Created:** 2026-11-15
**Agent roles:** backend-agent (este PR), frontend-agent (cockpit e voz, PR separado), qa-agent

---

## Objective

Rotina "Aurora, bom dia" do usuário: ao cumprimentar a Aurora (bom dia, boa tarde ou boa noite) ou no horário do
worker, ela entrega clima detalhado, reuniões e cobertura do Meetbot, atividades do Azure DevOps na sprint,
top 3 projetos em andamento e um texto falado curto (cerca de 60 s). Estende `services/morning_briefing.py`.

## User Story

Como Usuário, quero cumprimentar a Aurora e ouvir um resumo objetivo do que importa agora (ou amanhã, à noite),
para começar o expediente sem abrir cinco telas e sem esquecer de gravar reuniões importantes.

## Contrato do JSON (`GET /api/aurora/briefing/today`)

Campos novos em relação ao resumo da manhã de V6a (os antigos continuam):

| Campo | Descrição |
|---|---|
| `period` | `morning` \| `afternoon` \| `night` |
| `scope` | `today` (manhã, tarde) \| `tomorrow` (noite) |
| `target_date` | dia a que o conteúdo se refere (hoje ou amanhã) |
| `greeting` | "Bom dia" / "Boa tarde" / "Boa noite", pela **hora real** (America/Sao_Paulo) |
| `speech` | texto falado em pt-BR (ver "Fala") |
| `acknowledged_at` | ISO ou `null`: 1ª ativação do dia do usuário (não vai para o arquivo) |

`sections` ganha `meetings`, `azure_devops` e `projects` (além de `agenda`, `weather`, `uptime`, `radar`, `tasks`).
Cada seção é isolada por `_safe`: falha vira `{available:false}` e o resto sai normalmente.

### Período e escopo

- Padrão pela hora local: `<12h` manhã, `12h-18h` tarde, `>=18h` noite. `?period=` força.
- **morning**: dia todo de hoje. **afternoon**: hoje, só reuniões com início `>= agora` e chuva só nas horas restantes.
  **night**: `scope=tomorrow`: clima, reuniões e cobertura do Meetbot de amanhã (`GET ...?date=amanhã`); Azure,
  projetos, tarefas e uptime iguais.
- Persistência por (data de geração, período): `YYYY-MM-DD.json` (manhã, formato antigo) e
  `YYYY-MM-DD-afternoon.json` / `-night.json`. Cache e "stale" valem por esse par.

### weather

`{temp_now, temp_min, temp_max, rain:{will_rain, prob_max, periods:["14h-17h"]}, alerts:[{level, event, start, end}],
has_yellow_alert, max_alert_level, city:{city_name, uf, lat, lon, source}}` mais as chaves antigas (`location`,
`current`, `today`). `temp_now` é `null` à noite (previsão de amanhã). `periods` agrupa horas contíguas com
probabilidade `>= 50%` ou `>= 0,5 mm` (fim exclusivo: 14h, 15h, 16h = `14h-17h`). `level`: `amarelo`, `laranja`,
`vermelho` (cinza não entra). `alerts` só traz o que cobre o dia-alvo. `has_yellow_alert` = existe alerta amarelo.

**Fonte única da cidade.** `PersonalSettings.weather_city`, se definida, manda no `weather_sync` (previsão e
filtro de alertas) e no Bom dia. As coordenadas vêm da geocodificação do Open-Meteo, uma vez, e ficam em
`weather_latitude/longitude` (o `PUT /api/personal/settings` as zera ao trocar a cidade). Sem cidade do usuário
valem `WEATHER_CITY_NAME/UF/IBGE/LAT/LON`. A UF vem do sufixo ("São Paulo-SP") ou da geocodificação.
Cidade do usuário não traz IBGE: alertas casam por nome + UF e polígono (o IBGE do ambiente só vale se a cidade
é a mesma). O snapshot do Open-Meteo é etiquetado com (lat, lon); se a cidade mudou, o Bom dia refaz a previsão.
Limitação conhecida: alertas já persistidos da cidade anterior expiram sozinhos (`ends_at`).

### azure_devops (somente leitura)

`{configured, items[], count, error?}`; item: `id, title, state, type, project, iteration, due, url`.
REST 7.1, PAT em Basic. Por projeto (a macro `@CurrentIteration` exige contexto de time): `POST
{org}/{projeto}/_apis/wit/wiql` com `[System.AssignedTo] = @Me AND [System.IterationPath] = @CurrentIteration AND
[System.State] NOT IN ('Closed','Done','Removed')`, depois `POST {org}/_apis/wit/workitemsbatch`. Sem filtro de
projetos, lista `GET {org}/_apis/projects`. `due` = `Microsoft.VSTS.Scheduling.DueDate` ou `TargetDate`. Só `GET`
e os dois `POST` de consulta são permitidos (lista fixa no código; outra coisa levanta antes de sair da máquina).
httpx assíncrono, timeouts 15 s/8 s. Erros viram mensagens curtas sem corpo de resposta. O PAT é cifrado com
`integration_vault` (AES-GCM, contexto `azure-devops-pat:<user_id>`; é o cofre das credenciais de integração),
write-only e nunca logado. Ferramenta da Aurora: `azure_atividades` (R0, leitura, `untrusted`).

### meetings (cobertura do Meetbot)

Agenda do dia-alvo (`agenda_view`, id do evento = sha256(título|início)) cruzada com
`GET {MEETBOT_URL}/api/agent/meetings?date=YYYY-MM-DD` (`Bearer MEETBOT_AGENT_TOKEN`). Casamento: `icalUid == id`,
senão `join_url` normalizado (host + caminho, sem query), senão título + início. `kind`: `daily` (daily, standup,
stand-up), `retro` (retro, retrospectiva) ou `regular` (regex sem caso e sem acento). `recording` = casou, não
`skipRecording` e `status` não começa com "skip". `missing_recording` = reuniões `regular` online não gravando.
Reunião sem link e sem correspondência não é gravável e não entra no aviso (desvio consciente do enunciado, para
não alertar "Almoço"). Endpoint 404, token ausente ou rede fora: `{available:false, reason}` (as reuniões saem
com `matched/recording` nulos e sem aviso).

### projects

Top 3 de `projects` com `status in (active, mvp)`, ordenados por: atividade git nos últimos 14 dias, prioridade e
data do último commit. Cada um: `name, group, restricted, priority, last_activity, last_activity_subject,
next_action, suggestion`. A sugestão é determinística (próxima pendência de `o_que_falta`, senão mudanças não
commitadas, senão a `next_action` cadastrada). Sem LLM (nenhuma chamada a provedor). Projetos `corp`/restritos
só são lidos.

### Fala (`speech`)

Saudação + nome de exibição do usuário (`User.name`, primeiro nome; nunca fixo) > clima (temperatura, faixas de
chuva, alerta de maior nível) > reuniões e quais **não** gravam (dailies e retros ignoradas) > Azure (contagem e 3
títulos) > 1 sugestão de projeto. Limite de 900 caracteres: descarta do fim para o começo.

## Endpoints

| Rota | Permissão | Notas |
|---|---|---|
| `GET /api/aurora/briefing/today?period=&refresh=` | `integrations.read` + owner | gera se não existir; `refresh=true` refaz se `> 30 min` |
| `POST /api/aurora/briefing/today/refresh?period=` | idem | refaz se o do período tem `> 30 min`; sem novo alerta de sino |
| `POST /api/aurora/briefing/today/ack` | idem | `{acknowledged_at}`; idempotente (devolve a 1ª ativação) |
| `GET /api/aurora/morning/settings` | `integrations.read` + owner | ver abaixo |
| `PUT /api/aurora/morning/settings` | `integrations.manage` + owner | campos ausentes não mudam |
| `POST /api/aurora/morning/azure/test` | `integrations.manage` + owner | `{ok, user_display_name?, count?, error?}` |

Settings: `{enabled, run_at:"HH:MM", weekdays:[0-6], speak_on_greeting, weather:{city_name, uf, lat, lon,
source:"user"|"env"}, azure:{organization, projects[], pat_configured}, meetbot:{url, enabled, last_sent_at,
last_error, consecutive_failures}}`. `PUT` aceita `azure_pat` (write-only; `""` limpa), `azure.organization`
(nome ou URL `https://dev.azure.com/org`), `azure.projects` e `weather.city_name` (grava em `PersonalSettings`).
O teste aceita os mesmos campos no corpo (opcionais) para validar antes de salvar.

**Ack diário.** `morning_briefing_acks (user_id, ack_date)` com a data local de São Paulo: a rotina automática da
voz só toca na 1ª ativação do dia; no dia seguinte a data muda e o ack zera.

**Worker.** Lê `enabled`, `run_at` e `weekdays` de `morning_settings` do owner a cada 5 min (mudança vale sem
reiniciar), com fallback em `MORNING_BRIEFING_ENABLED/RUN_AT/WEEKDAYS` (padrão 07:10, seg-sex). A variável
`MORNING_BRIEFING_ENABLED=false` continua sendo a chave geral (o worker nem sobe).

## Acceptance Criteria

- [ ] AC1: weather traz `temp_now/min/max`, `rain.periods` das horas, `alerts` por nível e `has_yellow_alert`.
- [ ] AC2: com `PersonalSettings.weather_city` definida, previsão e alertas usam essa cidade (coordenadas em cache).
- [ ] AC3: `azure_devops` devolve os itens da iteração corrente e nunca devolve nem loga o PAT; só leitura.
- [ ] AC4: `meetings` marca `recording`, ignora dailies/retros no aviso e degrada para `available:false`.
- [ ] AC5: `projects` lista até 3 projetos com sugestão determinística.
- [ ] AC6: `speech` abre com a saudação certa pela hora real e o nome do usuário, e cabe em 900 caracteres.
- [ ] AC7: `period` padrão pela hora; manhã/tarde/noite com escopo, reuniões e chuva corretos.
- [ ] AC8: refresh só refaz com mais de 30 min; cache por (data, período).
- [ ] AC9: settings GET/PUT/teste exigem autenticação e permissão; o PAT jamais aparece na resposta.
- [ ] AC10: ack é idempotente, isolado por usuário e zera no dia seguinte.
- [ ] AC11: migration `20261115_120000_morning_settings` com downgrade; cabeça única do Alembic.

## Out of Scope

- NOT: escrever no Azure DevOps (nem comentar, nem mudar estado). Corp é somente leitura.
- NOT: sugestões de projeto geradas por LLM (só determinístico neste PR).
- NOT: frontend e voz (PR do agente de frontend) e o endpoint do Meetbot (outro repositório).
- NOT: remover `PersonalSettings.digest_auto/digest_speak`.

## Technical Notes

- `PersonalSettings.digest_auto` e `digest_speak` não são consumidos por lógica do backend: só são gravados/lidos
  por `routers/personal.py` e expostos ao cockpit. A decisão de remover ou religar à voz fica com o frontend.
- Sonar: sem `print`, sem `except` vazio, sem segredo em código; erros do Azure são rótulos curtos.

## Affected Systems

| System | Impact |
|--------|--------|
| `backend/app/services/` | `morning_briefing` (período, novas seções), `azure_devops`, `meetbot_coverage`, `morning_weather`, `morning_projects`, `morning_speech`, `morning_settings`, `weather_location`, `weather_sync`, `aurora_tools` |
| `backend/app/routers/` | `aurora_briefing` (refresh, ack, period), `aurora_morning` (novo) |
| `backend/app/models/` + `migrations/` | `MorningSettings`, `MorningBriefingAck` |

## Dependencies

- Blocked by: endpoint `GET /api/agent/meetings` do Meetbot (contrato fixo; sem ele a seção degrada).
- Related: `specs/features/metricas-negocio.spec.md` (DRAFT).

## Validation

```bash
cd backend && python -m pytest -q
~/.local/bin/ruff check app tests
```
