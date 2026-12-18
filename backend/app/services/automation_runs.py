"""Ledger idempotente e sanitizado de ferramentas operacionais."""

from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AutomationExecution
from app.services import operational_tools


class IdempotencyConflict(RuntimeError):
    """A mesma chave foi reutilizada para outra requisição."""


class ExecutionInProgress(RuntimeError):
    """A execução com a chave informada ainda não terminou."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def request_fingerprint(
    tool_id: str,
    params: dict,
    *,
    confirmed: bool,
    agent_id: str | None,
) -> tuple[str, dict]:
    metadata = operational_tools.audit_metadata(tool_id, params)
    canonical = json.dumps(
        {
            "tool_id": tool_id,
            "agent_id": agent_id,
            "confirmed": confirmed,
            "metadata": metadata,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest(), metadata


def _safe_evidence(evidence: dict) -> dict:
    """Manté evidência operacional sem persistir tela ou texto capturado."""
    safe: dict = {}
    for key in (
        "url",
        "title",
        "status",
        "pid",
        "app_name",
        "launch_method",
        "assertion",
        "filename",
        "format",
        "path",
        "cloud_code_installed",
    ):
        value = evidence.get(key)
        if isinstance(value, (str, int, float, bool)) or value is None:
            if key in evidence:
                safe[key] = value
    for key in ("text", "description", "image_base64", "screenshot_base64"):
        if evidence.get(key) is not None:
            safe[f"{key}_chars"] = len(str(evidence[key]))
    if isinstance(evidence.get("windows"), list):
        safe["windows_count"] = len(evidence["windows"])
    return safe


def safe_response(response: dict, *, execution_id: str, replayed: bool = False) -> dict:
    return {
        "ok": bool(response.get("ok")),
        "tool_id": str(response.get("tool_id") or ""),
        "status": str(response.get("status") or "error"),
        "evidence": _safe_evidence(response.get("evidence") or {}),
        "reason": response.get("reason"),
        "execution_id": execution_id,
        "replayed": replayed,
    }


def replay_response(execution: AutomationExecution) -> dict:
    payload = dict(execution.result_json or {})
    payload.update(
        {
            "ok": bool(payload.get("ok")),
            "tool_id": execution.tool_id,
            "status": payload.get("status")
            if payload.get("status") in {"approved", "requires_confirmation", "blocked", "error"}
            else "error",
            "evidence": payload.get("evidence") or {},
            "reason": payload.get("reason"),
            "execution_id": execution.id,
            "replayed": True,
        }
    )
    return payload


async def begin(
    session: AsyncSession,
    *,
    user_id: str,
    tool_id: str,
    params: dict,
    confirmed: bool,
    agent_id: str | None,
    idempotency_key: str | None,
) -> tuple[AutomationExecution, bool]:
    fingerprint, metadata = request_fingerprint(tool_id, params, confirmed=confirmed, agent_id=agent_id)
    normalized_key = idempotency_key.strip() if idempotency_key else None
    if normalized_key:
        existing = (
            await session.execute(
                select(AutomationExecution).where(
                    AutomationExecution.user_id == user_id,
                    AutomationExecution.idempotency_key == normalized_key,
                )
            )
        ).scalar_one_or_none()
        if existing:
            if existing.request_fingerprint != fingerprint:
                raise IdempotencyConflict("A chave de idempotência já foi usada em outra operação.")
            if existing.status == "running":
                raise ExecutionInProgress("A execução ainda está em andamento.")
            return existing, True

    execution = AutomationExecution(
        user_id=user_id,
        agent_id=agent_id,
        idempotency_key=normalized_key,
        request_fingerprint=fingerprint,
        tool_id=tool_id,
        status="running",
        params_metadata_json=metadata,
    )
    session.add(execution)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        if not normalized_key:
            raise
        existing = (
            await session.execute(
                select(AutomationExecution).where(
                    AutomationExecution.user_id == user_id,
                    AutomationExecution.idempotency_key == normalized_key,
                )
            )
        ).scalar_one()
        if existing.request_fingerprint != fingerprint:
            raise IdempotencyConflict("A chave de idempotência já foi usada em outra operação.") from None
        if existing.status == "running":
            raise ExecutionInProgress("A execução ainda está em andamento.") from None
        return existing, True
    await session.refresh(execution)
    return execution, False


async def finish(
    session: AsyncSession,
    execution: AutomationExecution,
    response: dict,
    *,
    status: str,
    started_perf: float,
    error_type: str | None = None,
) -> dict:
    persisted = safe_response(response, execution_id=execution.id)
    execution.status = status
    execution.result_json = persisted
    execution.error_type = error_type
    execution.finished_at = _now()
    execution.duration_ms = int((time.perf_counter() - started_perf) * 1000)
    await session.commit()
    return persisted


async def mark_interrupted(session: AsyncSession) -> int:
    now = _now()
    result = await session.execute(
        update(AutomationExecution)
        .where(AutomationExecution.status == "running")
        .values(
            status="interrupted",
            error_type="ProcessRestarted",
            finished_at=now,
            result_json={
                "ok": False,
                "status": "error",
                "evidence": {},
                "reason": "Execução interrompida por reinício; confirme o estado antes de tentar novamente.",
            },
        )
    )
    await session.commit()
    return int(result.rowcount or 0)
