# Agenda fresca, link da reunião e TTS aquecido

## Objetivo
Aurora responde a agenda sabendo quão fresca ela é, expõe o link da reunião quando a fonte o fornece e fala a primeira frase sem a latência do edge-tts frio.

## Achados
- Fonte da agenda: snapshot JSON (`storage/agenda/latest.json`) gravado por um coletor EXTERNO do Outlook web, fora deste repositório. O backend só lê. O worker `agenda_sync.dispatcher` já existia (boot + periódico), mas o coletor não renova o arquivo sozinho: o snapshot atual tem `captured_at` de 13/11.
- O snapshot NÃO traz link de reunião: só o booleano `teams`.
- Bug no TTS: `edge_tts.Communicate` exige `int` nos timeouts; o código passava `float`, então toda síntese real caía em `VoiceUnavailable` (503). Os testes mascaravam isso com um fake.

## Requisitos
1. `AGENDA_SYNC_INTERVAL_MINUTES` (default 15; 0 desliga o worker; substitui `AGENDA_SYNC_INTERVAL_SECONDS`). Roda no boot sem bloquear o lifespan.
2. `aurora_context` (agenda e resumo) acrescenta "Agenda sincronizada às HH:MM." (com data se não for hoje). Snapshot com mais de 2 h: "ATENÇÃO: ... pode estar desatualizada". O worker loga `agenda_snapshot_stale` (sem conteúdo).
3. `agenda_view` captura `join_url` (chaves `join_url`, `joinUrl`, `online_meeting_url`, `onlineMeetingUrl`, `teams_url`; só http/https, sem espaço, até 2048 chars) e o expõe em `events[].join_url` (null quando ausente). Nunca é logado nem enviado ao LLM; não vai ao banco (sem coluna, sem migration).
4. TTS: `tts_edge.warmup()` no boot (task `tts-warmup`, best-effort) sintetiza as frases fixas com a voz da Aurora no LRU. `AURORA_TTS_WARMUP=false` desliga. Timeouts do edge-tts sempre `int`.

## Decisão
- Não criar novo scheduler: reaproveitar `AgendaDispatcher`, trocando a unidade para minutos.
- Frescor vem de `captured_at` (momento da coleta), não do instante da leitura pelo backend, para detectar coletor parado.
- O link da reunião fica fora do contexto do LLM e do banco; só a API de agenda o devolve.
- Renovar o snapshot continua responsabilidade do coletor externo (ver "Pendência do usuário").

## Pendência do usuário
- Agendar o coletor do Outlook (cron/systemd no host) para regravar `storage/agenda/latest.json` a cada 15 min.
- Para ter o link: fazer o coletor gravar `join_url` (ex.: `onlineMeeting.joinUrl`) em cada evento.

## Testes
`tests/test_agenda.py`, `tests/test_aurora_context.py`, `tests/test_tts_edge.py` (mocks e tmp; nunca `storage/agenda` real).
