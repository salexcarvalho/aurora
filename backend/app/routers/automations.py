from __future__ import annotations

import base64
import logging
import time
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import Agent, AutomationExecution, User
from app.schemas import (
    AutomationExecutionOut,
    AutomationResponse,
    BrowserActRequest,
    BrowserActResponse,
    ExportDocumentRequest,
    OpenAppRequest,
    OpenNativeAppRequest,
    OpenUrlRequest,
    OperationalToolOut,
    ScreenCaptureReadRequest,
    ScreenDescribeRequest,
    ScreenDescribeResponse,
    ToolExecuteRequest,
    ToolExecuteResponse,
)
from app.services import (
    auth,
    automation_runs,
    branding,
    browser_automation,
    desktop_automation,
    llm,
    operational_tools,
    performance,
)

router = APIRouter(prefix="/automations", tags=["automations"])

logger = logging.getLogger(__name__)

# Apps suportados — lançados pelo navegador do usuário via protocolo/URL.
# Sem caminhos absolutos nem execução de shell no servidor.
APP_REGISTRY: dict[str, dict[str, str]] = {
    "vscode": {"label": "VS Code", "target": "vscode://", "kind": "protocol"},
    "browser": {"label": "Navegador", "target": "https://www.google.com", "kind": "url"},
}

# Limite de upload da captura de tela (~6 MB de imagem ≈ 8 MB em base64).
MAX_SCREEN_IMAGE_B64_CHARS = 8_000_000

ACTION_OPEN_URL = "browser.open_url"
ACTION_OPEN_APP = "apps.open"
ACTION_SCREEN_DESCRIBE = "screen.describe"
ACTION_BROWSER_ACT = "browser.act"
PERM_AUTOMATIONS = "automations.*"


async def _audit(
    session: AsyncSession,
    action: str,
    user: User,
    status_value: str,
    metadata: dict | None = None,
    resource: str | None = None,
) -> None:
    await auth.audit(
        session,
        f"automations.{action}",
        user,
        resource=resource,
        status_value=status_value,
        metadata=metadata,
    )


def _normalize_url(url: str) -> str:
    cleaned = url.strip()
    if not cleaned:
        return cleaned
    parsed = urlparse(cleaned)
    if not parsed.scheme:
        cleaned = f"https://{cleaned}"
    return cleaned


@router.post("/browser/open-url", response_model=AutomationResponse)
async def open_url(
    body: OpenUrlRequest,
    user: User = Depends(auth.require_permission(PERM_AUTOMATIONS)),
    session: AsyncSession = Depends(get_session),
):
    url = _normalize_url(body.url)
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        await auth.audit(
            session,
            f"automations.{ACTION_OPEN_URL}",
            user,
            status_value="blocked",
            metadata={"url": body.url, "reason": "invalid_scheme"},
        )
        return AutomationResponse(
            action_id=ACTION_OPEN_URL,
            status="blocked",
            reason="Apenas URLs http/https são permitidas.",
        )

    if not body.confirmed and parsed.netloc not in {"localhost", "127.0.0.1"}:
        return AutomationResponse(
            action_id=ACTION_OPEN_URL,
            status="requires_confirmation",
            url=url,
            reason="Confirme a abertura de URL externa.",
        )

    await auth.audit(
        session,
        f"automations.{ACTION_OPEN_URL}",
        user,
        resource=url,
        status_value="ok",
    )
    return AutomationResponse(action_id=ACTION_OPEN_URL, status="approved", url=url)


@router.post("/apps/open", response_model=AutomationResponse)
async def open_app(
    body: OpenAppRequest,
    user: User = Depends(auth.require_permission(PERM_AUTOMATIONS)),
    session: AsyncSession = Depends(get_session),
):
    """Resolve o alvo de lançamento de um app suportado (protocolo/URL).

    O lançamento acontece no navegador do usuário (handler de protocolo do SO),
    nunca via shell no servidor — o backend só valida, audita e devolve o alvo.
    """
    app_id = body.app_id.strip().lower()
    entry = APP_REGISTRY.get(app_id)
    if not entry:
        await auth.audit(
            session,
            f"automations.{ACTION_OPEN_APP}",
            user,
            status_value="blocked",
            metadata={"app_id": app_id, "reason": "unknown_app"},
        )
        return AutomationResponse(
            action_id=ACTION_OPEN_APP,
            status="blocked",
            reason=(f"Aplicativo não suportado: {app_id}. Suportados: {', '.join(sorted(APP_REGISTRY))}."),
        )

    await auth.audit(
        session,
        f"automations.{ACTION_OPEN_APP}",
        user,
        resource=app_id,
        status_value="ok",
    )
    return AutomationResponse(action_id=ACTION_OPEN_APP, status="approved", url=entry["target"])


@router.post("/browser/act", response_model=BrowserActResponse)
async def browser_act(
    body: BrowserActRequest,
    user: User = Depends(auth.require_permission(PERM_AUTOMATIONS)),
    session: AsyncSession = Depends(get_session),
):
    """Executa uma ação na sessão de automação do navegador da conversa.

    Sucesso só com evidência (url/título reais). Texto digitado NUNCA vai para
    log/auditoria — apenas o tamanho. Falha vira erro específico, nunca
    resposta genérica.
    """
    try:
        evidence = await browser_automation.act(
            body.session_id,
            body.action,
            url=body.url,
            text=body.text,
            target=body.target,
        )
    except browser_automation.BrowserAutomationUnavailable as exc:
        await _audit(session, ACTION_BROWSER_ACT, user, "blocked", {"action": body.action, "reason": "unavailable"})
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except browser_automation.BrowserAutomationError as exc:
        await _audit(session, ACTION_BROWSER_ACT, user, "error", {"action": body.action, "reason": type(exc).__name__})
        return BrowserActResponse(ok=False, action=body.action, detail=str(exc))

    # nunca o conteúdo digitado em auditoria — apenas o tamanho
    meta = {"action": body.action, **({"text_chars": len(body.text)} if body.text else {})}
    await _audit(session, ACTION_BROWSER_ACT, user, "ok", meta, resource=evidence.get("url"))
    return BrowserActResponse(
        ok=True,
        action=body.action,
        url=evidence.get("url"),
        title=evidence.get("title"),
    )


@router.get("/tools/status", response_model=list[OperationalToolOut])
async def tools_status(
    user: User = Depends(auth.require_permission(PERM_AUTOMATIONS)),
):
    """Catálogo único de capacidades operacionais disponíveis ao Aurora."""
    return operational_tools.catalog()


@router.post("/tools/execute", response_model=ToolExecuteResponse)
async def tools_execute(
    body: ToolExecuteRequest,
    user: User = Depends(auth.require_permission(PERM_AUTOMATIONS)),
    session: AsyncSession = Depends(get_session),
):
    """Executa uma ferramenta operacional via política única de permissão."""
    started = time.perf_counter()
    try:
        execution, replayed = await automation_runs.begin(
            session,
            user_id=user.id,
            tool_id=body.tool_id,
            params=body.params,
            confirmed=body.confirmed,
            agent_id=body.agent_id,
            idempotency_key=body.idempotency_key,
        )
    except (automation_runs.IdempotencyConflict, automation_runs.ExecutionInProgress) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if replayed:
        return ToolExecuteResponse.model_validate(automation_runs.replay_response(execution))

    agent = await session.get(Agent, body.agent_id) if body.agent_id else None
    try:
        result = await operational_tools.execute(
            body.tool_id,
            body.params,
            confirmed=body.confirmed,
            agent=agent,
        )
    except operational_tools.ToolUnavailable as exc:
        await _audit(
            session,
            "tools.execute",
            user,
            "blocked",
            operational_tools.audit_metadata(body.tool_id, body.params),
        )
        await performance.flush_to_db(session)
        await session.commit()
        await automation_runs.finish(
            session,
            execution,
            {
                "ok": False,
                "tool_id": body.tool_id,
                "status": "error",
                "evidence": {},
                "reason": str(exc),
            },
            status="error",
            started_perf=started,
            error_type=type(exc).__name__,
        )
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except operational_tools.ToolError as exc:
        await _audit(
            session,
            "tools.execute",
            user,
            "error",
            operational_tools.audit_metadata(body.tool_id, body.params),
        )
        await performance.flush_to_db(session)
        await session.commit()
        response = {
            "ok": False,
            "tool_id": body.tool_id,
            "status": "error",
            "evidence": {},
            "reason": str(exc),
        }
        await automation_runs.finish(
            session,
            execution,
            response,
            status="error",
            started_perf=started,
            error_type=type(exc).__name__,
        )
        return ToolExecuteResponse(**response, execution_id=execution.id, replayed=False)

    audit_status = "ok" if result.get("ok") else result.get("status", "blocked")
    resource = None
    evidence = result.get("evidence") or {}
    if isinstance(evidence, dict):
        resource = evidence.get("url")
    await _audit(
        session,
        "tools.execute",
        user,
        audit_status,
        operational_tools.audit_metadata(body.tool_id, body.params, result),
        resource=resource,
    )
    await performance.flush_to_db(session)
    await session.commit()
    response = {
        "ok": bool(result.get("ok")),
        "tool_id": body.tool_id,
        "status": result.get("status", "approved" if result.get("ok") else "blocked"),
        "evidence": evidence,
        "reason": result.get("reason"),
    }
    await automation_runs.finish(
        session,
        execution,
        response,
        status=response["status"],
        started_perf=started,
    )
    return ToolExecuteResponse(**response, execution_id=execution.id, replayed=False)


@router.get("/executions", response_model=list[AutomationExecutionOut])
async def list_executions(
    limit: int = 50,
    user: User = Depends(auth.require_permission(PERM_AUTOMATIONS)),
    session: AsyncSession = Depends(get_session),
):
    safe_limit = max(1, min(limit, 100))
    return list(
        (
            await session.execute(
                select(AutomationExecution)
                .where(AutomationExecution.user_id == user.id)
                .order_by(AutomationExecution.started_at.desc())
                .limit(safe_limit)
            )
        ).scalars()
    )


@router.get("/executions/{execution_id}", response_model=AutomationExecutionOut)
async def get_execution(
    execution_id: str,
    user: User = Depends(auth.require_permission(PERM_AUTOMATIONS)),
    session: AsyncSession = Depends(get_session),
):
    execution = (
        await session.execute(
            select(AutomationExecution).where(
                AutomationExecution.id == execution_id,
                AutomationExecution.user_id == user.id,
            )
        )
    ).scalar_one_or_none()
    if not execution:
        raise HTTPException(status_code=404, detail="Execução não encontrada")
    return execution


async def _run_operational_tool(
    session: AsyncSession,
    user: User,
    *,
    action: str,
    tool_id: str,
    params: dict,
    confirmed: bool,
    agent_id: str | None = None,
) -> ToolExecuteResponse:
    """Executa uma ferramenta operacional com audit + flush, padrão único."""
    agent = await session.get(Agent, agent_id) if agent_id else None
    try:
        result = await operational_tools.execute(tool_id, params, confirmed=confirmed, agent=agent)
    except operational_tools.ToolUnavailable as exc:
        await _audit(session, action, user, "blocked", operational_tools.audit_metadata(tool_id, params))
        await performance.flush_to_db(session)
        await session.commit()
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except operational_tools.ToolError as exc:
        await _audit(session, action, user, "error", operational_tools.audit_metadata(tool_id, params))
        await performance.flush_to_db(session)
        await session.commit()
        return ToolExecuteResponse(ok=False, tool_id=tool_id, status="error", reason=str(exc))

    audit_status = "ok" if result.get("ok") else result.get("status", "blocked")
    await _audit(session, action, user, audit_status, operational_tools.audit_metadata(tool_id, params, result))
    await performance.flush_to_db(session)
    await session.commit()
    return ToolExecuteResponse(
        ok=bool(result.get("ok")),
        tool_id=tool_id,
        status=result.get("status", "approved" if result.get("ok") else "blocked"),
        evidence=result.get("evidence") or {},
        reason=result.get("reason"),
    )


@router.post("/apps/open-native", response_model=ToolExecuteResponse)
async def open_native_app(
    body: OpenNativeAppRequest,
    user: User = Depends(auth.require_permission(PERM_AUTOMATIONS)),
    session: AsyncSession = Depends(get_session),
):
    """Abre aplicação nativa no host (Linux ou Windows via WSL2).

    Requer DESKTOP_HOST_CONTROL_ENABLED=true e confirmação explícita.
    """
    return await _run_operational_tool(
        session,
        user,
        action="apps.open_native",
        tool_id="desktop.open_app",
        params={
            "name_or_path": body.name_or_path,
            "cwd": body.cwd,
            "prefer_wsl": body.prefer_wsl,
        },
        confirmed=body.confirmed,
        agent_id=body.agent_id,
    )


@router.post("/screen/capture-read", response_model=ToolExecuteResponse)
async def screen_capture_read(
    body: ScreenCaptureReadRequest,
    user: User = Depends(auth.require_permission(PERM_AUTOMATIONS)),
    session: AsyncSession = Depends(get_session),
):
    """Captura tela do host + OCR local (pytesseract). Texto nunca é logado."""
    params = {"region": body.region.model_dump() if body.region else None}
    return await _run_operational_tool(
        session,
        user,
        action="screen.capture_read",
        tool_id="desktop.screenshot",
        params=params,
        confirmed=body.confirmed,
        agent_id=body.agent_id,
    )


@router.get("/screen/read-text", response_model=ToolExecuteResponse)
async def screen_read_text(
    confirmed: bool = False,
    user: User = Depends(auth.require_permission(PERM_AUTOMATIONS)),
    session: AsyncSession = Depends(get_session),
):
    """Versão leve: só texto OCR da tela, sem base64 — p/ loops de verificação."""
    return await _run_operational_tool(
        session,
        user,
        action="screen.read_text",
        tool_id="desktop.read_text",
        params={},
        confirmed=confirmed,
    )


@router.post("/exports", response_model=ToolExecuteResponse)
async def create_export(
    body: ExportDocumentRequest,
    user: User = Depends(auth.require_permission(PERM_AUTOMATIONS)),
    session: AsyncSession = Depends(get_session),
):
    """Gera documento exportável (txt/pdf/xlsx) em storage/exports."""
    return await _run_operational_tool(
        session,
        user,
        action="exports.create",
        tool_id="export.document",
        params={
            "content": body.content,
            "filename": body.filename,
            "format": body.format,
            "data": body.data,
        },
        confirmed=True,
    )


@router.get("/exports", response_model=ToolExecuteResponse)
async def list_exports(
    user: User = Depends(auth.require_permission(PERM_AUTOMATIONS)),
    session: AsyncSession = Depends(get_session),
):
    """Lista documentos exportados com paths local e Windows (\\\\wsl$)."""
    return await _run_operational_tool(
        session,
        user,
        action="exports.list",
        tool_id="export.list",
        params={},
        confirmed=True,
    )


@router.post("/screen/ocr", response_model=ToolExecuteResponse)
async def screen_ocr(
    body: ScreenDescribeRequest,
    user: User = Depends(auth.require_permission(PERM_AUTOMATIONS)),
    session: AsyncSession = Depends(get_session),
):
    """OCR visual seguro a partir de captura enviada pelo frontend."""
    agent = await session.get(Agent, body.agent_id) if body.agent_id else None
    params = {
        "image_base64": body.image_base64,
        "media_type": body.media_type,
    }
    try:
        result = await operational_tools.execute(
            "desktop.ocr",
            params,
            confirmed=True,
            agent=agent,
        )
    except operational_tools.ToolUnavailable as exc:
        await _audit(
            session,
            "screen.ocr",
            user,
            "blocked",
            operational_tools.audit_metadata("desktop.ocr", params),
        )
        await performance.flush_to_db(session)
        await session.commit()
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except operational_tools.ToolError as exc:
        await _audit(
            session,
            "screen.ocr",
            user,
            "error",
            operational_tools.audit_metadata("desktop.ocr", params),
        )
        await performance.flush_to_db(session)
        await session.commit()
        return ToolExecuteResponse(ok=False, tool_id="desktop.ocr", status="error", reason=str(exc))

    await _audit(
        session,
        "screen.ocr",
        user,
        "ok",
        operational_tools.audit_metadata("desktop.ocr", params, result),
    )
    await performance.flush_to_db(session)
    await session.commit()
    return ToolExecuteResponse(ok=True, tool_id="desktop.ocr", status="approved", evidence=result["evidence"])


@router.get("/desktop/windows", response_model=ToolExecuteResponse)
async def desktop_windows(
    confirmed: bool = False,
    user: User = Depends(auth.require_permission(PERM_AUTOMATIONS)),
    session: AsyncSession = Depends(get_session),
):
    """Identifica janelas do desktop quando desktop automation está habilitado."""
    try:
        result = await operational_tools.execute("desktop.list_windows", {}, confirmed=confirmed)
    except operational_tools.ToolUnavailable as exc:
        await _audit(session, "desktop.windows", user, "blocked", {"tool_id": "desktop.list_windows"})
        await performance.flush_to_db(session)
        await session.commit()
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except operational_tools.ToolError as exc:
        await _audit(session, "desktop.windows", user, "error", {"tool_id": "desktop.list_windows"})
        await performance.flush_to_db(session)
        await session.commit()
        return ToolExecuteResponse(ok=False, tool_id="desktop.list_windows", status="error", reason=str(exc))

    await _audit(session, "desktop.windows", user, "ok" if result.get("ok") else result.get("status", "blocked"))
    await performance.flush_to_db(session)
    await session.commit()
    return ToolExecuteResponse(
        ok=bool(result.get("ok")),
        tool_id="desktop.list_windows",
        status=result.get("status", "approved" if result.get("ok") else "blocked"),
        evidence=result.get("evidence") or {},
        reason=result.get("reason"),
    )


@router.post("/screen/describe", response_model=ScreenDescribeResponse)
async def describe_screen(
    body: ScreenDescribeRequest,
    user: User = Depends(auth.require_permission(PERM_AUTOMATIONS)),
    session: AsyncSession = Depends(get_session),
):
    """Lê/interpreta uma captura de tela enviada pelo frontend.

    A captura é feita no navegador (getDisplayMedia, com permissão do SO/usuário).
    O conteúdo da imagem nunca é persistido nem registrado em logs — o audit
    guarda apenas o agente e o tamanho do payload.
    """
    if len(body.image_base64) > MAX_SCREEN_IMAGE_B64_CHARS:
        raise HTTPException(status_code=413, detail="Captura de tela grande demais.")
    try:
        base64.b64decode(body.image_base64[:100], validate=True)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=422, detail="Imagem inválida (base64 malformado).") from exc

    agent_id = (body.agent_id or "aurora").strip() or "aurora"
    agent = await session.get(Agent, agent_id)
    persona = (
        agent.system_prompt
        if agent and agent.system_prompt
        else f"Você é {branding.active_profile().orchestrator_name}, assistente pessoal do usuário."
    )
    system = (
        f"{persona}\n\n"
        "Tarefa atual: descrever a tela capturada do usuário de forma útil e objetiva, "
        "em português. Não invente conteúdo que não esteja visível. "
        "NÃO transcreva senhas, tokens, chaves ou dados sensíveis que apareçam na tela."
    )
    prompt = body.question or "Descreva o que está visível nesta tela e o que é mais relevante."

    if not llm.llm_enabled():
        await auth.audit(
            session,
            f"automations.{ACTION_SCREEN_DESCRIBE}",
            user,
            status_value="blocked",
            metadata={"agent_id": agent_id, "reason": "llm_disabled"},
        )
        raise HTTPException(
            status_code=503,
            detail="Leitura de tela indisponível: configure um provedor de LLM com suporte a visão.",
        )

    try:
        description = await desktop_automation.describe_screen(
            system=system,
            question=prompt,
            image_base64=body.image_base64,
            media_type=body.media_type,
        )
    except llm.LLMUnavailable as exc:
        # Loga apenas o erro técnico — nunca o conteúdo da imagem.
        logger.warning("screen.describe falhou para agent=%s: %s", agent_id, exc)
        await auth.audit(
            session,
            f"automations.{ACTION_SCREEN_DESCRIBE}",
            user,
            status_value="error",
            metadata={"agent_id": agent_id, "reason": "llm_error"},
        )
        await performance.flush_to_db(session)
        await session.commit()
        raise HTTPException(
            status_code=503,
            detail="Não consegui analisar a tela agora (LLM indisponível ou sem suporte a visão).",
        ) from exc

    await auth.audit(
        session,
        f"automations.{ACTION_SCREEN_DESCRIBE}",
        user,
        status_value="ok",
        metadata={"agent_id": agent_id, "image_b64_chars": len(body.image_base64)},
    )
    await performance.flush_to_db(session)
    await session.commit()
    return ScreenDescribeResponse(description=description.strip(), agent_id=agent_id)
