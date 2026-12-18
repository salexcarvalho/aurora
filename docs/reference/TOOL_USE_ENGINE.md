# Tool Use Engine — Inspiração Jork

## Objetivo

Criar uma engine local que execute tarefas em etapas, com verificação antes de avançar.

## Fluxo

```txt
User Request
  ↓
Intent Detection
  ↓
Plan Generation
  ↓
Safety Check
  ↓
Tool Selection
  ↓
Step Execution
  ↓
Verification
  ↓
Next Step or Stop
  ↓
Final Report
```

## Ferramentas iniciais

```txt
ReadFile
WriteMarkdown
ListDirectory
GenerateReport
GeneratePrompt
CreateTask
UpdateTask
GitStatus
DockerStatus
LogSummary
CsvImport
ScreenSnapshotAnalysis future
BrowserAssistedReview future
```

## Regras

- tools destrutivas desativadas no MVP;
- execução real somente com confirmação;
- primeira versão pode ser mockada;
- registrar cada etapa.

## Tipos de etapa

```txt
analysis
suggestion
task_creation
report_generation
prompt_generation
verification
```

## Verification Pipeline

Cada etapa deve responder:

```txt
A etapa foi concluída?
Há erro?
Há risco?
Precisa de confirmação?
Pode seguir para próxima etapa?
```

## Exemplo

Pedido:

```txt
Aurora, revise o InfraVision e gere um plano para Codex.
```

Fluxo:

1. Atlas identifica projeto.
2. Pilar gera análise técnica.
3. Sonda identifica riscos.
4. Crivo sugere testes.
5. Sentinela valida segurança.
6. Aurora gera prompt final.
