# CLAUDE CODE MASTER PROMPT — Aurora Command Center

Você é um Senior Full Stack Engineer.

## Contexto

Crie um projeto local chamado `aurora-command-center`.

O objetivo é criar uma interface web local estilo **Aurora Command Center**, com agentes temáticos, para organizar o dia a dia do usuário, revisar projetos, tarefas, vendas, renovações, marketing, redes sociais, arquitetura de software, testes, infraestrutura e segurança.

Este projeto é pessoal e local.

Não é SaaS.

Não deve ser implementado dentro de outro projeto existente.

## Referências conceituais

- Sistema multiagentes estilo AI agents.
- Interface web com Aurora acionando agentes.
- Inspiração arquitetural em engine local com execução por etapas, verificação e memória local.

## Stack

Use:

```txt
React
TypeScript
Vite
Tailwind CSS
Framer Motion
Lucide React
Node.js
Fastify ou Express
SQLite opcional
```

## Objetivo do MVP

Criar uma interface web funcional com:

1. Dashboard.
2. Botão "Iniciar Conselho Diário".
3. Timeline animada.
4. 16 agentes com nome, cor, papel e status.
5. Cards de agentes.
6. Projetos iniciais.
7. Tarefas iniciais.
8. Relatório diário.
9. Gerador de prompt para Claude Code/Codex.
10. Regras de segurança visíveis.

## Agentes

Criar os agentes:

1. Aurora — Orquestrador
2. Bússola — Estratégia
3. Atlas — Projetos
4. Pilar — Arquitetura de Software
5. Crivo — Testes e QA
6. Farol — Marketing
7. Eco — Redes Sociais
8. Cume — Carreira e Entregas
9. Alicerce — Infraestrutura e DevOps
10. Sentinela — Segurança
11. Vigia — Pesquisa e Tendências
12. Acervo — Memória e Documentação
13. Lume — Inovação Técnica e UX
14. Sonda — Debug e Troubleshooting
15. Órbita — Comunicação e Follow-up
16. Engrenagem — Automações Pequenas

## Projetos iniciais

- ARS Digital
- InfraVision
- Magnet AI
- Magnet AgentOS
- Magnet Dental
- Planivus
- SaaS futuros
- Aurora Command Center

## Funcionalidades

### Dashboard

Mostrar:

- saudação;
- data/hora;
- status geral;
- botões rápidos;
- resumo de projetos;
- resumo de tarefas;
- agentes ativos.

### Briefing

Ao clicar em "Iniciar Conselho Diário":

1. Aurora faz abertura.
2. Cada agente entra em sequência.
3. Cada agente exibe resumo e ações sugeridas.
4. Aurora consolida top 3 prioridades.

### Tarefas

Permitir:

- listar;
- criar;
- concluir;
- filtrar por projeto;
- filtrar por prioridade.

### Projetos

Permitir:

- listar;
- ver status;
- ver prioridade;
- ver próxima ação.

### Prompt Builder

Gerar prompt técnico com:

```txt
Contexto
Objetivo
Arquivos a analisar
Regras
Plano
Critérios de aceite
Testes
Como validar
```

## Segurança

Implementar avisos visíveis:

- não coletar senhas;
- não exportar cookies;
- não executar ações destrutivas;
- não fazer deploy/commit/push sem confirmação;
- não enviar mensagens sem confirmação.

## Estrutura sugerida

```txt
aurora-command-center/
  package.json
  README.md
  src/
    components/
    pages/
    data/
    services/
    types/
  server/
    routes/
    services/
  storage/
    reports/
```

## Critérios de aceite

1. O projeto roda com `npm install` e `npm run dev`.
2. Dashboard carrega.
3. Botão de briefing funciona.
4. 16 agentes aparecem em sequência.
5. Cards têm cores diferentes.
6. Timeline aparece.
7. Tarefas aparecem.
8. Projetos aparecem.
9. Prompt Builder gera texto.
10. README explica como usar.

## Não fazer

- Não criar SaaS.
- Não integrar contas externas.
- Não coletar cookies.
- Não salvar senhas.
- Não executar comandos reais destrutivos.
- Não fazer scraping.
