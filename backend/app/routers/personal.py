from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.models import (
    CalendarEvent,
    EmailMessage,
    NewsItem,
    NewsTopic,
    User,
)
from app.schemas import (
    CalendarEventOut,
    DigestOut,
    DigestRequest,
    EmailMessageOut,
    EmailResolveRequest,
    NewsItemOut,
    NewsTopicCreate,
    NewsTopicOut,
    PersonalSettingsOut,
    PersonalSettingsUpdate,
)
from app.services import auth, personal_data

router = APIRouter(prefix="/personal", tags=["personal"])
_settings = get_settings()


@router.get("/emails", response_model=list[EmailMessageOut])
async def list_emails(
    account_id: str | None = None,
    bucket: str | None = Query(default=None, pattern=r"^(acao|info|ruido)$"),
    include_resolved: bool = False,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    query = select(EmailMessage).where(
        EmailMessage.user_id == user.id, EmailMessage.expires_at > datetime.now(timezone.utc)
    )
    if account_id:
        query = query.where(EmailMessage.account_id == account_id)
    if bucket:
        query = query.where(EmailMessage.bucket == bucket)
    if not include_resolved:
        query = query.where(EmailMessage.resolved_at.is_(None))
    return (await session.execute(query.order_by(EmailMessage.received_at.desc()).limit(200))).scalars().all()


@router.patch("/emails/{message_id}", response_model=EmailMessageOut)
async def resolve_email(
    message_id: str,
    body: EmailResolveRequest,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission("integrations.manage")),
):
    message = await session.get(EmailMessage, message_id)
    if not message or message.user_id != user.id:
        raise HTTPException(status_code=404, detail="E-mail não encontrado.")
    message.resolved_at = datetime.now(timezone.utc) if body.resolved else None
    await session.commit()
    await session.refresh(message)
    return message


@router.get("/calendar", response_model=list[CalendarEventOut])
async def list_calendar(
    start: datetime | None = None,
    end: datetime | None = None,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    start = start or datetime.now(timezone.utc) - timedelta(days=1)
    end = end or datetime.now(timezone.utc) + timedelta(days=8)
    if end <= start or end - start > timedelta(days=32):
        raise HTTPException(status_code=422, detail="Intervalo de agenda inválido.")
    return (
        (
            await session.execute(
                select(CalendarEvent)
                .where(
                    CalendarEvent.user_id == user.id,
                    CalendarEvent.ends_at >= start,
                    CalendarEvent.starts_at <= end,
                )
                .order_by(CalendarEvent.starts_at)
                .limit(500)
            )
        )
        .scalars()
        .all()
    )


@router.get("/news/topics", response_model=list[NewsTopicOut])
async def list_news_topics(
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    return (
        (await session.execute(select(NewsTopic).where(NewsTopic.user_id == user.id).order_by(NewsTopic.display_name)))
        .scalars()
        .all()
    )


@router.post("/news/topics", response_model=NewsTopicOut, status_code=status.HTTP_201_CREATED)
async def create_news_topic(
    body: NewsTopicCreate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission("integrations.manage")),
):
    normalized = " ".join(body.query.split())
    existing = (
        await session.execute(
            select(NewsTopic).where(NewsTopic.user_id == user.id, func.lower(NewsTopic.query) == normalized.lower())
        )
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=409, detail="Este assunto já está no radar.")
    topic = NewsTopic(
        user_id=user.id,
        query=normalized,
        display_name=body.display_name or normalized,
        language=body.language,
        region=body.region.upper(),
        color=body.color,
        max_headlines=body.max_headlines,
        refresh_interval_minutes=_settings.integration_news_sync_minutes,
    )
    session.add(topic)
    await session.commit()
    await session.refresh(topic)
    try:
        await personal_data.sync_news_topic(session, topic)
    except RuntimeError:
        pass
    return topic


@router.delete("/news/topics/{topic_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_news_topic(
    topic_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission("integrations.manage")),
):
    topic = await session.get(NewsTopic, topic_id)
    if not topic or topic.user_id != user.id:
        raise HTTPException(status_code=404, detail="Assunto não encontrado.")
    await session.execute(delete(NewsTopic).where(NewsTopic.id == topic.id))
    await session.commit()


@router.get("/news", response_model=list[NewsItemOut])
async def list_news(
    topic_id: str | None = None,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    query = select(NewsItem).join(NewsTopic).where(NewsTopic.user_id == user.id)
    if topic_id:
        query = query.where(NewsItem.topic_id == topic_id)
    return (await session.execute(query.order_by(NewsItem.published_at.desc()).limit(200))).scalars().all()


@router.post("/news/refresh", response_model=dict)
async def refresh_news(
    topic_id: str | None = None,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission("integrations.manage")),
):
    query = select(NewsTopic).where(NewsTopic.user_id == user.id, NewsTopic.enabled.is_(True))
    if topic_id:
        query = query.where(NewsTopic.id == topic_id)
    topics = (await session.execute(query)).scalars().all()
    if topic_id and not topics:
        raise HTTPException(status_code=404, detail="Assunto não encontrado.")
    updated, errors = 0, 0
    for topic in topics:
        try:
            updated += await personal_data.sync_news_topic(session, topic)
        except RuntimeError:
            errors += 1
    return {"topics": len(topics), "headlines": updated, "errors": errors}


@router.get("/settings", response_model=PersonalSettingsOut)
async def get_personal_settings(
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    return await personal_data.ensure_settings(session, user.id)


@router.put("/settings", response_model=PersonalSettingsOut)
async def update_personal_settings(
    body: PersonalSettingsUpdate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission("integrations.manage")),
):
    settings = await personal_data.ensure_settings(session, user.id)
    if settings.weather_city != body.weather_city:
        settings.weather_latitude = None
        settings.weather_longitude = None
    for field, value in body.model_dump().items():
        setattr(settings, field, value)
    await session.commit()
    await session.refresh(settings)
    return settings


@router.post("/digest", response_model=DigestOut)
async def generate_digest(
    body: DigestRequest,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    return await personal_data.generate_digest(session, user=user, force=body.force)


@router.get("/digest", response_model=DigestOut)
async def get_digest(
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    """Consulta o digest do dia, gerando-o apenas quando ainda não existe."""
    return await personal_data.generate_digest(session, user=user, force=False)


@router.get("/summary")
async def personal_summary(
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    current = datetime.now(timezone.utc)
    actions = await session.scalar(
        select(func.count(EmailMessage.id)).where(
            EmailMessage.user_id == user.id,
            EmailMessage.bucket == "acao",
            EmailMessage.resolved_at.is_(None),
            EmailMessage.expires_at > current,
        )
    )
    next_event = (
        await session.execute(
            select(CalendarEvent)
            .where(CalendarEvent.user_id == user.id, CalendarEvent.starts_at >= current)
            .order_by(CalendarEvent.starts_at)
            .limit(1)
        )
    ).scalar_one_or_none()
    headlines = await session.scalar(
        select(func.count(NewsItem.id)).join(NewsTopic).where(NewsTopic.user_id == user.id)
    )
    return {
        "action_emails": actions or 0,
        "headlines": headlines or 0,
        "next_event": CalendarEventOut.model_validate(next_event).model_dump(mode="json") if next_event else None,
    }
