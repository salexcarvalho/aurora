# Núcleo orquestrador Aurora (v1: planejar e registrar)

Recebe uma solicitação, classifica domínio/intenção, seleciona o squad do catálogo e gera um plano rastreável de execução e aprovação. **Não executa agentes, não chama LLM e não realiza nenhuma ação externa.** A seleção é determinística (regras/keywords): mesma entrada, mesma saída.

## API (prefixo `/api/aurora/orchestrator`)

| Método | Path | Permissão | O que faz |
|---|---|---|---|
| GET | `/squads` | `squads.read` | Lista o catálogo e a versão. |
| POST | `/simulate` | `squads.read` | Simula a seleção. Não persiste. |
| POST | `/plans` | `squads.manage` | Cria plano `pending_approval` (persiste plano, etapas, aprovação e auditoria). |
| GET | `/plans/{id}` | `squads.read` | Lê plano do próprio solicitante. |
| POST | `/plans/{id}/decision` | `squads.manage` | Registra decisão humana (`approved`/`rejected`). Só muda status; **nada executa**. |

Sem token: 401. Sem a permissão: 403 (ex.: `viewer` lê, mas não cria nem decide). Reaproveita as permissões existentes `squads.read`/`squads.manage`.

Request (simulate/plans):

```json
{ "request_text": "Revisar o pull request do projeto Corp EXAMPLE", "project_id": "<id do projeto cadastrado>" }
```

`project_id` é opcional. A condição "restrito" vem **somente do cadastro do projeto** (`risk == "restricted"` ou `project_group == "corp"`); o cliente não consegue se declarar restrito.

Response (resumo de `POST /plans`, 201):

```json
{
  "id": "…", "request_id": "…", "status": "pending_approval",
  "squad_id": "engineering", "human_fallback": false, "catalog_version": "catalog-v1+a1b2c3d4",
  "selection": {
    "domain": "code_review", "intent": "review", "sensitive_actions": [],
    "ranking": [{"squad_id": "engineering", "score": 6.5, "reasons": ["domínio (2 termos): +4.0", "…"]}],
    "excluded": [{"squad_id": "content", "reason": "contexto externo/publicação não é permitido em projeto restrito"}],
    "gates": [{"gate": "always", "sources": ["capability:…"], "risk": "R2", "policy_decision": "needs_approval", "reason": "…"}],
    "confidence": 0.8125, "human_fallback": false, "criteria": {"min_confidence": 0.4, "…": "…"}
  },
  "steps": [{"position": 1, "kind": "routing", "model": "claude-opus-5-5", "status": "planned", "…": "…"}],
  "approval": {"status": "pending", "audit_trail": [{"event": "plan_created", "…": "…"}]}
}
```

## Modelo de dados (migration `20261113_160000`)

- `aurora_plans`: id, `request_id` (rastreio), solicitante, texto, projeto, `project_restricted`, squad, `human_fallback`, `status`, `catalog_version`, `selection_json` (critérios, ranking, excluídos), timestamps.
- `aurora_plan_steps`: posição, título, `kind`, `model`, squad, `sensitive`, `requires_approval`, `action_type`, `status` (sempre `planned`).
- `aurora_approvals`: 1 por plano; status, solicitante, decisor, nota, `requested_at`/`decided_at`, `audit_trail` (lista de eventos). Além disso, criação e decisão geram `AuditLog`.

Schemas Pydantic (`Squad`, `Capability`, `PlanStep`, `PlanOut`, `ApprovalOut`…) em `app/schemas/aurora_orchestrator.py`.

## Regras de seleção

1. Normaliza o texto (minúsculas, sem acentos, tokens) e casa keywords por token/frase inteira (sem regex custosa).
2. Classifica domínio (`content_creation`, `code_review`, `architecture`, `qa`, `operations`, `publication`), intenção e ações sensíveis (publicação externa, push, mensagem externa, ação destrutiva, deploy em produção).
3. Pontuação por squad: domínio (2/termo, teto 6) + keywords do squad (1,5 cada) + capacidades (1 cada) + bônus 2 para squad restrito em projeto restrito.
4. Confiança = `min(score/8, 1)`. **Fallback humano** (`human_fallback=True`, nenhum squad) se: sem correspondência, confiança < 0,4, ou 2º colocado >= 90% do 1º (empate ambíguo). Desempate de ordenação: score desc, depois `squad_id`.
5. Corp/restrito (decisão documentada): squad restrito (`restricted` ou `scope == "corp"`) só em projeto restrito; **em projeto restrito, squads de contexto externo/publicação (`external_context`) são excluídos**; squads comuns não externos continuam permitidos. Toda exclusão traz motivo.

## Garantias de segurança

- Plano nasce sempre `pending_approval`; não existe caminho de criação para `approved`.
- Nenhum endpoint executa nada; a decisão só altera status e auditoria. Plano com fallback humano não pode ser aprovado (409). Decisão só uma vez (409).
- Etapa sensível/externa/destrutiva: `sensitive=True` e `requires_approval=True` (validado no schema).
- Política de modelos validada no código (`PlanStep`): orquestradora Aurora `claude-opus-5-5` (routing/synthesis/conflict_resolution, exclusivo dela); subagentes `claude-sonnet-5-5`; `claude-haiku-5-5` apenas em etapa `mechanical` não sensível — nunca arquitetura, revisão final ou ação sensível.
- Planos são visíveis só ao solicitante. Nenhum acesso a `.env`, storage ou chamada externa.

## Catálogo ativo do runtime

`get_catalog()` devolve o catálogo versionado de `config/aurora-catalog` (carregador `app/services/aurora_catalog_yaml.py`, referência em [aurora-squads-catalog.md](reference/aurora-squads-catalog.md)). O seed (`app/seed/aurora_squads.py`) só entra como fallback quando o YAML está ausente/inválido (erro registrado em log).

- `catalog_version` = `catalog-v<manifesto>+<sha256[:8]>` do conteúdo lido; é gravada em cada plano e planos antigos mantêm a versão usada.
- Cache em memória. Depois de editar o catálogo: `POST /api/aurora/orchestrator/catalog/reload` (`squads.manage`, auditado) ou `invalidate_catalog()` / `reload_catalog()` no código. `AURORA_CATALOG_DIR` aponta para outro diretório.
- Catálogo próprio: implemente o Protocol `SquadCatalog` (`version`, `list_squads()`, `get(id)`) e chame `set_catalog(...)`. Ajuste `DOMAIN_KEYWORDS` em `aurora_orchestrator.py` se surgirem novos domínios.
- Roteamento vem do bloco `routing` de cada squad em `squads.yaml` (domínios, palavras-chave, capacidades, `external_context`); o `lead` do squad vai em `Squad.lead`.

### Gates humanos (`risk.human_gate`)

`aurora_gates.required_gates(squad, project_restricted)` junta os gates das capacidades membros (`before_write`, `before_publish`, `always`) e os `human_gates` do squad (`squad`); o mais restritivo vem primeiro. Cada gate vira um passo `sensitive_action` com `requires_approval=True` (`action_type = gate_<tipo>`) e é gravado em `selection.gates` com a decisão da política R0-R3 (`aurora_policy.gate_decision`): gate é R2 (aprovação humana assinada) e, em projeto restrito, gate de escrita/publicação sai como `deny`. Capacidades de `restricted_extensions` só contam em projeto restrito. O passo de gate é um registro no plano: a aplicação da política na execução continua em `aurora_policy.check`.

**`deny` bloqueia de fato (e vence a aprovação humana).** `aurora_gates.denied_gates(selection, project_restricted)` lista os gates negados: vale o `deny` gravado no plano OU a decisão recalculada na hora (o projeto pode ter virado restrito depois). Consumidores:

| Caminho | Resposta ao `deny` |
|---|---|
| `POST /plans/{id}/decision` (cockpit) e bot do Telegram, `approved` | 403 com mensagem clara; plano continua `pending_approval` (só dá para recusar); `AuditLog` `aurora.plan.approve_denied` (`denied`) e entrada `approve_denied_by_policy` no `audit_trail`; nada é despachado |
| `orca_runs.dispatch_on_approval` (defesa em profundidade: plano já `approved`, legado ou adulterado) | não cria `OrcaRun`, não chama o host; `AuditLog` `aurora.run.dispatch_denied` |
| Chat `executar_plano` | `ToolError` (o pedido de aprovação nem é registrado) |
| `orca_runs.dispatch_prepared` (núcleo único, usado também pela sessão) | `DispatchDenied` para projeto restrito, antes de criar run ou chamar o host |

Rejeitar um plano negado continua permitido. Sessão orquestradora: ver `docs/aurora-sessao-orquestradora.md`.

## Riscos e rollback

- Classificação por keywords é grosseira: o fallback humano e a aprovação são a rede de segurança. Domínios novos exigem keywords novas.
- `AURORA_MODEL_CHIEF` em `config.py` (Sonnet) é independente: este módulo apenas registra o modelo planejado; a execução futura deve respeitar a política acima.
- Rollback: remover o `include_router` em `main.py` e `alembic downgrade 20261113_150000` (remove só as 3 tabelas novas; nenhuma tabela existente é alterada).
