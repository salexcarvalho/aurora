from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.models import (
    AuditLog,
    Permission,
    RefreshToken,
    Role,
    RolePermission,
    User,
    UserRole,
)

settings = get_settings()
bearer = HTTPBearer(auto_error=False)

PERMISSIONS = [
    "auth.login",
    "auth.logout",
    "users.*",
    "roles.*",
    "permissions.manage",
    "agents.*",
    "projects.*",
    "tasks.*",
    "voices.*",
    "memories.*",
    "knowledge.*",
    "automations.*",
    "performance.view",
    "code_workflow.execute",
    "code_review.execute",
    "git.commit",
    "pr.create",
    "hermes.*",
    "audit_logs.view",
    "settings.*",
    "integrations.read",
    "integrations.manage",
    "squads.read",
    "squads.manage",
]

ROLE_PERMISSIONS = {
    "owner": ["*"],
    "manager": [
        "auth.login",
        "auth.logout",
        "agents.*",
        "projects.*",
        "tasks.*",
        "voices.*",
        "memories.*",
        "knowledge.*",
        "automations.*",
        "performance.view",
        "audit_logs.view",
        "integrations.read",
        "squads.read",
        "squads.manage",
    ],
    "agent": [
        "auth.login",
        "auth.logout",
        "agents.*",
        "projects.*",
        "tasks.*",
        "voices.*",
        "memories.*",
        "knowledge.*",
        "integrations.read",
        "squads.read",
    ],
    "viewer": [
        "auth.login",
        "auth.logout",
        "agents.*",
        "projects.*",
        "tasks.*",
        "voices.*",
        "memories.*",
        "reports.*",
        "knowledge.*",
        "integrations.read",
        "squads.read",
    ],
}

ROLE_LABELS = {
    "owner": "Owner/Admin",
    "manager": "Manager/Operador",
    "agent": "Agent/User",
    "viewer": "Viewer",
}


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    """Normaliza timestamps de drivers que removem o timezone (ex.: SQLite)."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def jwt_secret() -> str:
    configured = settings.auth_jwt_secret.strip()
    if configured:
        if len(configured) < 32 and settings.app_env.strip().lower() not in {"development", "test"}:
            raise RuntimeError("AUTH_JWT_SECRET deve ter pelo menos 32 caracteres.")
        return configured
    if settings.app_env.strip().lower() in {"development", "test"}:
        return "aurora-local-dev-secret-change-me"
    raise RuntimeError("AUTH_JWT_SECRET é obrigatório fora do ambiente de desenvolvimento.")


def validate_auth_configuration() -> None:
    if settings.auth_enabled:
        jwt_secret()


def validate_browser_origin(request: Request) -> None:
    """Bloqueia CSRF em chamadas autenticadas por cookie vindas do navegador."""
    origin = (request.headers.get("origin") or "").rstrip("/")
    if not origin:
        return

    forwarded_proto = request.headers.get("x-forwarded-proto")
    forwarded_host = request.headers.get("x-forwarded-host")
    request_origin = f"{forwarded_proto or request.url.scheme}://{forwarded_host or request.headers.get('host', '')}"
    allowed = {settings.frontend_origin.rstrip("/"), request_origin.rstrip("/")}
    if origin not in allowed:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Origem não autorizada")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    iterations = 260_000
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, raw_iterations, raw_salt, expected = encoded.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iterations = int(raw_iterations)
        salt = _unb64(raw_salt)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
        return hmac.compare_digest(_b64(digest), expected)
    except (ValueError, TypeError):
        return False


def create_access_token(user: User, permissions: list[str]) -> str:
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": user.id,
        "email": user.email,
        "permissions": permissions,
        "type": "access",
        "iat": int(now_utc().timestamp()),
        "exp": int((now_utc() + timedelta(minutes=settings.auth_access_token_minutes)).timestamp()),
        "jti": secrets.token_urlsafe(12),
    }
    header_b64 = _b64(json.dumps(header, separators=(",", ":")).encode())
    payload_b64 = _b64(json.dumps(payload, separators=(",", ":")).encode())
    signing_input = f"{header_b64}.{payload_b64}"
    signature = hmac.new(jwt_secret().encode("utf-8"), signing_input.encode("ascii"), hashlib.sha256).digest()
    return f"{signing_input}.{_b64(signature)}"


def decode_access_token(token: str) -> dict[str, Any]:
    try:
        header, payload, signature = token.split(".", 2)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token inválido") from exc
    expected = hmac.new(jwt_secret().encode("utf-8"), f"{header}.{payload}".encode("ascii"), hashlib.sha256).digest()
    if not hmac.compare_digest(_b64(expected), signature):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token inválido")
    data = json.loads(_unb64(payload))
    if data.get("type") != "access":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token inválido")
    if int(data.get("exp", 0)) < int(now_utc().timestamp()):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token expirado")
    return data


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


async def user_permissions(session: AsyncSession, user_id: str) -> list[str]:
    rows = await session.execute(
        select(RolePermission.permission_code)
        .join(UserRole, UserRole.role_id == RolePermission.role_id)
        .where(UserRole.user_id == user_id)
    )
    permissions = sorted(set(rows.scalars().all()))
    return permissions


def has_permission(grants: list[str], needed: str) -> bool:
    if "*" in grants or needed in grants:
        return True
    prefix = needed.split(".", 1)[0]
    return f"{prefix}.*" in grants


async def current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    session: AsyncSession = Depends(get_session),
) -> User:
    if not settings.auth_enabled:
        user = (await session.execute(select(User).limit(1))).scalar_one_or_none()
        if user:
            return user
    if not credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Login necessário")
    payload = decode_access_token(credentials.credentials)
    user = await session.get(User, payload["sub"])
    if not user or not user.active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Usuário inválido")
    return user


def require_permission(permission: str):
    async def dependency(
        user: User = Depends(current_user),
        session: AsyncSession = Depends(get_session),
    ) -> User:
        grants = await user_permissions(session, user.id)
        if not has_permission(grants, permission):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Permissão negada")
        return user

    return dependency


async def audit(
    session: AsyncSession,
    action: str,
    user: User | None = None,
    resource: str | None = None,
    status_value: str = "ok",
    metadata: dict[str, Any] | None = None,
) -> None:
    session.add(
        AuditLog(
            actor_user_id=user.id if user else None,
            action=action,
            resource=resource,
            status=status_value,
            metadata_json=metadata or {},
        )
    )
    await session.commit()


async def ensure_roles_and_permissions(session: AsyncSession) -> None:
    for code in sorted(set(PERMISSIONS + ["*", "reports.*"])):
        if not await session.get(Permission, code):
            session.add(Permission(code=code, description=code))

    for role_id, label in ROLE_LABELS.items():
        if not await session.get(Role, role_id):
            session.add(Role(id=role_id, name=label, description=label))
    await session.flush()

    existing = {
        (row.role_id, row.permission_code) for row in (await session.execute(select(RolePermission))).scalars().all()
    }
    for role_id, permissions in ROLE_PERMISSIONS.items():
        for permission in permissions:
            if (role_id, permission) not in existing:
                session.add(RolePermission(role_id=role_id, permission_code=permission))
    await session.commit()


async def create_owner(session: AsyncSession, email: str, password: str, name: str = "Owner") -> User:
    await ensure_roles_and_permissions(session)
    normalized_email = email.strip().lower()
    user = (await session.execute(select(User).where(User.email == normalized_email))).scalar_one_or_none()
    if user:
        return user
    user = User(email=normalized_email, name=name.strip() or "Owner", password_hash=hash_password(password))
    session.add(user)
    await session.flush()
    session.add(UserRole(user_id=user.id, role_id="owner"))
    await session.commit()
    await session.refresh(user)
    return user


async def bootstrap_from_env(session: AsyncSession) -> None:
    if not settings.auth_bootstrap_email or not settings.auth_bootstrap_password:
        return
    count = await session.scalar(select(func.count(User.id)))
    if count:
        return
    await create_owner(
        session,
        settings.auth_bootstrap_email,
        settings.auth_bootstrap_password,
        settings.auth_bootstrap_name,
    )


async def issue_refresh_token(session: AsyncSession, user: User) -> str:
    raw = secrets.token_urlsafe(48)
    session.add(
        RefreshToken(
            user_id=user.id,
            token_hash=token_hash(raw),
            expires_at=now_utc() + timedelta(days=settings.auth_refresh_token_days),
        )
    )
    await session.commit()
    return raw


async def consume_refresh_token(session: AsyncSession, refresh_token: str) -> User:
    row = (
        await session.execute(
            select(RefreshToken).where(RefreshToken.token_hash == token_hash(refresh_token)).with_for_update()
        )
    ).scalar_one_or_none()
    if not row or row.revoked_at or _as_utc(row.expires_at) < now_utc():
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token inválido")
    user = await session.get(User, row.user_id)
    if not user or not user.active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Usuário inválido")
    row.revoked_at = now_utc()
    await session.commit()
    return user


async def revoke_refresh_token(session: AsyncSession, refresh_token: str) -> None:
    row = (
        await session.execute(select(RefreshToken).where(RefreshToken.token_hash == token_hash(refresh_token)))
    ).scalar_one_or_none()
    if row and not row.revoked_at:
        row.revoked_at = now_utc()
        await session.commit()


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",", 1)[0].strip()
    return request.client.host if request.client else "unknown"
