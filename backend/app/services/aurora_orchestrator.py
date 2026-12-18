"""Núcleo orquestrador Aurora: classificação, seleção de squad e plano de execução.

Somente planejamento e registro. NÃO chama LLM, NÃO executa agentes e NÃO realiza
nenhuma ação externa. Seleção 100% determinística por regras/keywords.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuroraApproval, AuroraPlan, AuroraPlanStep
from app.schemas.aurora_orchestrator import (
    MODEL_MECHANICAL,
    MODEL_ORCHESTRATOR,
    MODEL_SUBAGENT,
    ExcludedSquad,
    PlanStep,
    RankedSquad,
    SelectionResult,
    Squad,
)
from app.services.aurora_catalog import SquadCatalog
from app.services.aurora_gates import gate_step, required_gates

DOMAIN_KEYWORDS: dict[str, list[str]] = {
    "content_creation": [
        "criar",
        "escrever",
        "redigir",
        "texto",
        "post",
        "artigo",
        "conteudo",
        "roteiro",
        "newsletter",
    ],
    "code_review": ["revisar", "revisao", "pull request", "pr", "diff", "code review", "codigo", "merge request"],
    "architecture": ["arquitetura", "adr", "design", "trade-off", "modulo", "escalabilidade", "c4", "desenho"],
    "qa": ["teste", "testes", "qa", "regressao", "cobertura", "bug", "e2e", "cenario"],
    "operations": [
        "deploy",
        "infra",
        "docker",
        "pipeline",
        "incidente",
        "monitoramento",
        "backup",
        "ci/cd",
        "servidor",
    ],
    "publication": ["publicar", "postar", "divulgar", "publicacao", "enviar", "e-mail", "email", "instagram"],
}

INTENT_KEYWORDS: dict[str, list[str]] = {
    "create": ["criar", "escrever", "redigir", "gerar", "elaborar"],
    "review": ["revisar", "revisao", "avaliar", "auditar"],
    "design": ["projetar", "desenhar", "arquitetura", "decidir"],
    "verify": ["testar", "validar", "verificar", "cobertura"],
    "operate": ["deploy", "configurar", "monitorar", "restaurar", "backup"],
    "publish": ["publicar", "postar", "divulgar", "enviar"],
}

SENSITIVE_ACTION_KEYWORDS: dict[str, list[str]] = {
    "publicacao_externa": ["publicar", "postar", "divulgar", "publish"],
    "push_remoto": ["push", "git push", "force push"],
    "mensagem_externa": ["e-mail", "email", "mensagem externa", "enviar"],
    "acao_destrutiva": ["apagar", "deletar", "excluir", "remover", "drop", "resetar"],
    "deploy_producao": ["deploy", "producao", "release"],
}

DOMAIN_POINTS_PER_HIT = 2.0
DOMAIN_POINTS_CAP = 6.0
KEYWORD_POINTS = 1.5
CAPABILITY_POINTS = 1.0
RESTRICTED_PROJECT_BONUS = 2.0
CONFIDENCE_SCALE = 8.0
MIN_CONFIDENCE = 0.4
AMBIGUITY_RATIO = 0.9

REASON_RESTRICTED = "squad restrito (Corp) só pode ser usado em projeto marcado restrito"
REASON_EXTERNAL = "contexto externo/publicação não é permitido em projeto restrito"
FALLBACK_NO_MATCH = "nenhum squad com correspondência suficiente"
FALLBACK_LOW_CONFIDENCE = "confiança abaixo do limiar"
FALLBACK_AMBIGUOUS = "empate ambíguo entre squads"

_TOKEN_RE = re.compile(r"[a-z0-9/\-]+")


def normalize(text: str) -> str:
    """Minúsculas, sem acentos, tokens separados por espaço único."""
    stripped = "".join(ch for ch in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(ch))
    return " ".join(_TOKEN_RE.findall(stripped))


def _padded(text: str) -> str:
    return f" {text} "


def count_hits(padded_text: str, keywords: list[str]) -> list[str]:
    """Keywords distintas presentes no texto (casamento por token/frase inteira)."""
    seen: list[str] = []
    for keyword in keywords:
        norm = normalize(keyword)
        if norm and norm not in seen and _padded(norm) in padded_text:
            seen.append(norm)
    return seen


def classify(text: str) -> tuple[str | None, dict[str, int], str, list[str]]:
    """Retorna (domínio principal, hits por domínio, intenção, ações sensíveis)."""
    padded = _padded(normalize(text))
    scores = {domain: len(count_hits(padded, words)) for domain, words in DOMAIN_KEYWORDS.items()}
    ranked = sorted(
        ((hits, domain) for domain, hits in scores.items() if hits > 0), key=lambda item: (-item[0], item[1])
    )
    domain = ranked[0][1] if ranked else None
    intent = "unknown"
    for name in sorted(INTENT_KEYWORDS):
        if count_hits(padded, INTENT_KEYWORDS[name]):
            intent = name
            break
    sensitive = sorted(name for name, words in SENSITIVE_ACTION_KEYWORDS.items() if count_hits(padded, words))
    return domain, scores, intent, sensitive


def exclusion_reason(squad: Squad, project_restricted: bool) -> str | None:
    """Regra Corp/restrito.

    - squad restrito só em projeto restrito;
    - em projeto restrito, squads de contexto externo/publicação são excluídos.
    """
    if squad.is_restricted and not project_restricted:
        return REASON_RESTRICTED
    if project_restricted and squad.external_context:
        return REASON_EXTERNAL
    return None


def score_squad(squad: Squad, padded: str, domain_scores: dict[str, int], project_restricted: bool) -> RankedSquad:
    reasons: list[str] = []
    domain_hits = sum(domain_scores.get(domain, 0) for domain in squad.domains)
    score = 0.0
    if domain_hits:
        points = min(domain_hits * DOMAIN_POINTS_PER_HIT, DOMAIN_POINTS_CAP)
        score += points
        reasons.append(f"domínio ({domain_hits} termos): +{points}")
    keyword_hits = count_hits(padded, squad.keywords)
    if keyword_hits:
        score += KEYWORD_POINTS * len(keyword_hits)
        reasons.append(f"palavras-chave do squad {keyword_hits}: +{KEYWORD_POINTS * len(keyword_hits)}")
    for capability in squad.capabilities:
        cap_hits = count_hits(padded, capability.keywords)
        if cap_hits:
            score += CAPABILITY_POINTS * len(cap_hits)
            reasons.append(f"capacidade '{capability.id}' {cap_hits}: +{CAPABILITY_POINTS * len(cap_hits)}")
    if project_restricted and squad.is_restricted and score > 0:
        score += RESTRICTED_PROJECT_BONUS
        reasons.append(f"projeto restrito favorece squad restrito: +{RESTRICTED_PROJECT_BONUS}")
    return RankedSquad(squad_id=squad.id, name=squad.name, score=score, reasons=reasons)


def _decide(ranking: list[RankedSquad]) -> tuple[str | None, float, str | None]:
    """Aplica limiar de confiança e desempate; retorna (squad, confiança, motivo de fallback)."""
    if not ranking or ranking[0].score <= 0:
        return None, 0.0, FALLBACK_NO_MATCH
    top = ranking[0]
    confidence = round(min(top.score / CONFIDENCE_SCALE, 1.0), 4)
    if confidence < MIN_CONFIDENCE:
        return None, confidence, FALLBACK_LOW_CONFIDENCE
    if len(ranking) > 1 and ranking[1].score >= top.score * AMBIGUITY_RATIO:
        return None, confidence, FALLBACK_AMBIGUOUS
    return top.squad_id, confidence, None


def select_squad(text: str, catalog: SquadCatalog, project_restricted: bool = False) -> SelectionResult:
    domain, domain_scores, intent, sensitive = classify(text)
    padded = _padded(normalize(text))
    ranking: list[RankedSquad] = []
    excluded: list[ExcludedSquad] = []
    squads = catalog.list_squads()
    for squad in squads:
        reason = exclusion_reason(squad, project_restricted)
        if reason:
            excluded.append(ExcludedSquad(squad_id=squad.id, reason=reason))
            continue
        ranked = score_squad(squad, padded, domain_scores, project_restricted)
        if ranked.score > 0:
            ranking.append(ranked)
    ranking.sort(key=lambda item: (-item.score, item.squad_id))
    excluded.sort(key=lambda item: item.squad_id)
    selected, confidence, fallback_reason = _decide(ranking)
    chosen = next((squad for squad in squads if squad.id == selected), None)
    gates = required_gates(chosen, project_restricted) if chosen else []
    return SelectionResult(
        domain=domain,
        domain_scores=domain_scores,
        intent=intent,
        sensitive_actions=sensitive,
        project_restricted=project_restricted,
        ranking=ranking,
        excluded=excluded,
        selected_squad_id=selected,
        confidence=confidence,
        human_fallback=selected is None,
        fallback_reason=fallback_reason,
        gates=gates,
        criteria={
            "domain_points_per_hit": DOMAIN_POINTS_PER_HIT,
            "domain_points_cap": DOMAIN_POINTS_CAP,
            "keyword_points": KEYWORD_POINTS,
            "capability_points": CAPABILITY_POINTS,
            "restricted_project_bonus": RESTRICTED_PROJECT_BONUS,
            "confidence_scale": CONFIDENCE_SCALE,
            "min_confidence": MIN_CONFIDENCE,
            "ambiguity_ratio": AMBIGUITY_RATIO,
        },
        catalog_version=catalog.version,
    )


def _sensitive_step(position: int, squad_id: str, action: str) -> PlanStep:
    return PlanStep(
        position=position,
        title=f"Ação sensível ({action}) — aguarda aprovação explícita",
        kind="sensitive_action",
        model=MODEL_SUBAGENT,
        squad_id=squad_id,
        sensitive=True,
        requires_approval=True,
        action_type=action,
    )


def build_steps(selection: SelectionResult, squad: Squad | None) -> list[PlanStep]:
    """Gera as etapas do plano. Nenhuma é executada; todas nascem 'planned'."""
    if selection.human_fallback or squad is None:
        return [PlanStep(position=1, title="Triagem humana: sem squad adequado", kind="human_triage")]
    work_kind = "architecture" if selection.domain == "architecture" else "analysis"
    steps = [
        PlanStep(position=1, title="Roteamento e decisão (Aurora)", kind="routing", model=MODEL_ORCHESTRATOR),
        PlanStep(
            position=2,
            title="Coleta de contexto somente leitura",
            kind="mechanical",
            model=MODEL_MECHANICAL,
            squad_id=squad.id,
        ),
        PlanStep(
            position=3, title=f"Trabalho do squad {squad.name}", kind=work_kind, model=MODEL_SUBAGENT, squad_id=squad.id
        ),
        PlanStep(position=4, title="Revisão final", kind="review_final", model=MODEL_SUBAGENT, squad_id=squad.id),
    ]
    actions = sorted(set(selection.sensitive_actions) | set(squad.sensitive_actions))
    for action in actions:
        steps.append(_sensitive_step(len(steps) + 1, squad.id, action))
    for requirement in selection.gates:
        steps.append(gate_step(len(steps) + 1, squad.id, requirement, MODEL_SUBAGENT))
    steps.append(
        PlanStep(position=len(steps) + 1, title="Síntese final (Aurora)", kind="synthesis", model=MODEL_ORCHESTRATOR)
    )
    return steps


async def persist_plan(
    session: AsyncSession,
    *,
    user_id: str | None,
    request_text: str,
    project_id: str | None,
    restricted: bool,
    catalog: SquadCatalog,
) -> AuroraPlan:
    """Seleciona o squad e grava o plano `pending_approval` (commit incluso). Não executa nada."""
    selection = select_squad(request_text, catalog, restricted)
    squad = catalog.get(selection.selected_squad_id) if selection.selected_squad_id else None
    steps = build_steps(selection, squad)
    now = datetime.now(timezone.utc)
    plan = AuroraPlan(
        requester_user_id=user_id,
        request_text=request_text,
        project_id=project_id,
        project_restricted=restricted,
        squad_id=selection.selected_squad_id,
        human_fallback=selection.human_fallback,
        status="pending_approval",
        catalog_version=catalog.version,
        selection_json=selection.model_dump(mode="json"),
        steps=[AuroraPlanStep(**step.model_dump()) for step in steps],
    )
    plan.approval = AuroraApproval(
        status="pending",
        requested_by=user_id,
        requested_at=now,
        audit_trail=[
            {
                "event": "plan_created",
                "at": now.isoformat(),
                "by": user_id,
                "catalog_version": catalog.version,
                "selected_squad_id": selection.selected_squad_id,
                "human_fallback": selection.human_fallback,
            }
        ],
    )
    session.add(plan)
    await session.commit()
    return plan
