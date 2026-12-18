"""Sessão persistente orquestrada (Opus). Nada aqui executa subagente, processo ou ação externa.

RBAC por rota: `squads.read` (leitura) e `squads.manage` (escrita). Cada usuário só enxerga as
próprias sessões (404 para as demais). `POST /{id}/resume` com `suggest=true` consulta o Opus
pela ASSINATURA Claude (CLI), via cliente injetável (`get_suggest_client`).

`POST /tasks/{id}/execute` é o único ponto que executa (subagente no Orca, R2): exige a flag
`AURORA_SESSION_EXECUTION_ENABLED`, tarefa despachada e o token de aprovação humana emitido por
`POST /tasks/{id}/execute-approval` (cabeçalho `X-Aurora-Approval`). Ver `aurora_session_exec`.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Literal, TypeVar

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import User
from app.schemas.aurora_session import (
    ArtifactCreate,
    ArtifactOut,
    ContextCreate,
    ContextOut,
    DecisionCreate,
    DecisionOut,
    DispatchPacket,
    EventOut,
    ExecuteApprovalOut,
    ExecuteOut,
    HandoffCreate,
    HandoffOut,
    ResumeOut,
    ResumeRequest,
    SessionCreate,
    SessionDetail,
    SessionOut,
    SessionStatusUpdate,
    Suggestion,
    TaskCompleteIn,
    TaskCreate,
    TaskDecisionIn,
    TaskOut,
    TaskRunOut,
)
from app.services import approval_token, auth
from app.services import aurora_session as svc
from app.services import aurora_session_exec as exec_svc

router = APIRouter(prefix="/aurora/sessions", tags=["aurora-sessions"])

PERM_READ = "squads.read"
PERM_WRITE = "squads.manage"
NOT_FOUND = "Sessão ou item não encontrado"
HTTP_UNPROCESSABLE = 422


def get_suggest_client() -> svc.SuggestClient:
    """Cliente do Opus por assinatura; testes sobrescrevem com um fake."""
    return svc.subscription_client


def _translate(exc: Exception) -> HTTPException:
    if isinstance(exc, svc.SessionNotFound):
        return HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    if isinstance(exc, svc.InvalidState):
        return HTTPException(status.HTTP_409_CONFLICT, str(exc))
    if isinstance(exc, svc.PolicyViolation):
        return HTTPException(HTTP_UNPROCESSABLE, {"code": exc.code, "message": str(exc)})
    if isinstance(exc, exec_svc.ExecutionError):
        return HTTPException(exc.status_code, {"code": exc.code, "message": str(exc)})
    raise exc


_DOMAIN_ERRORS = (svc.SessionNotFound, svc.InvalidState, svc.PolicyViolation, exec_svc.ExecutionError)


T = TypeVar("T")


async def _guard(call: Callable[[], Awaitable[T]]) -> T:
    try:
        return await call()
    except _DOMAIN_ERRORS as exc:
        raise _translate(exc) from exc


@router.post("", response_model=SessionOut, status_code=status.HTTP_201_CREATED)
async def create_session(
    payload: SessionCreate,
    db: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission(PERM_WRITE)),
) -> SessionOut:
    sess = await svc.create_session(db, user, payload.title, payload.project_id)
    return SessionOut.model_validate(sess)


@router.get("", response_model=list[SessionOut])
async def list_sessions(
    studio: Literal["include", "exclude", "only"] = Query(
        default="include", description="Sessões do Estúdio de Prompt: incluir (padrão), ocultar ou mostrar só elas."
    ),
    db: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission(PERM_READ)),
) -> list[SessionOut]:
    items = await svc.list_sessions(db, user, studio)
    studio_ids = await svc.studio_session_ids(db, [item.id for item in items])
    return [SessionOut.model_validate(item).model_copy(update={"studio": item.id in studio_ids}) for item in items]


@router.post("/tasks/{task_id}/dispatch", response_model=DispatchPacket)
async def dispatch_task(
    task_id: str,
    db: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission(PERM_WRITE)),
) -> DispatchPacket:
    """Gera o pacote de despacho e o persiste como evento. NÃO executa o subagente."""
    packet = await _guard(lambda: svc.dispatch_task(db, user, task_id))
    return DispatchPacket.model_validate(packet)


@router.post("/tasks/{task_id}/execute-approval", response_model=ExecuteApprovalOut)
async def approve_execution(
    task_id: str,
    db: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission(PERM_WRITE)),
) -> ExecuteApprovalOut:
    """Gesto humano: emite a aprovação assinada (uso único, 30 min) ligada ao pacote desta tarefa."""
    data = await _guard(lambda: exec_svc.issue_execute_approval(db, user, task_id))
    return ExecuteApprovalOut.model_validate(data)


@router.post("/tasks/{task_id}/execute", response_model=ExecuteOut, status_code=status.HTTP_201_CREATED)
async def execute_task(
    task_id: str,
    approval: str | None = Header(default=None, alias=approval_token.APPROVAL_HEADER),
    db: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission(PERM_WRITE)),
) -> ExecuteOut:
    """Executa o pacote num subagente do Orca. Sem a flag, sem dispatch ou sem aprovação válida: recusa."""
    task, run = await _guard(lambda: exec_svc.execute_task(db, user, task_id, approval))
    return ExecuteOut(task=TaskOut.model_validate(task), run=TaskRunOut.model_validate(run))


@router.post("/tasks/{task_id}/decision", response_model=TaskOut)
async def decide_task(
    task_id: str,
    payload: TaskDecisionIn,
    db: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission(PERM_WRITE)),
) -> TaskOut:
    """Decisão humana sobre tarefa com ação sensível. Aprovar só libera o despacho; nada é executado."""
    task = await _guard(lambda: svc.decide_task(db, user, task_id, payload.decision, payload.note))
    return TaskOut.model_validate(task)


@router.post("/tasks/{task_id}/complete", response_model=TaskOut)
async def complete_task(
    task_id: str,
    payload: TaskCompleteIn,
    db: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission(PERM_WRITE)),
) -> TaskOut:
    """Fecha a tarefa após o handoff (done/failed) ou a interrompe (failed/blocked). Nada é executado."""
    task = await _guard(lambda: svc.complete_task(db, user, task_id, payload.outcome, payload.note))
    return TaskOut.model_validate(task)


@router.post("/tasks/{task_id}/handoff", response_model=HandoffOut, status_code=status.HTTP_201_CREATED)
async def create_handoff(
    task_id: str,
    payload: HandoffCreate,
    db: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission(PERM_WRITE)),
) -> HandoffOut:
    handoff, _ = await _guard(lambda: svc.add_handoff(db, user, task_id, payload))
    return HandoffOut.model_validate(handoff)


@router.get("/{session_id}", response_model=SessionDetail)
async def get_session_detail(
    session_id: str,
    db: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission(PERM_READ)),
) -> SessionDetail:
    sess = await _guard(lambda: svc.get_session(db, user, session_id))
    snap = await svc.snapshot(db, sess, handoff_limit=None)
    return SessionDetail(
        **SessionOut.model_validate(sess).model_dump(),
        context=[ContextOut.model_validate(item) for item in snap.all_context],
        decisions=[DecisionOut.model_validate(item) for item in snap.decisions],
        tasks=[TaskOut.model_validate(t) for tasks in snap.tasks_by_status.values() for t in tasks],
        handoffs=[HandoffOut.model_validate(item) for item in snap.recent_handoffs],
        artifacts=[ArtifactOut.model_validate(item) for item in snap.artifacts],
        runs=[TaskRunOut.model_validate(item) for item in snap.runs],
    )


@router.post("/{session_id}/status", response_model=SessionOut)
async def update_status(
    session_id: str,
    payload: SessionStatusUpdate,
    db: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission(PERM_WRITE)),
) -> SessionOut:
    sess = await _guard(lambda: svc.set_status(db, user, session_id, payload.status))
    return SessionOut.model_validate(sess)


@router.post("/{session_id}/resume", response_model=ResumeOut)
async def resume_session(
    session_id: str,
    payload: ResumeRequest | None = None,
    db: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission(PERM_WRITE)),
    client: svc.SuggestClient = Depends(get_suggest_client),
) -> ResumeOut:
    """Snapshot da sessão; `suggest=true` pede próximos passos ao Opus (assinatura Claude)."""
    wants = bool(payload and payload.suggest)
    snap, suggestion = await _guard(lambda: svc.resume(db, user, session_id, suggest=wants, client=client))
    return ResumeOut(
        session=SessionOut.model_validate(snap.session),
        active_context=[ContextOut.model_validate(item) for item in snap.active_context],
        tasks_by_status={
            key: [TaskOut.model_validate(t) for t in tasks] for key, tasks in snap.tasks_by_status.items()
        },
        decisions=[DecisionOut.model_validate(item) for item in snap.decisions],
        recent_handoffs=[HandoffOut.model_validate(item) for item in snap.recent_handoffs],
        artifacts=[ArtifactOut.model_validate(item) for item in snap.artifacts],
        runs=[TaskRunOut.model_validate(item) for item in snap.runs],
        suggestion=Suggestion.model_validate(suggestion),
    )


@router.post("/{session_id}/context", response_model=ContextOut, status_code=status.HTTP_201_CREATED)
async def add_context(
    session_id: str,
    payload: ContextCreate,
    db: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission(PERM_WRITE)),
) -> ContextOut:
    return ContextOut.model_validate(await _guard(lambda: svc.add_context(db, user, session_id, payload)))


@router.post("/{session_id}/context/{context_id}/deactivate", response_model=ContextOut)
async def deactivate_context(
    session_id: str,
    context_id: str,
    db: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission(PERM_WRITE)),
) -> ContextOut:
    return ContextOut.model_validate(await _guard(lambda: svc.deactivate_context(db, user, session_id, context_id)))


@router.post("/{session_id}/decisions", response_model=DecisionOut, status_code=status.HTTP_201_CREATED)
async def add_decision(
    session_id: str,
    payload: DecisionCreate,
    db: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission(PERM_WRITE)),
) -> DecisionOut:
    return DecisionOut.model_validate(await _guard(lambda: svc.add_decision(db, user, session_id, payload)))


@router.post("/{session_id}/tasks", response_model=TaskOut, status_code=status.HTTP_201_CREATED)
async def create_task(
    session_id: str,
    payload: TaskCreate,
    db: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission(PERM_WRITE)),
) -> TaskOut:
    return TaskOut.model_validate(await _guard(lambda: svc.create_task(db, user, session_id, payload)))


@router.post("/{session_id}/artifacts", response_model=ArtifactOut, status_code=status.HTTP_201_CREATED)
async def add_artifact(
    session_id: str,
    payload: ArtifactCreate,
    db: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission(PERM_WRITE)),
) -> ArtifactOut:
    return ArtifactOut.model_validate(await _guard(lambda: svc.add_artifact(db, user, session_id, payload)))


@router.get("/{session_id}/events", response_model=list[EventOut])
async def list_events(
    session_id: str,
    limit: int = 200,
    db: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission(PERM_READ)),
) -> list[EventOut]:
    events = await _guard(lambda: svc.list_events(db, user, session_id, max(1, min(limit, 1000))))
    return [EventOut.model_validate(item) for item in events]
