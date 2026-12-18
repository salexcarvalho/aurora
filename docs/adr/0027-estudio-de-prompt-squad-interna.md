# ADR 0027 — Estúdio de Prompt: squad interna, perfil `studio` e lançamento aprovado

**Status:** Accepted  
**Data:** 2026-11-15  
**Relação:** estende o [ADR 0022](0022-cerebro-por-assinatura.md) (cérebro por assinatura) e o
[ADR 0024](0024-sessao-orquestradora-opus.md) (sessão orquestradora); o lançamento (fases 3 e 4) usa o
[ADR 0021](0021-aurora-v3-execucao-via-orca.md) (execução no Orca) e o [ADR 0026](0026-agentes-locais-por-aplicativo-no-host-agent.md)
(agentes locais, política R2). Spec: `specs/features/estudio-prompt.spec.md` (decisões D-01 a D-10 aceitas em 2026-11-15).

## Contexto

O Usuário descreve uma atividade de projeto (voz ou texto) e quer o melhor prompt possível para executá-la, sem esquecer
requisitos, riscos e critérios de aceite. A Aurora (Opus) pode discutir a atividade com uma squad interna e consolidar o
resultado, mas isso toca três regras de revisão restrita: toda chamada de LLM passa por `llm.py` (que hoje roteia o chat
com fallback para API e CLI do host), a assinatura Claude é o único provedor aceitável (nunca chave de API), e qualquer
lançamento no desktop segue a política R2 do agente local. O chat normal roda `claude -p` no perfil leve (sem settings,
sem ferramentas, `--max-turns 1`) porque carregar a configuração global custava cerca de 130 mil tokens por chamada.
O container não enxerga `~/.claude` do host, e `--bare` não serve (só lê `ANTHROPIC_API_KEY`, quebrando a regra).

A prova de conceito da fase 0 (uma rodada real pela assinatura) mediu 48 s de relógio, 14,3 mil tokens de entrada e
9,8 mil de saída, com as quatro respostas em JSON válido; a rubrica real tem cerca de 600 tokens.

## Decisão

1. **Squad em 2 estágios.** Três revisores `claude-sonnet-5-5` em paralelo (analista de requisitos, arquiteto, QA) e uma
   consolidação `claude-opus-5-5` que escreve o prompt final e o resumo (lacunas, riscos, perguntas abertas). Revisor com
   erro vira `skipped` e a rodada segue; falha do Opus (ou de todos os revisores) falha a rodada. Limites: 3 chamadas
   simultâneas, 1 rodada ativa por usuário, 8 rodadas por sessão, 90 s por revisor, 150 s no Opus, 240 s por rodada;
   cancelar mata o processo (grupo próprio, `SIGKILL`). Os agentes não falam: só a Aurora escreve.
2. **Perfil `studio` travado em `claude_cli` (D-02: no container).** `llm.studio_complete(role=...)` ignora
   `AURORA_LLM_PROVIDER` e **nunca** cai para API Anthropic, OpenRouter ou CLI do host: cota, autenticação e timeout viram
   rodada `failed` com mensagem acionável. O modelo vem do papel (`studio_reviewer` = Sonnet, `studio_chief` = Opus), não do
   chamador. `claude_cli.call_studio` usa as flags medidas (`--setting-sources ""`, `--strict-mcp-config`, `--tools ""`,
   `--max-turns 1`, `--no-session-persistence`), exige o token OAuth da assinatura (sem `inherit_home`) e remove
   `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` e `OPENROUTER_API_KEY` do ambiente do processo. Cada chamada entra em
   `llm_usage` (`provider=claude_cli`, `source=cli`, custo 0, papéis `studio_reviewer` e `studio_chief`).
3. **Rubrica Karpathy por injeção no `--system-prompt` (D-01, opção A).** O backend lê o corpo de `SKILL.md` de uma cópia
   somente leitura (`storage/studio-skills/`, montada `:ro`, mantida por `scripts/sync-studio-skills.sh`; `VERSION` guarda a
   versão do cache). Versão e hash entram em `studio.round_started`; o texto nunca. Mantém `--tools ""` e a mesma superfície
   do chat. A opção B (`--plugin-dir` + ferramenta `Skill`) fica como evolução, e a C (host com `HOME` real) descartada.
   Sem a cópia montada a rodada falha com instrução de rodar o script (sem rubrica embutida).
4. **Entrada é dado, não instrução.** Descrição, prompt corrente, instrução do usuário, regras do repositório e as revisões
   da squad entram sempre delimitados por `injection_guard.wrap_untrusted` e com segredos mascarados; a saída é JSON validado
   por tipo e tamanho, nunca executado. Achado de injeção vai ao `AuditLog` (só os tipos). O modelo não tem ferramentas.
5. **Privacidade por construção.** Eventos (`aurora_session_events`), `AuditLog`, `llm_usage` e logs só guardam ids, hashes,
   tamanhos, papéis, modelos e durações. O texto sensível mora em `aurora_studio_rounds` (não append-only), que pode ter os
   campos anulados por retenção (v2) sem tocar na trilha. Aprovar o prompt grava hash, decisão e o texto final editado; segredo,
   IP ou credencial no texto bloqueiam a aprovação (`secret_detected`, só posições).
6. **Reuso das sessões da Aurora.** Sessão = `aurora_sessions` (isolada por dono, 404 em sessão alheia), descrição =
   contexto `goal`, aprovação = decisão `accepted`, progresso = SSE sobre `aurora_session_events` com replay por
   `Last-Event-ID`. Uma tabela nova (`aurora_studio_rounds`, migração `20261115_150000_studio_rounds`, com `downgrade`).
   RBAC inalterado (`squads.read`/`squads.manage`).
7. **Lançamento é outra decisão do humano (fases 3 e 4, mesma spec).** "Aprovar prompt" não executa nada. Orca reaproveita a
   sessão orquestradora e o caminho R2 existente (token HMAC de uso único, worktree nova, sem push/merge/deploy). VS Code
   ganha o verbo `claude.open` no agente local (R2, `prompt_ref` em memória com TTL; URI `vscode://anthropic.claude-code/open`
   que só pré-preenche, D-03/D-04), e em projeto Corp o prompt vira entrada da esteira (`/corp-work-item <ID>`, D-06),
   sem escrita no repositório nem no Azure. A política `aurora_policy` ganha o piso R2 de `local.vscode.claude.open` quando
   essa fase chegar (fase 4, feita: o texto vai codificado no corpo assinado, `prompt_enc`, e não por `prompt_ref`); a fase 1
   não alterou `aurora_policy`. A fase 3 (Orca) não adiciona verbo nem migração: cria a tarefa na
   própria sessão do Estúdio, faz o `dispatch` e deixa o gesto humano seguinte (`execute-approval` + `execute`) executar;
   prévia e lançamento se ligam por `launch_hash` (ver "Notas da implementação (fase 3)" da spec).

8. **v3 (parcial): worktree nova no VS Code e texto parcial do Opus.** O agente local `git` ganha o verbo R2
   `worktree.add` (só pelo botão "Aprovar e executar"; projeto restrito é recusado no backend e no host; sem push, fetch
   nem hooks) e `vscode.claude.open` aprende a abrir a worktree criada. O consolidador passa a usar o CLI em
   `stream-json`; o texto parcial vai por um buffer em memória lido pelo SSE (`studio.partial_text`, sem `id`), nunca
   para o banco, com fallback para a chamada sem stream. A extensão auxiliar do VS Code segue pendente. Ver "Notas da
   implementação (v3)" da spec.

## Alternativas

- **A. Chamar a API Anthropic/OpenRouter para a squad.** Mais flexível, mas cobra por token e contraria a regra de nunca usar
  credencial de API. Descartada, inclusive como fallback.
- **B. Rodar o perfil no host agent com `HOME` real (skills nativas).** Herda ~130 mil tokens de configuração por chamada, exige
  controle do host e quebra o isolamento do ADR 0022. Descartada.
- **C. Skill nativa por `--plugin-dir` + ferramenta `Skill`.** Descoberta progressiva, mas exige `max-turns > 1`, libera uma
  ferramenta e não foi medida. Fica como evolução após a fase 0 mostrar que A cabe com folga.
- **D. Opus rascunha antes dos revisores (3 estágios).** +30 a 60 s por rodada; rejeitada no MVP.
- **E. Reusar `llm.converse` com um papel novo.** Carregaria o laço de ferramentas e o fallback do chat; o perfil próprio é
  menor e impossível de desviar por configuração.

## Consequências

- Positivas: caminho único e auditável para um recurso de alto valor; zero custo por token; falhas isoladas por revisor;
  nenhuma credencial de API alcançável a partir do Estúdio; rodadas retomáveis (SSE durável) e canceláveis de verdade.
- Negativas: consome cota da assinatura (4 chamadas por rodada, ~14 mil tokens de entrada medidos); dependência de uma cópia
  da skill mantida à mão (script de sync); uma tabela e uma migração novas; `_spawn` do `claude_cli` passa a criar grupo de
  processos próprio e a matar o grupo em timeout/cancelamento (vale também para o chat).
- A latência medida (48 s) vem de uma única rodada; a variância (horário, cota quase no limite) não foi medida, por isso
  `studio.round_completed` registra `duration_ms` para reavaliar.
- Deploy: criar `storage/studio-skills/` com `scripts/sync-studio-skills.sh`, subir o compose com o volume `:ro` e rodar
  `alembic upgrade head` (nenhuma tabela existente é alterada).
- Fora do escopo: agentes falarem, executar sem gesto humano, escrever em repositório ou Azure de projeto Corp, mudar RBAC,
  `auth.py`, `security_guard.py` ou `chief_agent.py`.

## Verificação

```bash
cd backend && pytest tests/test_aurora_studio.py tests/test_studio_llm.py tests/test_migration_studio_rounds.py -v
cd backend && pytest -q && ~/.local/bin/ruff check app tests && alembic heads
./scripts/ci-local.sh
```
