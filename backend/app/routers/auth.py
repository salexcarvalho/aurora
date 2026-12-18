from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import User
from app.schemas import (
    BootstrapRequest,
    LoginRequest,
    TokenResponse,
    UserOut,
)
from app.services import auth

router = APIRouter(prefix="/auth", tags=["auth"])


async def _user_out(session: AsyncSession, user: User) -> UserOut:
    return UserOut(
        id=user.id,
        email=user.email,
        name=user.name,
        active=user.active,
        permissions=await auth.user_permissions(session, user.id),
    )


def _set_refresh_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=auth.settings.auth_refresh_cookie_name,
        value=token,
        max_age=auth.settings.auth_refresh_token_days * 24 * 60 * 60,
        httponly=True,
        secure=auth.settings.auth_cookie_secure,
        samesite="strict",
        path="/api/auth",
    )


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        key=auth.settings.auth_refresh_cookie_name,
        httponly=True,
        secure=auth.settings.auth_cookie_secure,
        samesite="strict",
        path="/api/auth",
    )


async def _token_response(session: AsyncSession, user: User, response: Response) -> TokenResponse:
    permissions = await auth.user_permissions(session, user.id)
    _set_refresh_cookie(response, await auth.issue_refresh_token(session, user))
    return TokenResponse(
        access_token=auth.create_access_token(user, permissions),
        expires_in=auth.settings.auth_access_token_minutes * 60,
        user=UserOut(
            id=user.id,
            email=user.email,
            name=user.name,
            active=user.active,
            permissions=permissions,
        ),
    )


@router.post("/bootstrap", response_model=TokenResponse, status_code=201)
async def bootstrap(
    body: BootstrapRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
):
    auth.validate_browser_origin(request)
    user_count = await session.scalar(select(func.count(User.id)))
    if user_count:
        raise HTTPException(status_code=409, detail="Bootstrap já foi executado")
    expected = auth.settings.auth_bootstrap_token.strip()
    if expected and body.bootstrap_token != expected:
        raise HTTPException(status_code=403, detail="Bootstrap token inválido")
    user = await auth.create_owner(session, body.email, body.password, body.name)
    await auth.audit(
        session,
        "auth.bootstrap",
        user,
        status_value="ok",
        metadata={"ip": auth.client_ip(request)},
    )
    return await _token_response(session, user, response)


@router.post("/login", response_model=TokenResponse)
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
):
    auth.validate_browser_origin(request)
    await auth.ensure_roles_and_permissions(session)
    normalized_email = body.email.strip().lower()
    user = (await session.execute(select(User).where(User.email == normalized_email))).scalar_one_or_none()
    if not user or not user.active or not auth.verify_password(body.password, user.password_hash):
        await auth.audit(
            session,
            "auth.login",
            None,
            status_value="denied",
            metadata={"email": normalized_email, "ip": auth.client_ip(request)},
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Credenciais inválidas")
    await auth.audit(
        session,
        "auth.login",
        user,
        status_value="ok",
        metadata={"ip": auth.client_ip(request)},
    )
    return await _token_response(session, user, response)


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
):
    auth.validate_browser_origin(request)
    refresh_token = request.cookies.get(auth.settings.auth_refresh_cookie_name)
    if not refresh_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token ausente")
    user = await auth.consume_refresh_token(session, refresh_token)
    return await _token_response(session, user, response)


@router.post("/logout", status_code=204)
async def logout(
    request: Request,
    response: Response,
    user: User = Depends(auth.require_permission("auth.logout")),
    session: AsyncSession = Depends(get_session),
):
    auth.validate_browser_origin(request)
    refresh_token = request.cookies.get(auth.settings.auth_refresh_cookie_name)
    if refresh_token:
        await auth.revoke_refresh_token(session, refresh_token)
    _clear_refresh_cookie(response)
    await auth.audit(session, "auth.logout", user)


@router.get("/me", response_model=UserOut)
async def me(user: User = Depends(auth.current_user), session: AsyncSession = Depends(get_session)):
    return await _user_out(session, user)
