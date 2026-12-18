# Estúdio de Prompt da Aurora Spec

**Status:** Aprovada (decisões D-01 a D-10 aceitas em 2026-11-15); Fase 0 (prova de conceito) concluída, ver "Resultados da Fase 0"; Fase 1 (MVP backend) implementada, ver "Notas da implementação (fase 1)"; Fase 3 (lançamento Orca) implementada, ver "Notas da implementação (fase 3)"; Fase 4 (VS Code e Corp) implementada, ver "Notas da implementação (fase 4)"; v3 parcial (worktree nova no VS Code e streaming do Opus) implementada, ver "Notas da implementação (v3)" (a extensão auxiliar do VS Code segue pendente)
**Created:** 2026-11-15
**Agent roles:** backend-agent, frontend-agent, host-agent, qa-agent, security-agent
**Related ADR:** [ADR 0027](../../docs/adr/0027-estudio-de-prompt-squad-interna.md) (Estúdio de Prompt: squad interna, perfil `studio` e lançamento aprovado)

---

## Objective

Dar à Aurora um **Estúdio de Prompt**: o usuário descreve (por voz ou texto) uma atividade de um projeto e a Aurora devolve, **em texto e numa janela na própria tela inicial**, o melhor prompt possível para executá-la. Por dentro, o orquestrador (`claude-opus-5-5`) discute a atividade com uma **squad interna** (analista de requisitos, arquiteto, QA e a skill `andrej-karpathy-skills:karpathy-guidelines` como rubrica de qualidade) e consolida o resultado. Os agentes **não falam**: só a Aurora escreve (e, no máximo, fala uma linha curta).

Depois que o usuário **aprova** o prompt, a Aurora pergunta o projeto, se abre workspace/worktree nova e a IDE (VS Code ou Orca) e, **só com confirmação humana explícita**, lança a execução:

- **Orca** (projetos pessoais por padrão): reaproveita a sessão orquestradora e o caminho R2 já existentes (`aurora_session_exec` -> `orca_runs.dispatch_prepared`).
- **VS Code** (projetos Corp por padrão): abre o workspace do projeto e entrega o prompt ao Claude Code do VS Code, já pronto para o usuário apertar Enter. Em projeto Corp o prompt é montado como **entrada da esteira do plugin Corp** (`/corp-work-item <ID da US>`), não como prompt livre.

Princípios: nada executa sozinho; a assinatura Claude (`claude_cli`) é o único provedor (nunca chave de API, nunca fallback para API/OpenRouter); logs sem conteúdo; Spec Kit só quando o usuário pedir.

## Personas

| Persona | Necessidade |
|---|---|
| **Usuário (dono, usuário único)** | Transformar uma ideia solta de atividade em prompt completo, sem esquecer requisitos, riscos e critérios de aceite, e iniciar a execução sem copiar e colar entre ferramentas. |
| **Aurora (orquestradora, Opus)** | Única voz do sistema. Coordena a squad, consolida, apresenta e pergunta. |
| **Squad interna (Sonnet, silenciosa)** | Revisores especializados em paralelo. Aparecem na tela só como progresso ("arquiteto revisando...") e como apontamentos. |
| **Executor** | Subagente Orca (Sonnet/Haiku conforme política) ou o Claude Code interativo do VS Code, sob supervisão do usuário. |

## User Stories e critérios de aceite

Formato Given/When/Then. Cada história tem rastreio em "Acceptance Criteria" (AC).

### US-1. Pedir ajuda para escrever o prompt (voz ou texto)
- **Given** o usuário na tela inicial autenticada (`/cockpit/immersive`) com permissão `squads.manage`,
  **When** ele diz "Aurora, me ajuda a escrever um prompt para ..." (ou clica em "Estúdio de Prompt" e digita),
  **Then** abre um painel na própria tela com a descrição transcrita editável, a rodada 1 começa e a Aurora fala **no máximo uma frase** ("Abri o Estúdio, acompanhe na tela").
- **Given** a transcrição de voz com erro,
  **When** o usuário edita o texto antes de enviar,
  **Then** só o texto editado segue para o backend (a transcrição crua fica só no navegador).

### US-2. Ver o progresso da squad (1 a 2 minutos)
- **Given** uma rodada em andamento,
  **When** a squad trabalha,
  **Then** o painel mostra, por revisor, estado e tempo ("analista de requisitos revisando...", "arquiteto concluído em 28 s", "Aurora consolidando...") via SSE, sem nenhum áudio dos agentes.
- **Given** a rodada passa de 4 minutos,
  **When** o limite estoura,
  **Then** a rodada falha com `timeout`, o painel oferece "Tentar de novo" e nada é executado.
- **Given** o usuário fecha o painel durante a rodada,
  **When** ele reabre,
  **Then** o estado é recuperado (replay por `Last-Event-ID`) e a rodada não é perdida.

### US-3. Ler o prompt, os apontamentos e editar
- **Given** a rodada concluída,
  **When** o painel exibe o resultado,
  **Then** mostra (1) o **prompt editável** (limite 7000 caracteres) e (2) o **resumo dos apontamentos** da squad em três grupos: lacunas, riscos e perguntas abertas, cada item com o papel de origem e, quando existir, a regra da rubrica Karpathy envolvida.
- **Given** perguntas abertas,
  **When** o usuário responde nelas no campo de ajuste,
  **Then** a resposta entra na próxima rodada como instrução do usuário.

### US-4. Iterar
- **Given** um prompt exibido,
  **When** o usuário pede "deixa mais curto" / "inclui testes de regressão" (texto ou voz) e/ou edita o prompt à mão,
  **Then** uma nova rodada (n+1) roda a partir do prompt **como editado**, mantém o histórico de versões e permite voltar a uma versão anterior.
- **Given** uma rodada em andamento,
  **When** o usuário pede nova rodada,
  **Then** recebe 409 `round_in_progress` (ou cancela a atual antes).

### US-5. Aprovar o prompt
- **Given** um prompt exibido,
  **When** o usuário clica em "Aprovar prompt",
  **Then** o backend grava a decisão (hash do texto aprovado), a edição manual feita até ali vale como texto final, e a Aurora abre as perguntas de lançamento. Aprovar o prompt **não executa nada**.
- **Given** o prompt contém algo que parece segredo (token, chave, senha, IP/credencial),
  **When** o usuário tenta aprovar,
  **Then** a aprovação é recusada com `secret_detected` e o trecho é indicado por posição, sem ecoar o valor.

### US-6. Escolher projeto, worktree e IDE
- **Given** o prompt aprovado,
  **When** a Aurora pergunta, no painel, (a) projeto, (b) abrir workspace/worktree nova, (c) IDE,
  **Then** o painel pré-seleciona o projeto inferido da descrição (aliases do catálogo) e a IDE pela regra de default (ver "Regra de default de IDE"), e o usuário confirma ou troca.
- **Given** projeto do grupo `corp`,
  **When** a IDE padrão é calculada,
  **Then** vem **VS Code** pré-selecionado com o `.code-workspace`; os demais vêm **Orca**.
- **Given** projeto Corp,
  **When** o usuário tenta escolher Orca,
  **Then** a opção aparece desabilitada com o motivo "projeto restrito (R3)"; se forçar pela API, 403 `project_restricted`.

### US-7. Executar no Orca (projeto não restrito)
- **Given** projeto não restrito com `path`, `default_branch` e `orca_repo`, IDE Orca, e `AURORA_SESSION_EXECUTION_ENABLED=true`,
  **When** o usuário confirma na tela de resumo do lançamento,
  **Then** o prompt vira tarefa da sessão orquestradora (`aurora_session_tasks`), segue a máquina de estados existente (`ready` -> `in_progress`), o token de aprovação de uso único é emitido por gesto humano e o run Orca é criado em worktree **nova** (`aurora/session-<slug>-<id8>`), sem push, merge, deploy ou exclusão.
- **Given** a flag desligada,
  **When** o usuário tenta executar,
  **Then** 403 `execution_disabled` e o painel mantém o prompt aprovado para copiar.

### US-8. Executar no VS Code (projeto pessoal)
- **Given** IDE VS Code,
  **When** o usuário confirma o preview,
  **Then** a Aurora abre o projeto/workspace no VS Code e entrega o prompt ao Claude Code do VS Code **sem enviá-lo**: o usuário revisa e aperta Enter.

### US-9. Executar no VS Code (projeto Corp, esteira)
- **Given** projeto Corp,
  **When** o painel pergunta o **ID da US do Azure DevOps** (campo numérico; chips das atividades da sprint vindas de `azure_atividades`, somente leitura; opção "informar depois"),
  **Then** o comando inicial é `/corp-work-item <ID>` seguido do bloco "Contexto do desenvolvedor" com o prompt aprovado. Sem ID, o comando é só `/corp-work-item` (a skill do plugin pergunta o ID).
- **Given** o prompt for projeto Corp,
  **When** a squad o monta,
  **Then** ele **não inventa** critérios de aceite nem escopo: a US do Azure é a fonte da verdade e o que faltar sai como `[DÚVIDA]` (convenção do plugin).
- **Given** projeto Corp,
  **When** o lançamento acontece,
  **Then** a Aurora **não escreve** no repositório nem no Azure, **não cria** worktree e **não envia** a primeira mensagem; as etapas seguintes (`/corp-exec`, `/corp-test`, `/corp-qa`, `/corp-pr`) são conduzidas pelo plugin, com os gates humanos dele.

### US-10. Spec Kit só sob pedido
- **Given** o usuário não marcou "Usar Spec Kit",
  **When** o prompt é gerado e a execução lançada,
  **Then** nenhuma etapa `/speckit-*` aparece no prompt nem no comando inicial.
- **Given** a opção marcada (projeto não Corp),
  **When** o prompt é regenerado,
  **Then** ele inclui a sequência `/speckit-specify` -> `/speckit-plan` -> `/speckit-tasks` -> `/speckit-implement`. Em projeto Corp a opção fica oculta (a esteira Corp substitui).

### US-11. Falhas e cota
- **Given** a assinatura sem cota ou sem login,
  **When** uma chamada falha (`quota`, `auth`, `timeout`),
  **Then** a rodada vira `failed` com mensagem curta e acionável, **sem fallback** para API Anthropic, OpenRouter ou CLI do host, e o prompt da rodada anterior continua disponível.

## Acceptance Criteria

- [ ] AC1: painel abre na tela inicial por voz ou botão; voz só inicia e confirma com uma frase; agentes não falam (US-1).
- [ ] AC2: progresso por revisor via SSE com replay por `Last-Event-ID`; duração típica 1 a 2 min, teto de 4 min (US-2).
- [ ] AC3: resultado traz prompt editável (<= 7000 caracteres) e apontamentos em lacunas/riscos/perguntas (US-3).
- [ ] AC4: iteração gera nova rodada a partir do texto editado, com histórico de versões; rodada simultânea dá 409 (US-4).
- [ ] AC5: aprovação grava hash e decisão; segredo detectado bloqueia (US-5).
- [ ] AC6: default de IDE por grupo do projeto; Orca recusado para Corp (US-6).
- [ ] AC7: Orca reusa `aurora_session_exec` (flag, token de uso único, R2, `dispatch_prepared`); nunca executa sem o gesto humano (US-7).
- [ ] AC8: VS Code abre workspace e entrega o prompt sem enviá-lo; ação passa por política R2 e aprovação (US-8).
- [ ] AC9: Corp: comando inicial `/corp-work-item <ID>` + contexto; pergunta de ID da US; sem escrita no repo/Azure; sem worktree (US-9).
- [ ] AC10: Spec Kit desmarcado por padrão e ausente do prompt e do comando (US-10).
- [ ] AC11: Estúdio usa só `claude_cli`; nenhuma rota do código chama API Anthropic/OpenRouter; falha de cota/auth não troca de provedor (US-11).
- [ ] AC12: nenhum log, evento ou `AuditLog` contém texto do prompt, da descrição ou dos apontamentos (só ids, hashes, tamanhos, durações).
- [ ] AC13: entrada do usuário e arquivos do repositório são tratados como não confiáveis (`injection_guard`); revisores não têm ferramentas de escrita nem de rede.
- [ ] AC14: migração com `downgrade`, cabeça única do Alembic, isolamento por usuário (404 em sessão alheia).

## Fluxo

```mermaid
sequenceDiagram
    autonumber
    actor S as Usuário
    participant UI as Painel Estúdio (frontend)
    participant API as Backend /api/aurora/studio
    participant OPUS as Aurora (claude-opus-5-5)
    participant REV as Revisores (claude-sonnet-5-5 x3, paralelo)
    participant HOST as Host agent (VS Code / Orca)

    S->>UI: descreve a atividade (voz ou texto)
    UI->>API: POST /sessions {input_text, project_hint?}
    API-->>UI: 202 {session_id, round_id}
    UI->>API: GET /sessions/{id}/events (SSE)
    par analista de requisitos
        API->>REV: perfil estudio + rubrica Karpathy
    and arquiteto
        API->>REV: perfil estudio + rubrica Karpathy
    and QA
        API->>REV: perfil estudio + rubrica Karpathy
    end
    REV-->>API: apontamentos estruturados (JSON validado)
    API-->>UI: SSE reviewer.finished (papel, tempo)
    API->>OPUS: consolida descrição + apontamentos + rubrica
    OPUS-->>API: prompt + findings (JSON validado)
    API-->>UI: SSE round.completed
    UI->>API: GET /sessions/{id}/rounds/{rid}
    loop iteração (opcional)
        S->>UI: ajuste e/ou edição manual do prompt
        UI->>API: POST /sessions/{id}/rounds {instruction, prompt_text}
        API-->>UI: 202 nova rodada (repete squad + consolidação)
    end
    S->>UI: Aprovar prompt
    UI->>API: POST /sessions/{id}/approve {round_id, prompt_text}
    API-->>UI: 200 {prompt_hash}
    UI-->>S: projeto? worktree nova? IDE? (US da Azure se Corp)
    S->>UI: confirma escolhas
    UI->>API: POST /sessions/{id}/launch/preview
    API-->>UI: preview (o que vai acontecer, hash do lançamento)
    S->>UI: Confirmar (gesto humano explícito)
    alt Orca (não restrito)
        UI->>API: POST /launch/orca (cria tarefa + dispatch, sem executar)
        UI->>API: POST /tasks/{id}/execute-approval (token, uso único)
        UI->>API: POST /tasks/{id}/execute (X-Aurora-Approval)
        API->>HOST: orca_runs.dispatch_prepared (worktree nova, R2)
    else VS Code
        UI->>API: POST /launch/vscode (confirmação, R2)
        API->>HOST: /host/local/vscode/claude.open (workspace + prompt)
        HOST-->>S: VS Code aberto, prompt pronto no Claude Code
        S->>HOST: revisa e aperta Enter
    end
    API-->>UI: estado do lançamento (evento append-only)
```

## Execução da squad (modelos, rubrica, latência)

### Rodada (2 estágios, o mais curto que mantém a qualidade)

1. **Revisão em paralelo** (3 chamadas `claude-sonnet-5-5`): analista de requisitos (lacunas, ambiguidade, critérios de aceite), arquiteto (impacto, camadas, riscos técnicos, testabilidade) e QA (casos de borda, regressão, como provar que acabou). Cada um recebe: descrição do usuário, prompt corrente (rodadas 2+), instrução do usuário, ficha do projeto (nome, grupo, stack, `test_cmd`, `lint_cmd`) e trecho limitado das regras do repositório (`CLAUDE.md`/`AGENTS.md`, até 3000 caracteres, via `orca_runs.read_repo_rules`, tratado como **não confiável**). Saída: JSON com `gaps[]`, `risks[]`, `open_questions[]`, `rubric_notes[]`.
2. **Consolidação** (1 chamada `claude-opus-5-5`): escreve o prompt final e o resumo dos apontamentos, deduplicando e descartando o que for especulativo. Saída: JSON `{prompt, findings{gaps,risks,open_questions}, assumptions[]}`.

A rubrica Karpathy (pensar antes de codar, simplicidade, mudanças cirúrgicas, objetivos verificáveis) entra nos dois estágios; o prompt resultante deve trazer critérios de aceite verificáveis e escopo mínimo. Alternativa considerada: Opus rascunha antes dos revisores (3 estágios, +30 a 60 s); rejeitada no MVP.

Cada rodada falha de forma isolada: um revisor com erro vira `skipped` e a consolidação segue com os demais, sinalizando "revisor X indisponível"; se o Opus falhar, a rodada inteira falha.

### Perfil de execução "estudio" do CLI (separado do chat)

O chat normal da Aurora roda `claude -p` com `--setting-sources ""`, `--strict-mcp-config`, `--tools ""`, `--max-turns 1`, `--no-session-persistence`, `HOME` e `cwd` temporários (ADR 0022). Isso é rápido porque não carrega nada do usuário (carregar a configuração global somava cerca de 130 mil tokens por chamada, conforme nota em `desktop_host.py`). Os fatos que moldam o Estúdio:

- O container **não** enxerga `~/.claude` do host (ADR 0022); a skill precisa chegar por outro caminho.
- `--bare` não serve: nesse modo a autenticação OAuth/assinatura **não é lida** (só `ANTHROPIC_API_KEY`), o que quebraria a regra "nunca credencial de API".
- `--setting-sources ""` desliga também plugins e skills habilitados nos settings do usuário. Por isso as skills entram por mecanismo explícito.

Flags relevantes do `claude` (2.1.325, `claude --help`, somente leitura): `--plugin-dir <path>` (carrega plugin só para a sessão), `--setting-sources <user,project,local>`, `--tools <lista>` (use `""` para nenhuma), `--max-turns`, `--model`, `--system-prompt`, `--exclude-dynamic-system-prompt-sections`, `--disable-slash-commands`, `--effort`, `--output-format json`.

| Opção de carga da skill | Como | Prós | Contras |
|---|---|---|---|
| **A. Texto da skill injetado no `--system-prompt` (recomendada no MVP)** | Backend lê `SKILL.md` de uma cópia somente leitura montada no container e injeta o corpo (medido na fase 0: 2224 caracteres, 70 linhas, cerca de 600 tokens; a estimativa original de 4 mil estava superestimada) | Determinística, sem ferramenta, mantém `--tools ""`, mesma superfície de segurança do chat, sem `Skill` tool | Não é "skill nativa"; custa ~4 mil tokens por chamada (4 chamadas por rodada) |
| **B. `--plugin-dir` com diretório curado + `--tools Skill`** | Pasta só com o plugin karpathy (cópia, não symlink) montada `:ro`; flags `--setting-sources "" --plugin-dir <dir> --tools Skill --max-turns 3` | Skill carregada de verdade (descoberta progressiva: só a descrição entra no contexto até a skill ser invocada) | Exige liberar a ferramenta `Skill`, `max-turns > 1`, mais latência e variância; precisa de prova de conceito |
| **C. Rodar pelo host agent com `HOME` real** | `desktop_host` com `~/.claude` do usuário | Skills e plugins reais | Herda config global (~130 mil tokens se `--setting-sources` não for vazio), exige host control, quebra o isolamento do ADR 0022 |

Recomendação: **A no MVP, B como evolução** depois de uma prova de conceito que meça tokens e latência (fase 0). C descartada. A cópia da skill é mantida por `scripts/sync-studio-skills.sh` (copia de `~/.claude/plugins/cache/karpathy-skills/...` para `storage/studio-skills/`, montado `:ro`); versão e hash da skill vão no evento `studio.round_started` (sem conteúdo).

Impacto estimado (**estimativa**; a medição da fase 0 está em "Resultados da Fase 0" e ficou abaixo desta tabela: 48 s e ~14 mil tokens de entrada na rodada):

| Cenário | Entrada | Saída | Latência típica |
|---|---|---|---|
| Chat normal da Aurora (referência) | 2 a 5 mil tokens | < 1 mil | 3 a 8 s |
| Revisor Sonnet (opção A) | ~8 mil (rubrica ~4 mil + contexto) | 1 a 2 mil | 20 a 40 s (em paralelo) |
| Consolidação Opus | ~14 mil | ~2 mil | 40 a 80 s |
| **Rodada completa** | ~40 mil | ~7 mil | **60 a 120 s** |
| Sessão típica (3 rodadas) | ~120 mil | ~21 mil | 3 a 6 min de relógio |

Custo em dinheiro: zero por token (assinatura), mas **consome cota da assinatura**: o `llm_usage` registra cada chamada (`provider=claude_cli`, `source=cli`, `cost_usd=0`, `role` `studio_reviewer`/`studio_chief`). Limites: no máximo 3 chamadas simultâneas (semáforo), 1 rodada ativa por usuário, timeout por chamada 90 s (revisor) e 150 s (Opus), teto da rodada 240 s, no máximo 8 rodadas por sessão. A skill só é carregada nas chamadas do Estúdio; o chat e o resto da Aurora continuam no perfil leve.

Integração com `llm.py` (regra "toda chamada de LLM passa por `llm.py`"): novo papel/perfil `studio` com `provider_lock=claude_cli`; o roteamento `auto` **não** pode cair para API/OpenRouter/host. Isso exige mudança em `llm.py` e `claude_cli.py` (arquivos de revisão restrita: confirmar antes de implementar).

## Regra de default de IDE e detecção de projeto Corp

**Fonte única:** `Project.project_group` (coluna `projects.project_group`, semeada de `config/projects.yaml`). Hoje o catálogo tem 84 projetos: 74 `corp` (todos `risk: restricted`, `provider: azure`) e 10 `pessoal`. O próprio repositório já usa isso: `orca_runs.RESTRICTED_GROUPS = {"corp"}` e `project_is_restricted()`. Propõe-se um auxiliar `project_is_corp(project)` (grupo `corp`), sem novo campo.

| Condição | IDE padrão | Observações |
|---|---|---|
| `project_group == "corp"` | **VS Code** com `.code-workspace` | Orca recusado (R3, `project_restricted`); sem worktree criada pela Aurora; pergunta ID da US |
| demais com `orca_repo` | **Orca** | Worktree nova (único comportamento do `dispatch_prepared`) |
| demais sem `orca_repo` | **VS Code** (pasta) | Aviso "sem repositório no Orca" |

**Workspace do VS Code.** O catálogo não tem campo de workspace. Levantamento no host: dos 74 projetos Corp, só 10 têm um `*.code-workspace` até 3 níveis acima do `path` (ex.: `~/Corp/ProdutoExemplo/ProdutoExemplo.code-workspace`, que agrupa vários repositórios do mesmo produto). Proposta: **detectar em tempo de execução no host agent**, dentro de `DESKTOP_ALLOWED_ROOTS` (procura `*.code-workspace` somente na raiz do projeto, sem subir ancestrais; se houver mais de um, o verbo recusa e o usuário desmarca o workspace). Sem workspace: abre a pasta com aviso. Override opcional: campo `workspace` em `projects.yaml` (entregue na v2, com a coluna `projects.workspace`; ver notas da v2). O caminho nunca vem do texto falado nem do modelo; o ID do projeto é revalidado no host (mesmo padrão de `resolve_project`).

## Lançamento: como iniciar o Claude Code com o prompt

### Orca (projeto não restrito)

Sem novo subprocesso. O Estúdio só empacota o prompt aprovado como tarefa da sessão e delega:

1. Cria a tarefa em `aurora_session_tasks`: `objective` = prompt aprovado (<= 8000, limite do schema), `minimal_context` = resumo de lacunas/riscos/perguntas abertas, `limits` = escopo e proibições do prompt, `acceptance_criteria` = critérios extraídos do prompt (mínimo 1; se o prompt não tiver, o Estúdio bloqueia e pede um critério), `worktree` = nome planejado, `executor_model` = `claude-sonnet-5-5` (padrão da política; o Opus nunca é executor, `opus_not_executor`).
2. Fluxo existente, sem alteração: `decision` (se houver ação sensível) -> `dispatch` -> `execute-approval` (token HMAC, uso único, 30 min, preso a `{task_id, packet_hash}`) -> `execute` com `X-Aurora-Approval` -> `orca_runs.dispatch_prepared` -> host agent. Projeto restrito é recusado antes de consumir o token.
3. Resultado: `OrcaRun` com `session_task_id`; handoff automático só com resumo; fechar a tarefa continua decisão humana.

A tela do Estúdio apresenta isso como **um** diálogo de confirmação ("Aprovar e executar") que mostra projeto, branch, modelo, hash do pacote e as proibições, e só então encadeia `execute-approval` e `execute` a partir do clique; o token fica apenas em memória do componente (mesmo padrão de `/sessoes`).

Limitação: `dispatch_prepared` sempre cria worktree nova. "Usar worktree existente" **não** existe no caminho aprovado; o PR #74 (aberto) traz o agente local `orca` com `project.open` (ativar worktree principal), mas não cria nem roda agente. Por isso, no Orca, a pergunta (b) tem a resposta fixa "worktree nova" no MVP.

### VS Code: opções técnicas levantadas

O VS Code do host tem a extensão `anthropic.claude-code` (versão 2.1.323 instalada) e o agente local `vscode` (`backend/app/host_local/executors/vscode.py`) hoje só abre projeto/arquivo (`code --reuse-window <path>`). O PR #74 (aberto) corrige o resolvedor do `vscode` e adiciona o agente `orca`; não adiciona verbo de Claude. Opções:

| # | Opção | Como | Evidência / estado | Avaliação |
|---|---|---|---|---|
| 1 | **URI da extensão** | `code --open-url "vscode://anthropic.claude-code/open?prompt=<texto>"` (ou `xdg-open`/`cmd start` no host). A extensão trata o caminho `/open` com parâmetros `prompt` e `session` e chama `claude-vscode.primaryEditor.open(session, prompt)` | Lido no `extension.js` instalado (função `handleUri`). **Não testado**: se pré-preenche sem enviar, se aceita `/comando` de plugin, e se `--open-url` funciona do WSL | Limpa: sem escrita no repo, sem shell, humano aperta Enter. Abre o **painel nativo**, não o terminal integrado |
| 2 | **Terminal integrado via comando da extensão** | `claude-vscode.terminal.open(prompt?, args?)` com `claudeCode.useTerminal=true` | Comando existe e aceita argumentos, mas só é acionável de dentro do VS Code (paleta, atalho, task, extensão); o `handleUri` não o expõe | Sem gatilho externo limpo. Possível se a opção 1 respeitar `useTerminal` (a validar) |
| 3 | **Task do VS Code com `runOn: folderOpen`** | `tasks.json` do workspace com `claude "<prompt>"` no terminal integrado | Funciona, mas exige **escrever** em `.vscode/tasks.json` ou no `.code-workspace` e o VS Code pede "permitir tarefas automáticas" | **Rejeitada para Corp** (`restricted.write` é R3). Para projetos pessoais suja o repositório |
| 4 | **Extensão auxiliar da Aurora** | Pequena extensão com URI `vscode://aurora.studio/run?...` que abre terminal e faz `terminal.sendText('claude ...')` com confirmação própria | Componente novo a manter e publicar localmente | Limpa e flexível; custo de manutenção. Candidata a v3 |
| 5 | **Terminal externo no diretório do projeto** | Estender `open_claude_code` do host agent (`host_launcher`: Orca CLI -> Windows Terminal/WSL -> terminal do sistema) com `prompt_file`: script temporário 0600 que roda `exec claude "$(cat <arquivo>)"` e apaga o arquivo | Reaproveita código existente; prompt não vai no `argv` | Não é o terminal integrado do VS Code. Fallback sólido |
| 6 | **Opção 5 + `claude --ide`** | O `claude` externo se conecta à janela do VS Code já aberta (`--ide`: conecta se houver exatamente uma IDE válida) | Flag existe no CLI; comportamento com várias janelas a validar | Dá experiência próxima da integrada (diffs na IDE) sem escrever no repo |

**Recomendação:** MVP = opção **1** (painel do Claude Code com o prompt pré-preenchido) e, como alternativa selecionável quando a 1 falhar, opção **5/6**. "Terminal integrado literal" fica como **decisão aberta D-03**: nenhuma opção é limpa hoje; a prova de conceito (fase 0) decide entre validar a 1 com `useTerminal`, investir na 4 ou aceitar o painel nativo.

Em qualquer opção: ação nova do agente local `vscode`, verbo `claude.open` (`project_id`, `use_workspace`, `prompt_ref`), **R2** (aprovação assinada, TTL 5 min, ligada a caminho + corpo, mesmo mecanismo do ADR 0026), com `preview_template` gerado pelo executor ("Abrir <projeto> no VS Code e preparar o prompt de N caracteres"). Flag `LOCAL_AGENT_VSCODE_ENABLED` e `DESKTOP_HOST_CONTROL_ENABLED` continuam obrigatórias. O prompt trafega do backend ao host por referência (`prompt_ref`, texto em memória do host com TTL de 2 min e uso único), nunca em log; na opção 1 ele precisa ir na URI (limite prático de alguns milhares de caracteres e visível por segundos na lista de processos), por isso o limite de 7000 caracteres vale e segredos são proibidos.

### Corp: entrada da esteira, não prompt livre

Detecção: `project_group == "corp"`. O plugin `corp` (versão 1.11.2, escopo usuário, habilitado em `claude plugin list`) já fica disponível no Claude Code do VS Code.

Esteira do plugin (README do plugin): `/corp-work-item <ID>` (lê a US no Azure, classifica a complexidade e **já encadeia** `corp-spec` e `corp-plan`) -> `/corp-exec` -> `/corp-test` -> `/corp-qa` -> `/corp-pr`. `/corp-spec` e `/corp-plan` também existem como comandos avulsos.

| Pergunta extra (só Corp) | Detalhe |
|---|---|
| ID da US | Numérico (`^\d{1,9}$`), opcional. Sugestões vindas de `azure_atividades` (somente leitura, R0, `untrusted`). Sem ID: comando `/corp-work-item` puro, e a skill pergunta |
| Worktree nova | Desabilitada (a Aurora não escreve em repositório restrito) |
| Spec Kit | Oculto |

Primeira mensagem entregue ao Claude Code:

```
/corp-work-item 2048

Contexto do desenvolvedor (preparado pela Aurora, revisado e aprovado pelo usuário):
<prompt aprovado>
```

O bloco de contexto segue as regras do plugin: a US é a fonte de requisitos; o Estúdio no modo Corp gera objetivo, restrições, riscos e `[DÚVIDA]`, e **não** inventa critérios de aceite. Se o projeto só for definido depois da aprovação, a Aurora oferece uma rodada curta de adaptação ao formato Corp (só Opus, sem revisores, 20 a 40 s) e pede nova aprovação do texto adaptado. Pontos a validar na prova de conceito: se a skill `corp-work-item` aceita texto após o ID sem tratá-lo como parte do ID (fallback: só a linha de comando na primeira mensagem e o contexto como segunda mensagem ou na área de transferência).

Como o comando chega ao Claude: opção 1 (URI) pré-preenche o campo do painel com a mensagem acima; o usuário aperta Enter (gate humano). Via opção 5/6, `claude "<mensagem>"` inicia o modo interativo com a mensagem inicial (o argumento posicional `[prompt]` do CLI). O Claude Code roda no modo de permissão **padrão** (sem `--dangerously-skip-permissions`), então cada ação sensível continua pedindo permissão ao usuário, e as ações no Azure continuam sujeitas aos gates do plugin (confirmação literal digitada).

## Contratos de API propostos

Prefixo `/api/aurora/studio`. Permissões reaproveitadas: `squads.read` (leitura) e `squads.manage` (escrita), as mesmas da sessão orquestradora (nenhuma mudança de RBAC). Sem token: 401; sem permissão: 403; sessão de outro usuário: 404. Erros de domínio: `{code, message}`.

| Método | Rota | Corpo / resposta |
|---|---|---|
| POST | `/sessions` | `{input_text (<=4000), input_mode: "text"\|"voice", project_id?, use_speckit?: false}` -> 202 `{session_id, round_id}` (cria `aurora_sessions` e inicia a rodada 1) |
| GET | `/sessions` | Lista sessões do Estúdio do usuário (as que têm rodadas) |
| GET | `/sessions/{id}` | Estado, projeto, rodadas (resumo), prompt aprovado (hash), lançamento |
| GET | `/sessions/{id}/events` | **SSE** (ver abaixo) |
| POST | `/sessions/{id}/rounds` | `{instruction?, prompt_text?, kind?: "revision"\|"corp_adapt", project_id?}` -> 202 `{round_id}`; 409 `round_in_progress`; 409 `round_limit` (> 8). `kind=corp_adapt` (v2) exige `project_id` Corp (ver notas da v2) |
| GET | `/sessions/{id}/rounds/{rid}` | `{round_no, status, prompt_text, prompt_hash, findings{gaps[],risks[],open_questions[]}, reviewers[], assumptions[], duration_ms}` |
| POST | `/sessions/{id}/rounds/{rid}/cancel` | Cancela a rodada ativa (mata os subprocessos) |
| POST | `/sessions/{id}/approve` | `{round_id, prompt_text}` -> 200 `{prompt_hash}`; 422 `secret_detected`, `prompt_too_long`, `no_acceptance_criteria` (Orca) |
| GET | `/sessions/{id}/launch-options` | `{project{id,name,group,restricted}, suggested_projects[], default_ide, ides{orca{available,reason?}, vscode{available,workspace?}}, requires_us_id, us_candidates[]}` |
| POST | `/sessions/{id}/launch/preview` | `{project_id, ide: "orca"\|"vscode", new_worktree, use_speckit, us_id?, use_workspace?}` -> `{preview{texto curto, comando inicial (mascarado em log), proibições}, launch_hash}`. Sem efeito colateral |
| POST | `/sessions/{id}/launch/orca` | `{launch_hash}` -> 201 `{task_id}`: cria a tarefa e faz `dispatch` (não executa). Em seguida a tela usa `POST /api/aurora/sessions/tasks/{task_id}/execute-approval` e `/execute` (contratos existentes) |
| POST | `/sessions/{id}/launch/vscode` | `{launch_hash}` + confirmação humana -> 200 `{status, launcher, workspace?}`; 403 `approval_required`/`project_restricted` (para escrita), 503 `host_unavailable` |

Erros de política herdados: `execution_disabled`, `approval_required`, `approval_<motivo>`, `project_restricted`, `project_not_executable`, `already_executed`.

### SSE de progresso (`GET /sessions/{id}/events`)

`sse-starlette` com `ping=15`, como o briefing. Origem durável: `aurora_session_events` (id incremental = `Last-Event-ID`; replay com `id > Last-Event-ID`). Payloads **sem conteúdo**.

| `event` | `data` (exemplo) |
|---|---|
| `studio.round_started` | `{round_id, round_no, skill:{name, version, hash}}` |
| `studio.reviewer_started` | `{round_id, role:"arquiteto", model:"claude-sonnet-5-5"}` |
| `studio.reviewer_finished` | `{round_id, role, ok:true, duration_ms, tokens_in, tokens_out}` (ou `ok:false, kind:"timeout"`) |
| `studio.consolidation_started` | `{round_id, model:"claude-opus-5-5"}` |
| `studio.round_completed` | `{round_id, prompt_hash, duration_ms}` (o texto vem do `GET` da rodada) |
| `studio.round_failed` / `studio.round_cancelled` | `{round_id, kind:"quota"\|"auth"\|"timeout"\|"invalid_output"\|"error"}` |
| `studio.prompt_approved` | `{prompt_hash}` |
| `studio.launch_previewed` / `studio.launch_confirmed` / `studio.launch_denied` / `studio.launch_failed` | `{ide, project_id, corp, reason?}` |

O texto "arquiteto revisando..." é montado no frontend a partir de `role` + tipo de evento (rótulos fixos em pt-BR).

## Modelo de dados

Reuso máximo das tabelas `aurora_session*` (migração `20261114_180000_aurora_session`):

| Necessidade | Onde fica |
|---|---|
| Sessão do Estúdio | `aurora_sessions` (`title` "Estúdio: <resumo curto>", `orchestrator_model` Opus, `project_id` definido ao aprovar) |
| Descrição original do usuário | `aurora_session_contexts` (`kind=goal`) |
| Aprovação do prompt | `aurora_session_decisions` (`status=accepted`, título com número da versão e hash; sem o texto) |
| Auditoria de tudo | `aurora_session_events` (append-only; só ids, hashes, tamanhos e durações) e `AuditLog` (`aurora.studio.*`) |
| Execução Orca | `aurora_session_tasks` + `OrcaRun` (existentes) |
| Execução VS Code | `aurora_session_artifacts` (`kind=link`, rótulo "VS Code: <projeto>", `uri` sem conteúdo) + evento `studio.launch_confirmed` |
| **Rodadas, versões do prompt e apontamentos** | **Tabela nova `aurora_studio_rounds`** (única necessária) |

`aurora_studio_rounds`: `id`, `session_id` (FK `aurora_sessions` ON DELETE CASCADE, índice), `round_no` (único com `session_id`), `kind` (`initial`\|`revision`\|`corp_adapt`), `user_instruction` (Text, nulo), `base_prompt` (Text, nulo; prompt como o usuário o deixou), `prompt_text` (Text, nulo), `prompt_hash` (String 64), `findings` (JSON: `gaps`, `risks`, `open_questions`, `assumptions`), `reviewers` (JSON: papel, modelo, estado, duração, tokens), `status` (`running`\|`completed`\|`failed`\|`cancelled`), `failure_kind` (nulo), `created_at`, `finished_at`. Migração com `downgrade`, sem trigger (a trilha de auditoria é a de eventos).

Pontos de atenção:
- **Retenção.** Os triggers de `aurora_session_events` bloqueiam `DELETE` em cascata, então sessões não são apagáveis; o texto sensível mora em `aurora_studio_rounds` (não append-only), que pode ter `prompt_text`/`base_prompt`/`findings` anulados por rotina de retenção (v2: 90 dias, `STUDIO_ROUNDS_RETENTION_DAYS`) sem tocar nos eventos (entregue na v2).
- `aurora_sessions.project_id` só é aceito na criação hoje; o Estúdio precisa de uma função interna `set_project` (evento `session.project_set`), sem novo endpoint público.
- A tela `/sessoes` passa a listar sessões do Estúdio junto das orquestradoras; o filtro de sessões do Estúdio entrou na v2 (D-09).

## Segurança e riscos

| Risco | Mitigação |
|---|---|
| **Prompt injection** na descrição, no `CLAUDE.md`/`AGENTS.md` do repositório ou em título de US | Tudo isso entra via `injection_guard.wrap_untrusted(source, text)` e `scan`; revisores sem ferramentas (opção A: `--tools ""`; opção B: só `Skill`); saída só como JSON validado por schema, sem executar nada do texto; achado de injeção rebaixa a sessão ("só leitura neste turno") e vai a `AuditLog` |
| **Prompt gerado manda o executor fazer algo perigoso** | O texto aprovado vira *objetivo*; no Orca o pacote acrescenta as regras fixas (sem push/merge/deploy/exclusão, sem ler `.env`); no VS Code o usuário revisa e envia; verificação de proibições antes da aprovação (ex.: `git push`, `rm -rf`, `sudo`, leitura de segredos) avisa o usuário |
| **Segredo no prompt** | `redact_secrets` na entrada, na saída da squad e na aprovação (`secret_detected` bloqueia); a Aurora instrui a nunca pedir valores de segredo |
| **Conteúdo em log** | Logs, eventos, `AuditLog` e `llm_usage` só com ids, hashes, tamanhos, papel, modelo e duração. O prompt na URI do VS Code é exposto por segundos no `argv`: documentado, limitado e sem segredo |
| **Execução sem aprovação** | R2 em todo lançamento; token HMAC de uso único (Orca) e aprovação assinada TTL 5 min (VS Code); nada automático; confirmação só após `status=ok` do executor |
| **Projeto restrito (Corp)** | Orca recusado (R3); sem worktree, sem escrita no repositório e no Azure pela Aurora; VS Code só abre e **pré-preenche**; execução é do plugin sob supervisão humana |
| **Credencial de API** | Perfil `studio` trava em `claude_cli`; `ANTHROPIC_API_KEY`, OpenRouter e CLI do host não são alcançáveis a partir do Estúdio; teste verifica que não há chamada HTTP ao provedor |
| **Esgotar a cota da assinatura** | Semáforo de 3, 1 rodada ativa, máximo 8 rodadas por sessão, cancelamento, `failed` claro sem retry automático em `quota` |
| **Vazamento de LGPD (Corp)** | O Estúdio não lê a US (só o ID); título/status de itens do Azure podem ir ao modelo, descrição e comentários não (D-04 do ADR 0026) |
| **Skill desatualizada ou adulterada** | Cópia somente leitura com hash registrado por rodada; script de sincronização manual |
| **Aprovação de usuário confundida com a do executor** | Dois gestos distintos e rotulados: "Aprovar prompt" (texto) e "Confirmar lançamento" (execução) |

## Plano em fases

| Fase | Entrega | Saída verificável |
|---|---|---|
| **0. Prova de conceito (sem código de produto)** | Medir tokens/latência de A vs B; validar `code --open-url` com `/open?prompt=` (pré-preenche? aceita `/corp-work-item`? respeita `useTerminal`?); validar texto após o ID na skill Corp | Relatório curto em `results/`; decide D-01, D-03, D-06 |
| **1. MVP backend** (entregue) | Perfil `studio` em `claude_cli`/`llm.py`; serviço da squad (2 estágios); `aurora_studio_rounds`; endpoints de sessão/rodada/aprovação; SSE; `llm_usage`; ADR 0027 | AC2 a AC5, AC11 a AC14 |
| **2. MVP frontend** | Painel na tela inicial; intent de voz determinístico ("estúdio de prompt", "me ajuda a escrever um prompt"); progresso, edição, histórico, apontamentos, aprovação | AC1 a AC5 |
| **3. Lançamento Orca** (entregue) | `launch-options`, `preview`, `launch/orca`; diálogo "Aprovar e executar" sobre `/sessions/tasks/...` | AC6, AC7, AC10 |
| **4. Lançamento VS Code e Corp** (entregue) | Verbo `vscode.claude.open` (R2) + detecção de workspace no host + pergunta de ID da US + modo Corp da squad | AC8, AC9 |
| **v2** (entregue, exceto a opção B) | Rodada de adaptação Corp, retenção de rodadas, override `workspace` no `projects.yaml`, filtro de sessões. A opção B (skill nativa) segue como evolução, **não implementada** (só se a prova mostrar ganho) | D-07 (override), D-08 (`corp_adapt`), D-09 (filtro), retenção de 90 dias: ver "Notas da implementação (v2)" |
| **v3** (parcial) | Worktree nova no VS Code para projetos pessoais (verbo `git.worktree.add`, R2) e streaming parcial do texto do Opus: **entregues**. Extensão auxiliar do VS Code (opção 4): **pendente**, proposta em `specs/features/estudio-extensao-vscode.spec.md` (aguarda decisões) | Ver "Notas da implementação (v3)" |

## Out of Scope

- NOT: os agentes da squad falarem, terem voz ou aparecerem como personas faladas.
- NOT: usar `ANTHROPIC_API_KEY`, OpenRouter ou o CLI do host agent como alternativa (nem como fallback).
- NOT: executar qualquer coisa sem o gesto humano explícito, inclusive "enviar" a primeira mensagem no Claude Code.
- NOT: escrever em repositório ou no Azure DevOps de projeto Corp; criar worktree em projeto restrito; mudar a esteira ou o plugin Corp.
- NOT: incluir etapas Spec Kit por padrão (só com a opção marcada, fora do Corp).
- NOT: push, merge, deploy ou exclusão pelo executor (regras fixas do pacote continuam valendo).
- NOT: reutilizar worktree existente do Orca (não existe caminho aprovado hoje).
- NOT: ler a US do Azure para montar o prompt Corp (a skill do plugin faz isso na esteira).
- NOT: mudar RBAC, `auth.py`, `security_guard.py` ou `chief_agent.py`.

## Decisões abertas (com recomendação)

- **D-01. Como a skill Karpathy chega à squad.** A (texto injetado no `--system-prompt`), B (`--plugin-dir` curado + ferramenta `Skill`) ou C (host com `HOME` real). **Recomendação: A no MVP**, avaliar B na fase 0. **Decisão aceita: A no MVP.** Confirmada pela fase 0 (rodada completa em 48 s, sem `Skill` tool). B segue como evolução, não medida.
- **D-02. Onde roda o perfil `studio`.** No container (token `CLAUDE_CODE_OAUTH_TOKEN`, isolado, skill por cópia `:ro`) ou no host agent. **Recomendação: container.** **Decisão aceita: container.**
- **D-03. "Claude no terminal integrado do VS Code" literal.** Nenhuma opção é limpa e totalmente validada. **Recomendação: MVP com a opção 1 (painel do Claude Code pré-preenchido via `vscode://anthropic.claude-code/open`) e fallback 5/6 (terminal externo com `--ide`); decidir após a prova de conceito entre manter o painel, validar `useTerminal` ou construir a extensão auxiliar (v3).** **Decisão aceita: opção 1 com fallback 5/6.** Fase 0: o handler `/open` abre o painel nativo e só pré-preenche (ver resultados); `useTerminal` não é honrado pela URI; teste visual manual pendente.
- **D-04. Prompt entregue ao VS Code pela URI ou por arquivo.** URI expõe o texto no `argv` por segundos e tem limite de tamanho. **Recomendação: URI no MVP com limite de 7000 caracteres e sem segredos; arquivo 0600 só se a prova mostrar truncamento.** **Decisão aceita: URI, limite 7000 caracteres, sem segredos.** Fase 0: no pior caso (7000 caracteres acentuados) a URI tem 42 mil caracteres; round-trip OK.
- **D-05. Um clique ou dois para executar no Orca.** `/sessoes` usa "Aprovar execução" e depois "Executar". **Recomendação: um diálogo único "Aprovar e executar" com o resumo completo do pacote (o clique é o gesto humano), mantendo o token só em memória.** **Decisão aceita: diálogo único "Aprovar e executar".**
- **D-06. Texto do contexto na esteira Corp.** Contexto após o ID na mesma mensagem, ou em mensagem separada. **Recomendação: mesma mensagem; cair para mensagem separada se a prova mostrar que a skill confunde o texto com o ID.** **Decisão aceita: mesma mensagem.** Fase 0: leitura do `SKILL.md` não mostra conflito; teste ao vivo pendente (ver resultados).
- **D-07. Descoberta do `.code-workspace`.** Detecção em tempo de execução (só na raiz do projeto) ou campo `workspace` no catálogo. **Recomendação: detecção no MVP; campo na v2 (exige coluna e migração).** **Decisão aceita: detecção em tempo de execução; v2 entregue: campo opcional `workspace` no catálogo, com precedência sobre a detecção.**
- **D-08. Projeto escolhido no início ou só ao lançar.** Perguntar o projeto no começo permite o modo Corp desde a rodada 1. **Recomendação: campo opcional no início, com inferência por alias; se só definido depois e for Corp, rodada de adaptação (`corp_adapt`).** **Decisão aceita: projeto opcional no início.** v2 entregue: rodada `corp_adapt`.
- **D-09. Mostrar sessões do Estúdio em `/sessoes`.** **Recomendação: sim, sem filtro no MVP.** **Decisão aceita: listar em `/sessoes`.** v2 entregue: filtro `?studio=include|exclude|only` + selo "Estúdio".
- **D-10. ADR.** A spec cria uma ADR (0027) ao ser aprovada, porque toca roteamento de LLM (`llm.py`) e política R2 do agente local. **Recomendação: escrever a ADR junto com a fase 1.** **Decisão aceita: ADR 0027 junto da fase 1.**

## Resultados da Fase 0

Prova de conceito executada em 2026-11-15 no host (Claude Code 2.1.325, extensão `anthropic.claude-code` 2.1.323). Scripts em `scripts/poc/estudio/` (`poc_rodada.py`, `poc_uri.py`, `verificar_extensao.sh`); relatórios em `.claude/tmp/estudio-poc/` (não versionado). Nenhuma linha de código de produção.

### Rodada real (D-01)

Uma rodada, pela assinatura (`claude -p`, sem `--bare`, sem chave de API; variáveis `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` e `OPENROUTER_API_KEY` removidas do ambiente do subprocesso), com a rubrica Karpathy no `--system-prompt` e as flags do perfil leve (`--setting-sources ""`, `--strict-mcp-config`, `--tools ""`, `--max-turns 1`, `--no-session-persistence`). Pedido fictício: botão "Exportar CSV" na tela de histórico de briefings.

| Chamada | Modelo | Relógio | Entrada (total) | Saída |
|---|---|---|---|---|
| Analista | `claude-sonnet-5-5` | 18,5 s | 1777 | 2267 |
| Arquiteto | `claude-sonnet-5-5` | 20,7 s | 1778 | 2329 |
| QA | `claude-sonnet-5-5` | 21,3 s | 1770 | 2464 |
| Consolidação | `claude-opus-5-5` | 26,7 s | 8988 | 2781 |
| **Rodada** | | **48,0 s** (21,3 s estágio 1 + 26,7 s estágio 2) | **14 313** | **9841** |

Entrada total = `input_tokens` + `cache_creation_input_tokens` + `cache_read_input_tokens` do JSON do CLI (a cópia do prompt entrou como `cache_creation`, sem leitura de cache na primeira chamada). Todas as 4 respostas vieram em JSON válido e no esquema pedido (revisores com 6 a 10 itens por lista; consolidação com prompt de 3638 caracteres, 6 lacunas, 7 riscos, 9 perguntas e 9 premissas).

Comparação com a estimativa da spec (por rodada):

| Item | Estimado | Medido |
|---|---|---|
| Entrada | ~40 mil tokens | 14,3 mil (rubrica real tem ~600 tokens, não 4 mil) |
| Saída | ~7 mil | 9,8 mil |
| Latência | 60 a 120 s | 48 s |
| Sessão de 3 rodadas | 3 a 6 min | ~2,5 min (extrapolado; rodadas 2+ levam o prompt corrente e podem ser um pouco maiores) |

Os custos em dólar que o CLI informa (~US$ 0,22 por rodada) são apenas informativos: a cobrança é da cota da assinatura (`llm_usage` grava `cost_usd=0`). Os tetos da spec (90 s revisor, 150 s Opus, 240 s rodada) têm folga de pelo menos 3x.

Limites da medição: uma única rodada, um único pedido, sem leitura de cache. A variância (outras horas, cota quase no limite) não foi medida; recomenda-se registrar latência em `studio.round_finished` e reavaliar.

**Conclusão D-01:** A (rubrica injetada no `--system-prompt`) funciona, é determinística e cabe com folga na latência prevista; mantida no MVP. B (`--plugin-dir` + `Skill`) não foi medida e continua como evolução, sem urgência.

### URI do VS Code (D-03 e D-04)

Verificação somente leitura no código instalado (`scripts/poc/estudio/verificar_extensao.sh`):

- `extension.js:1280`, `handleUri`: `case"/open":{let w=A.get("session")??void 0,C=A.get("prompt")??void 0; ... executeCommand("claude-vscode.primaryEditor.open",w,C)}`.
- `extension.js:1280`: `primaryEditor.open` chama `c.createPanel(b,A,...)`, ou seja, abre o **painel nativo** do Claude Code; o handler não consulta `claudeCode.useTerminal`.
- `webview/index.js:2557`: sem sessão informada, o caso `fresh_with_prompt` faz `createSession().then(O=>{O.initialPrompt.value=j})`.
- `webview/index.js:2555`: `let xr=e.initialPrompt.value;Z(()=>{if(xr)l.current?.setInputText(xr),e.initialPrompt.value=void 0},[e,xr])`. O texto vai para o campo (`setInputText`) e **não é enviado**; nenhuma ocorrência de `initialPrompt` fica ao lado de send/submit (conferido pelo script).

Encoding (`poc_uri.py`): `urllib.parse.quote(..., safe='')` (espaço vira `%20`, `+` vira `%2B`; necessário porque o parser da extensão, `URLSearchParams`, trata `+` como espaço). Round-trip idêntico em Python e em Node `URLSearchParams` para: texto com acentos, quebras de linha, aspas, `&`, `#`, `%`, `+`, URL embutida e o caso Corp. Limite: 7000 caracteres aceitos, 7001 rejeitado, segredo (`sk-...`) rejeitado. No pior caso (7000 caracteres acentuados) a URI tem 42 043 caracteres, abaixo do limite de 128 KB por argumento do Linux; o limite de 7000 caracteres continua sendo o de produto, não o técnico.

**Conclusão D-03:** a opção 1 é a mais adequada: pré-preenche sem enviar (gate humano preservado). Ressalva: abre o painel, não o terminal integrado, e ignora `useTerminal`. Fica pendente o teste visual no host (abaixo), que também verifica o comportamento com `/comando` de plugin e o `code --open-url` no ambiente do usuário. **Conclusão D-04:** URI viável no MVP com o limite de 7000 caracteres; arquivo 0600 não é necessário.

### Esteira Corp (D-06)

O `SKILL.md` do `corp-work-item` (plugin 1.11.2) manda "obter o ID da US (argumento ou pergunta)" e nunca prosseguir sem ID; não define sintaxe rígida nem trata o restante do argumento como ID. Não foi executada ao vivo de propósito: a skill leria a US no Azure. A mensagem gerada põe o ID sozinho na primeira linha e o contexto depois de uma linha em branco, o que minimiza o risco de o modelo confundir números do contexto com o ID. O ID passa por `^\d{1,9}$` antes de entrar na mensagem.

**Conclusão D-06:** manter a mesma mensagem. Teste manual a pedir ao usuário com o ID fictício 12345: ao apertar Enter a skill tentará ler a US (somente leitura, deve responder "US inexistente"); basta ver que ela usou **12345** como ID e tratou o restante como contexto. Se confundir, cair para a mensagem separada (decisão já prevista em D-06).

### Comandos para o teste manual (não executados pelo agente)

Gerados por `python3 scripts/poc/estudio/poc_uri.py` (também gravados em `.claude/tmp/estudio-poc/uris.json`). Esperado: abre o painel do Claude Code com o texto no campo, sem enviar.

Comum:

```bash
code --open-url 'vscode://anthropic.claude-code/open?prompt=Objetivo%3A%20adicionar%20o%20botao%20%22Exportar%20CSV%22%20na%20tela%20de%20historico%20de%20briefings.%0ACriterios%20de%20aceite%3A%0A-%20403%20sem%20permissao%0A-%20CSV%20com%20acentos%20%28a%C3%A7%C3%A3o%2C%20cora%C3%A7%C3%A3o%29%20%26%20aspas%20%27simples%27%0A-%20100%25%20dos%20testes%3A%20pytest%20-q%20%26%26%20npm%20run%20test%20%20%23%20sem%20regressao%0AObs.%3A%20URL%20de%20exemplo%20https%3A%2F%2Fexemplo.invalid%2Fa%3Fb%3D1%26c%3D2%2B3%23x'
```

Corp (`/corp-work-item 12345` + contexto):

```bash
code --open-url 'vscode://anthropic.claude-code/open?prompt=%2Fcorp-work-item%2012345%0A%0AContexto%20do%20desenvolvedor%20%28preparado%20pela%20Aurora%2C%20revisado%20e%20aprovado%20pelo%20usu%C3%A1rio%29%3A%0AObjetivo%3A%20corrigir%20o%20filtro%20por%20periodo%20na%20listagem%20de%20atendimentos.%0ARestricoes%3A%20nao%20alterar%20migracoes%3B%20manter%20a%20API%20publica.%0A%5BDUVIDA%5D%20o%20periodo%20e%20em%20UTC%3F'
```

## Notas da implementação (fase 1)

Backend em `app/routers/aurora_studio.py`, `app/services/studio_{squad,sessions,prompts}.py`, `app/schemas/aurora_studio.py`; perfil em `claude_cli.call_studio` e `llm.studio_complete`; migração `20261115_150000_studio_rounds`. Os contratos acima valem; o que a implementação **precisou fixar ou acrescentar** (aditivo, nenhuma rota ou campo do contrato mudou de significado):

| Tema | Como ficou |
|---|---|
| Item de apontamento | `findings.gaps|risks|open_questions` são listas de `{text, role, rubric_rule}`: `role` em `analista|arquiteto|qa` (ou `aurora` quando a consolidação não atribui) e `rubric_rule` = regra da rubrica ou `null` (a saída do modelo também pode trazer `rule`, normalizado para `rubric_rule`). Máximo 20 itens por lista, 600 caracteres por item |
| `reviewers[]` | `{role, model, ok, kind?, duration_ms, tokens_in, tokens_out}` (mesmos campos de `studio.reviewer_finished`); revisor ausente ou com `ok=false` recebe uma nota em `assumptions` ("Revisor <papel> indisponível nesta rodada (<kind>)") |
| `GET /rounds/{rid}` | Além do contrato: `id`, `session_id`, `kind`, `instruction`, `failure_kind`, `failure_message` (texto fixo e acionável, sem conteúdo), `skill{name,version,hash}`, `use_speckit`, `created_at`, `finished_at` |
| `GET /sessions` | Lista `{id, title, status, project_id, rounds, last_round_status, approved, created_at, updated_at}`; só sessões com rodadas (sessão orquestradora comum responde 404 em `/studio/sessions/{id}`) |
| `GET /sessions/{id}` | Resumo das rodadas em `rounds[]` (`{id, round_no, kind, status, failure_kind, prompt_hash, duration_ms, created_at, finished_at}`). Formato: `{id, title, status, project_id, created_at, updated_at, rounds[resumo], approved{round_id, round_no, prompt_hash, approved_at}|null, launch: null}`; `launch` é reservado às fases 3 e 4 |
| Erros de domínio | `detail = {code, message, ...}`: `round_in_progress` e `round_limit` (409), `round_not_running` e `round_not_completed` (409), `session_closed` (409), `project_not_found`, `prompt_too_long` e `secret_detected` (422; este traz `positions: [{start, end}]`, nunca o valor). `no_acceptance_criteria` fica para o lançamento Orca (fase 3), quando a IDE é conhecida |
| `POST /rounds/{rid}/cancel` | Responde 200 com a rodada (`status=cancelled`); mata os subprocessos; evento `studio.round_cancelled` com `kind:"cancelled"` |
| SSE | `ping=15`; o fluxo **encerra** quando não há rodada `running` e nada novo após o cursor (replay por `Last-Event-ID` ou `?after=`); o cliente reabre ao iniciar nova rodada. `studio.session_created` e `studio.round_requested` são só de auditoria e não vão ao SSE. `studio.prompt_approved` traz `{round_id, prompt_hash}` |
| Sessão e título | Título `Estúdio: <primeiros 60 caracteres, segredos mascarados>`; o evento `studio.session_created` leva só `project_id`, `input_mode`, tamanho e hash da entrada |
| Colunas extras em `aurora_studio_rounds` | `use_speckit` (herdado pelas rodadas seguintes), `skill_meta` (nome/versão/hash da rubrica, ou `error`), `duration_ms`, `approved_text`, `approved_hash`, `approved_at` (texto final aprovado, incl. edição manual; fica fora da trilha append-only) |
| Rubrica | Lida de `STUDIO_SKILLS_DIR` (padrão `storage/studio-skills`, montado `:ro` no compose) em `karpathy-guidelines/SKILL.md` (+ `VERSION`); mantida por `scripts/sync-studio-skills.sh`. Sem a cópia a rodada falha (`failure_kind=error`, mensagem manda rodar o script) |
| Revisor `rubric_notes` | Substituído por `rubric_rule` em cada item (mesma informação, já associada ao apontamento) |
| Corp / Spec Kit | A ficha do projeto e a regra "não inventar critérios; usar [DÚVIDA]" entram desde a rodada 1 quando o projeto é do grupo `corp`; o Spec Kit só entra no prompt com `use_speckit=true` (linhas `/speckit-*` são removidas se o modelo as escrever sem pedido) |
| Segredos na aprovação | Chaves conhecidas (`injection_guard`), atribuições `senha|token|api_key|secret = valor` com letra e dígito e IPv4 (exceto loopback `127.*` e `0.*`) bloqueiam com `secret_detected` |

Limites e constantes: 3 chamadas simultâneas (semáforo), 1 rodada ativa por usuário (rodada `running` sem tarefa viva, por exemplo após reinício do backend, vira `failed` ao próximo pedido), 8 rodadas por sessão, 90 s por revisor, 150 s no Opus, 240 s por rodada, `studio.round_completed` registra `duration_ms`.

## Notas da implementação (fase 3)

Backend em `app/services/studio_launch.py` (+ rotas em `app/routers/aurora_studio.py`, schemas `Launch*` em `app/schemas/aurora_studio.py`); frontend em `features/estudio-prompt/StudioLaunch.tsx`, `useStudioLaunch.ts`, `launchModel.ts`. **Sem migração e sem verbo novo no host agent**: o Orca reaproveita `aurora_session` -> `aurora_session_exec` -> `orca_runs.dispatch_prepared` sem alteração de política, e o runbook de integrações (§6.6) não muda. Aditivo ao contrato:

| Tema | Como ficou |
|---|---|
| `GET /launch-options` | Exige prompt aprovado (409 `not_approved`). Além do contrato: `projects[]` (catálogo inteiro: `{id,name,group,restricted,default_ide,orca_available,orca_reason}`, sem `path`), `execution_enabled`, `use_speckit` (herdado da rodada, falso em Corp) e `prompt_hash`. `suggested_projects` = nome/alias na descrição (sem acento/caixa, alias >= 3 caracteres, no máximo 5). `ides.vscode.available=false` com motivo (fase 4); `requires_us_id` e `us_candidates` já no formato final (candidatos vazios até a fase 4) |
| Regra de IDE | `default_ide`: grupo `corp` -> VS Code; demais com `orca_repo` -> Orca; sem `orca_repo` -> VS Code. Orca disponível só se não restrito, com `path`, `default_branch` e `orca_repo` (motivo textual em `orca_reason`) |
| `POST /launch/preview` | Corpo do contrato (+ `us_id`, `use_workspace` aceitos e ignorados no Orca). Sem tarefa nem host; grava o evento `studio.launch_previewed` (ids, escolhas e `launch_hash`, sem texto). Resposta `{preview{summary, project, ide, base_branch, branch_pattern, executor_model, prompt_hash, prompt_len, acceptance_criteria[], prohibitions[], use_speckit, warnings[], execution_enabled, command:null}, launch_hash}`. `launch_hash` = sha256[:32] de sessão + hash aprovado + escolhas |
| Erros do preview/launch | `not_approved` e `launch_not_previewed`/`launch_stale` (409), `project_not_found`, `new_worktree_required` e `no_acceptance_criteria` (422), `project_not_executable` e `ide_unavailable` (409), `project_restricted` e `execution_disabled` (403). Recusas de política emitem `studio.launch_denied` + `AuditLog` `denied` |
| `no_acceptance_criteria` | Fase 1 deixou para cá. Critérios = itens de lista sob título com "critério(s)", "aceite", "acceptance criteria", "definição de pronto" ou "definition of done" (Markdown, negrito ou `Título:`; também `Critérios: texto` na mesma linha). Sem nenhum, 422 já na prévia |
| `POST /launch/orca` | Corpo `{launch_hash}`; relê o evento da prévia e recusa se o texto aprovado mudou (`launch_stale`). Cria a tarefa na MESMA sessão do Estúdio (`objective` = texto aprovado, `minimal_context` = apontamentos abertos (+ sequência Spec Kit só se marcada), `limits` = itens sob "restrições/limites/proibido", `acceptance_criteria` extraídos, `executor_model` Sonnet, `worktree` = nome planejado), define o projeto da sessão (`session.project_set`) e faz o `dispatch` (status `in_progress`). Responde 201 `{task_id, packet_hash, project_id, branch, reused}`. **Idempotente por `launch_hash`** (repetir devolve a mesma tarefa com `reused=true`). Não executa: o gesto seguinte é `execute-approval` + `execute` |
| Flag desligada | `execution_disabled` (403) no `launch/orca`, antes de criar a tarefa; a prévia só informa `execution_enabled` |
| Spec Kit (AC10) | Desmarcado por padrão; marcado, a sequência entra no `minimal_context` da tarefa; desmarcado, nada de `/speckit-*` é acrescentado, e a prévia avisa se o prompt aprovado (editado à mão) cita etapas Spec Kit |
| `GET /sessions/{id}` | `launch` deixou de ser sempre nulo: `{ide, project_id, task_id, launch_hash, confirmed_at}` do último `studio.launch_confirmed` |
| Diálogo "Aprovar e executar" | Painel "Lançar execução" dentro do Estúdio, após aprovar (projeto, worktree nova fixa, IDE com default, Spec Kit, prévia). Um clique encadeia `launch/orca` -> `execute-approval` -> `execute`; o token só existe no escopo da função (memória). Acompanha o run por `GET /aurora/sessions/{id}` (poll 5 s enquanto ativo) e aponta para `/sessoes`. Falha em qualquer etapa diz qual foi; tentar de novo é seguro (idempotência + token novo) |
| `secret_detected` | O frontend mostra as `positions[]` (caracteres X a Y, sem o valor) e seleciona o trecho no editor; `AuroraApiError` agora guarda o `detail` bruto |

Divergências e pontos de atenção:

- **Sem hash do pacote na prévia.** O pacote só existe depois de a tarefa ser criada (o `task_id` entra no hash); a prévia mostra o `launch_hash` e o hash do prompt, e o `packet_hash` volta no `launch/orca` (e na aprovação de execução).
- **AC12 e `task.dispatched`.** O `dispatch` existente grava o pacote inteiro (incluindo o objetivo, ou seja, o prompt aprovado) no evento append-only `task.dispatched`. É o comportamento do caminho Orca reaproveitado (ADR 0024) e a spec manda não alterá-lo; os eventos `studio.*`, o `AuditLog` e os logs continuam só com ids e hashes. Retenção desse texto fica para a v2 (anular/redigir no dispatch exigiria mudar a sessão orquestradora).
- **Diálogo inline.** Para não aninhar dois modais com foco preso, o "diálogo" é uma seção do próprio painel do Estúdio.
- **VS Code e Corp** seguem para a fase 4 (`ide_unavailable`; Corp já vem com Orca recusado e VS Code como padrão).

## Notas da implementação (fase 4)

Backend: `app/services/studio_vscode.py` (mensagem, URI, ponte com o host) e `studio_launch.py` (`launch_vscode`); rota `POST /sessions/{id}/launch/vscode` em `routers/aurora_studio.py`; verbo `vscode.claude.open` em `host_local/executors/vscode.py` + `docs/reference/configs/local-agents.json`; `local_agents.run_confirmed`; piso R2 `local.vscode.claude.open` em `aurora_policy.py`. Frontend: `StudioLaunch.tsx`, `useStudioLaunch.ts`, `launchModel.ts`. **Sem migração** (a execução VS Code usa `aurora_session_artifacts` e eventos existentes). Aditivo ao contrato:

| Tema | Como ficou |
|---|---|
| Verbo `vscode.claude.open` (R2) | Params `{project_id (24 hex do catálogo do host), use_workspace?, prompt_enc}`; `approval: voice` + `preview_template` (exigência do manifesto), **sem `triggers`** (a fala não alcança o verbo; só o Estúdio). Flags: `LOCAL_AGENTS_ENABLED`, `LOCAL_AGENT_VSCODE_ENABLED` e `DESKTOP_HOST_CONTROL_ENABLED` (backend e host agent). Aprovação assinada HMAC (TTL 5 min, uso único) ligada a caminho + corpo, emitida dentro de `approval_token.user_confirmed` por `local_agents.run_confirmed` |
| Sem `prompt_ref` | A spec previa referência em memória no host (TTL 2 min). Não foi preciso: o texto vai no corpo assinado (a aprovação cobre o hash do corpo) como `prompt_enc`, percent-encoding UTF-8 de tudo (inclusive `-`, para o valor nunca virar flag e passar no validador de parâmetros: sem controle, sem `-` inicial). O host decodifica e revalida: tamanho (<= 7000), UTF-8, segredo conhecido (`injection_guard.secret_spans`). Nada do texto vai a log, evento, `AuditLog` ou `LocalActionPending` (não há pendência: a confirmação é o botão) |
| Execução no host | Sem shell, argv em lista: `code --reuse-window <workspace ou pasta>`, espera de 2,5 s (a URI vai à janela ativa) e `code --open-url vscode://anthropic.claude-code/open?prompt=<prompt_enc>`. Só pré-preenche o painel do Claude Code; ninguém envia (AC8) |
| Projeto e caminho | O cliente manda só o `project_id` do catálogo do servidor. O backend acha o `project_id` do host casando o fim de `projects.path` com `root/relative_path` da listagem do host (`desktop_host.list_local_projects`); sem casamento único: 409 `host_project_not_found`. O host revalida o ID com `resolve_project` (dentro de `DESKTOP_ALLOWED_ROOTS`) |
| Workspace (D-07) | Detecção só no host: `*.code-workspace` apenas na raiz do projeto (nunca em ancestrais), dentro de `DESKTOP_ALLOWED_ROOTS`, sem symlink nem nome sensível. **Empate no mesmo nível não abre o painel de escolha**: o verbo recusa (`INVALID_PARAMS`, "desmarque o workspace") e o usuário desmarca o toggle. Sem workspace, abre a pasta (`target: folder`). `use_workspace` vem ligado por padrão só em Corp |
| `POST /launch/preview` (vscode) | `new_worktree=true` no VS Code: 422 `new_worktree_unavailable`. `us_id` só vale em Corp (ignorado nos demais) e é validado 1 a 99999999. A prévia já monta a mensagem inicial e recusa se passar de 7000 caracteres (comando e cabeçalho contam): 422 `prompt_too_long`. Sem exigência de critério de aceite (o humano revisa no VS Code). `command` mostra só `/corp-work-item <ID>` (nunca o contexto); `base_branch`, `branch_pattern` e `executor_model` vêm vazios |
| Mensagem inicial | Corp: `/corp-work-item <ID>` (ou sem ID), linha em branco, `Contexto do desenvolvedor (preparado pela Aurora, revisado e aprovado pelo usuário):` e o prompt aprovado. Demais: o prompt aprovado; Spec Kit só se marcado e se o texto ainda não o cita (AC10). Em Corp o Spec Kit fica oculto e é ignorado |
| `POST /launch/vscode` | Corpo `{launch_hash, confirmed}`; `confirmed=true` é o gesto humano ("Aprovar e executar"), senão 403 `approval_required` (+ `studio.launch_denied`). Erros do contrato: `not_approved`, `launch_not_previewed`, `launch_stale`, `ide_unavailable` (prévia era do Orca), `project_not_executable` (sem `path`), `execution_disabled` (403; também vale `AURORA_SESSION_EXECUTION_ENABLED`, por espelhar o Orca), `host_disabled` (503, flag desligada, com o nome da flag), `host_unavailable` (503, host agent fora), `host_project_not_found` (409), `policy_denied` (403), `host_timeout` (504), `host_failed` (502). Falha grava `studio.launch_failed` (só código) e permite tentar de novo. Resposta 200 `{status, launcher, project_id, target: workspace|folder, workspace (nome do arquivo), reused}` |
| Idempotência | Repetir a confirmação **sem nova prévia** devolve `reused=true` sem abrir o VS Code de novo (duplo clique). Uma nova prévia (mesmo `launch_hash`) libera reabrir. O Orca segue idempotente por tarefa |
| Auditoria | `studio.launch_confirmed` (ide, projeto, `launch_hash`, `target`, `us_id`, flags), `AuditLog` `aurora.studio.launch_vscode` e `aurora.local.vscode.claude.open` (só `param_keys`, tamanhos de evidência e risco), artefato `aurora_session_artifacts` (`link`, "VS Code: <projeto>", URI sem conteúdo) e `session.project_set`. Nenhum texto do prompt (AC12) |
| `launch-options` | `ides.vscode.available` = projeto com `path`; `workspace` fica nulo (só o host sabe). `us_candidates` (Corp): itens da iteração atual vindos de `azure_devops.section_for` (somente leitura, `{id,title,type,state}`, até 15, título não confiável e cortado em 120); sem Azure configurado ou com falha: lista vazia |
| ID da US opcional | A spec manda opcional ("informar depois") e vence o pedido de "obrigatório": o painel exige uma escolha explícita (ID válido **ou** "Informar depois"), o backend aceita sem ID e a mensagem vira o comando puro `/corp-work-item` |
| Modo Corp da squad | Já vinha da fase 1 (`_CORP_RULE` desde a rodada 1 quando o projeto é Corp); a rodada `corp_adapt` segue na v2 |
| Painel | VS Code habilitado; toggle de workspace; campo numérico do ID com chips das atividades; "Sem worktree nova" explicado; mesma ação "Aprovar e executar" (um clique) que chama `launch/vscode` com `confirmed=true`; resultado diz se abriu workspace ou pasta e que nada foi enviado. Voz: a spec não pede nada além do gatilho do Estúdio (AC1), então não há intent novo |

Pendências manuais (D-03/D-06, não executáveis pelo agente): o teste visual no host de que `code --open-url` entrega a URI à janela recém-aberta e de que o `/corp-work-item <ID>` pré-preenchido é aceito (ver "Comandos para o teste manual"); a espera de 2,5 s (`SETTLE_SECONDS`) pode precisar de ajuste.

## Notas da implementação (v2)

Backend: `services/studio_retention.py` (retenção), `studio_sessions.start_round` + `studio_squad._adapt` + `studio_prompts.adapt_system` (adaptação Corp), `host_local/executors/vscode.py` + `studio_vscode.open_claude` (override de workspace), `services/aurora_session.list_sessions` + `routers/aurora_session.py` (filtro). Frontend: `StudioLaunch.tsx` (botão de adaptação), `useEstudioPrompt.adaptTo`, `pages/Sessoes.tsx` (filtro e selo). **Uma migração** (`20261116_100000_proj_workspace`, só `projects.workspace`); **uma env nova** (`STUDIO_ROUNDS_RETENTION_DAYS`). A opção B (skill nativa) **não** foi implementada (fora do escopo desta entrega).

| Item | Como ficou |
|---|---|
| Rodada `corp_adapt` (D-08) | `POST /sessions/{id}/rounds` com `{kind:"corp_adapt", project_id}` (+ `prompt_text` opcional, o texto como está no editor). Só o Opus roda (sem revisores, `reviewers=[]`; eventos `round_started`, `consolidation_started`, `round_completed`), teto de 90 s. Base = `prompt_text` enviado, senão o prompt aprovado mais recente, senão o último concluído. Entrada: pedido original + `<prompt_atual>` + ficha do projeto + `repo_rules` + a mesma rubrica e `_CORP_RULE`. Saída no mesmo contrato (prompt + apontamentos); critério que o pedido não trouxe vira `[DÚVIDA]`; etapas `/speckit-*` e linhas `/corp-*` são removidas do texto |
| O comando `/corp-work-item <ID>` | **Desvio da leitura literal do pedido de v2** ("começa com `/corp-work-item <ID>`"): o texto adaptado NÃO leva o comando. O comando continua montado no lançamento (`studio_vscode.build_message`, fase 4), com o ID escolhido no painel; gravá-lo também no texto o duplicaria. A adaptação entrega o bloco "Contexto do desenvolvedor" (objetivo, restrições, riscos, `[DÚVIDA]`) |
| Efeitos da adaptação | O projeto Corp passa a ser o da sessão (`session.project_set`), a rodada é nova (conta no limite de 8) e herda `use_speckit=false`. O texto adaptado exige **nova aprovação** (a anterior continua valendo até lá). `skill_meta.corp` marca rodadas escritas no modo Corp (rodada normal com projeto Corp ou adaptação) |
| Erros da adaptação | 422 `project_required`, `project_not_found`, `project_not_corp`; 409 `no_prompt_to_adapt`, `already_corp` (a rodada de referência já é do modo Corp), `round_in_progress`, `round_limit`, `session_expired` (retenção) |
| `GET /launch-options` | `approved_corp` (a rodada aprovada já está no modo Corp). A prévia de projeto Corp avisa quando não está (`warnings`, texto "Adaptar ao formato Corp") sem bloquear |
| Painel | Projeto Corp escolhido no painel de lançamento + prompt aprovado fora do modo Corp: aviso e botão "Adaptar ao formato Corp" (desabilitado com rodada em andamento ou limite de rodadas). O clique cria a rodada; o resultado aparece no editor e pede "Aprovar prompt" de novo |
| Retenção | `STUDIO_ROUNDS_RETENTION_DAYS` (padrão 90, `0` desliga; no compose `${STUDIO_ROUNDS_RETENTION_DAYS:-90}`). Laço próprio (`studio_retention.dispatcher`, 1 passada 60 s após o boot e a cada 6 h). Em rodadas com mais de N dias e fora de `running`: `prompt_text`, `base_prompt`, `user_instruction` e `approved_text` viram nulos e `findings` vira `{}`; ids, hashes, `reviewers` (papel, modelo, tokens), `skill_meta`, durações e status ficam. A descrição original (`aurora_session_contexts`, `kind=goal`) vira o marcador `[descrição removida pela retenção do Estúdio]` só quando TODAS as rodadas da sessão são mais antigas que o corte. Idempotente; `AuditLog` `aurora.studio.retention` só com contagens. Sessão expirada: nova rodada responde 409 `session_expired` e o lançamento 409 `not_approved`; a sessão e o resumo das rodadas continuam legíveis |
| Retenção: o que NÃO cobre | `aurora_session_events` (append-only por trigger; payloads sem texto, exceto o `task.dispatched` do caminho Orca, que guarda o pacote com o prompt aprovado, ver fase 3); tarefas, artefatos e decisões da sessão (título da decisão só tem versão e hash); o título da sessão (primeiros 60 caracteres da descrição, segredos mascarados). Anular o `task.dispatched` exigiria mudar a sessão orquestradora e continua fora do escopo |
| Override `workspace` (D-07) | Campo opcional `workspace` por projeto em `config/projects.yaml`, semeado em `projects.workspace` (migração `20261116_100000_proj_workspace`, `String(300)`, nulo). Validado no carregamento do catálogo (`project_aliases.normalize_workspace`): extensão `.code-workspace`, sem controle nem `-` inicial, ≤ 300 caracteres; absoluto ou `~/...` vira **relativo ao `path` do projeto** (o servidor roda em container e o caminho absoluto dele não existe no host). Inválido invalida o arquivo do catálogo (como `provider` inválido). Remover a chave do YAML limpa a coluna no próximo seed |
| Override: validação no host | Vai no corpo assinado de `vscode.claude.open` como `workspace` (manifesto: `pattern \.code-workspace$`, ≤ 300), só quando `use_workspace=true`. O host agent (`resolve_workspace_override`) exige: não absoluto, sem nome sensível, arquivo regular que não seja symlink e que, resolvido, fique **dentro da raiz de `DESKTOP_ALLOWED_ROOTS` que contém o projeto**. O override vence a detecção (inclusive o empate de dois arquivos na raiz). Inválido ou ausente **não** cai para a detecção: recusa (`INVALID_PARAMS`, "desmarque o workspace"), e o painel mostra o erro; desmarcar o workspace abre a pasta |
| Override: interpretação de "dentro da raiz do projeto" | O pedido de v2 diz "dentro de `DESKTOP_ALLOWED_ROOTS` e da raiz do projeto". Interpretado como a **raiz permitida** do projeto, não a pasta do repositório: o levantamento da fase 0 mostrou que os `.code-workspace` do Corp ficam acima do repositório (até 3 níveis), e restringir à pasta do projeto deixaria o override sem uso. Escapar da raiz permitida (ex.: `../../fora.code-workspace`) é recusado. O workspace também precisa estar no projeto ou num **ancestral** dele (`project_root.is_relative_to(target.parent)`): o workspace de um projeto irmão (mesmo dentro da raiz permitida) é recusado, e o filtro de nome sensível roda também no caminho resolvido (symlink em diretório intermediário). Se a restrição literal (só dentro da pasta do projeto) for preferida, é uma troca de uma linha em `resolve_workspace_override` |
| Override: leitura | `launch-options` expõe `ides.vscode.workspace` (só o nome do arquivo) quando a sessão tem projeto com override; a prévia diz "workspace do catálogo: <nome>". O caminho relativo nunca vai à UI |
| Filtro de sessões (D-09) | `GET /api/aurora/sessions?studio=include\|exclude\|only` (padrão `include`: comportamento anterior; valor inválido = 422). `SessionOut.studio` (selo, só na listagem). Sessão do Estúdio = tem ao menos uma rodada. Em `/sessoes`: seletor "Filtrar sessões" (todas / ocultar as do Estúdio / só as do Estúdio) e selo "Estúdio" no item; trocar o filtro limpa a seleção |

Limites e pendências da v2: a rodada de adaptação não foi medida ao vivo (a meta de 20 a 40 s da spec vem do desenho; o teto é 90 s); `already_corp` só enxerga rodadas criadas depois desta versão (rodadas antigas sem `skill_meta.corp` contam como "fora do modo Corp" e podem ser adaptadas); a opção B segue em aberto.

## Notas da implementação (v3)

Entregues da linha v3: **(1) worktree nova no VS Code para projeto pessoal** e **(2) streaming parcial do texto do Opus**. **A extensão auxiliar do VS Code (opção 4) foi entregue como v1 em `specs/features/estudio-extensao-vscode.spec.md` (ADR 0028, 2026-11-17; Fases 3 e 4 dela ficam fora da v1)**, fora do escopo desta entrega (D-03 continua com o painel do Claude Code pré-preenchido). **Sem migração.** Envs novas: `LOCAL_AGENT_GIT_ENABLED` e `STUDIO_STREAM_PARTIAL_ENABLED`.

### Worktree nova no VS Code

Backend: `host_local/executors/git.py` (verbo `git.worktree.add`), `host_local/executors/vscode.py` (`claude.open` com `worktree`), `services/studio_vscode.py` (`add_worktree`, `worktree_branch`), `services/studio_launch.py`, manifesto `docs/reference/configs/local-agents.json`, piso R2 `local.git.worktree.add` em `aurora_policy.py` e `CONFIRMED_VERBS` em `local_agents.py`. Frontend: opção "Criar worktree nova e abrir o VS Code nela (sem push)" em `StudioLaunch.tsx`.

| Tema | Como ficou |
|---|---|
| Agente e verbo | Agente novo `git` (flag `LOCAL_AGENT_GIT_ENABLED`, no `.env` do backend e do host agent) com o verbo `worktree.add` (`git.worktree.add`), **R2**, `approval: voice` + `preview_template`, **sem `triggers`** (a fala não alcança o verbo; só o botão "Aprovar e executar"). Params `{project_id (24 hex do catálogo do host), branch}`; sem caminho e sem base no corpo: o host decide os dois. Está em `CONFIRMED_VERBS` (`("git", "worktree.add")`) e no piso da política (`local.git.worktree.add`: R2) |
| Fluxo (um clique) | `POST /launch/vscode` com `new_worktree` na prévia: (1) `host_project_id`; (2) `git.worktree.add` com aprovação assinada HMAC emitida dentro de `user_confirmed`; (3) confere que o host criou a worktree pedida (`evidence.worktree`); (4) `vscode.claude.open` com o novo parâmetro `worktree=<pasta>` (e `use_workspace=false`: o workspace do projeto principal não vale na worktree), também com aprovação assinada. O prompt pré-preenchido é o mesmo da fase 4; nada é enviado (AC8). O verbo `claude.open` com `worktree` só abre pasta já registrada como worktree em `<projeto>/.claude/worktrees/<slug>` |
| Branch e caminho | Branch `aurora/estudio-<resumo>-<id8>` (resumo = `orca_runs.make_slug` da descrição, id8 = início do id da sessão): determinística por sessão, então repetir o lançamento **reaproveita** a worktree em vez de criar outra. Caminho = `<repo>/.claude/worktrees/<resumo>-<id8>` (a branch sem `aurora/`), calculado no host a partir da branch. A prévia mostra `branch_pattern` (a branch exata) e `base_branch`; `LaunchVscodeOut.branch` devolve a branch usada |
| Validações NO HOST (não confiam no container) | (a) `project_id` resolvido em `DESKTOP_ALLOWED_ROOTS`; (b) o repositório precisa estar no catálogo `config/projects.yaml` do repositório da Aurora (o host agent não recebe o `PROJECTS_CATALOG_FILE` do `.env`; só vale se exportado no ambiente dele) e **não** ser restrito (`risk: restricted` ou grupo `corp`), nem estar dentro do caminho de um projeto restrito: recusa `POLICY_DENIED` (status `denied`, sem chamar o `git`); catálogo ausente ou ilegível também recusa (fail-closed); (c) branch só `^aurora/[a-z0-9]+(-[a-z0-9]+)*$` (sem sobreposição de quantificadores, ou seja, sem backtracking), até 80 caracteres, sem `..`, sem `-` inicial (o validador de parâmetros já recusa `-` e controle) e sem `.`/`/` extra; (d) caminho sempre dentro do repositório, `.claude` e `worktrees` nunca symlink, pasta não pode já existir (a menos que seja a worktree da mesma branch: reaproveita); (e) o repositório precisa ser o checkout principal (`.git` pasta); (f) base = `default_branch` **do catálogo do host**, resolvida como `refs/remotes/origin/<base>` (última busca) e, sem ela, `refs/heads/<base>`; nunca faz `fetch` |
| Execução do git | `git -C <repo> -c core.hooksPath=/dev/null worktree add --no-track -b <branch> <caminho> <base>`: argv em lista (sem `shell=True`), `stdin` fechado, `GIT_TERMINAL_PROMPT=0`, timeout de 45 s por chamada (o verbo tem 60 s), processo morto em timeout ou cancelamento, saída do git nunca vai a log ou fala. **Sem push, fetch ou pull**; `--no-track` evita upstream `origin/<base>` (um `git push` desatento não iria para a branch padrão); sem hooks do repositório. Depois acrescenta `/.claude/worktrees/` a `.git/info/exclude` (local, não versionado; idempotente) para a pasta não sujar o `git status` nem ser commitada por engano |
| Idempotência e falha parcial | O verbo é idempotente: worktree já registrada no mesmo caminho e branch devolve `reused=true` sem tocar em nada. Se a worktree foi criada e o `claude.open` falhou, o evento `studio.launch_failed` (só código) permite tentar de novo; a nova tentativa reaproveita a worktree. A confirmação repetida sem nova prévia continua devolvendo `reused=true` sem chamar o host |
| Projeto restrito (Corp) | Recusado em **duas** camadas: no backend (prévia e lançamento: 403 `project_restricted` + `studio.launch_denied`) e no host (`POLICY_DENIED`). O backend mapeia a recusa do host para 403 `policy_denied`. `new_worktree_unavailable` deixou de existir (o `new_worktree` agora é válido no VS Code para projeto pessoal) |
| Privacidade | A branch carrega palavras da descrição, por isso **não** vai a `studio.*`, `AuditLog` (`aurora.studio.launch_vscode` leva só `new_worktree`; `aurora.local.git.worktree.add` só `param_keys` e tamanhos de evidência) nem log; só a resposta da prévia e do lançamento (para a tela) a mostram |
| Erros novos | `project_restricted` (403) e `project_not_executable` (409, sem branch base) na prévia/lançamento com worktree; `host_failed` (502) se o host confirmar outra worktree; demais herdados da fase 4 (`host_disabled` com o nome da flag, `host_unavailable`, `policy_denied`, `host_timeout`) |
| Painel | No VS Code, checkbox "Criar worktree nova e abrir o VS Code nela (sem push)" (desligada por padrão; desabilitada e explicada em projeto restrito); com ela marcada o toggle de workspace fica desligado; a prévia mostra base e branch e o resultado informa a branch. No Orca segue a opção fixa "worktree nova" |

### Streaming parcial do texto do Opus

Backend: `services/claude_cli.py` (`call_studio_stream`), `services/llm.py` (`studio_complete(on_partial=)`), novo `services/studio_stream.py`, `services/studio_squad.py` (`_chief_call`) e o SSE em `routers/aurora_studio.py`. Frontend: `studioModel.ts` (`partialText`), `StudioProgressPanel.tsx`.

| Tema | Como ficou |
|---|---|
| O que o CLI oferece | `claude` 2.1.325: `--output-format stream-json` (exige `--verbose` com `--print`) + `--include-partial-messages`. Verificado ao vivo: uma linha JSON por evento; o texto vem em `stream_event` -> `content_block_delta` -> `text_delta`; a última linha (`type: result`) traz o mesmo envelope do formato `json` (`result`, `usage`, `modelUsage`, `is_error`), reaproveitado por `_parse_reply` |
| Só o consolidador | Os 3 revisores seguem sem stream (JSON único). O Opus (consolidação e `corp_adapt`) usa `call_studio_stream` quando o chamador passa `on_partial`; as demais flags do perfil `studio` (sem settings, MCP, ferramentas nem sessão, token OAuth, sem credencial de API) são as mesmas |
| Do JSON parcial ao texto | A saída do Opus é `{"prompt": "...", "findings": ..., "assumptions": ...}` (`prompt` é a 1ª chave). `studio_stream.extract_prompt_text` decodifica só o valor de `prompt` do JSON incompleto (escapes `\n`, `\"`, `\uXXXX` e pares substitutos cortados no fim nunca viram lixo), sem regex |
| Canal e throttle | **Não** passa por `aurora_session_events` (append-only e durável, seria persistir o parcial). Vai para um buffer **em memória por sessão** (`studio_stream._live`), lido pelo laço do SSE existente e enviado como `event: studio.partial_text`, `data: {round_id, seq, text}` (texto acumulado), **sem `id`** (fora do replay e de `Last-Event-ID`; o consumidor recém-conectado já recebe o parcial atual). Throttle no produtor: no máximo 1 publicação a cada 250 ms, salvo rajada de 400 ou mais caracteres brutos; o laço do SSE consulta o buffer a cada 250 ms enquanto há parcial (0,5 s sem) |
| Privacidade e limpeza | O parcial passa por `redact_secrets`, é cortado em 7000 caracteres e **nunca** vai a banco, evento, `AuditLog`, `llm_usage` ou log. É apagado quando a chamada do Opus termina (sucesso, falha ou cancelamento: `finally` em `_chief_call`). O texto oficial continua sendo o final, gravado em `aurora_studio_rounds` por `_complete`, que o frontend busca no `GET` da rodada |
| Cancelamento | Cancelar a rodada cancela a tarefa asyncio; `_spawn_stream` mata o grupo de processos (`SIGKILL`) e descarta o que sobrou nos pipes (`_reap`) antes de terminar, como o `_spawn` do perfil sem stream |
| Fallback | Só falha **do próprio stream** repete a chamada sem stream (`ClaudeCliError.kind == "stream"`: CLI sem as flags, nenhuma linha `result`, linha acima de 8 MB). Cota, autenticação, timeout, saída inválida e erro do modelo **não** repetem (gastariam a assinatura duas vezes). Callback que levanta exceção é desligado e a chamada segue. `STUDIO_STREAM_PARTIAL_ENABLED=false` volta ao comportamento anterior (sem parcial) |
| Limite de streams SSE e lançamento concorrente | `STUDIO_SSE_MAX_STREAMS_PER_USER` (padrão 3; no compose `${STUDIO_SSE_MAX_STREAMS_PER_USER:-3}`): acima do limite `GET .../events` responde 429 `too_many_streams`; a vaga é liberada no `finally` do gerador (fim normal ou desconexão) e, de reserva, por `BackgroundTask` (liberação idempotente). `studio_launch.launch_orca`/`launch_vscode` rodam sob `studio_guards.key_lock` por sessão: o pedido concorrente espera o primeiro e cai no caminho idempotente (`reused=true`), sem segunda tarefa nem segunda abertura. Estado em memória (processo único) |
| Frontend | `studio.partial_text` é tratado **antes** do filtro de replay (o parser SSE repete o `id` anterior em eventos sem `id`) e nunca avança `lastEventId`; vale só para rodada em andamento e `seq` mais novo. `StudioProgressPanel` mostra o texto crescendo num `<pre>` (texto puro, sem `dangerouslySetInnerHTML`) fora da região `aria-live` (não anuncia a cada trecho), com rolagem para o fim. Conclusão, falha e cancelamento apagam o parcial; o resultado final substitui o painel como antes |

Limites e pendências da v3: o streaming não foi medido ao vivo na rodada completa (só o formato dos eventos, com uma chamada mínima ao `claude` do host); o ganho de percepção depende de o Opus escrever `prompt` antes de `findings` (é a ordem pedida em `CHIEF_OUTPUT`, mas o modelo pode inverter: nesse caso o parcial só aparece no fim). A worktree criada fica em `.claude/worktrees` do projeto; removê-la é manual (`git worktree remove`). A extensão auxiliar (opção 4) continua pendente.

## Technical Notes

- Arquivos de revisão restrita tocados: `backend/app/services/llm.py` (perfil `studio` travado em `claude_cli`, fase 1, feito; `on_partial` na v3), `docker-compose.yml` (volume `studio-skills:ro`, fase 1, feito; envs da v3) e, nas fases 3 e 4 e na v3, `backend/app/services/aurora_policy.py` (pisos R2 dos verbos `local.vscode.claude.open` e `local.git.worktree.add`). Pedir confirmação antes de alterar.
- A skill do chat (`--max-turns 1`, sem ferramentas) não muda; o perfil `studio` é um segundo `argv` em `claude_cli.py` com limites próprios.
- Modelos vêm da política já existente (`claude-opus-5-5` orquestrador; `claude-sonnet-5-5` revisores/executor); ids fora disso são recusados.
- Sonar: sem `print`, sem `except` vazio, sem literal repetido, sem segredo ou IP em código; complexidade cognitiva <= 15 por função (a orquestração da rodada deve ser dividida em estágios pequenos).
- Cobertura do backend exige `concurrency = ["greenlet", "thread"]`.
- Frontend: funcional, React Query para estado do servidor, SSE com reconexão e `Last-Event-ID`, `aria-live` para progresso, sem estilos inline (exceto Framer Motion), respeita movimento reduzido.

## Affected Systems

| System | Impact |
|---|---|
| `backend/app/services/` | Novo `studio_squad.py` (rodada), `studio_launch.py` (preview e lançamento); `claude_cli.py` (perfil `studio`); `llm.py` (travar provedor); `aurora_session.py` (`set_project`); `aurora_policy.py` (verbo R2); `injection_guard` (uso) |
| `backend/app/routers/` | Novo `aurora_studio.py` |
| `backend/app/schemas/` e `models/` + `migrations/` | Schemas do Estúdio; `AuroraStudioRound`; migração nova com downgrade |
| `backend/app/host_local/executors/vscode.py` e `docs/reference/configs/local-agents.json` | Verbo `claude.open`, detecção de workspace; depende do PR #74 (aberto) para o resolvedor corrigido |
| `frontend/src/` | Painel do Estúdio na tela inicial, intent de voz, cliente SSE, `lib/auroraStudioApi.ts` |
| `docker-compose.yml` e `scripts/` | Volume `storage/studio-skills:ro` e `sync-studio-skills.sh` (revisão restrita do compose) |
| v2: `studio_retention.py`, `project_aliases.py`, `seed/projects.py`, `aurora_session.py`, `docker-compose.yml`, `.env.example` | Retenção (`STUDIO_ROUNDS_RETENTION_DAYS`), campo `workspace` do catálogo (migração `20261116_100000_proj_workspace`), filtro `?studio=` das sessões |
| v3: `host_local/executors/git.py` (novo), `vscode.py`, `local-agents.json`, `local_agents.py`, `aurora_policy.py`, `studio_vscode.py`, `studio_launch.py`, `claude_cli.py`, `llm.py`, `studio_stream.py` (novo), `studio_squad.py`, `routers/aurora_studio.py`, `host_agent_runner.py`, `docker-compose.yml`, `.env.example` | Agente `git` (`LOCAL_AGENT_GIT_ENABLED`), `claude.open` com `worktree`, streaming parcial (`STUDIO_STREAM_PARTIAL_ENABLED`); sem migração |
| `docs/` e `.ai/decisions.md` | ADR 0027, `docs/aurora-estudio-prompt.md` e registro da decisão |

## Dependencies

- Blocks: nenhuma.
- Blocked by: PR #74 (agentes `orca` e correções do `vscode`) para a fase 4; prova de conceito da fase 0 para D-01, D-03 e D-06.
- Related: `specs/features/agentes-locais.spec.md` (ADR 0026), `specs/features/aurora-v3-execucao-orca.spec.md` (ADR 0021), `docs/aurora-sessao-orquestradora.md` (ADR 0024, seção "Execução no Orca"), ADR 0019 e 0022 (assinatura Claude via CLI).

## Validation

```bash
cd backend && pytest tests/test_aurora_studio*.py -v
cd backend && pytest -q && ~/.local/bin/ruff check app tests
cd frontend && npm run test -- Estudio
./scripts/ci-local.sh
# Prova de conceito (fase 0, manual, no host): medir tokens/latência e testar a URI
claude --help | grep -E "plugin-dir|setting-sources|tools"
code --open-url "vscode://anthropic.claude-code/open?prompt=teste"
```
