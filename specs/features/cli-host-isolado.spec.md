# CLI do host isolado da config global

Status: implementado (backend). Sem migration, sem env novo.

## Problema
`desktop_host.cli_chat` (provedor `cli-claude`, via host agent) chamava `claude -p <prompt> --tools ""` e herdava a
config global do usuário (CLAUDE.md, plugins, skills, MCP, hooks): ~131k tokens de contexto por chamada, ~5s de
latência mesmo para "oi". O `claude_cli` do container já era isolado; o host não.

## Mudança
- Host (`desktop_host._cli_chat_argv`, agente `claude`): `--setting-sources ""`, `--strict-mcp-config`,
  `--no-session-persistence`, `--system-prompt <system>` (padrão mínimo em pt-BR quando vazio), `--tools ""`,
  `--model` (quando informado). Codex inalterado, exceto que o system, sem flag própria, vai à frente do prompt.
- System separado do prompt em toda a cadeia: `llm._complete_cli` -> `desktop_host.cli_chat(system=...)` ->
  `POST /host/cli-chat` (campo opcional `system`, até 20.000 chars) -> argv.
- Env do subprocesso do host e `claude_cli.base_env`: `DISABLE_AUTOUPDATER=1` e
  `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` (nomes confirmados na doc do Claude Code).
- `claude_cli.flatten`: catálogo de ferramentas passa para o system (prefixo estável, melhor cache); o histórico e o
  schema de saída (por chamada) ficam no corpo. JSON Schema das ferramentas serializado com `sort_keys` para o
  system ser determinístico entre turnos.
- Warm-up: no startup, em task própria (`claude-cli-warmup`), `claude_cli.warmup()` roda `claude --version`
  (probe existente, cacheado). Não bloqueia o boot, cancelado no shutdown, nunca propaga erro (CLI ausente = `False`).

## Medição (CLI do host, assinatura, `claude -p "oi"`, `--tools ""`)
| Modelo | Antes | Depois |
|---|---|---|
| haiku | ~4,9s, ~131.7k tokens de contexto | ~1,9s, ~0,6k tokens |
| sonnet | 4,9-7,1s, ~131k tokens | ~2,0-2,3s, ~0,5k tokens |

## Restrições mantidas
Sem ferramentas, sem escrita, cwd neutro (`aurora-cli-chat`), sem API key (assinatura do CLI já autenticado).

## Operação
Host agent é processo do host (fora do Docker): precisa reiniciar para carregar o campo `system` e o novo argv.
Host antigo ignora `system` em silêncio (campo extra) — o modelo respondia sem a persona até o restart.

## Decisão
Isolar o CLI do host com as mesmas flags do container, separar system de prompt e mover as ferramentas para o system.
Alternativas descartadas: `--bare` (exige API key/ignora OAuth da assinatura) e manter a config global (custo de ~5s
e 130k tokens por turno). Registro em `.ai/decisions.md` fica a cargo do orquestrador.
