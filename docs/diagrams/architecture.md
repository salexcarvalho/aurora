# Diagramas — Arquitetura e Fluxos

## Arquitetura (camadas)

```mermaid
flowchart TD
  U[Usuário / Usuário] --> FE[Frontend React + Vite]
  FE -->|REST + SSE + JWT| API[FastAPI /api]
  FE -->|Web Speech fallback| WS[Browser Speech APIs]
  API --> ENG[Briefing Engine]
  API --> CRUD[CRUD Projects/Tasks/Memories]
  API --> AUTH[Auth/RBAC/Audit]
  API --> AUTO[Automations]
  API --> TTS[TTS Status/edge-tts]
  API --> KB[Knowledge / Obsidian API]
  ENG --> CHIEF[Chief Agent / Aurora]
  ENG --> REG[Agent Registry]
  ENG --> LLM[LLM Wrapper]
  ENG --> SG[SecurityGuard / Sentinela]
  ENG --> RG[Report Generator]
  CHIEF --> MC[Memory Conclave]
  CHIEF --> REG
  REG --> MEM[Memórias relevantes]
  CRUD --> DB[(PostgreSQL)]
  AUTH --> DB
  ENG --> DB
  KB --> MC
  KB --> OV[storage/obsidian vault]
  MC --> DB
  MC --> OV
  RG --> FS[storage/reports/*.md]
  TTS --> EDGE[Microsoft edge-tts neural voices]
  AUTO --> BA[Playwright opcional]
  AUTO --> VISION[Describe screen]
  LLM -->|Anthropic compatibility| ANTH[Anthropic API]
  LLM -->|Default GPT-5 strategy| OR[OpenRouter API]
  VISION --> LLM
```

## Fluxo do Briefing (SSE)

```mermaid
sequenceDiagram
  participant FE as Frontend
  participant API as FastAPI
  participant ENG as Engine
  participant LLM as OpenRouter/Anthropic
  participant DB as Postgres

  FE->>API: POST /api/briefing/run
  API->>API: valida JWT + permissão
  API->>DB: cria briefing (running)
  API-->>FE: 202 {briefing_id}
  FE->>API: GET /briefing/{id}/stream (SSE)
  ENG->>DB: carrega contexto do dia
  ENG->>DB: Chief recupera memória
  ENG->>ENG: Chief identifica objetivo, prioriza e seleciona agentes
  ENG->>DB: persiste chief_plan na Memory Conclave
  loop agentes selecionados
    ENG->>DB: carrega tarefas/projetos/memórias do agente
    ENG->>LLM: system+contexto+memórias
    LLM-->>ENG: {status,summary,actions}
    ENG->>ENG: SecurityGuard.review
    ENG->>DB: persiste briefing_message + duration_ms/error_type
    ENG-->>FE: event: agent
  end
  ENG->>LLM: consolidação Aurora
  LLM-->>ENG: top 3
  ENG->>DB: consolidation + report
  ENG-->>FE: event: consolidation
  ENG-->>FE: event: done
```

## Fluxo de memória

```mermaid
flowchart LR
  FE[Memórias UI] --> API[/api/memories]
  KUI[Knowledge UI/API] --> KB[/api/knowledge]
  API --> MC[Memory Conclave]
  KB --> OBS[Obsidian Vault Markdown]
  TASKS[Tarefas/Projetos] --> MC
  BRMSG[Briefing Messages] --> MC
  TASKS --> OBS
  BRMSG --> OBS
  MC --> STM[Short Term virtual]
  MC --> WM[Working Memory]
  MC --> LTM[Long Term Memory]
  MC --> PM[Project Memory]
  MC --> UM[User Memory]
  MC --> AM[Agent Memory]
  MC --> DB[(agent_memories)]
  DB --> BR[Briefing Engine]
  BR --> MC
  MC --> CTX[DayContext por agente]
  CTX --> LLM[Prompt do agente]
  OBS --> MC
  MC --> OBS
```

## Fluxo de automação

```mermaid
flowchart LR
  FE[Comando voz/clique] --> API[/api/automations]
  API --> SEC[RBAC + auditoria]
  SEC --> OPEN[Abrir URL/app]
  SEC --> SCREEN[Descrever tela via LLM visão]
  SEC --> BROWSER[Playwright opcional]
  BROWSER --> FLAG{BROWSER_AUTOMATION_ENABLED}
  FLAG -->|false| UNAV[503 configurável]
  FLAG -->|true| ACT[Navegar/clicar/digitar com evidência]
```

## Fluxo de segurança (princípio)

```mermaid
flowchart LR
  O[observar] --> A[analisar] --> S[sugerir] --> C[confirmar] --> E[executar] --> R[registrar]
```
