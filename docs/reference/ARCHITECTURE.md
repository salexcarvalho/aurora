# Architecture — Aurora Command Center

## Visão geral

```txt
Usuário
  ↓
Interface Web Local
  ↓
Aurora Core Orchestrator
  ↓
Agent Router
  ↓
Agentes Especializados
  ↓
Ferramentas Locais / Memória / Relatórios
  ↓
Resposta Consolidada
```

## Camadas

### 1. Web UI

Responsável por:

- dashboard;
- cards dos agentes;
- timeline;
- tarefas;
- projetos;
- relatórios;
- comandos do usuário.

### 2. API Local

Responsável por:

- servir dados dos agentes;
- gerar briefing;
- criar tarefas;
- listar projetos;
- gerar relatórios;
- gerar prompts.

### 3. Agent Engine

Responsável por:

- receber comando;
- identificar intenção;
- selecionar agentes;
- executar fluxo;
- consolidar respostas;
- validar segurança.

### 4. Tools

Ferramentas locais:

- leitor de arquivos;
- leitor de Markdown;
- gerador de relatório;
- gerador de prompt;
- Git inspector;
- Docker inspector;
- CSV reader;
- futuro screen reader.

### 5. Memory/Nucleus

Memória local inspirada em estrutura tipo Jork:

```txt
nucleus/
  SELF.md
  USUARIO.md
  PROJECTS.md
  TASKS.md
  GOALS.json
  SNAPSHOT.md
  AGENTS.md
  SECURITY.md
```

## Arquitetura futura

```txt
Frontend React
  ↓
Local API Fastify
  ↓
Agent Engine
  ↓
Tools
  ├── Files
  ├── Git
  ├── Docker
  ├── CSV
  ├── Screen Snapshot
  ├── Browser Assisted Review
  └── External APIs autorizadas
```

## Segurança

O motor deve sempre seguir:

```txt
observar → analisar → sugerir → confirmar → executar → registrar
```
