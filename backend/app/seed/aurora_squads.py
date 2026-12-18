"""Catálogo seed local de squads do núcleo Aurora (provisório).

Substituível pelo catálogo definitivo: basta fornecer outra implementação do
Protocol `SquadCatalog` (ver `app/services/aurora_catalog.py`). Os dados aqui são
apenas dados; nenhuma ação é executada a partir deles.
"""

from __future__ import annotations

SEED_CATALOG_VERSION = "seed-2026.11.1"

SEED_SQUADS: list[dict] = [
    {
        "id": "content-studio",
        "name": "Estúdio de Conteúdo",
        "description": "Criação e edição de textos, posts, roteiros e newsletters.",
        "domains": ["content_creation"],
        "capabilities": [
            {"id": "writing", "label": "Redação", "keywords": ["redigir", "escrever", "texto", "artigo", "copy"]},
            {"id": "social", "label": "Social", "keywords": ["post", "legenda", "roteiro", "newsletter"]},
        ],
        "keywords": ["conteudo", "criar", "rascunho", "titulo", "blog"],
    },
    {
        "id": "pr-review-squad",
        "name": "Revisão de Pull Requests",
        "description": "Revisão de código, diffs e pull requests do repositório.",
        "domains": ["code_review"],
        "capabilities": [
            {"id": "pr-review", "label": "Revisão de PR", "keywords": ["pull request", "pr", "diff", "merge request"]},
            {"id": "code-quality", "label": "Qualidade de código", "keywords": ["lint", "sonar", "refactor", "smell"]},
        ],
        "keywords": ["revisar", "revisao", "code review", "codigo", "commit"],
    },
    {
        "id": "architecture-council",
        "name": "Conselho de Arquitetura",
        "description": "Decisões de arquitetura, ADRs, trade-offs e desenho de módulos.",
        "domains": ["architecture"],
        "capabilities": [
            {"id": "adr", "label": "ADR", "keywords": ["adr", "decisao", "trade-off", "tradeoff"]},
            {"id": "design", "label": "Desenho", "keywords": ["c4", "diagrama", "modulo", "escalabilidade", "camadas"]},
        ],
        "keywords": ["arquitetura", "arquitetural", "design", "desenho", "integracao"],
    },
    {
        "id": "qa-squad",
        "name": "Squad de QA",
        "description": "Planejamento e análise de testes, regressão, cobertura e bugs.",
        "domains": ["qa"],
        "capabilities": [
            {"id": "test-plan", "label": "Plano de testes", "keywords": ["cenario", "plano de testes", "regressao"]},
            {"id": "coverage", "label": "Cobertura", "keywords": ["cobertura", "e2e", "pytest", "vitest"]},
        ],
        "keywords": ["teste", "testes", "qa", "bug", "qualidade"],
    },
    {
        "id": "ops-squad",
        "name": "Squad de Operação",
        "description": "Infraestrutura, deploy, monitoramento, incidentes e backup.",
        "domains": ["operations"],
        "capabilities": [
            {"id": "infra", "label": "Infra", "keywords": ["docker", "container", "infra", "servidor"]},
            {"id": "pipeline", "label": "Pipeline", "keywords": ["pipeline", "ci/cd", "deploy", "release"]},
        ],
        "keywords": ["operacao", "incidente", "monitoramento", "backup", "logs"],
    },
    {
        "id": "publication-squad",
        "name": "Squad de Publicação",
        "description": "Publicação externa de conteúdo e comunicações. Sempre exige aprovação.",
        "domains": ["publication"],
        "capabilities": [
            {"id": "publish", "label": "Publicação", "keywords": ["publicar", "postar", "divulgar"]},
            {
                "id": "outbound",
                "label": "Comunicação externa",
                "keywords": ["email", "e-mail", "mensagem", "instagram"],
            },
        ],
        "keywords": ["publicacao", "externo", "enviar"],
        "external_context": True,
        "sensitive_actions": ["publicacao_externa", "mensagem_externa"],
    },
    {
        "id": "corp-delivery-squad",
        "name": "Squad Corp (restrito)",
        "description": "Esteira de entrega do contexto Corp/EXAMPLE. Só em projeto restrito.",
        "domains": ["code_review", "qa", "architecture"],
        "capabilities": [
            {
                "id": "corp-flow",
                "label": "Esteira Corp",
                "keywords": ["corp", "example", "azure devops", "cliente"],
            },
        ],
        "keywords": ["corp", "example", "os", "us"],
        "restricted": True,
        "scope": "corp",
    },
]
