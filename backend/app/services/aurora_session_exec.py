"""Execução de tarefa da sessão orquestradora num subagente do Orca (R2, com aprovação humana).

Liga o pacote de despacho (`aurora_session.build_packet`) ao caminho de execução que o Chat→Orca
já usa (`orca_runs.dispatch_prepared` -> `desktop_host.orca_dispatch` -> host agent): este módulo NÃO
abre subprocesso próprio. O que ele acrescenta é só o portão de aprovação e o vínculo tarefa<->run.

Portão (nada é automático; o `dispatch` continua só registrando o pacote):
1. `AURORA_SESSION_EXECUTION_ENABLED` ligado (padrão desligado);
2. tarefa `in_progress` (pacote já despachado; `pending_approval`/`blocked` nunca executam) e sem run
   ativo ou concluído;
3. projeto da sessão no catálogo, com path e branch base, e NÃO restrito (Corp nunca executa);
4. política R2 (`aurora_policy`, ação `host:orca-dispatch`): precisa de aprovação humana assinada;
5. aprovação = token assinado de uso único (`approval_token`, nonce persistido, 30 min) emitido por
   `issue_execute_approval` e amarrado a (tarefa, hash do pacote); chega no cabeçalho
   `X-Aurora-Approval`. Pacote alterado, token reutilizado, expirado ou de outra ação => recusa.

O prompt do subagente é o próprio pacote (objetivo, contexto mínimo, limites, critérios, modelo,
proibição de push/merge/deploy/exclusão). Cada passo (aprovação emitida, recusa, execução) gera
evento append-only em `aurora_session_events`; o token nunca é gravado nem logado.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import AuroraSession, AuroraSessionTask, OrcaRun, Project, User
from app.services import approval_token, aurora_policy, auth, orca_exec, orca_runs
from app.services import aurora_session as session_svc

APPROVAL_ACTION = f"{approval_token.PLAN_ACTION_PREFIX}.session-task-execute"
POLICY_ACTION = "host:orca-dispatch"
BRANCH_PREFIX = "aurora/session-"
NAME_PREFIX = "aurora-session-"
EVENT_DENIED = "task.execute_denied"
NO_LIMITS = "- (nenhum limite adicional)"

HTTP_FORBIDDEN = 403
HTTP_CONFLICT = 409
HTTP_UNPROCESSABLE = 422
HTTP_UNAVAILABLE = 503


class ExecutionError(Exception):
    """Execução recusada. `status_code`/`code` mapeiam direto para a resposta HTTP."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code


def _require_enabled() -> None:
    if not get_settings().aurora_session_execution_enabled:
        raise ExecutionError(
            HTTP_FORBIDDEN, "execution_disabled", "Execução de sessão desligada (AURORA_SESSION_EXECUTION_ENABLED)."
        )


def _approval_payload(task: AuroraSessionTask, packet: dict[str, Any]) -> dict[str, str]:
    return {"task_id": task.id, "packet_hash": packet["packet_hash"]}


def _policy(restricted: bool, *, approved: bool) -> aurora_policy.Decision:
    context = aurora_policy.PolicyContext(restricted_project=restricted, writes=True, approval_valid=approved)
    return aurora_policy.check(POLICY_ACTION, context)


def _require_executable_status(task: AuroraSessionTask) -> None:
    if task.status in (session_svc.TASK_PENDING, session_svc.TASK_BLOCKED):
        raise ExecutionError(HTTP_CONFLICT, "task_not_approved", "Tarefa com ação sensível aguarda aprovação humana.")
    if task.status != session_svc.TASK_IN_PROGRESS:
        raise ExecutionError(
            HTTP_CONFLICT,
            "task_not_dispatched",
            f"Tarefa em '{task.status}' não pode executar (exige 'in_progress': faça o dispatch antes).",
        )


async def _task_runs(db: AsyncSession, task_id: str) -> list[OrcaRun]:
    query = select(OrcaRun).where(OrcaRun.session_task_id == task_id).order_by(OrcaRun.created_at, OrcaRun.id)
    return list((await db.execute(query)).scalars())


async def _project_of(db: AsyncSession, sess: AuroraSession) -> Project:
    project = await db.get(Project, sess.project_id) if sess.project_id else None
    if project is None or not project.path or not project.default_branch:
        raise ExecutionError(
            HTTP_CONFLICT,
            "project_not_executable",
            "A sessão precisa de um projeto do catálogo com path e branch base para executar.",
        )
    return project


async def _refuse(db: AsyncSession, sess: AuroraSession, task: AuroraSessionTask, error: ExecutionError) -> None:
    """Registra a recusa no log da sessão (sem o token) e relança."""
    session_svc.emit_event(db, sess, EVENT_DENIED, {"task_id": task.id, "code": error.code}, "system")
    await db.commit()
    raise error


async def _refuse_policy(
    db: AsyncSession, user: User, sess: AuroraSession, task: AuroraSessionTask, error: ExecutionError
) -> None:
    """Negação da política: evento da sessão + AuditLog `denied` (prevalece sobre qualquer aprovação)."""
    await auth.audit(
        db,
        "aurora.session.task.execute_denied",
        user,
        resource=task.id,
        status_value="denied",
        metadata={"code": error.code, "reason": str(error)},
    )
    await _refuse(db, sess, task, error)


async def _prepare(
    db: AsyncSession, user: User, task_id: str
) -> tuple[AuroraSessionTask, AuroraSession, Project, dict[str, Any]]:
    """Checagens comuns à emissão da aprovação e à execução. Não consome nonce."""
    _require_enabled()
    task, sess = await session_svc.get_task(db, user, task_id)
    session_svc.require_open(sess)
    _require_executable_status(task)
    if any(run.state != "error" for run in await _task_runs(db, task.id)):
        raise ExecutionError(HTTP_CONFLICT, "already_executed", "A tarefa já tem um run ativo ou concluído.")
    project = await _project_of(db, sess)
    restricted = orca_runs.project_is_restricted(project)
    decision = _policy(restricted, approved=False)
    if decision.denied:
        code = "project_restricted" if restricted else "policy_denied"
        await _refuse_policy(db, user, sess, task, ExecutionError(HTTP_FORBIDDEN, code, decision.reason))
    return task, sess, project, session_svc.build_packet(task, sess)


# --- aprovação ------------------------------------------------------------------------------
async def issue_execute_approval(db: AsyncSession, user: User, task_id: str) -> dict[str, Any]:
    """Gesto humano explícito: emite o token de uso único que autoriza ESTE pacote a executar."""
    task, sess, _, packet = await _prepare(db, user, task_id)
    try:
        token = approval_token.issue(APPROVAL_ACTION, _approval_payload(task, packet))
    except approval_token.ApprovalNotConfigured as exc:
        raise ExecutionError(HTTP_UNAVAILABLE, "approval_not_configured", str(exc)) from exc
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=approval_token.default_ttl(APPROVAL_ACTION))
    event = {"task_id": task.id, "packet_hash": packet["packet_hash"], "expires_at": expires_at.isoformat()}
    session_svc.emit_event(db, sess, "task.execute_approval_issued", event, user.id)
    await db.commit()
    await auth.audit(db, "aurora.session.task.execute_approval", user, resource=task.id)
    return {
        "task_id": task.id,
        "packet_hash": packet["packet_hash"],
        "approval_token": token,
        "header": approval_token.APPROVAL_HEADER,
        "expires_at": expires_at,
    }


async def _verify_approval(
    db: AsyncSession,
    user: User,
    sess: AuroraSession,
    task: AuroraSessionTask,
    packet: dict[str, Any],
    token: str | None,
) -> None:
    """Valida e CONSOME a aprovação (uso único). Qualquer falha vira recusa 403/503 + evento."""
    if not token:
        await approval_token.record_denial(db, "missing", APPROVAL_ACTION, user.id)
        error = ExecutionError(HTTP_FORBIDDEN, "approval_required", "Execução exige aprovação humana.")
        await _refuse(db, sess, task, error)
    try:
        await approval_token.verify_persisted(
            token, APPROVAL_ACTION, _approval_payload(task, packet), session=db, actor_id=user.id
        )
    except approval_token.ApprovalNotConfigured as exc:
        await _refuse(db, sess, task, ExecutionError(HTTP_UNAVAILABLE, "approval_not_configured", str(exc)))
    except approval_token.ApprovalError as exc:
        await _refuse(db, sess, task, ExecutionError(HTTP_FORBIDDEN, f"approval_{exc.code}", str(exc)))


# --- prompt ---------------------------------------------------------------------------------
def _bullets(items: list[str], empty: str = "") -> list[str]:
    return [f"- {item}" for item in items] or ([empty] if empty else [])


def build_execution_prompt(packet: dict[str, Any], branch: str, base_branch: str) -> str:
    """Prompt do subagente = pacote de despacho (somente o que o pacote contém)."""
    worktree = packet["worktree"] or "criada pelo Orca para esta execução"
    forbidden = ", ".join(packet["forbidden_actions"])
    lines = [
        f"# Tarefa da sessão orquestradora (pacote {packet['packet_hash'][:12]})",
        f"Executor: {packet['executor_model']} · risco: {packet['risk']}",
        f"Orquestrador: {packet['orchestrator_model']}",
        "",
        "## Objetivo",
        packet["objective"],
    ]
    if packet["minimal_context"]:
        lines += ["", "## Contexto mínimo", packet["minimal_context"]]
    lines += ["", "## Limites", *_bullets(packet["limits"], NO_LIMITS)]
    lines += ["", "## Critérios de aceite", *_bullets(packet["acceptance_criteria"])]
    lines += [
        "",
        "## Worktree",
        f"- Worktree: {worktree}; branch `{branch}` (base `{base_branch}`); commits pequenos.",
        "",
        "## Proibido (mesmo se pedirem)",
        f"- Ações proibidas: {forbidden}. Sem push, sem PR, sem merge, sem deploy, sem exclusão.",
        "- Não leia nem altere .env, segredos, chaves ou credenciais.",
    ]
    if packet["sensitive_actions"]:
        declared = ", ".join(packet["sensitive_actions"])
        lines.append(
            f"- Ações sensíveis declaradas ({declared}) NÃO estão autorizadas aqui: devolva-as como próximos passos."
        )
    lines += ["", "## Regras", *_bullets(packet["rules"])]
    lines.append("- Se precisar de decisão humana, pergunte e aguarde em vez de supor.")
    return "\n".join(lines)


def _worktree_names(task: AuroraSessionTask, attempt: int) -> tuple[str, str]:
    suffix = f"{orca_runs.make_slug(task.objective)}-{task.id[:8]}"
    if attempt > 1:
        suffix = f"{suffix}-{attempt}"
    return f"{NAME_PREFIX}{suffix}", f"{BRANCH_PREFIX}{suffix}"


def planned_names(task: AuroraSessionTask) -> tuple[str, str]:
    """Nome da worktree e branch que a primeira execução da tarefa vai usar (para prévia e para o pacote)."""
    return _worktree_names(task, 1)


# --- execução -------------------------------------------------------------------------------
async def execute_task(
    db: AsyncSession, user: User, task_id: str, approval: str | None
) -> tuple[AuroraSessionTask, OrcaRun]:
    """Executa a tarefa despachada no Orca. Sem aprovação válida, nada é despachado."""
    task, sess, project, packet = await _prepare(db, user, task_id)
    attempt = len(await _task_runs(db, task.id)) + 1
    name, branch = _worktree_names(task, attempt)
    prompt = build_execution_prompt(packet, branch, project.default_branch or "")
    if len(prompt) > orca_exec.MAX_PROMPT_CHARS:
        error = ExecutionError(HTTP_UNPROCESSABLE, "prompt_too_long", "O pacote excede o tamanho máximo do prompt.")
        await _refuse(db, sess, task, error)
    await _verify_approval(db, user, sess, task, packet, approval)
    allowed = _policy(orca_runs.project_is_restricted(project), approved=True)
    if not allowed.allowed:
        await _refuse_policy(db, user, sess, task, ExecutionError(HTTP_FORBIDDEN, "policy_denied", allowed.reason))
    try:
        run = await orca_runs.dispatch_prepared(
            db,
            project=project,
            name=name,
            branch=branch,
            prompt=prompt,
            user=user,
            session_task_id=task.id,
            model=task.executor_model,
        )
    except orca_runs.DispatchDenied as exc:  # última barreira: nenhum run foi criado nem o host chamado
        await _refuse_policy(db, user, sess, task, ExecutionError(HTTP_FORBIDDEN, "project_restricted", str(exc)))
    event = {
        "task_id": task.id,
        "run_id": run.id,
        "state": run.state,
        "branch": run.branch,
        "executor_model": task.executor_model,
        "packet_hash": packet["packet_hash"],
        "approval": "signed_token",
    }
    session_svc.emit_event(db, sess, "task.executed", event, user.id)
    await db.commit()
    await auth.audit(db, "aurora.session.task.execute", user, resource=task.id, metadata={"run_id": run.id})
    return task, run
