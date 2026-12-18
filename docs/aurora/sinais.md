# Sinais da Aurora (contrato para Hermes, Iara e scripts)

A Aurora recebe avisos de fora (e-mail importante, PR para revisar, tarefa atribuída, novidade do radar)
por **arquivos JSONL**, sem API nem token. O heartbeat do backend lê esses arquivos a cada 5 minutos e
decide o que interrompe o usuário (sino e Telegram) e o que só entra no resumo.

## Onde gravar

`storage/signals/<source>.jsonl`, uma linha JSON por sinal (no container: `/app/storage/signals`, volume
`./storage/signals`). Um arquivo por produtor: `outlook.jsonl`, `azure.jsonl`, `radar.jsonl`. Pasta
configurável por `SIGNALS_DIR`. A pasta é pessoal e está no `.gitignore`.

## Formato da linha

| Campo | Tipo | Regra |
|---|---|---|
| `at` | string ISO8601 **com fuso** | quando o fato aconteceu (sem fuso = Brasília). Use "agora" |
| `source` | string | `[a-z0-9._-]`, igual ao nome do arquivo (`outlook`, `azure`, `radar`...) |
| `kind` | string | tipo do sinal (`email_importante`, `pr_review`, `task_atribuida`, `novidade`...) |
| `severity` | `info` \| `warning` \| `critical` | ver "O que interrompe" |
| `title` | string, até 200 | o que o usuário lê no sino. Obrigatório |
| `body` | string, até 1000 | detalhe curto (motivo, projeto). Pode ser vazio |
| `dedupe_key` | string, até 120 | mesma chave = mesmo assunto, não reemite. Sem chave, a Aurora deriva uma de `source+kind+title+at` (então cada linha vira um aviso novo) |
| `data` | objeto, até 4 KB | detalhes. `url` ou `action_url` (http/https) viram o link do card "Agora" |

`severity` vira o nível do `alerts.jsonl` (sino/Telegram): `info` -> `info`, `warning` -> `importante`,
`critical` -> `urgente`.

## O que interrompe (regra do PLANO)

- `warning` e `critical`: exigem decisão do usuário agora. Viram alerta (`importante` / `urgente`).
- `info`: item de resumo. Nunca gera alerta; aparece no card "Agora" (6 h) e no resumo do fim do expediente.
- **Silêncio 22h-7h** (Brasília): só `critical` interrompe. Os `warning` acumulam e saem quando o silêncio
  acaba; mais de 3 acumulados saem como um único alerta "N avisos acumulados durante o silêncio".

Escolha `warning` só para o que precisa de ação ou decisão. Aviso que é só "bom saber" é `info`.

## Dedupe

O heartbeat guarda cada `dedupe_key` já emitida por 48 h (`AURORA_HEARTBEAT_DEDUPE_TTL_HOURS`) em
`storage/signals/.heartbeat-state.json`. Reemitir a mesma chave dentro do TTL não gera novo alerta; depois
do TTL, se a linha ainda estiver no arquivo e recente, avisa de novo. Use chaves estáveis por assunto:
`outlook:<message-id>`, `azure:pr:<id>`, `azure:task:<id>`. Quando o assunto muda de verdade (PR recebeu
novo commit e precisa de novo review), mude a chave (`azure:pr:12:r2`).

O heartbeat só olha sinais com `at` até 6 h antes do último ciclo: grave `at` = agora, não uma data antiga.

## E-mail (`source=outlook`): nunca o corpo

Só remetente, assunto e motivo. A Aurora saneia na leitura e na gravação:

- `data` passa por allowlist: `from`, `sender`, `remetente`, `subject`, `assunto`, `reason`, `motivo`, `url`,
  `action_url`, `importance`. Qualquer outra chave (`body`, `html`, `conteudo`...) é descartada.
- `body` que pareça HTML é descartado; texto é truncado em 300 caracteres. Coloque no `body` o **motivo** de
  ser importante ("pede aprovação até hoje"), não o texto do e-mail.

## Exemplos

```json
{"at":"2026-11-14T09:12:00-03:00","source":"outlook","kind":"email_importante","severity":"warning","title":"E-mail de Maria (Financeiro): contrato para assinar","body":"Pede assinatura até hoje","dedupe_key":"outlook:AAMkAD-123","data":{"from":"maria@example.com","subject":"Contrato para assinar","reason":"prazo hoje","url":"https://outlook.office.com/mail/id/AAMkAD-123"}}
{"at":"2026-11-14T10:03:00-03:00","source":"azure","kind":"pr_review","severity":"warning","title":"PR #482 aguarda seu review","body":"Projeto Corp / api","dedupe_key":"azure:pr:482","data":{"url":"https://dev.azure.com/org/proj/_git/api/pullrequest/482"}}
{"at":"2026-11-14T10:05:00-03:00","source":"azure","kind":"task_atribuida","severity":"warning","title":"Task 5531 atribuída a você","body":"Prazo: sexta","dedupe_key":"azure:task:5531","data":{"url":"https://dev.azure.com/org/proj/_workitems/edit/5531"}}
{"at":"2026-11-14T07:15:00-03:00","source":"radar","kind":"novidade","severity":"info","title":"Radar IA: 5 itens do dia","body":"","dedupe_key":"radar:2026-11-14","data":{}}
```

Produção fora do ar ou segurança: `severity":"critical"` (interrompe até de madrugada).

## Como gravar com segurança

Vários processos podem gravar ao mesmo tempo: use **`flock` exclusivo** no arquivo `<source>.lock` (na mesma
pasta) enquanto anexa a linha em `<source>.jsonl`. A CLI e o backend fazem isso. Não reescreva o arquivo: só
anexe.

### CLI (stdlib, sem dependências)

```bash
python3 scripts/signals/emit_signal.py --source azure --kind pr_review --severity warning \
  --title "PR #482 aguarda seu review" --body "Projeto Corp / api" \
  --dedupe-key azure:pr:482 --data '{"url": "https://dev.azure.com/org/proj/_git/api/pullrequest/482"}'
```

Opções: `--at` (ISO8601 com fuso; padrão agora), `--dir` (padrão: env `SIGNALS_DIR`, senão
`storage/signals`). Saída 0 = gravou; 2 = sinal inválido (nada é gravado); 1 = erro de E/S. No host, o
caminho é `<repo>/storage/signals` (o mesmo volume que o container enxerga).

## Rotação

Quando `<source>.jsonl` passa de 5 MB, o próximo `append` o renomeia para
`<source>.<AAAAMMDDhhmmss>.jsonl.old` (fora do `*.jsonl`, a Aurora não lê) e recomeça um arquivo novo. A
leitura considera no máximo as últimas 5000 linhas de cada arquivo. Apague os `.old` quando quiser.

## Leitura tolerante

Linha com JSON quebrado, sem `title`, com `severity` fora do contrato ou `at` inválido é **pulada** (só a
contagem aparece em `skipped_lines`), nunca derruba o heartbeat. Erro do produtor não afeta os demais.

## API (somente leitura, dono da Aurora)

- `GET /api/aurora/signals?since=<ISO>&limit=50`: sinais recentes (mais novo primeiro).
- `GET /api/aurora/now`: até 5 itens para o card "Agora":
  `{generated_at, quiet_hours, items:[{id, source, kind, severity, title, body, at, action_url}]}`,
  ordenado por severidade (critical > warning > info) e, dentro dela, do mais recente ao mais antigo.
  Mistura sinais abertos, reunião nos próximos 60 min, conflitos de agenda e alertas `importante`/`urgente`
  das últimas 12 h do `alerts.jsonl` (uptime, clima, execuções do Orca), sem repetir o que o heartbeat já
  transformou em alerta.

## O que o heartbeat faz além dos sinais

- **Reunião em 10 minutos** e **conflito novo de agenda**: alerta `importante`, uma vez por reunião/conflito.
- **Reunião que começou sem o Meetbot gravando**: ainda **não** é coberto. O Meetbot só informa, para a Aurora,
  se a agenda foi enviada (`meetbot_sync.get_status`), não se está gravando. Quando o Meetbot expuser o estado
  de gravação, a regra entra em `aurora_heartbeat.py`.
- Uptime, clima e execuções do Orca já escrevem no `alerts.jsonl`; o heartbeat não os reemite (evita sino
  duplicado). Eles aparecem no card "Agora" e no resumo de fim de expediente.
- **Resumo de fim de expediente** (seg-sex, a partir das 18:10): `storage/briefings/AAAA-MM-DD-fim.md`
  (commits e PRs do dia, execuções do Orca, incidentes, pendências para amanhã) e 1 alerta `info`.
  Idempotente. O parágrafo de abertura é opcional (modelo fast, só com números); sem LLM o resumo sai igual.
  `project_git` expõe só o commit de HEAD de cada projeto: "commits do dia" = projetos cujo HEAD é de hoje.

## Configuração

`SIGNALS_DIR`, `AURORA_HEARTBEAT_ENABLED` (true), `AURORA_HEARTBEAT_INTERVAL_SECONDS` (300),
`AURORA_HEARTBEAT_DEDUPE_TTL_HOURS` (48), `AURORA_ENDOFDAY_ENABLED` (true).
