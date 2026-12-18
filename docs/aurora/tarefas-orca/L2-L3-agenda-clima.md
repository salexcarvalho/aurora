Você está no repositório da Aurora, que está evoluindo para o assistente AURORA (assistente operacional do usuário). Responda e commite em PT-BR. Leia CLAUDE.md, AGENTS.md e o plano /home/user/.hermes/plans/2026-11-13-retomada/Aurora-AURORA-PLANO.md (fases L2 e L3).

TAREFA L2+L3: AGENDA INTEGRADA + CLIMA E ALERTAS EM TEMPO REAL (backend, componentes e páginas, com testes)

Arquivos proibidos, porque há tarefas paralelas mexendo neles:
- frontend/src/pages/Dashboard.tsx
- frontend/src/components/AppLayout.tsx
- frontend/src/router.tsx
- frontend/src/config/cockpitCards.ts
- VoiceOrb.tsx, ReactiveVoiceCore.tsx, hud/BootOverlay.tsx

Crie os componentes e as páginas exportados, prontos para plugar. A integração liga tudo depois. No final, descreva exatamente o que precisa ser adicionado nesses arquivos.

L2 — AGENDA DO OUTLOOK DENTRO DO Aurora
- Fonte: arquivos JSON gravados por um coletor externo em storage/agenda/ (no host: /home/user/Pessoal/aurora/storage/agenda).
  - Arquivos: latest.json com {schema_version, captured_at, source:"outlook-web", days[], events[]} e um YYYY-MM-DD.json por dia.
  - Cada evento tem: title, start, end (ISO -03:00), all_day, organizer, status (Busy/Tentative/Free…), recurring, teams, canceled.
  - Veja exemplos reais no diretório. NÃO commite esses dados.
- Montar no compose: ./storage/agenda:/app/storage/agenda:ro. Criar a config agenda_dir no mesmo padrão de radar_ia_dir.
- Criar o worker periódico, no mesmo padrão dos dispatchers de main.py:
  - Roda a cada 10 min e no startup.
  - Faz upsert em calendar_events com uma IntegrationAccount própria (provider "outlook-web", criada se não existir, vinculada ao owner).
  - provider_event_id = sha256(title|start).
  - Eventos que sumiram dentro da janela coberta pelo arquivo são removidos ou marcados como cancelados.
  - Respeite a constraint uq_calendar_account_event.
- Criar o endpoint GET /api/aurora/agenda/today?date=, que devolve:
  - eventos do dia, sem Free e sem cancelados;
  - conflitos (pares sobrepostos);
  - blocos livres ≥ 60 min entre 08:00 e 18:00;
  - horas ocupadas;
  - próximo evento.
- Componente AgendaTodayCard (frontend/src/components/cockpit/) e melhoria da página Calendar para mostrar os eventos do Outlook com conflito e Tentative destacados.

L3 — CLIMA E ALERTAS (São Paulo/SP: IBGE 3550308, lat -23.55, lon -46.63, configurável por env)
- Worker a cada 10 min (sem LLM), com três fontes:
  - (a) Open-Meteo forecast: atual + 12h horárias + 3 dias.
  - (b) INMET: GET https://apiprevmet3.inmet.gov.br/avisos/ativos. Exige User-Agent próprio ("Aurora/0.1"); com UA de curl a conexão cai. Filtrar os avisos que citam o município (por nome ou geocode) em "hoje" e "futuro". Severidades: Perigo Potencial = amarelo, Perigo = laranja, Grande Perigo = vermelho.
  - (c) Defesa Civil IDAP: https://idapfile.mdr.gov.br/idap/api/rss/cap, Atom com CAP 1.2, cerca de 20 MB, guarda só ~12h. Use streaming/iterparse, filtre pelo município (areaDesc/geocode IBGE) e persista os alertas porque o feed expira.
- Criar a tabela weather_alerts com migration Alembic. ATENÇÃO: o head atual é 20261113_120000 (llm_usage); encadeie a partir dele.
  - Campos: source, external_id único, event, severity, color, starts_at, ends_at, area, description, instruction, url, first_seen_at.
- Alerta novo de cor laranja ou vermelha no município: gravar uma linha em storage/alerts/alerts.jsonl. O formato já existe: {"at","level","title","body"}, com level "urgente" para vermelho e "importante" para laranja. Grave uma única vez por alerta.
- Endpoints: GET /api/aurora/weather (agora, próximas horas, 3 dias e alertas ativos).
- Componentes: WeatherAlertsCard (cockpit) e página WeatherPage.
- Testes pytest com fixtures reais. Salve amostras pequenas: recorte do JSON do INMET e um XML CAP do IDAP com 2 entries, 1 delas do município. Sem rede nos testes.

VALIDAÇÃO OBRIGATÓRIA (relate os números reais):
- pytest completo e ruff (em app/ e tests/)
- vitest, lint e build do frontend
- alembic upgrade head num banco descartável:
  - dentro do container: docker exec jarvis-db psql -U jarvis -c 'create database aurora_l23_test'
  - rode a migration com DATABASE_URL apontando para ele
  - depois drop
- NÃO rode docker compose up e NÃO reinicie o stack principal.
- Faça uma chamada real às fontes (INMET, IDAP, Open-Meteo) por script, só para conferir o parser, e informe quantos alertas vieram para o município.

Commits pequenos nesta branch, sem push. Termine com um resumo de 15 linhas com a lista do que plugar nos arquivos proibidos.
