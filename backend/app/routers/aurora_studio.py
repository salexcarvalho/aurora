"""Estúdio de Prompt da Aurora (ADR 0027): sessões, rodadas da squad, SSE de progresso e aprovação.

RBAC por rota (`squads.read` leitura, `squads.manage` escrita), as mesmas da sessão orquestradora. Sessão de outro
usuário responde 404. Aprovar o prompt só grava a decisão (hash). O lançamento (fase 3, Orca) só cria e despacha a
tarefa: executar é o gesto humano seguinte, em `/aurora/sessions/tasks/{id}/execute-approval` e `/execute`. O VS Code
(fase 4) abre o projeto e pré-preenche o Claude Code pelo verbo R2 `vscode.claude.open`, com `confirmed=true`.
Erros de domínio: `{code, message}`. Só o provedor `claude_cli` (assinatura) é usado; falha de cota/autenticação
vira rodada `failed`, sem fallback.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import TypeVar

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse
from starlette.background import BackgroundTask

from app.config import get_settings
from app.db import get_session
from app.models import User
from app.schemas.aurora_studio import (
    LaunchOptions,
    LaunchOrcaOut,
    LaunchOrcaRequest,
    LaunchPreview,
    LaunchPreviewRequest,
    LaunchVscodeOut,
    LaunchVscodeRequest,
    RoundOut,
    StudioApprove,
    StudioApproved,
    StudioRoundCreate,
    StudioRoundStarted,
    StudioSessionCreate,
    StudioSessionDetail,
    StudioSessionSummary,
    StudioStarted,
)
from app.services import auth, studio_guards, studio_launch, studio_sessions, studio_stream
from app.services.aurora_session import SessionNotFound

router = APIRouter(prefix="/aurora/studio", tags=["aurora-studio"])

PERM_READ = "squads.read"
PERM_WRITE = "squads.manage"
NOT_FOUND = "Sessão ou rodada não encontrada"
SSE_PING_SECONDS = 15
SSE_POLL_SECONDS = 0.5
SSE_PARTIAL_POLL_SECONDS = 0.25
T = TypeVar("T")


async def _guard(call: Callable[[], Awaitable[T]]) -> T:
    try:
        return await call()
    except SessionNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND) from exc
    except studio_sessions.StudioError as exc:
        detail = {"code": exc.code, "message": exc.message, **exc.extra}
        raise HTTPException(exc.status_code, detail) from exc


def _resume_cursor(after: int, last_event_id: str | None) -> int:
    """Cursor de retomada: o maior entre `after` e `Last-Event-ID`; cabeçalho que não é número ASCII é ignorado."""
    if last_event_id and last_event_id.isascii() and last_event_id.isdigit():
        return max(after, int(last_event_id))
    return after


def _reserve_stream_slot(user: User) -> Callable[[], None]:
    """Reserva uma vaga de SSE do usuário (`STUDIO_SSE_MAX_STREAMS_PER_USER`); acima do limite responde 429."""
    limit = get_settings().studio_sse_max_streams_per_user
    release = studio_guards.sse_slots.acquire(user.id, limit)
    if release is None:
        detail = {"code": "too_many_streams", "message": f"Limite de {limit} acompanhamentos simultâneos atingido."}
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, detail, headers={"Retry-After": "5"})
    return release


@router.post("/sessions", response_model=StudioStarted, status_code=status.HTTP_202_ACCEPTED)
async def create_session(
    payload: StudioSessionCreate,
    db: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission(PERM_WRITE)),
) -> StudioStarted:
    """Cria a sessão e inicia a rodada 1 em segundo plano; acompanhe pelo SSE."""
    sess, rnd = await _guard(lambda: studio_sessions.create_session(db, user, payload))
    return StudioStarted(session_id=sess.id, round_id=rnd.id)


@router.get("/sessions", response_model=list[StudioSessionSummary])
async def list_sessions(
    db: AsyncSession = Depends(get_session), user: User = Depends(auth.require_permission(PERM_READ))
) -> list[StudioSessionSummary]:
    return await studio_sessions.list_sessions(db, user)


@router.get("/sessions/{session_id}", response_model=StudioSessionDetail)
async def get_session_detail(
    session_id: str, db: AsyncSession = Depends(get_session), user: User = Depends(auth.require_permission(PERM_READ))
) -> StudioSessionDetail:
    return await _guard(lambda: studio_launch.detail_with_launch(db, user, session_id))


@router.get("/sessions/{session_id}/events")
async def stream_events(
    session_id: str,
    request: Request,
    after: int = Query(default=0, ge=0),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    db: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission(PERM_READ)),
) -> EventSourceResponse:
    """SSE durável (`aurora_session_events`): replay com `id > Last-Event-ID`; encerra quando não há rodada ativa."""
    await _guard(lambda: studio_sessions.authorize_stream(db, user, session_id))
    cursor = _resume_cursor(after, last_event_id)  # antes da vaga: header inválido nunca pode vazar contador
    release = _reserve_stream_slot(user)
    try:
        return _event_response(request, session_id, cursor, release)
    except BaseException:  # defesa: qualquer falha antes de o stream existir devolve a vaga
        release()
        raise


def _event_response(request: Request, session_id: str, cursor: int, release: Callable[[], None]) -> EventSourceResponse:
    async def event_generator():
        nonlocal cursor
        partial_seen: tuple[str, int] | None = None
        try:
            while not await request.is_disconnected():
                page = await studio_sessions.events_after(session_id, cursor)
                for event in page.events:
                    cursor = event.id
                    yield {
                        "id": str(event.id),
                        "event": event.type,
                        "data": json.dumps(event.payload or {}, ensure_ascii=False),
                    }
                live = studio_stream.snapshot(session_id)
                if live is not None and (live.round_id, live.seq) != partial_seen:
                    # Texto parcial do Opus (v3): só em memória, SEM `id` (fora do replay e de `Last-Event-ID`).
                    partial_seen = (live.round_id, live.seq)
                    data = {"round_id": live.round_id, "seq": live.seq, "text": live.text}
                    yield {"event": studio_stream.PARTIAL_EVENT, "data": json.dumps(data, ensure_ascii=False)}
                if not page.events and not page.running:
                    return
                await asyncio.sleep(SSE_PARTIAL_POLL_SECONDS if live is not None else SSE_POLL_SECONDS)
        finally:
            release()

    # `release` é idempotente: o `finally` do gerador cobre o fim normal e a desconexão; a tarefa de fundo cobre o
    # caso do gerador nunca ter começado.
    return EventSourceResponse(event_generator(), ping=SSE_PING_SECONDS, background=BackgroundTask(release))


@router.post("/sessions/{session_id}/rounds", response_model=StudioRoundStarted, status_code=status.HTTP_202_ACCEPTED)
async def start_round(
    session_id: str,
    payload: StudioRoundCreate,
    db: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission(PERM_WRITE)),
) -> StudioRoundStarted:
    rnd = await _guard(lambda: studio_sessions.start_round(db, user, session_id, payload))
    return StudioRoundStarted(round_id=rnd.id)


@router.get("/sessions/{session_id}/rounds/{round_id}", response_model=RoundOut)
async def get_round(
    session_id: str,
    round_id: str,
    db: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission(PERM_READ)),
) -> RoundOut:
    return await _guard(lambda: studio_sessions.get_round(db, user, session_id, round_id))


@router.post("/sessions/{session_id}/rounds/{round_id}/cancel", response_model=RoundOut)
async def cancel_round(
    session_id: str,
    round_id: str,
    db: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission(PERM_WRITE)),
) -> RoundOut:
    rnd = await _guard(lambda: studio_sessions.cancel_round(db, user, session_id, round_id))
    return studio_sessions.round_out(rnd)


@router.post("/sessions/{session_id}/approve", response_model=StudioApproved)
async def approve_prompt(
    session_id: str,
    payload: StudioApprove,
    db: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission(PERM_WRITE)),
) -> StudioApproved:
    """Grava a decisão (hash do texto aprovado). Aprovar o prompt NÃO executa nada."""
    digest = await _guard(lambda: studio_sessions.approve(db, user, session_id, payload))
    return StudioApproved(prompt_hash=digest)


@router.get("/sessions/{session_id}/launch-options", response_model=LaunchOptions)
async def launch_options(
    session_id: str, db: AsyncSession = Depends(get_session), user: User = Depends(auth.require_permission(PERM_READ))
) -> LaunchOptions:
    """Projetos, IDE padrão por grupo e disponibilidade de cada IDE. Exige prompt aprovado; sem efeito colateral."""
    return await _guard(lambda: studio_launch.launch_options(db, user, session_id))


@router.post("/sessions/{session_id}/launch/preview", response_model=LaunchPreview)
async def launch_preview(
    session_id: str,
    payload: LaunchPreviewRequest,
    db: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission(PERM_WRITE)),
) -> LaunchPreview:
    """Prévia do lançamento e `launch_hash`. Não cria tarefa, worktree nem executa nada."""
    return await _guard(lambda: studio_launch.preview(db, user, session_id, payload))


@router.post("/sessions/{session_id}/launch/orca", response_model=LaunchOrcaOut, status_code=status.HTTP_201_CREATED)
async def launch_orca(
    session_id: str,
    payload: LaunchOrcaRequest,
    db: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission(PERM_WRITE)),
) -> LaunchOrcaOut:
    """Cria a tarefa e faz o dispatch (registro do pacote). NÃO executa: use `execute-approval` e `execute`."""
    return await _guard(lambda: studio_launch.launch_orca(db, user, session_id, payload.launch_hash))


@router.post("/sessions/{session_id}/launch/vscode", response_model=LaunchVscodeOut)
async def launch_vscode(
    session_id: str,
    payload: LaunchVscodeRequest,
    db: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission(PERM_WRITE)),
) -> LaunchVscodeOut:
    """Abre o projeto no VS Code e pré-preenche o prompt no Claude Code (R2). NÃO envia: o humano aperta Enter.

    Com `delivery="extension"` o host agent não é chamado: a resposta traz `launch_text` para a extensão entregar.
    """
    return await _guard(
        lambda: studio_launch.launch_vscode(
            db, user, session_id, payload.launch_hash, confirmed=payload.confirmed, delivery=payload.delivery
        )
    )
