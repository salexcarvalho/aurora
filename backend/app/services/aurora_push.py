"""Aurora V5: pedido e execução do push de branch aprovado (lado backend).

Fluxo (a única escrita em git que a Aurora faz; merge, `worktree rm` e `terminal send` seguem proibidos):

  1. A ferramenta de chat `solicitar_push` (R2, portão de aprovação) chama `request_push`: confere
     flag, run do usuário, projeto não restrito e regras da branch; pede ao host (somente leitura) o SHA
     da ponta da branch e grava um plano `pending_approval` (catálogo `git-push`) com o pedido em
     `selection_json["push"]` = {run_id, worktree_path, branch, sha}. Nada é publicado.
  2. O Usuário decide no cockpit ou no Telegram, pelo mesmo mecanismo de planos (`aurora_plan_decision`).
  3. Só ao aprovar, `execute_on_approval` chama o host (`desktop_host.git_push`) dentro de
     `approval_token.user_confirmed`: o backend emite o token assinado (ação `git-push`, TTL de 5 min,
     nonce de uso único, hash de worktree + branch + SHA) e o host reverifica tudo antes do `git push`.
  4. Resultado: `AuditLog` `aurora.push.executed` (ok/error), alerta (evento) e `selection_json["push_result"]`.
     A saída do git é dado não confiável: redigida e truncada; nunca vai a log, alerta ou AuditLog.
"""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog, AuroraApproval, AuroraPlan, AuroraPlanStep, OrcaRun, Project, User
from app.schemas.aurora_orchestrator import SelectionResult
from app.services import approval_token, aurora_alerts, aurora_chat_orca, desktop_host
from app.services import git_push_rules as rules

logger = logging.getLogger(__name__)

PUSH_CATALOG_VERSION = "git-push"
K_PUSH = "push"
K_RESULT = "push_result"
ACTION_TYPE = "git.push"
STEP_KIND = "sensitive_action"
STEP_MODEL = "claude-sonnet-5-5"
AUDIT_REQUESTED = "aurora.push.requested"
AUDIT_EXECUTED = "aurora.push.executed"
PENDING_SCAN_LIMIT = 20
TITLE_MAX_CHARS = 120
REASON_MAX_CHARS = 200
SHORT_SHA = 8
K_BRANCH = "branch"
K_EXIT_CODE = "exit_code"
OFF_MESSAGE = f"push desligado ({rules.FLAG_ENV}=false)"


class PushRefused(Exception):
    """Pedido recusado antes de chegar ao usuário (mensagem curta, sem segredo, volta ao modelo)."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def is_push_plan(plan: AuroraPlan) -> bool:
    return plan.catalog_version == PUSH_CATALOG_VERSION


@dataclass(frozen=True)
class PushClaims:
    """O que o usuário aprova: de qual run, qual worktree, qual branch e qual commit."""

    run_id: str
    worktree_path: str
    branch: str
    sha: str


@dataclass(frozen=True)
class PushResult:
    ok: bool
    exit_code: int | None = None
    reason: str | None = None
    output: str = ""


def claims_of(plan: AuroraPlan) -> PushClaims | None:
    """Pedido de push do plano, revalidado (forma, branch `aurora/*`, SHA). None se ausente ou inválido."""
    if not is_push_plan(plan):
        return None
    raw = (plan.selection_json or {}).get(K_PUSH)
    if not isinstance(raw, dict):
        return None
    values = {field: raw.get(field) for field in PushClaims.__dataclass_fields__}
    if not all(isinstance(value, str) for value in values.values()):
        return None
    claims = PushClaims(**values)
    try:
        rules.check_request(claims.worktree_path, claims.branch, claims.sha)
    except rules.PushRuleError:
        return None
    return claims


def _short(exc: BaseException) -> str:
    detail = str(exc).strip() or exc.__class__.__name__
    return rules.clean_output(detail)[:REASON_MAX_CHARS]


async def _audit(session: AsyncSession, action: str, actor_id: str | None, resource: str, ok: bool, meta: dict) -> None:
    session.add(
        AuditLog(
            actor_user_id=actor_id, action=action, resource=resource, status="ok" if ok else "error", metadata_json=meta
        )
    )
    await session.commit()


# ---------------------------------------------------------------- pedido


async def _load_run(session: AsyncSession, user_id: str | None, run_id: str) -> OrcaRun:
    query = (
        select(OrcaRun)
        .join(AuroraPlan, AuroraPlan.id == OrcaRun.plan_id)
        .where(OrcaRun.id == run_id, AuroraPlan.requester_user_id == user_id)
    )
    run = (await session.execute(query)).scalar_one_or_none()
    if run is None:
        raise PushRefused("run não encontrado")
    if not run.worktree_path:
        raise PushRefused("o run ainda não tem worktree")
    return run


def _check_local(run: OrcaRun, project: Project | None) -> Project:
    """Forma do pedido e projeto do run (cadastrado, não restrito, branch não padrão)."""
    try:
        rules.check_request(run.worktree_path, run.branch)
        rules.check_project(project, run.branch)
    except rules.PushRuleError as exc:
        raise PushRefused(str(exc)) from exc
    if project is None:  # inalcançável: check_project recusa None; mantém o tipo honesto
        raise PushRefused("run sem projeto do catálogo")
    return project


async def _host_preview(run: OrcaRun) -> dict:
    try:
        info = await desktop_host.git_push_preview(run.worktree_path or "", run.branch)
    except (desktop_host.DesktopHostError, OSError) as exc:
        raise PushRefused(f"o host recusou o push: {_short(exc)}") from exc
    if not rules.is_sha(info.get("sha")) or info.get(K_BRANCH) != run.branch:
        raise PushRefused("o host devolveu uma resposta inesperada")
    return info


def _selection(sha_info: dict) -> dict:
    base = SelectionResult(
        domain=None,
        domain_scores={},
        intent=ACTION_TYPE,
        sensitive_actions=[ACTION_TYPE],
        project_restricted=False,
        ranking=[],
        excluded=[],
        selected_squad_id=None,
        confidence=1.0,
        human_fallback=False,
        criteria={"origem": "solicitar_push"},
        catalog_version=PUSH_CATALOG_VERSION,
    )
    return {**base.model_dump(mode="json"), K_PUSH: sha_info}


def _view(plan: AuroraPlan, claims: PushClaims, ahead: Any) -> dict:
    return {
        "status": "aguardando_aprovacao",
        "plan_id": plan.id,
        K_BRANCH: claims.branch,
        "sha": claims.sha[:SHORT_SHA],
        "commits_a_frente": ahead if isinstance(ahead, int) else None,
        "expires_at": aurora_chat_orca.iso_z(aurora_chat_orca.decision_deadline(plan)),
        "mensagem": "Aguardando a aprovação do usuário no cartão do plano; nada foi publicado.",
    }


async def _pending_duplicate(session: AsyncSession, user_id: str | None, run_id: str, sha: str) -> AuroraPlan | None:
    query = (
        select(AuroraPlan.id)
        .where(
            AuroraPlan.requester_user_id == user_id,
            AuroraPlan.catalog_version == PUSH_CATALOG_VERSION,
            AuroraPlan.status == aurora_chat_orca.STATUS_PENDING,
        )
        .order_by(AuroraPlan.created_at.desc())
        .limit(PENDING_SCAN_LIMIT)
    )
    for plan_id in (await session.execute(query)).scalars():
        plan = await aurora_chat_orca.load_plan(session, plan_id)
        claims = claims_of(plan) if plan is not None else None
        same = claims is not None and claims.run_id == run_id and claims.sha == sha
        if plan is not None and same and not aurora_chat_orca.is_expired(plan):
            return plan
    return None


async def _persist(session: AsyncSession, user_id: str | None, claims: PushClaims, project: Project) -> AuroraPlan:
    now = _now()
    title = f"Publicar a branch {claims.branch} ({claims.sha[:SHORT_SHA]}) em origin"
    plan = AuroraPlan(
        requester_user_id=user_id,
        request_text=title[:TITLE_MAX_CHARS],
        project_id=project.id,
        project_restricted=False,
        squad_id=None,
        human_fallback=False,
        status=aurora_chat_orca.STATUS_PENDING,
        catalog_version=PUSH_CATALOG_VERSION,
        selection_json=_selection(asdict(claims)),
        steps=[
            AuroraPlanStep(
                position=0,
                title=title[:TITLE_MAX_CHARS],
                kind=STEP_KIND,
                model=STEP_MODEL,
                sensitive=True,
                requires_approval=True,
                action_type=ACTION_TYPE,
            )
        ],
    )
    plan.approval = AuroraApproval(
        status="pending",
        requested_by=user_id,
        requested_at=now,
        audit_trail=[{"event": "push_requested", "at": now.isoformat(), "by": user_id, K_BRANCH: claims.branch}],
    )
    session.add(plan)
    await session.commit()
    return plan


async def request_push(session: AsyncSession, user_id: str | None, run_id: str) -> dict:
    """Registra o pedido pendente de push da branch de um run. Nunca publica nada."""
    if not rules.push_enabled():
        raise PushRefused(OFF_MESSAGE)
    run = await _load_run(session, user_id, run_id)
    project = await session.get(Project, run.project_id) if run.project_id else None
    checked = _check_local(run, project)
    info = await _host_preview(run)
    claims = PushClaims(run.id, run.worktree_path or "", run.branch, info["sha"])
    plan = await _pending_duplicate(session, user_id, run.id, claims.sha)
    if plan is None:
        plan = await _persist(session, user_id, claims, checked)
        await _audit(session, AUDIT_REQUESTED, user_id, plan.id, True, {K_BRANCH: run.branch, "sha": claims.sha})
    plan = await aurora_chat_orca.load_plan(session, plan.id) or plan
    return _view(plan, claims, info.get("ahead"))


# ------------------------------------------------------------- execução


def _failure(reason: str) -> PushResult:
    return PushResult(ok=False, reason=reason)


async def _run_push(claims: PushClaims | None) -> PushResult:
    """Chama o host com a aprovação assinada. Nunca levanta: falha vira resultado `ok=False`."""
    if claims is None:
        return _failure("pedido de push inválido")
    if not rules.push_enabled():
        return _failure(OFF_MESSAGE)
    try:
        with approval_token.user_confirmed("git-push"):
            data = await desktop_host.git_push(worktree_path=claims.worktree_path, branch=claims.branch, sha=claims.sha)
    except (desktop_host.DesktopHostError, OSError) as exc:
        return _failure(_short(exc))
    raw_code = data.get(K_EXIT_CODE)
    code = raw_code if isinstance(raw_code, int) else None
    ok = data.get("ok") is True
    output = rules.clean_output(str(data.get("output") or ""))
    return PushResult(ok=ok, exit_code=code, reason=None if ok else f"git terminou com código {code}", output=output)


def _emit(claims: PushClaims | None, result: PushResult) -> None:
    branch = claims.branch if claims else "?"
    sha = claims.sha[:SHORT_SHA] if claims else "?"
    if result.ok:
        aurora_alerts.emit("info", f"Aurora · push de {branch} publicado", f"Commit {sha} em {rules.REMOTE}.")
        return
    aurora_alerts.emit("importante", f"Aurora · push de {branch} falhou", f"Commit {sha}. Motivo: {result.reason}")


async def execute_on_approval(
    session: AsyncSession, plan_id: str, claims: PushClaims | None, user: User | None
) -> PushResult:
    """Publica a branch aprovada e registra o resultado. `claims` vem de `claims_of` (lido ANTES do commit)."""
    result = await _run_push(claims)
    plan = await session.get(AuroraPlan, plan_id)
    if plan is not None:
        record = {**asdict(result), "at": _now().isoformat()}
        plan.selection_json = {**(plan.selection_json or {}), K_RESULT: record}
        await session.commit()
    meta = {**(asdict(claims) if claims else {}), K_EXIT_CODE: result.exit_code, "reason": result.reason}
    meta.pop("worktree_path", None)
    actor_id = user.id if user else None
    await _audit(session, AUDIT_EXECUTED, actor_id, plan_id, result.ok, meta)
    _emit(claims, result)
    logger.info("aurora_push_executed", extra={"plan_id": plan_id, "ok": result.ok})
    return result
