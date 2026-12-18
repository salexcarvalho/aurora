# Aurora: plano de evolução (v2, atualizado 13/11)

> Plano vivo. A Iara mantém este arquivo; cada fase vira uma spec curta e é executada com testes e aprovação.
> Versão anterior: `Aurora-V2-SOLUCAO-v1.md`.
> Base: auditoria do código (`audit-aurora.md`), inventário das 20 telas, referências de mercado (OpenClaw, Claude Agent SDK, ElevenLabs/AI-Orb) e os pedidos do usuário de 13/11.

## 0. Onde estamos (atualizado 13/11, 23h)

**Já mesclado na `main`** (PRs #3, #4, #6):
- Radar IA (cron diário às 07:15 → card + página `/radar-ia`).
- Cérebro Claude: Sonnet 5.5, tool use, teto de US$ 200/mês, tela "Aurora · Cérebro".
- **AuroraOrb** (esfera holográfica) e marca AURORA no cockpit; a esfera faz a ativação.
- L1 Limpeza do menu e do cockpit.
- L2 Agenda do Outlook no cockpit e L3 Clima/alertas (rota `/clima`).
- V0+V1: host agent no Linux, catálogo de projetos, frontend só em loopback.

**Fora do repo, ativo:**
- Agenda Outlook/Teams no Telegram às 07:00 e 12:00 (dias úteis).
- Vigia de hora em hora (Outlook + PRs do Azure) com sino no desktop.
- Acompanhamento das tarefas do Orca a cada 15 min.

**Branches abertas** (worktrees no Orca):
- `feat/aurora-orquestrador`
- `docs/aurora-catalogo-squads`
- `chore/aurora-ci-local-secure`
- `feat/aurora-visual-squads`

**Pendente do usuário:** ligar o *Serve/HTTPS* da Tailscale (o microfone remoto depende disso, e o frontend agora só escuta em loopback) e colocar `ANTHROPIC_API_KEY` no `.env`.

<details><summary>Estado anterior (13/11, 14h)</summary>

| Item | Estado |
|---|---|
| Stack Aurora rodando (db, backend, frontend) | ✅ |
| Radar IA (branch `feat/radar-ia`) | ✅ |
| Agenda Outlook/Teams sem API | ✅ |
| Login do Aurora | ✅ |
| Globo da Aurora: 3 protótipos | ✅ escolhida a esfera holográfica |

</details>

## 1. Visão

Aurora é a assistente operacional do usuário:
- **Um só cérebro** (Claude Agent SDK, no padrão OpenClaw) que conversa pelo Telegram e pelo cockpit.
- **Executa de verdade**: worktree, testes, PR com aprovação.
- **Enxerga o dia**: agenda, clima e alertas, Radar IA, estado dos projetos.
- **Fica em silêncio**, salvo quando importa.
- **Melhora a si mesma**: o próprio Aurora é um dos projetos que a Aurora mantém.

### 1.1 Um dia com a Aurora (pedido do usuário, 13/11)

| Hora | O que a Aurora faz | Canal | Estado |
|---|---|---|---|
| 07:00 | Agenda do dia (Outlook): reuniões, conflitos, blocos livres, mudanças | Telegram | ✅ ativo |
| 07:00 | Joga a agenda do dia no **Meetbot** (import `.ics`) para ele avisar 15/5/1 min antes e gravar | local | ✅ L6 (precisa do token do Meetbot) |
| 07:15 | Radar IA | Telegram + cockpit | ✅ ativo |
| 08:00 | Digest Azure DevOps: tarefas do dia, bugs, PRs | Telegram | ✅ já existia (voltou a funcionar) |
| 08:05–18:05, de hora em hora | **Vigia**: e-mails novos importantes no Outlook + PRs novos no seu escopo → sino no desktop + Telegram; senão silêncio | desktop 🔔 + Telegram | ✅ ativo (hoje) |
| a cada 5 min | **Disponibilidade**: InfraVision + os 2 projetos que entram no ar na semana que vem → sino urgente se cair | desktop 🔔 + Telegram | 🔜 L5 (falta URLs) |
| quando você bate palma / abre o cockpit | Check-in: "em qual projeto vamos andar?"; mostra o que falta pelas specs de cada projeto pessoal e sugere a próxima entrega e melhorias | voz + cockpit | 🔜 V2 |
| durante a conversa | Arquitetura: revisa decisões usando seus frameworks (claude-architecture-framework, plugins Corp, QA Squad) e abre ADR/spec | voz/Telegram | 🔜 V2 |
| 12:00 | Agenda da tarde + prévia do próximo dia útil | Telegram | ✅ ativo |
| sexta 17:00 | Retrospectiva: o que entregou, o que travou, 3 melhorias | Telegram | 🔜 M3 |

**Regra de interrupção:**
- **Sino urgente:** produção fora do ar, segurança, prazo hoje.
- **Sino normal:** decisão ou aprovação pendente.
- **O resto vai no resumo**, nunca interrompe.
- O cockpit ganha um **sino com contador** que lê `storage/alerts/alerts.jsonl`.
- Entre 22h e 7h só toca o urgente.

### 1.2 Cérebro: Claude (assinatura Max + API)

- **Execução de código** (Claude Code / Agent SDK): usa a **assinatura Max**, já logada na máquina (`claude.ai`).
- **Conversa e triagem 24h** (vigia, check-in, voz): usa a **API da Anthropic** com **teto mensal de US$ 200 (~R$ 1.100–1.200)**. Alerta em 50%, 80% e 100%, e degrada para um modelo menor antes de estourar.
- **Crons da Aurora:** já fixados no **Claude Sonnet 5** (antes rodavam no gpt-5.6-terra).
- **Chave da API:** vai no `.env` do Aurora, colocada por você. Nunca em chat.

## 2. Inventário: o que fica, o que sai, o que muda

### Cockpit (tela inicial)

| Card hoje | Decisão | Novo papel |
|---|---|---|
| Briefing do dia | **Muda** | vira **"Hoje"**: agenda + clima/alertas + top 3 do Radar IA + o que a Aurora fez/precisa de você |
| Agenda (mês) | **Muda** | alimentada pelo Outlook; mostra o dia com conflitos e blocos livres |
| Tarefas | **Fica** | une tarefas e execuções da Aurora (status ao vivo) |
| Caixa de entrada (e-mail) | **Sai** | — |
| Radar de notícias (Google News) | **Sai** | substituído pelo Radar IA |
| Morning Jest | **Sai** | — |
| *(novo)* Radar IA | **Entra** | top 5 do dia com link para o relatório |
| *(novo)* Clima & Alertas | **Entra** | tempo real + Defesa Civil + INMET |
| *(novo)* Aprovações | **Entra** | o que a Aurora espera de você (PR, push, post) com Aprovar/Negar |
| *(novo)* Projetos em foco | **Entra** | StarLabs, Scout, Magnetus…: branch, CI, PRs abertos, último commit |

### Menu (20 itens → 12)

| Grupo | Tela | Decisão |
|---|---|---|
| Comando | Cockpit | **Fica** (redesenho acima) |
| Comando | Modo imersivo | **Fica** → vira **"Falar com a Aurora"** com o globo novo |
| Comando | Briefing | **Sai** (fundido no card "Hoje") |
| Operação | Capacidades (personas) | **Muda** → "Aurora": ferramentas, skills, níveis de autonomia, limites |
| Operação | Squads | **Sai** (congelado por flag) |
| Operação | Processos (constelação de personas) | **Muda** → **"Execuções"**: fila de runs com log ao vivo, diff e testes |
| Operação | Projetos | **Fica e cresce**: catálogo real (`projects.yaml`), status git/CI/PR, botão "rodar testes" |
| Operação | Tarefas | **Fica** |
| Operação | Second Brain | **Fica e cresce**: memória da Aurora (decisões por projeto, preferências), mais o Obsidian |
| Operação | Analista Instagram (1.006 linhas) | **Sai** do Aurora → Instagram fica com PostCraft/Hermes |
| Pessoal | Agenda | **Fica** (Outlook integrado) |
| Pessoal | E-mails | **Sai** |
| Pessoal | Notícias | **Sai** |
| Pessoal | Radar IA | **Fica** |
| Pessoal | Morning Digest | **Sai** (fundido no card "Hoje" e no Telegram das 07:00) |
| Pessoal | *(novo)* Clima & Alertas | **Entra** (lista e mapa dos alertas ativos) |
| Sistema | Performance | **Muda** → "Custos & uso": tokens, runs por dia, teto diário |
| Sistema | Relatórios | **Fica** (relatórios de runs e do Radar) |
| Sistema | Prompt Builder | **Sai** |
| Sistema | Configurações | **Fica** |

**E-mail (minha opinião):** não vale ter caixa de entrada no Aurora.
- O Outlook corporativo não permite API.
- Raspar a caixa inteira todo dia traz risco (dados de cliente) e pouco ganho.
- Melhor uso: **sob demanda**. Você pergunta "tem e-mail do Rafael sobre a planning?" e a Aurora abre o Outlook no navegador, procura e resume, sem guardar nada.
- Fica como ferramenta da Aurora (V2), não como tela.

## 3. Fases

### Trilha L — Limpeza e "enxergar o dia" (rápida, antes do motor novo)

| Fase | Entrega | Esforço | Aceite |
|---|---|---|---|
| **L1 Limpeza** | Remover do menu/rotas/cockpit: E-mails, Notícias, Morning Digest/Jest, Briefing, Squads, Analista Instagram, Prompt Builder (flags + remoção de rotas; código morto apagado em seguida). Radar IA no Cockpit. Testes ajustados | 1–2 d | menu com 12 itens; cockpit sem cards mortos; testes verdes |
| **L2 Agenda integrada** | Worker lê `storage/agenda/latest.json` (gerado pelo coletor do Outlook) e faz upsert em `calendar_events` (conta `outlook-web`, id estável = hash título+início, remove o que sumiu na janela). Página Agenda e card "Hoje" com conflitos, Tentative e blocos livres | 1–2 d | as reuniões de 16–20/11 aparecem no Aurora iguais ao Outlook |
| **L3 Clima & Alertas em tempo real** | Worker a cada 10 min: **Open-Meteo** (previsão horária), **INMET** `apiprevmet3.inmet.gov.br/avisos/ativos` (exige User-Agent próprio), **Defesa Civil/IDAP** CAP `idapfile.mdr.gov.br/idap/api/rss/cap` (≈10 MB, guarda ~12h; armazenar e filtrar pelo município). Card + página. **Telegram só para nível ≥ laranja/alto no seu município** | 2 d | alerta real do IDAP/INMET aparece em até 10 min; nada de spam |
| **L4 Globo da Aurora** | Variante escolhida entre os 3 protótipos, como componente React (`AuroraOrb`), estados idle/listening/thinking/speaking ligados ao microfone e à voz Thalita; fallback CSS e `prefers-reduced-motion` | 1–2 d | o modo imersivo reage à sua voz e à da Aurora a 60 fps |
| **L5 Disponibilidade** | `uptime_check.py` + `monitors.yaml` (URL, health endpoint, conteúdo esperado, TLS/expiração do certificado, latência); a cada 5 min, sem LLM; 2 falhas seguidas → sino urgente + Telegram; volta → aviso de recuperação; card "Saúde" no cockpit com histórico 24h. Alvos: **InfraVision + os 2 projetos novos** | 1 d | derrubar um alvo de teste gera alerta em < 10 min |
| **L6 Meetbot alimentado** ✅ | `agenda_parse.py` passa a gerar também `.ics` (UID estável por evento); às 07:00 importa no Meetbot (`POST /api/calendar/import`) com token de serviço; link do Teams extraído do evento (leitura) quando disponível, senão captura local de áudio | 1–2 d | reuniões do dia aparecem no Meetbot "Hoje" sem cadastro manual |
| **L7 Sino no cockpit** | ícone de sino com contador e som (Web Audio) lendo `alerts.jsonl` via API; marcar como visto | 0,5 d | alerta da vigia aparece e toca no cockpit |

### Trilha V — Motor da Aurora (o que faz ela executar)

| Fase | Entrega | Esforço |
|---|---|---|
| **V0 Base** | branding Aurora; host agent em systemd `--user` no Linux, 127.0.0.1; Postgres local com senha forte; settings próprios do Claude (não herda a allowlist global); `_git_branch` com worktrees | 2 d |
| **V1 Catálogo** | `projects.yaml`: path, aliases (Magnetus→agentsia, Bússola→Financeiro, Scout→ScoutManager), remote, `test_cmd`, risco; Corp/Cliente **restrito** | 1–2 d |
| **V2 Cérebro** | Agent SDK com sessão por conversa; SOUL/USER/RULES; ferramentas: projetos, agenda, clima, radar, tarefas, execuções, memória, **e-mail sob demanda via navegador**; MCPs azure-devops (leitura), gh, postcraft, canva. **Check-in por projeto**: lê `specs/`, `STATUS.md`, `BACKLOG.md`/`ROADMAP.md` e o git de cada projeto pessoal → "o que falta", próxima entrega sugerida, melhorias; sempre **pergunta antes** de agir nos projetos pessoais. **Modo arquiteto**: usa claude-architecture-framework, plugins Corp e QA Squad como ferramentas/skills | 3–4 d |
| **V3 Executor** (✅ entregue, em PR: ver [ADR 0021](../adr/0021-aurora-v3-execucao-via-orca.md); **fica para V5**: `terminal send`, `worktree rm`, push/merge; ferramenta de chat `executar_no_orca` após o merge da V2) | **Orca como camada de execução** (em vez de construir runner próprio): a Aurora usa o CLI `orca-ide` para `worktree create` → `agent launch` (Claude Code/Codex) → `terminal read/wait` → `orchestration task-*`/`gate-create` (aprovação) → diff/testes → PR só com aprovação. Tudo aparece no Orca que o usuário já usa (worktrees, terminais, automações, contas). Fila `code_runs` no Aurora só registra e espelha o estado do Orca | 2–3 d |
| **V4 Telegram + voz** | bot próprio, allowlist, áudio → Whisper → Aurora → resposta em texto + voz Thalita, botões Aprovar/Negar | 2–3 d |
| **V5 Segurança** | R0–R3 em hook; expiração de aprovações; red-team de prompt injection; rotacionar senhas da allowlist global | 2 d |
| **V6 Proatividade** (V6a ✅ resumo da manhã "Bom dia" 07:10) | heartbeat 30 min em horário comercial; coletores git/gh/Azure; migrar os crons do Azure DevOps e da agenda para dentro da Aurora | 2–3 d |
| **V7 Cockpit vivo** | telas Execuções, Aprovações e Projetos em tempo real (SSE) | 2–3 d |

### Trilha M — Melhoria contínua (o Aurora melhorando todo dia)

- **M1 Backlog vivo:** cada pedido seu ("quero X no Aurora") vira uma spec curta em `specs/` (o Spec Kit já está staged no repo) com critério de aceite.
- **M2 Aurora se mantém:** o próprio `aurora` está no catálogo. A Aurora implementa specs pequenas numa worktree, roda os ~700 testes e manda o PR para você aprovar.
- **M3 Ritual semanal (sexta 17h, Telegram, 5 linhas):** o que foi entregue, o que quebrou, as 3 melhorias propostas a partir do uso real (comandos que falharam, telas não usadas).
- **M4 Métrica de sucesso:** horas no computador fora de reunião e quantidade de tarefas resolvidas pelo celular.

## 4. Ordem e prazos

```
Semana 1: L1 → L2 → L3 → L4 → L5 → L6 → L7   (+ login criado, globo escolhido)
Semana 2: V0 → V1 → V2
Semana 3: V3 → V4             ← MVP: pedir pelo celular, ela executa
Semana 4: V5 → V6 → V7, M1–M3 ligados
```

## 5. Segurança (resumo; detalhes em `audit-aurora.md`)

- **Agenda e e-mail:**
  - Somente leitura via sessão do navegador.
  - Nunca aceitar/recusar convites nem responder e-mails sem aprovação.
  - Dados ficam na máquina, fora do git.
  - No Telegram vão só horário e título.
- **Cliente Corp:** leitura; escrita só com aprovação; nunca vira conteúdo.
- **Sempre bloqueado:** `sudo`, `.env`/credenciais, force-push, merge em `main/staging`, deploy de produção.
- **Conteúdo externo** (notícia, issue, e-mail, alerta) nunca vira comando sem aprovação.

## 6. Decisões pendentes

0. **Os 2 projetos que entram no ar semana que vem**: nomes + URLs (e a URL/health do InfraVision) para a L5.
00. **Meetbot**: posso criar um token de serviço para a Aurora importar a agenda?
000. **Antes da V2**: rodar o Claude nos projetos pessoais para atualizar specs/STATUS (é a base do check-in).

1. ~~Cidade~~ → **São Paulo/SP** (IBGE 3550308; lat −23,55, lon −46,63) — confirmar.
2. ~~Globo~~ → **Esfera holográfica** (escolhida 13/11; portando para `AuroraOrb` na branch `feat/aurora-orb`).
2b. **Modelo:** Aurora em **Claude Sonnet 5.5** (`claude-sonnet-5-5`); rápido = Haiku 5.5; Opus 5.5 opcional para o papel chief.
3. **Bot do Telegram** novo para a Aurora (recomendado) ou o do Hermes?
4. **Corp/Cliente:** a Aurora pode abrir PR com aprovação ou só leitura?
5. **Começar L1 + L2 agora?** (branch própria, testes, sem tocar produção)
