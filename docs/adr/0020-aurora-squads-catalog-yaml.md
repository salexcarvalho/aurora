# ADR 0020 — Catálogo de squads da Aurora em YAML versionado

**Status:** Aceito  
**Data:** 2026-11-13

## Contexto

A Aurora precisa escolher quem executa cada pedido entre ~250 capacidades de fontes
distintas (Orion, agentes/skills de arquitetura, QA Squad, PostCraft, Squads100,
Corp), com duplicações, riscos e restrições de contexto (dados Corp não
podem vazar para outros projetos). Hoje isso está só em pesquisa solta.

"Squad" já existe no repo ([ADR 0012](0012-squad-workflows.md)): grupo temporário
de agentes permanentes. Aqui o termo designa outra coisa: grupo estático de
capacidades roteáveis.

## Decisão

Manter o catálogo em `config/aurora-catalog/` (YAML versionado, sem código de
runtime): capacidades, 6 squads (architecture, qa, engineering, content,
operations, research-decision) e `policies.yaml` (contexto, modelos, seleção,
gates, ambiente). Validação por `scripts/validate_aurora_catalog.py --strict`.
Capacidades `restricted_corp` só em `restricted_extensions` com
`activation: corp_project_only`. Modelos: Aurora `claude-opus-5-5`, subagentes
`claude-sonnet-5-5`, `claude-haiku-5-5` só para trabalho mecânico de baixo risco.
Documentação em [reference/aurora-squads-catalog.md](../reference/aurora-squads-catalog.md).

## Consequências

- Fonte única e revisável por PR; o validador barra referência quebrada, segredo e caminho absoluto.
- Nada é lido pelo runtime ainda: loader, rota e roteador ficam para próximas entregas.
- Parte dos dados é inferida (Orion sem frontmatter); precisa de confirmação humana antes de virar Aceito.
- Dois sentidos de "squad" coexistem; a documentação os distingue explicitamente.
