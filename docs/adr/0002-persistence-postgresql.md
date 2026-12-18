# ADR 0002 — Persistência em PostgreSQL

- **Status:** Aceito
- **Data:** 2026-06-10
- **Decisores:** Usuário

## Contexto

A spec original (`docs/reference/ARCHITECTURE.md`, `ROADMAP.md`) previa memória local em **Markdown/JSON** no MVP 1 e SQLite só no MVP 2. O usuário optou por **PostgreSQL** desde o início, e por escopo **MVP 1 + 2** (CRUD persistido + histórico).

## Decisão

Persistência em **PostgreSQL 16**, acessado via **SQLAlchemy 2.0 (async, `asyncpg`)** com **Alembic** para migrations. Postgres roda via **Docker Compose** localmente.

Dados de seed (16 agentes, projetos, tarefas, goals) vêm dos arquivos em `docs/reference/configs/*.json` e `docs/reference/agents/*.md`, carregados por um script idempotente.

## Consequências

- Eleva o MVP 2 (persistência) para o início do projeto.
- Adiciona dependências: Docker, Postgres, Alembic. Requer `DATABASE_URL` no `.env`.
- Relatórios de briefing são gravados **tanto** no DB (tabela `reports`) **quanto** em arquivo `storage/reports/*.md` — mantendo o conceito de "memória local em Markdown" da spec.
- Histórico de briefings fica disponível para a tela Reports.

## Alternativas consideradas

- **JSON + Markdown (original MVP 1):** rejeitado — usuário quer CRUD relacional robusto.
- **SQLite:** rejeitado em favor de Postgres por preferência; SQLAlchemy mantém o caminho de migração trivial caso mude.
