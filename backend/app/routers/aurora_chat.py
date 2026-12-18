"""Aurora V2 · conversa e check-in.

RBAC por rota: o chat pode criar plano/tarefa/memória (ferramentas R1) e pedir aprovação de plano
(`executar_plano`, que não executa nada), então exige `squads.manage` (owner/manager); o check-in e as
atualizações de execução só leem e usam `squads.read`.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import User
from app.schemas.aurora_chat import ChatRequest, ChatResponse, CheckinRequest, CheckinResponse, UpdatesResponse
from app.services import aurora_chat, auth, llm

router = APIRouter(prefix="/aurora", tags=["aurora-chat"])

PERM_CHAT = "squads.manage"
PERM_CHECKIN = "squads.read"
UNAVAILABLE_DETAIL = "A Aurora não conseguiu responder agora. Tente de novo em instantes."


@router.post("/chat", response_model=ChatResponse)
async def post_chat(
    body: ChatRequest,
    user: User = Depends(auth.require_permission(PERM_CHAT)),
    session: AsyncSession = Depends(get_session),
) -> dict:
    try:
        return await aurora_chat.chat(session, user, text=body.text, channel=body.channel, session_id=body.session_id)
    except aurora_chat.ConversationNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except aurora_chat.InvalidMessage as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except llm.BudgetExhausted as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except llm.LLMUnavailable as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=UNAVAILABLE_DETAIL) from exc


@router.post("/checkin", response_model=CheckinResponse)
async def post_checkin(
    _body: CheckinRequest | None = None,
    user: User = Depends(auth.require_permission(PERM_CHECKIN)),
    session: AsyncSession = Depends(get_session),
) -> dict:
    return await aurora_chat.checkin(session, user)


@router.get("/chat/{session_id}/updates", response_model=UpdatesResponse)
async def get_chat_updates(
    session_id: str,
    after_id: int = Query(default=0, ge=0),
    user: User = Depends(auth.require_permission(PERM_CHECKIN)),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Mensagens de sistema (`run_update`) da conversa do usuário com id > `after_id`."""
    try:
        return await aurora_chat.run_updates(session, user, session_id, after_id)
    except aurora_chat.ConversationNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
