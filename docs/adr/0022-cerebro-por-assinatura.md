# ADR 0022 — Cérebro da Aurora pela assinatura Claude (CLI `claude`)

**Status:** Aceito  
**Data:** 2026-11-14  
**Relacionados:** [ADR 0019](0019-aurora-claude-api-budget-and-subscription-cli.md) (API com teto + CLI do host),
ADR-0009 do Bússola (`Financeiro/docs/decisions/ADR-0009-ia-por-assinatura-cli.md`, mesmo modelo)

## Contexto

O ADR 0019 deixou a Messages API como caminho principal (teto US$ 200/mês) e o CLI `claude` só como
fallback pelo host agent (`desktop_host`), que exige host control e `CLI_CHAT_ENABLED`. O Usuário já paga a
assinatura Claude e o Bússola já resolveu o problema: `claude --print` com token de `claude setup-token`,
dentro do container, sem chave de API e sem custo por token. A Aurora passa a usar o mesmo modelo.

## Decisão

1. **`AURORA_LLM_PROVIDER`** = `claude_cli` (padrão) | `anthropic_api` | `auto`.
   - `claude_cli`: só a assinatura.
   - `anthropic_api`: comportamento do ADR 0019, inalterado (alertas 50/80/100%, degradação em 90%, bloqueio
     em 100%).
   - `auto`: tenta o CLI; só **cota/rate limit**, **CLI indisponível** (binário ausente, serviço sobrecarregado)
     ou **token ausente** caem para a API (com o teto de US$ 200). O motivo vai para o log (sem segredo) e
     para `fallback_reason` do resultado. Autenticação inválida (`Not logged in`), timeout e erro genérico
     **não** trocam de provedor: esconderiam um problema de configuração e gerariam cobrança sem aviso.
   - Terceira opção, inalterada: CLI do host agent (`desktop_host`), quando habilitado, depois de cota/
     indisponibilidade do CLI embutido (modo `claude_cli`), de falta de chave da API (modo `auto`) ou de
     bloqueio do teto.
2. **`services/claude_cli.py`** (porte do `ClaudeCliClient` do Bússola ao formato Anthropic da Aurora):
   `claude --print --output-format json --model <m> --max-turns 1 --tools "" --strict-mcp-config
   --setting-sources "" --no-session-persistence --exclude-dynamic-system-prompt-sections --system-prompt <s>`,
   prompt por stdin.
   - **Isolamento:** ambiente mínimo (`PATH`, `HOME` temporário, `LANG`, `TERM=dumb`, `NO_COLOR`,
     `CLAUDE_CODE_OAUTH_TOKEN`, `CLAUDE_CONFIG_DIR` temporário). `ANTHROPIC_API_KEY`, `AUTH_JWT_SECRET`,
     `DATABASE_URL` etc. não chegam ao processo. `cwd` é um diretório temporário vazio. `~/.claude` do host
     **não** é montado. O token é `SecretStr`, nunca vai a log, mensagem de erro ou endpoint.
   - **Ferramentas:** a CLI não fala tool calling. O prompt descreve as ferramentas e a CLI responde só com
     `{"tool": "...", "arguments": {...}}`; o cliente executa o handler da Aurora (`ToolSpec`) e devolve o
     resultado na rodada seguinte (blocos `tool_use`/`tool_result` achatados em texto). Laço limitado por
     `ANTHROPIC_TOOL_MAX_ITERATIONS`; na última rodada as ferramentas saem do prompt para forçar texto.
     Só vale como chamada a resposta que é *inteiramente* o JSON.
   - **Saída estruturada** (opcional): schema no prompt e revalidação (`required` + tipos); uma nova rodada
     corrige a resposta inválida.
   - **Modelos:** `CLAUDE_MODEL_CHIEF`/`AGENT`/`FAST`, alias (`sonnet`/`haiku`/`opus`) ou id completo;
     padrão chief/agent = `sonnet`, fast = `haiku`; consolidation segue o chief.
   - **Erros tipados** (`ClaudeCliError.kind`): `not_configured`, `unavailable`, `auth`, `quota`, `timeout`,
     `invalid_output`, `error`. Mensagem de `auth`: "rode `claude setup-token` e coloque
     CLAUDE_CODE_OAUTH_TOKEN no .env". Timeout por rodada: `CLI_TIMEOUT_SECONDS` (180).
3. **Contabilidade:** cada chamada vira linha em `llm_usage` com `provider='claude_cli'`, `source='cli'`,
   `cost_usd=0` e tokens do JSON `usage` da CLI (entrada = input + cache criado + cache lido, como no
   Bússola; cache também gravado à parte). Não entra no teto da API. **Sem migration**: `provider` e
   `source` já são strings.
4. **Endpoints** (permissão `settings.*`): `GET /api/aurora/brain/status` mantém os campos atuais e acrescenta
   `brain_provider {configured, active, fallback_reason}`, `subscription {token_configured, cli_installed,
   cli_version, connected, checked_at, message}` e `usage_by_provider`. `connected` = token presente + CLI
   instalada + último teste/uso real ok há menos de 10 min (cache em memória); o GET só roda
   `claude --version` (cache de 10 min) e **nunca** uma chamada de modelo. `POST /api/aurora/brain/test`
   exercita o provedor ativo, devolve também `fallback_reason` e atualiza o cache.
5. **Imagem:** `backend/Dockerfile` ganha `ARG AI_CLIS=claude` (estágio `node:24-slim`, instala
   `@anthropic-ai/claude-code@2.1.325` em `/opt/ai`, `PATH` inclui `/opt/ai/bin`, node copiado). Com
   `AI_CLIS=none` a imagem não tem CLI e a Aurora cai no que estiver configurado (API/host).

## Consequências

- Sem custo por token no uso normal; quem limita é o plano da assinatura (cota vira `quota`, que no modo
  `auto` aciona a API com o teto).
- O padrão mudou de API para assinatura: quem já usava a API precisa definir `AURORA_LLM_PROVIDER=anthropic_api`
  (ou `auto`) ou gerar o token. Sem token, o modo `claude_cli` responde com a mensagem clara de conexão.
- O CLI não tem `max_tokens` nem prompt caching controlável; respostas curtas dependem do prompt de sistema.
  Cada chamada é um processo novo (alguns segundos a mais que a API).
- Privacidade: retenção e treino seguem as configurações da conta Claude do usuário.
- O token de `setup-token` vale 1 ano; expirar gera `auth` e o status mostra "não conectada".

## Rollback

`AURORA_LLM_PROVIDER=anthropic_api` restaura o ADR 0019 sem mudar código nem banco.
Build com `AI_CLIS=none` remove a CLI da imagem.
