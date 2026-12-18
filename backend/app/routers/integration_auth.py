from __future__ import annotations

from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Query
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.services import integration_oauth
from app.services.integration_connectors import IntegrationProviderError
from app.services.integration_vault import IntegrationVaultError

router = APIRouter(prefix="/auth/integrations", tags=["integration-auth"])
_settings = get_settings()


def _redirect(provider: str, status: str, code: str | None = None) -> RedirectResponse:
    params = {"integration_provider": provider, "integration_status": status}
    if code:
        params["integration_error"] = code
    return RedirectResponse(
        f"{_settings.frontend_origin.rstrip('/')}/settings?{urlencode(params)}",
        status_code=303,
    )


@router.get("/{provider}/oauth/callback")
async def oauth_callback(
    provider: str,
    state: str = Query(default="", max_length=512),
    code: str = Query(default="", max_length=4096),
    error: str | None = Query(default=None, max_length=200),
    session: AsyncSession = Depends(get_session),
):
    if error:
        error_code = "consent_required" if error in {"consent_required", "interaction_required"} else "consent_denied"
        if not state:
            return _redirect(provider, "error", "invalid_callback")
        try:
            await integration_oauth.reject_oauth(
                session,
                provider=provider,
                state=state,
                error_code=error_code,
            )
        except IntegrationProviderError as exc:
            return _redirect(provider, "error", exc.code)
        return _redirect(provider, "error", error_code)
    if not state or not code:
        return _redirect(provider, "error", "invalid_callback")
    try:
        account = await integration_oauth.finish_oauth(session, provider=provider, state=state, code=code)
    except IntegrationProviderError as exc:
        return _redirect(provider, "error", exc.code)
    except IntegrationVaultError:
        return _redirect(provider, "error", "credential_vault")
    return _redirect(account.provider, "connected")
