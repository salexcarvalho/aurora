# Aurora — System-first (agenda e tarefas internas antes de responder)

Status: implementado (backend). Base: `aurora-l2-agenda.spec.md`, ADR 0022 (LLM da Aurora).

## Problema
"Quais são as minhas reuniões segunda-feira?" -> a Aurora ignorou a agenda do Aurora e respondeu que não tinha acesso ao Gmail. A agenda interna (`storage/agenda/latest.json`, ferramenta `agenda`) só era consultada se o LLM decidisse chamar a ferramenta, e o prompt não proibia alegar falta de acesso.

## Comportamento
1. `backend/app/services/aurora_context.py` (novo, sem LLM): detecta intenção de agenda (agenda, reunião/reuniões, compromisso, evento, calendário) e de tarefas (tarefa, pendência, afazeres).
2. Resolve a data em pt-BR no fuso do app (America/Sao_Paulo): hoje, amanhã, depois de amanhã, ontem, dia da semana (próxima ocorrência; "segunda" numa segunda = hoje; "próxima/que vem" = +7), "segunda da semana que vem", semana que vem / esta semana (até 7 dias), `dd/mm[/aaaa]`, `dia N`, ISO. Sem data = hoje.
3. Lê o snapshot local (`agenda_sync.load_snapshot_for_day` + `agenda_view.build_day_view`, em thread) e, para tarefas, as abertas com prazo até o fim do período (atrasadas incluídas, máx. 8).
4. `aurora_chat.chat` anexa o bloco `[Contexto interno do Aurora ...]` ao turno do usuário (nunca ao system prompt, que segue estável para o prompt caching; nunca ao histórico gravado). Entra em `context_ms` do log `aurora_chat_timing` (formato inalterado).
5. Três estados para a agenda: com eventos (lista horário/título/conflito/Teams); vazio comprovado (snapshot cobre o dia: "nenhum evento"); sem dados (sem snapshot ou dia fora da janela: "SEM DADOS sincronizados", proibido afirmar vazio).
6. Só o dono da agenda recebe o bloco de agenda (mesma regra da ferramenta e do router).
7. Títulos de eventos/tarefas são dados de terceiros: dentro de `<<<DADOS_NAO_CONFIAVEIS fonte=...>>>`, com segredos mascarados e título truncado em 80 caracteres.
8. Falha na consulta interna é registrada (`aurora_internal_context_failed`) e o chat segue sem o bloco.

## Prompt
`aurora_identity.TOOL_INSTRUCTIONS`, regra 6 "System-first": consultar o Aurora antes de alegar falta de acesso; usar o bloco de contexto; agenda vazia = "na agenda do Aurora não há ..." e só então citar que Gmail/Google Calendar não estão conectados. A regra de voz (1-2 frases) é mantida.

## Critérios de aceite (testados em `backend/tests/test_aurora_context.py`)
- "segunda-feira" resolve para a data correta (e variantes de data relativa/explícita/semana).
- Contexto lista os eventos reais do dia (e só dele); caso vazio; caso sem snapshot não afirma vazio.
- Delimitador falso no título é neutralizado; segredo mascarado.
- Chat injeta o contexto no turno, não grava no histórico e não altera o system prompt.
- Prompt contém a regra system-first e continua sem data/hora.

## Fora de escopo
Gmail/Google Calendar (não integrados); e-mails; escrita na agenda; cache do bloco (leitura local de arquivo é barata).
