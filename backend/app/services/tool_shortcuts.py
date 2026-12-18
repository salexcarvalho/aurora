"""Catálogo pessoal de atalhos sem comandos arbitrários ou segredos."""

from __future__ import annotations

import re
import unicodedata
from urllib.parse import parse_qsl, urlparse

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models import UserToolShortcut
from app.services import approval_token, desktop_host

ALLOWED_APPLICATIONS = {"vscode": "vscode"}
SENSITIVE_QUERY_KEYS = {
    "access_token",
    "api_key",
    "apikey",
    "auth",
    "authorization",
    "key",
    "password",
    "secret",
    "token",
}


class ToolShortcutError(RuntimeError):
    pass


class ToolShortcutConflict(ToolShortcutError):
    pass


def normalize_name(value: str) -> str:
    normalized = unicodedata.normalize("NFD", value.strip().lower())
    normalized = "".join(char for char in normalized if unicodedata.category(char) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9._ -]+", " ", normalized)).strip()


def validate_target(kind: str, value: str) -> tuple[str, str]:
    target = value.strip()
    if kind == "application":
        normalized = normalize_name(target).replace(" ", "-")
        aliases = {"vs-code": "vscode", "visual-studio-code": "vscode", **ALLOWED_APPLICATIONS}
        app_id = aliases.get(normalized)
        if not app_id:
            raise ToolShortcutError("Aplicativo não permitido. Nesta versão, use apenas VS Code.")
        return app_id, "state"
    if kind != "url":
        raise ToolShortcutError("Tipo de ferramenta inválido.")
    parsed = urlparse(target if urlparse(target).scheme else f"https://{target}")
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ToolShortcutError("A ferramenta URL precisa usar http ou https.")
    if parsed.username or parsed.password:
        raise ToolShortcutError("URLs com credenciais embutidas não são permitidas.")
    if any(key.lower() in SENSITIVE_QUERY_KEYS for key, _ in parse_qsl(parsed.query)):
        raise ToolShortcutError("Remova tokens, chaves ou senhas da URL.")
    return parsed.geturl(), "external"


async def list_for_user(session, user_id: str) -> list[UserToolShortcut]:
    return list(
        (
            await session.execute(
                select(UserToolShortcut).where(UserToolShortcut.user_id == user_id).order_by(UserToolShortcut.name)
            )
        ).scalars()
    )


async def create(session, *, user_id: str, name: str, kind: str, target: str):
    normalized_name = normalize_name(name)
    if len(normalized_name) < 2:
        raise ToolShortcutError("Nome da ferramenta inválido.")
    safe_target, risk = validate_target(kind, target)
    item = UserToolShortcut(
        user_id=user_id,
        name=name.strip(),
        normalized_name=normalized_name,
        kind=kind,
        target=safe_target,
        permission_code="automations.*",
        risk=risk,
    )
    session.add(item)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ToolShortcutConflict("Já existe uma ferramenta com esse nome.") from exc
    await session.refresh(item)
    return item


async def update(session, item: UserToolShortcut, *, name: str | None, target: str | None):
    if name is not None:
        normalized_name = normalize_name(name)
        if len(normalized_name) < 2:
            raise ToolShortcutError("Nome da ferramenta inválido.")
        item.name = name.strip()
        item.normalized_name = normalized_name
    if target is not None:
        item.target, item.risk = validate_target(item.kind, target)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ToolShortcutConflict("Já existe uma ferramenta com esse nome.") from exc
    await session.refresh(item)
    return item


async def execute(item: UserToolShortcut, *, confirmed: bool) -> dict:
    tool_id = f"shortcut.{item.id}"
    if not confirmed:
        return {
            "ok": False,
            "tool_id": tool_id,
            "status": "requires_confirmation",
            "reason": "Confirme a abertura da ferramenta pessoal.",
        }
    if item.kind == "url":
        return {
            "ok": True,
            "tool_id": tool_id,
            "status": "approved",
            "evidence": {"url": item.target, "launch_method": "browser"},
        }
    try:
        # Só chegamos aqui com `confirmed=True`: a aprovação assinada pode ser emitida.
        with approval_token.user_confirmed(tool_id):
            evidence = await desktop_host.open_application(item.target, prefer_wsl=True)
    except desktop_host.DesktopHostUnavailable as exc:
        raise ToolShortcutError(str(exc)) from exc
    except desktop_host.DesktopHostError as exc:
        raise ToolShortcutError(str(exc)) from exc
    return {
        "ok": True,
        "tool_id": tool_id,
        "status": "approved",
        "evidence": evidence,
    }
