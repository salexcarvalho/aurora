from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import IntegrationAccount, User
from app.schemas import (
    IntegrationAccountOut,
    IntegrationAccountUpdate,
    IntegrationSyncOut,
    OAuthStartOut,
    OAuthStartRequest,
)
from app.services import auth, integration_oauth, integration_sync
from app.services.integration_connectors import IntegrationProviderError, oauth_connector
from app.services.integration_vault import IntegrationVaultError

router = APIRouter(prefix="/integrations", tags=["integrations"])


def _provider_error(exc: IntegrationProviderError | IntegrationVaultError) -> HTTPException:
    if isinstance(exc, IntegrationVaultError):
        return HTTPException(status_code=422, detail=str(exc))
    status_code = {
        "unsupported_provider": 404,
        "unsupported_capability": 422,
        "configuration": 503,
    }.get(exc.code, 400)
    return HTTPException(status_code=status_code, detail=exc.safe_message)


@router.get("/providers")
async def provider_status() -> dict:
    return {
        "google": {
            "configured": oauth_connector("google").configured(),
            "capabilities": ["mail", "calendar"],
        },
        "microsoft": {
            "configured": oauth_connector("microsoft").configured(),
            "capabilities": ["mail", "calendar"],
        },
    }


@router.post("/{provider}/oauth/start", response_model=OAuthStartOut)
async def start_oauth(
    provider: str,
    body: OAuthStartRequest,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission("integrations.manage")),
):
    try:
        url = await integration_oauth.start_oauth(session, user=user, provider=provider, capability=body.capability)
    except (IntegrationProviderError, IntegrationVaultError) as exc:
        raise _provider_error(exc) from exc
    await auth.audit(
        session,
        action="integrations.oauth.start",
        user=user,
        resource=provider,
        metadata={"capability": body.capability},
    )
    return OAuthStartOut(authorization_url=url)


@router.get("/accounts", response_model=list[IntegrationAccountOut])
async def list_accounts(
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    return (
        (
            await session.execute(
                select(IntegrationAccount)
                .where(IntegrationAccount.user_id == user.id)
                .order_by(IntegrationAccount.provider, IntegrationAccount.display_name)
            )
        )
        .scalars()
        .all()
    )


@router.patch("/accounts/{account_id}", response_model=IntegrationAccountOut)
async def update_account(
    account_id: str,
    body: IntegrationAccountUpdate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission("integrations.manage")),
):
    account = await session.get(IntegrationAccount, account_id)
    if not account or account.user_id != user.id:
        raise HTTPException(status_code=404, detail="Conta conectada não encontrada.")
    values = body.model_dump(exclude_unset=True, exclude_none=True)
    for field, value in values.items():
        setattr(account, field, value)
    await auth.audit(
        session,
        action=("integrations.privacy.update" if "ai_triage_enabled" in values else "integrations.account.update"),
        user=user,
        resource=account.id,
        metadata={"fields": sorted(values), "provider": account.provider},
    )
    await session.commit()
    await session.refresh(account)
    return account


@router.post("/accounts/{account_id}/sync", response_model=IntegrationSyncOut)
async def sync_account(
    account_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission("integrations.manage")),
):
    account = (
        await session.execute(
            select(IntegrationAccount)
            .where(
                IntegrationAccount.id == account_id,
                IntegrationAccount.user_id == user.id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if not account:
        raise HTTPException(status_code=404, detail="Conta conectada não encontrada.")
    if account.provider not in integration_sync.OAUTH_PROVIDERS:
        raise HTTPException(
            status_code=422,
            detail="Esta conta é alimentada por arquivo local; não há sincronização OAuth.",
        )
    current = datetime.now(timezone.utc)
    lease = account.sync_lease_until
    if lease and (lease.replace(tzinfo=timezone.utc) if lease.tzinfo is None else lease) > current:
        raise HTTPException(status_code=409, detail="Esta conta já está sendo sincronizada.")
    account.sync_lease_until = current + timedelta(minutes=5)
    await session.commit()
    result = await integration_sync.sync_account(session, account)
    await auth.audit(
        session,
        action="integrations.account.sync",
        user=user,
        resource=account.id,
        status_value="ok" if result["status"] == "connected" else "error",
        metadata={"provider": account.provider, "status": result["status"]},
    )
    return result


@router.delete("/accounts/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
async def disconnect_account(
    account_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission("integrations.manage")),
):
    account = await session.get(IntegrationAccount, account_id)
    if not account or account.user_id != user.id:
        raise HTTPException(status_code=404, detail="Conta conectada não encontrada.")
    provider = account.provider
    await session.execute(delete(IntegrationAccount).where(IntegrationAccount.id == account.id))
    await auth.audit(
        session,
        action="integrations.account.disconnect",
        user=user,
        resource=account.id,
        metadata={"provider": provider},
    )
    await session.commit()
