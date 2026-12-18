# Catálogo de Squads da Aurora

Catálogo versionado de **capacidades** (agentes, skills, fluxos, workers, módulos)
de várias fontes e dos **6 squads** que a Aurora usa para rotear pedidos.
Status: **Proposto** (ver [ADR 0020](../adr/0020-aurora-squads-catalog-yaml.md)).
O runtime da Aurora já carrega este catálogo (ver "Uso no runtime").

> **"Squad" aqui não é o squad do ADR 0012.** Em
> [ADR 0012](../adr/0012-squad-workflows.md) e
> [specs/19-squad-workflows](../specs/19-squad-workflows.md), squad é um grupo
> **temporário** de agentes permanentes montado para uma missão. Neste catálogo,
> squad é um **grupo estático de capacidades roteáveis** (lead + membros + políticas)
> que a Aurora escolhe por gatilho. Um squad do catálogo pode, no futuro, alimentar
> um squad temporário, mas são conceitos distintos.

## Estrutura de arquivos

```
config/aurora-catalog/
  catalog.yaml              manifesto (includes, squads_file, policies_file)
  capabilities/*.yaml       216 capacidades (orion, architecture, qa-squad, postcraft, squads100, corp)
  squads.yaml               6 squads (members, human_gates, bloco `routing` lido pelo runtime)
  policies.yaml             políticas de contexto, modelos, seleção, gates e ambiente
  schema/*.schema.json      contratos (capability, catalog)
scripts/validate_aurora_catalog.py   validador (estrutura, referências cruzadas, denylist)
backend/app/services/aurora_catalog_yaml.py   carregador do runtime (pydantic, versão por hash)
```

## Como ler e validar

```bash
python3 scripts/validate_aurora_catalog.py            # avisa se squads/policies faltam
python3 scripts/validate_aurora_catalog.py --strict   # exige squads.yaml e policies.yaml (exit 0 = ok)
```

O validador confere campos obrigatórios, ids únicos, membros existentes,
`input_policy`/`output_policy` por squad, os 3 modelos da `model_policy`, ausência
de caminhos absolutos e de segredos. Entrada com `status: duplicate` é erro (duplicata deve ser
fundida, ver "Duplicações"); membros `out_of_scope` geram aviso e o runtime os recusa.
Capacidades `restricted_corp` **não** podem estar em `members`; só em
`restricted_extensions` (abaixo).

## Cobertura por fonte

| Fonte | Capacidades | ready | needs_adaptation | duplicate | out_of_scope | draft |
|---|---:|---:|---:|---:|---:|---:|
| Orion | 48 | 0 | 42 | 0 | 6 | 0 |
| Architecture (agentes/skills Claude) | 26 | 0 | 26 | 0 | 0 | 0 |
| QA Squad | 37 | 0 | 37 | 0 | 0 | 0 |
| PostCraft | 39 | 0 | 35 | 0 | 4 | 0 |
| Squads100 | 32 | 5 | 21 | 0 | 5 | 1 |
| Corp | 34 | 7 | 27 | 0 | 0 | 0 |
| **Total** | **216** | **12** | **188** | **0** | **15** | **1** |

Contexto: 167 `generic_reusable`, 42 `project_bound`, 7 `restricted_corp`.
Risco: 103 baixo, 87 médio, 26 alto. Em squads: 176 capacidades distintas
(as demais `ready`/`needs_adaptation` ficam fora por serem de integração
específica, ex.: automação de DM, publicação Instagram, runtime do Squads100).

## Os 6 squads

Contagem: membros genéricos/projeto + `restricted_extensions` (só projeto Corp).

| Squad | Lead | Membros | Restritos |
|---|---|---:|---:|
| architecture | `arch-skill-entrypoint` | 28 | 0 |
| qa | `qa-agent-orchestrator` | 37 | 0 |
| engineering | `orion-technical-planner` | 47 | 6 |
| content | `pc-rt-content-strategist` | 42 | 0 |
| operations | `orion-sre` | 20 | 4 |
| research-decision | `orion-research-engineer` | 18 | 0 |

### architecture
- **Gatilhos:** arquitetura inicial/TO-BE/C4/ERD/42010; gap analysis; ADR; avaliação de infra, dados, API ou segurança.
- **Mapeamento:** agentes e skills `arch-*` (descoberta, aplicação, dados, plataforma, segurança, revisor, documentador) + `orion-cloud-architect` e `orion-flow-architecture` como referência.
- **Entrada:** objetivo, escopo, repositório somente leitura, contexto classificado. **Saída:** documentos, diagramas, ADRs, relatório de gaps em `docs/architecture/`.
- **Gates:** aprovar ADR (Aceito), publicar arquitetura.

### qa
- **Gatilhos:** auditoria QA, regressão, critérios de aceite, E2E de fluxos críticos, reteste.
- **Mapeamento:** QA Squad (orquestrador + 18 especialistas + skills/hooks), Corp genéricas (`corp-test-scenario-mapper`, `corp-qa-scenario-writer`, `corp-qa-handoff-writer`), `orion-qa-engineer` como referência.
- **Entrada:** alvo e escopo autorizado, ambiente, perfis de teste. **Saída:** achados com evidência, matriz de cobertura, testes, relatório.
- **Gates:** teste de segurança/ofensivo, navegador real, abrir bug externo. Nunca ofensivo em produção.

### engineering
- **Gatilhos:** implementar a partir de spec, revisar PR/diff, quality gate/Sonar/cobertura, planejar tarefas.
- **Mapeamento:** Orion (planner, SDD, senior-developer, reviewers, debugger, banco, git); Corp genéricas (verificador independente, quality gate, revisores de PR, Sonar, cobertura de diff/RBAC, hooks de guarda); PostCraft dev skills **como checklists** (feature, refactor, testes, API, SQL, performance, deploy, gate final) e especialistas como método; Claude/arch não duplicados (usar squad architecture).
- **Restritos (`restricted_extensions`):** leitores/escritores Azure, revisão de PR por políticas internas e orquestrador Corp.
- **Gates:** commit/push/merge, escrita externa, migração, aprovação final após verificador independente.

### content
- **Gatilhos:** post/carrossel/roteiro/blog/ebook/vídeo, criativos e estratégia de anúncios, revisão de copy e marca.
- **Mapeamento:** PostCraft runtime (`pc-rt-*`, carrossel, brand profiles, creative studio); Squads100 conteúdo e ads (conteúdo, Instagram, blog, ebook, vídeo, Meta/Google Ads, imagens); Orion copy/brand/marketing/social.
- **Gates:** publicar, alterar campanha/verba, usar ativo de terceiros, resposta automática.

### operations
- **Gatilhos:** container/serviço/pipeline com falha, deploy/release/rollback, status e memória de projetos.
- **Mapeamento:** Orion sre/devops/docker-watch/watch/memory/project-intelligence; arch platform/devops/infra; PostCraft release e checklists de deploy/performance; Corp genéricas de estado e guarda.
- **Restritos:** revisão de PR por políticas, planejamento de sprint e escrita no board (somente projeto Corp).
- **Gates:** deploy, infraestrutura, escrita externa, notificação externa, migração. Produção só leitura.

### research-decision
- **Gatilhos:** comparar tecnologias, analisar spec/lacunas, desafiar plano, preparar ADR.
- **Mapeamento:** Orion research/critic/spec/planner/project-intelligence; arch tech-evaluation/adr/gap-analysis/interview/reviewer; QA coverage (evita falso 100%).
- **Saída:** comparativo, recomendação, ADR **Proposto**; decisão arquitetural retorna `ESCALATION_REQUIRED`.

### Entradas e saídas (padrão)
Cada squad define em `squads.yaml`: `input_policy` (`required`, `validation`,
`forbidden_data`), `output_policy` (`artifacts`, `format`, `destination`,
`human_review`), `human_gates` e `model_policy_ref`.

## Política de contexto

Três classes: `generic`, `project`, `corp_restricted`. Regras principais
(`policies.yaml`):
- Dados Corp só em projeto Corp restrito; capacidades genéricas são reutilizáveis desde que a entrada não tenha dados restritos.
- A Aurora classifica o contexto **antes** de escolher o squad; na dúvida, trata como restrito e pergunta.
- Proibido misturar memória, vault, logs e cache entre contextos; logs só com metadados; redaction na saída.
- Sem segredos, IPs ou caminhos absolutos.
- Squads têm `contexts` generic/project; capacidades `restricted_corp` só em `restricted_extensions` com `activation: corp_project_only`.

## Política de modelos

| Tier | Modelo | Uso |
|---|---|---|
| orchestrator | `claude-opus-5-5` | Aurora (planeja, delega, verifica) |
| subagent | `claude-sonnet-5-5` | padrão de todo subagente |
| mechanical | `claude-haiku-5-5` | só trabalho mecânico de baixo risco, critério explícito; proibido para risco médio+, escrita externa e decisões |

Subagente **não troca de modelo** sozinho; decisão arquitetural/estratégica volta
como `ESCALATION_REQUIRED` (Problema, Contexto, Arquivos, Alternativas, Impactos,
Recomendação, Decisão necessária).

## Capacidades que precisam de adaptação

188 `needs_adaptation`. Motivos (uma capacidade pode ter vários; contagem aproximada por palavras-chave nas notas):

| Motivo | ~Qtd | Exemplos |
|---|---:|---|
| Ferramentas/dependências não declaradas | 83 | `orion-ai-engineer`, `orion-brand-guardian` |
| Escrita ou efeito externo (precisa de gate) | 61 | `orion-devops-engineer`, `pc-worker-publish`, `sq-skill-blotato` |
| Regras pessoais ou de organização hardcoded | 35 | `orion-azure-devops-specialist` |
| Sem manifesto/frontmatter | 34 | personas Orion em `~/.hermes` |
| Cópias divergentes de skill | 18 | `arch-skill-*` |
| Rede/segredo/token a tratar | 15 | `arch-agent-discovery`, `orion-security-engineer` |
| Mistura de contexto/dados Corp | 12 | `corp-quality-ledger-dossier`, `arch-skill-publish` |

## Duplicações e fora de escopo

- **33 duplicatas fundidas** (eram `status: duplicate` + `duplicates_of`): QA Squad 18, PostCraft 9, Orion 5, Squads100 1. Cada uma foi fundida no sobrevivente (`duplicates_of`): inputs/outputs/tools unidos, `role` mais completo, e os campos de segurança ficam com o mais restritivo (risco, `human_gate`, rede, filesystem, efeito externo, ambientes bloqueados). Os ids fundidos ficam em `merged_from` (id + origem) e **não podem voltar** ao catálogo. Detalhe no [resultado](../../results/2026-11-14-aurora-catalogo-runtime.md).
- **Guarda:** `backend/tests/test_aurora_catalog_runtime.py::test_catalog_has_no_duplicates` falha com id ou nome repetido, entrada `duplicate`/`duplicates_of` ou id fundido que reapareça; o validador estrito também recusa `status: duplicate`.
- **15 out_of_scope:** ex.: `orion-vmware-engineer`, `orion-telegram-assistant`, `pc-speckit-suite`, `sq-mcp-github-script`.

## Riscos e gates

28 capacidades de risco alto (deploy, Git/GitHub, Azure, publicação, DM automática,
Playwright MCP, anúncios). Todas exigem `human_gate`; o gate mais restritivo
(capacidade ou squad) vence. Teste ofensivo só em dev/staging com escopo
autorizado; produção só leitura.

## Lacunas de pesquisa conhecidas

- **Orion** vive em `~/.hermes/profiles/...` como personas sem frontmatter: **baixa confiança** (campos inferidos, a confirmar).
- **Squads100** tem **13 squads reais**, não 100.
- **Cópias divergentes** das skills de architecture entre fontes; a canônica foi escolhida por critério, não por diff completo.
- **Corpos de prompts não lidos** em profundidade: permissões e escopo vêm de metadados e amostras.
- Itens marcados "inferido" nas notas de adaptação precisam de confirmação humana.

## Uso no runtime

`get_catalog()` (`backend/app/services/aurora_catalog.py`) devolve o catálogo carregado por
`aurora_catalog_yaml.load_yaml_catalog()`; o seed provisório só entra se o YAML estiver ausente
ou inválido (erro em log).

- **Versão:** `catalog-v<manifesto>+<sha256[:8]>` do conteúdo; gravada em cada plano.
- **Cache invalidável:** `invalidate_catalog()` / `reload_catalog()` ou `POST /api/aurora/orchestrator/catalog/reload` (`squads.manage`, auditado). `AURORA_CATALOG_DIR` troca o diretório.
- **Roteamento:** cada squad tem `routing` em `squads.yaml` (domínios, palavras-chave, capacidades com palavras-chave, `external_context`). O squad `content` é `external_context` e fica fora de projeto restrito. O `lead` segue em `Squad.lead`.
- **Leitura:** `GET /api/aurora/orchestrator/squads` lista os squads do catálogo ativo.
- **Gates (`risk.human_gate`):** `aurora_gates.required_gates` reúne o gate de cada capacidade membro (`before_write`, `before_publish`, `always`) e os `human_gates` do squad; vira passo `sensitive_action` com aprovação obrigatória e registro em `selection.gates`, resolvido por `aurora_policy.gate_decision` (R2; em projeto restrito, escrita/publicação sai `deny`). Capacidades de `restricted_extensions` só contam em projeto restrito. Conservador: vale todo gate dos membros, não só o da capacidade que o lead acionar.

## Próximos passos de integração

1. Confirmar os itens `inferido` (lista no [resultado](../../results/2026-11-14-aurora-catalogo-runtime.md)).
2. Decidir se o gate deve valer só para as capacidades acionadas pelo lead (hoje vale para todas as do squad).
3. Revisar e aceitar o ADR 0020 (decisão do usuário).
