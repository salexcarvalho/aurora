"""Sessão persistente orquestrada: Opus coordena, subagentes (Sonnet/Haiku) recebem pacotes de despacho.

Este módulo NUNCA executa subagente, processo, git ou chamada externa: ele só registra
(tarefas, pacotes de despacho, aprovações, handoffs, artefatos) e audita cada mutação em
`aurora_session_events` (append-only). A execução real (Orca, R2, com aprovação humana) vive em
`aurora_session_exec`; aqui só entra o retorno do run (`record_run_update`).
A sugestão de próximos passos usa SOMENTE o cliente por assinatura Claude (`claude_cli`), injetável;
credencial de API não é usada.

Política de modelo (constantes deste módulo; `config.py` não é tocado):
- orquestrador: sempre Opus; Opus nunca é executor;
- executor padrão: Sonnet;
- Haiku só para tarefa mecânica de risco baixo e sem ação sensível.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AuroraSession,
    AuroraSessionArtifact,
    AuroraSessionContext,
    AuroraSessionDecision,
    AuroraSessionEvent,
    AuroraSessionHandoff,
    AuroraSessionTask,
    AuroraStudioRound,
    OrcaRun,
    User,
)
from app.schemas.aurora_orchestrator import MODEL_MECHANICAL, MODEL_ORCHESTRATOR, MODEL_SUBAGENT
from app.schemas.aurora_session import (
    ArtifactCreate,
    ContextCreate,
    DecisionCreate,
    HandoffCreate,
    TaskCreate,
)
from app.services import approval_token, aurora_chat_orca, auth, claude_cli

# --- política -------------------------------------------------------------------------------
EXECUTOR_MODELS = frozenset({MODEL_SUBAGENT, MODEL_MECHANICAL})
SENSITIVE_ACTIONS = frozenset({"push", "merge", "deploy", "delete", "open_pr", "external"})
FORBIDDEN_ACTIONS = ("push", "merge", "deploy", "delete")
PACKET_RULES = (
    "Trabalhe somente no worktree indicado e dentro dos limites.",
    "NÃO fazer push, merge, deploy nem exclusão; devolva commits/arquivos locais como artefatos.",
    "Ações sensíveis só com aprovação humana registrada; na dúvida, pare e devolva handoff.",
    "Entregue handoff com resumo, artefatos e próximos passos.",
)

# --- estados --------------------------------------------------------------------------------
SESSION_ACTIVE = "active"
SESSION_PAUSED = "paused"
SESSION_CLOSED = "closed"
TASK_PENDING = "pending_approval"
TASK_READY = "ready"
TASK_IN_PROGRESS = "in_progress"
TASK_HANDED_OFF = "handed_off"
TASK_BLOCKED = "blocked"
TASK_DONE = "done"
TASK_FAILED = "failed"
DECISION_APPROVED = "approved"
APPROVAL_NOT_REQUIRED = "not_required"
RECENT_HANDOFFS = 5
SUGGEST_TIMEOUT_SECONDS = 120.0
SUGGEST_SYSTEM = (
    "Você é a Aurora, orquestradora (Opus) de uma sessão de trabalho persistente. "
    "Com base no snapshot, sugira em português até 5 próximos passos objetivos e priorizados. "
    "Não execute nada e não peça credenciais."
)

# Fechamento do ciclo: estado atual -> desfechos permitidos. `blocked` é terminal; o resto é 409.
COMPLETION_TRANSITIONS: dict[str, frozenset[str]] = {
    TASK_HANDED_OFF: frozenset({TASK_DONE, TASK_FAILED}),
    TASK_IN_PROGRESS: frozenset({TASK_FAILED, TASK_BLOCKED}),
}

SuggestClient = Callable[[str, str, str], Awaitable[str]]


class SessionNotFound(LookupError):
    """Sessão, tarefa ou item inexistente ou de outro usuário (isolamento)."""


class InvalidState(RuntimeError):
    """Transição não permitida no estado atual."""


class PolicyViolation(ValueError):
    """Violação da política de modelo ou de contrato da tarefa."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Snapshot:
    session: AuroraSession
    all_context: list[AuroraSessionContext]
    active_context: list[AuroraSessionContext]
    tasks_by_status: dict[str, list[AuroraSessionTask]]
    decisions: list[AuroraSessionDecision]
    recent_handoffs: list[AuroraSessionHandoff]
    artifacts: list[AuroraSessionArtifact]
    runs: list[OrcaRun]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def emit_event(db: AsyncSession, sess: AuroraSession, etype: str, payload: dict[str, Any], actor: str) -> None:
    db.add(AuroraSessionEvent(session_id=sess.id, type=etype, payload=payload, actor=actor))
    sess.updated_at = _now()


def require_open(sess: AuroraSession) -> None:
    if sess.status == SESSION_CLOSED:
        raise InvalidState("Sessão encerrada.")


# --- política de modelo ---------------------------------------------------------------------
def resolve_executor(requested: str | None, *, risk: str, mechanical: bool, sensitive_actions: list[str]) -> str:
    """Valida e devolve o modelo executor. Levanta `PolicyViolation`."""
    model = requested or MODEL_SUBAGENT
    if model == MODEL_ORCHESTRATOR:
        raise PolicyViolation("opus_not_executor", "Opus é reservado ao orquestrador e não pode executar tarefas.")
    if model not in EXECUTOR_MODELS:
        raise PolicyViolation("unknown_executor", f"Modelo executor não permitido: {model}.")
    if model == MODEL_MECHANICAL and not (risk == "low" and mechanical and not sensitive_actions):
        raise PolicyViolation(
            "haiku_restricted", "Haiku só executa tarefa mecânica de risco baixo e sem ações sensíveis."
        )
    return model


def _validate_worktree(worktree: str | None) -> str | None:
    value = (worktree or "").strip()
    if not value:
        return None
    if "\x00" in value or ".." in value.replace("\\", "/").split("/"):
        raise PolicyViolation("bad_worktree", "Worktree inválido (sem '..' nem bytes nulos).")
    return value


def needs_approval(sensitive_actions: list[str]) -> bool:
    return bool(SENSITIVE_ACTIONS.intersection(sensitive_actions))


# --- sessões --------------------------------------------------------------------------------
async def create_session(db: AsyncSession, user: User, title: str, project_id: str | None = None) -> AuroraSession:
    sess = AuroraSession(
        title=title.strip(),
        project_id=project_id,
        orchestrator_model=MODEL_ORCHESTRATOR,
        status=SESSION_ACTIVE,
        owner_user_id=user.id,
    )
    db.add(sess)
    await db.flush()
    emit_event(db, sess, "session.created", {"title": sess.title, "project_id": project_id}, user.id)
    await db.commit()
    await auth.audit(db, "aurora.session.create", user, resource=sess.id)
    return sess


async def get_session(db: AsyncSession, user: User, session_id: str) -> AuroraSession:
    query = select(AuroraSession).where(AuroraSession.id == session_id, AuroraSession.owner_user_id == user.id)
    sess = (await db.execute(query)).scalar_one_or_none()
    if sess is None:
        raise SessionNotFound(session_id)
    return sess


STUDIO_INCLUDE, STUDIO_EXCLUDE, STUDIO_ONLY = "include", "exclude", "only"
STUDIO_FILTERS = (STUDIO_INCLUDE, STUDIO_EXCLUDE, STUDIO_ONLY)


def _is_studio_clause():
    """Sessão do Estúdio = tem ao menos uma rodada em `aurora_studio_rounds`."""
    return select(AuroraStudioRound.id).where(AuroraStudioRound.session_id == AuroraSession.id).exists()


async def list_sessions(db: AsyncSession, user: User, studio: str = STUDIO_INCLUDE) -> list[AuroraSession]:
    """Sessões do usuário. `studio`: `include` (todas), `exclude` (sem as do Estúdio) ou `only` (só as do Estúdio)."""
    query = select(AuroraSession).where(AuroraSession.owner_user_id == user.id)
    if studio == STUDIO_EXCLUDE:
        query = query.where(~_is_studio_clause())
    elif studio == STUDIO_ONLY:
        query = query.where(_is_studio_clause())
    query = query.order_by(AuroraSession.updated_at.desc(), AuroraSession.id)
    return list((await db.execute(query)).scalars())


async def studio_session_ids(db: AsyncSession, session_ids: list[str]) -> set[str]:
    """Quais destas sessões são do Estúdio (para o selo na listagem)."""
    if not session_ids:
        return set()
    rows = await db.execute(
        select(AuroraStudioRound.session_id).where(AuroraStudioRound.session_id.in_(session_ids)).distinct()
    )
    return set(rows.scalars())


async def set_status(db: AsyncSession, user: User, session_id: str, new_status: str) -> AuroraSession:
    sess = await get_session(db, user, session_id)
    require_open(sess)
    previous, sess.status = sess.status, new_status
    emit_event(db, sess, "session.status_changed", {"from": previous, "to": new_status}, user.id)
    await db.commit()
    return sess


# --- contexto e decisões --------------------------------------------------------------------
def set_project(db: AsyncSession, sess: AuroraSession, project_id: str, actor: str) -> None:
    """Define o projeto da sessão (uso interno do Estúdio no lançamento); só registra, o chamador faz commit."""
    previous, sess.project_id = sess.project_id, project_id
    if previous != project_id:
        emit_event(db, sess, "session.project_set", {"from": previous, "to": project_id}, actor)


async def add_context(db: AsyncSession, user: User, session_id: str, data: ContextCreate) -> AuroraSessionContext:
    sess = await get_session(db, user, session_id)
    require_open(sess)
    item = AuroraSessionContext(session_id=sess.id, kind=data.kind, content=data.content.strip(), active=True)
    db.add(item)
    await db.flush()
    emit_event(db, sess, "context.added", {"context_id": item.id, "kind": item.kind}, user.id)
    await db.commit()
    return item


async def deactivate_context(db: AsyncSession, user: User, session_id: str, context_id: str) -> AuroraSessionContext:
    sess = await get_session(db, user, session_id)
    require_open(sess)
    query = select(AuroraSessionContext).where(
        AuroraSessionContext.id == context_id, AuroraSessionContext.session_id == sess.id
    )
    item = (await db.execute(query)).scalar_one_or_none()
    if item is None:
        raise SessionNotFound(context_id)
    item.active = False
    emit_event(db, sess, "context.deactivated", {"context_id": item.id}, user.id)
    await db.commit()
    return item


async def add_decision(db: AsyncSession, user: User, session_id: str, data: DecisionCreate) -> AuroraSessionDecision:
    sess = await get_session(db, user, session_id)
    require_open(sess)
    item = AuroraSessionDecision(
        session_id=sess.id,
        title=data.title.strip(),
        rationale=data.rationale,
        alternatives=list(data.alternatives),
        status=data.status,
    )
    db.add(item)
    await db.flush()
    emit_event(db, sess, "decision.added", {"decision_id": item.id, "status": item.status}, user.id)
    await db.commit()
    return item


# --- tarefas --------------------------------------------------------------------------------
async def create_task(db: AsyncSession, user: User, session_id: str, data: TaskCreate) -> AuroraSessionTask:
    sess = await get_session(db, user, session_id)
    require_open(sess)
    sensitive = sorted(set(data.sensitive_actions))
    model = resolve_executor(
        data.executor_model, risk=data.risk, mechanical=data.mechanical, sensitive_actions=sensitive
    )
    task = AuroraSessionTask(
        session_id=sess.id,
        objective=data.objective.strip(),
        minimal_context=data.minimal_context,
        limits=list(data.limits),
        acceptance_criteria=list(data.acceptance_criteria),
        worktree=_validate_worktree(data.worktree),
        executor_model=model,
        risk=data.risk,
        mechanical=data.mechanical,
        sensitive_actions=sensitive,
        status=TASK_PENDING if needs_approval(sensitive) else TASK_READY,
    )
    db.add(task)
    await db.flush()
    payload = {"task_id": task.id, "status": task.status, "executor_model": model, "sensitive_actions": sensitive}
    emit_event(db, sess, "task.created", payload, user.id)
    await db.commit()
    return task


async def get_task(db: AsyncSession, user: User, task_id: str) -> tuple[AuroraSessionTask, AuroraSession]:
    query = (
        select(AuroraSessionTask, AuroraSession)
        .join(AuroraSession, AuroraSession.id == AuroraSessionTask.session_id)
        .where(AuroraSessionTask.id == task_id, AuroraSession.owner_user_id == user.id)
    )
    row = (await db.execute(query)).first()
    if row is None:
        raise SessionNotFound(task_id)
    return row[0], row[1]


def build_packet(task: AuroraSessionTask, sess: AuroraSession) -> dict[str, Any]:
    """Contrato de despacho. Só dados: não executa nada."""
    contract = {
        "task_id": task.id,
        "session_id": sess.id,
        "orchestrator_model": sess.orchestrator_model,
        "executor_model": task.executor_model,
        "objective": task.objective,
        "minimal_context": task.minimal_context,
        "limits": list(task.limits),
        "acceptance_criteria": list(task.acceptance_criteria),
        "worktree": task.worktree,
        "risk": task.risk,
        "sensitive_actions": list(task.sensitive_actions),
        "approval": DECISION_APPROVED if needs_approval(task.sensitive_actions) else APPROVAL_NOT_REQUIRED,
        "forbidden_actions": list(FORBIDDEN_ACTIONS),
        "rules": list(PACKET_RULES),
        "executes_automatically": False,
    }
    return {**contract, "packet_hash": approval_token.payload_hash(contract)}


async def dispatch_task(db: AsyncSession, user: User, task_id: str) -> dict[str, Any]:
    """Gera e persiste o pacote de despacho (evento). Só tarefas `ready`; NÃO executa o subagente."""
    task, sess = await get_task(db, user, task_id)
    require_open(sess)
    if task.status != TASK_READY:
        raise InvalidState(f"Tarefa em '{task.status}' não pode ser despachada (exige 'ready').")
    packet = build_packet(task, sess)
    task.status = TASK_IN_PROGRESS
    emit_event(db, sess, "task.dispatched", {"packet": packet}, user.id)
    await db.commit()
    return packet


async def decide_task(db: AsyncSession, user: User, task_id: str, decision: str, note: str = "") -> AuroraSessionTask:
    """Decisão humana (dono autenticado) sobre tarefa sensível. Só muda status e registra; não executa."""
    task, sess = await get_task(db, user, task_id)
    require_open(sess)
    if task.status != TASK_PENDING:
        raise InvalidState("Tarefa não está pendente de aprovação.")
    approved = decision == DECISION_APPROVED
    task.status = TASK_READY if approved else TASK_BLOCKED
    payload = {
        "task_id": task.id,
        "decision": decision,
        "note": note,
        "contract_hash": build_packet(task, sess)["packet_hash"],
        "executed": False,
    }
    emit_event(db, sess, f"task.{decision}", payload, user.id)
    await db.commit()
    await auth.audit(db, f"aurora.session.task.{decision}", user, resource=task.id)
    return task


# --- handoff e artefatos --------------------------------------------------------------------
def _new_artifact(sess: AuroraSession, task_id: str | None, data: ArtifactCreate) -> AuroraSessionArtifact:
    return AuroraSessionArtifact(
        session_id=sess.id, task_id=task_id, kind=data.kind, label=data.label.strip(), uri=data.uri.strip()
    )


async def add_artifact(db: AsyncSession, user: User, session_id: str, data: ArtifactCreate) -> AuroraSessionArtifact:
    sess = await get_session(db, user, session_id)
    require_open(sess)
    if data.task_id is not None:
        task, _ = await get_task(db, user, data.task_id)
        if task.session_id != sess.id:
            raise SessionNotFound(data.task_id)
    item = _new_artifact(sess, data.task_id, data)
    db.add(item)
    await db.flush()
    emit_event(
        db, sess, "artifact.added", {"artifact_id": item.id, "kind": item.kind, "task_id": item.task_id}, user.id
    )
    await db.commit()
    return item


async def add_handoff(
    db: AsyncSession, user: User, task_id: str, data: HandoffCreate
) -> tuple[AuroraSessionHandoff, list[AuroraSessionArtifact]]:
    """Registra o retorno do executor ao orquestrador. A tarefa precisa estar `in_progress`."""
    task, sess = await get_task(db, user, task_id)
    require_open(sess)
    if task.status != TASK_IN_PROGRESS:
        raise InvalidState("Handoff exige tarefa 'in_progress' (despachada).")
    artifacts = [_new_artifact(sess, task.id, item) for item in data.artifacts]
    db.add_all(artifacts)
    await db.flush()
    handoff = AuroraSessionHandoff(
        session_id=sess.id,
        task_id=task.id,
        from_role=data.from_role,
        to_role=data.to_role,
        summary=data.summary,
        artifacts=[{"id": a.id, "kind": a.kind, "label": a.label, "uri": a.uri} for a in artifacts],
        next_steps=list(data.next_steps),
    )
    db.add(handoff)
    await db.flush()
    task.status = TASK_HANDED_OFF
    for art in artifacts:
        emit_event(db, sess, "artifact.added", {"artifact_id": art.id, "kind": art.kind, "task_id": task.id}, user.id)
    emit_event(
        db,
        sess,
        "task.handed_off",
        {"task_id": task.id, "handoff_id": handoff.id, "artifacts": len(artifacts)},
        user.id,
    )
    await db.commit()
    return handoff, artifacts


async def complete_task(db: AsyncSession, user: User, task_id: str, outcome: str, note: str = "") -> AuroraSessionTask:
    """Fecha o ciclo da tarefa (done/failed/blocked) após o despacho. Só registra; nada é executado."""
    task, sess = await get_task(db, user, task_id)
    require_open(sess)
    allowed = COMPLETION_TRANSITIONS.get(task.status, frozenset())
    if outcome not in allowed:
        raise InvalidState(f"Tarefa em '{task.status}' não aceita o desfecho '{outcome}'.")
    previous = task.status
    task.status = outcome
    payload = {"task_id": task.id, "outcome": outcome, "from_status": previous, "note": note, "executed": False}
    emit_event(db, sess, "task.completed", payload, user.id)
    await db.commit()
    await auth.audit(db, "aurora.session.task.completed", user, resource=task.id)
    return task


# --- retorno do run no Orca -------------------------------------------------------------------
RUN_HANDOFF_ROLE = "orca"
RUN_STATE_TEXT = {
    "done": "concluída",
    "asking": "aguardando resposta humana no Orca",
    "error": "terminou com erro",
}


def _run_summary(run: OrcaRun) -> str:
    """Texto 100% determinístico: nada do terminal/host entra no handoff automático."""
    text = f"Execução no Orca {RUN_STATE_TEXT[run.state]}. Branch: {run.branch}."
    pr_url = aurora_chat_orca.safe_pr_url(run.pr_url)
    return f"{text} PR: {pr_url}" if pr_url else text


async def record_run_update(db: AsyncSession, run: OrcaRun) -> bool:
    """Registra no log da sessão a transição do run (done/asking/error) da tarefa ligada a ele.

    Run `done` de tarefa `in_progress` gera handoff automático SÓ com resumo (sem ação externa):
    a tarefa vai a `handed_off` e o fechamento (done/failed) continua sendo decisão humana.
    Devolve True se registrou algo.
    """
    if not run.session_task_id or run.state not in RUN_STATE_TEXT:
        return False
    task = await db.get(AuroraSessionTask, run.session_task_id)
    sess = await db.get(AuroraSession, task.session_id) if task else None
    if task is None or sess is None or sess.status == SESSION_CLOSED:
        return False
    payload = {
        "task_id": task.id,
        "run_id": run.id,
        "state": run.state,
        "branch": run.branch,
        "pr_url": aurora_chat_orca.safe_pr_url(run.pr_url),
    }
    emit_event(db, sess, "task.run_updated", payload, RUN_HANDOFF_ROLE)
    if run.state == "done" and task.status == TASK_IN_PROGRESS:
        await _auto_handoff(db, sess, task, run)
    await db.commit()
    return True


async def _auto_handoff(db: AsyncSession, sess: AuroraSession, task: AuroraSessionTask, run: OrcaRun) -> None:
    pr_url = aurora_chat_orca.safe_pr_url(run.pr_url)
    artifacts = (
        [_new_artifact(sess, task.id, ArtifactCreate(task_id=task.id, kind="link", label="PR do run", uri=pr_url))]
        if pr_url
        else []
    )
    db.add_all(artifacts)
    await db.flush()
    handoff = AuroraSessionHandoff(
        session_id=sess.id,
        task_id=task.id,
        from_role=RUN_HANDOFF_ROLE,
        to_role="orchestrator",
        summary=_run_summary(run),
        artifacts=[{"id": a.id, "kind": a.kind, "label": a.label, "uri": a.uri} for a in artifacts],
        next_steps=["Revisar o diff da branch e fechar a tarefa (done/failed)."],
    )
    db.add(handoff)
    await db.flush()
    task.status = TASK_HANDED_OFF
    emit_event(
        db, sess, "task.handed_off", {"task_id": task.id, "handoff_id": handoff.id, "automatic": True}, RUN_HANDOFF_ROLE
    )


# --- leitura, eventos e retomada ------------------------------------------------------------
async def _rows(db: AsyncSession, model: Any, session_id: str, order: Any, limit: int | None = None) -> list[Any]:
    query = select(model).where(model.session_id == session_id).order_by(*order)
    if limit is not None:
        query = query.limit(limit)
    return list((await db.execute(query)).scalars())


async def list_events(db: AsyncSession, user: User, session_id: str, limit: int = 200) -> list[AuroraSessionEvent]:
    sess = await get_session(db, user, session_id)
    return await _rows(db, AuroraSessionEvent, sess.id, (AuroraSessionEvent.id,), limit)


async def snapshot(db: AsyncSession, sess: AuroraSession, *, handoff_limit: int | None = RECENT_HANDOFFS) -> Snapshot:
    contexts = await _rows(
        db, AuroraSessionContext, sess.id, (AuroraSessionContext.created_at, AuroraSessionContext.id)
    )
    tasks = await _rows(db, AuroraSessionTask, sess.id, (AuroraSessionTask.created_at, AuroraSessionTask.id))
    by_status: dict[str, list[AuroraSessionTask]] = {}
    for task in tasks:
        by_status.setdefault(task.status, []).append(task)
    handoff_order = (AuroraSessionHandoff.created_at.desc(), AuroraSessionHandoff.id)
    task_ids = [task.id for task in tasks]
    runs_query = select(OrcaRun).where(OrcaRun.session_task_id.in_(task_ids)).order_by(OrcaRun.created_at, OrcaRun.id)
    runs = list((await db.execute(runs_query)).scalars()) if task_ids else []
    return Snapshot(
        session=sess,
        all_context=contexts,
        active_context=[item for item in contexts if item.active],
        tasks_by_status=by_status,
        decisions=await _rows(db, AuroraSessionDecision, sess.id, (AuroraSessionDecision.created_at,)),
        recent_handoffs=await _rows(db, AuroraSessionHandoff, sess.id, handoff_order, handoff_limit),
        artifacts=await _rows(db, AuroraSessionArtifact, sess.id, (AuroraSessionArtifact.created_at,)),
        runs=runs,
    )


def _snapshot_text(snap: Snapshot) -> str:
    lines = [f"Sessão: {snap.session.title}"]
    lines += [f"[{c.kind}] {c.content}" for c in snap.active_context]
    for status, tasks in snap.tasks_by_status.items():
        lines += [f"Tarefa ({status}): {t.objective}" for t in tasks]
    lines += [f"Decisão ({d.status}): {d.title}" for d in snap.decisions]
    lines += [f"Run ({r.state}) da tarefa {r.session_task_id}: branch {r.branch}" for r in snap.runs]
    lines += [f"Handoff: {h.summary} | próximos: {'; '.join(h.next_steps)}" for h in snap.recent_handoffs]
    return "\n".join(lines)


async def subscription_client(system: str, prompt: str, model: str) -> str:
    """Cliente padrão: CLI `claude` por ASSINATURA. Nunca usa chave de API."""
    result = await claude_cli.run(system=system, user=prompt, model=model, timeout=SUGGEST_TIMEOUT_SECONDS)
    return result.text


async def _suggest(snap: Snapshot, client: SuggestClient) -> dict[str, Any]:
    base = {"requested": True, "model": MODEL_ORCHESTRATOR, "text": None, "error": None}
    try:
        text = await client(SUGGEST_SYSTEM, _snapshot_text(snap), MODEL_ORCHESTRATOR)
    except claude_cli.ClaudeCliError as exc:
        return {**base, "error": exc.kind}
    except (TimeoutError, OSError):
        return {**base, "error": "unavailable"}
    return {**base, "text": text}


async def resume(
    db: AsyncSession,
    user: User,
    session_id: str,
    *,
    suggest: bool = False,
    client: SuggestClient | None = None,
) -> tuple[Snapshot, dict[str, Any]]:
    """Snapshot da sessão + (opcional) sugestão de próximos passos do Opus por assinatura."""
    sess = await get_session(db, user, session_id)
    require_open(sess)
    if sess.status == SESSION_PAUSED:
        sess.status = SESSION_ACTIVE
    snap = await snapshot(db, sess)
    suggestion: dict[str, Any] = {"requested": False}
    if suggest:
        suggestion = await _suggest(snap, client or subscription_client)
    payload = {
        "suggest": suggest,
        "suggestion_error": suggestion.get("error"),
        "tasks": sum(map(len, snap.tasks_by_status.values())),
    }
    emit_event(db, sess, "session.resumed", payload, user.id)
    await db.commit()
    return snap, suggestion
