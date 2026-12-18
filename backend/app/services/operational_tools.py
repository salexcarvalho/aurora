"""Camada única de ferramentas operacionais do Aurora."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from app.models import Agent
from app.services import (
    approval_token,
    branding,
    browser_automation,
    desktop_automation,
    desktop_host,
    performance,
)


class ToolError(RuntimeError):
    """Falha operacional específica."""


class ToolUnavailable(ToolError):
    """Ferramenta indisponível no ambiente."""


@dataclass(frozen=True)
class ToolSpec:
    id: str
    domain: str
    capability: str
    risk: str = "read"
    confirmation: str = "none"
    enabled: bool = True


TOOL_SPECS: dict[str, ToolSpec] = {
    "browser.open": ToolSpec("browser.open", "browser", "abrir navegador", "state", "none"),
    "browser.navigate": ToolSpec("browser.navigate", "browser", "navegar", "external", "external_url"),
    "browser.search": ToolSpec("browser.search", "browser", "pesquisar", "state", "none"),
    "browser.fill": ToolSpec("browser.fill", "browser", "preencher formulários", "write", "sensitive_action"),
    "browser.click": ToolSpec("browser.click", "browser", "clicar em elemento", "write", "dangerous_target"),
    "browser.press": ToolSpec("browser.press", "browser", "pressionar tecla", "write", "dangerous_key"),
    "browser.read": ToolSpec("browser.read", "browser", "ler estado da página", "read", "none"),
    "browser.test_smoke": ToolSpec("browser.test_smoke", "browser", "executar teste simples", "read", "none"),
    "desktop.read_screen": ToolSpec("desktop.read_screen", "desktop", "ler tela", "privacy", "screen_capture"),
    "desktop.ocr": ToolSpec("desktop.ocr", "desktop", "OCR visual", "privacy", "screen_capture"),
    "desktop.visual_context": ToolSpec(
        "desktop.visual_context", "desktop", "capturar contexto visual", "privacy", "screen_capture"
    ),
    "desktop.list_windows": ToolSpec(
        "desktop.list_windows", "desktop", "identificar janelas", "privacy", "desktop_access"
    ),
    "desktop.mouse": ToolSpec("desktop.mouse", "desktop", "ações de mouse", "write", "unsupported", False),
    "desktop.keyboard": ToolSpec("desktop.keyboard", "desktop", "ações de teclado", "write", "unsupported", False),
    # Controle nativo do host (desktop_host.py) — gated por DESKTOP_HOST_CONTROL_ENABLED.
    "desktop.open_app": ToolSpec("desktop.open_app", "desktop", "abrir aplicação nativa", "state", "app_launch"),
    "desktop.host_capabilities": ToolSpec(
        "desktop.host_capabilities", "desktop", "diagnosticar integrações do host", "read", "none"
    ),
    "desktop.screenshot": ToolSpec(
        "desktop.screenshot", "desktop", "capturar tela + OCR local", "privacy", "screen_capture"
    ),
    "desktop.read_text": ToolSpec(
        "desktop.read_text", "desktop", "ler texto da tela (OCR)", "privacy", "screen_capture"
    ),
    "desktop.launch_agent": ToolSpec(
        "desktop.launch_agent", "desktop", "abrir agente de código (claude/codex) em terminal", "state", "app_launch"
    ),
    "code.run_headless": ToolSpec(
        "code.run_headless",
        "code",
        "executar agente de código sem janela em projeto autorizado",
        # `write`: o agente escreve arquivos no repositório sem revisão visual.
        # `code_execution`: confirmação própria, com mensagem que diz o que
        # realmente vai acontecer (o texto de `sensitive_action` fala de
        # formulário e enganaria quem for confirmar por voz).
        "write",
        "code_execution",
    ),
    "desktop.list_projects": ToolSpec(
        "desktop.list_projects", "desktop", "descobrir projetos autorizados", "read", "none"
    ),
    "desktop.open_claude_workspace": ToolSpec(
        "desktop.open_claude_workspace", "desktop", "abrir Claude Code em projeto autorizado", "state", "app_launch"
    ),
    "export.document": ToolSpec("export.document", "export", "gerar documento (txt/pdf/xlsx)", "write", "none"),
    "export.list": ToolSpec("export.list", "export", "listar documentos exportados", "read", "none"),
}

DANGEROUS_TARGET_TERMS = {
    "apagar",
    "delete",
    "deletar",
    "excluir",
    "pagar",
    "pay",
    "purchase",
    "remove",
    "remover",
    "submit",
    "comprar",
    "confirmar",
    "salvar",
}

DANGEROUS_KEYS = {"Enter", "NumpadEnter"}


def catalog() -> list[dict]:
    return [
        {
            "id": spec.id,
            "domain": spec.domain,
            "capability": spec.capability,
            "risk": spec.risk,
            "confirmation": spec.confirmation,
            "enabled": spec.enabled,
        }
        for spec in TOOL_SPECS.values()
    ]


def normalize_url(url: str) -> str:
    cleaned = (url or "").strip()
    if cleaned and not urlparse(cleaned).scheme:
        cleaned = f"https://{cleaned}"
    return cleaned


def is_local_url(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.hostname in {"localhost", "127.0.0.1"}


def _dangerous_target(value: str | None) -> bool:
    normalized = (value or "").lower()
    return any(term in normalized for term in DANGEROUS_TARGET_TERMS)


def permission_check(tool_id: str, params: dict, *, confirmed: bool = False) -> dict:
    spec = TOOL_SPECS.get(tool_id)
    if not spec:
        return {"allowed": False, "status": "blocked", "reason": f"Ferramenta desconhecida: {tool_id}."}
    if not spec.enabled:
        return {"allowed": False, "status": "blocked", "reason": f"Ferramenta não habilitada: {tool_id}."}

    if tool_id == "browser.navigate":
        url = normalize_url(str(params.get("url") or ""))
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            return {"allowed": False, "status": "blocked", "reason": "Apenas URLs http/https são permitidas."}
        if not confirmed and not is_local_url(url):
            return {
                "allowed": False,
                "status": "requires_confirmation",
                "reason": "Confirme a navegação para URL externa.",
                "url": url,
            }
    if tool_id == "browser.click" and _dangerous_target(params.get("target")) and not confirmed:
        return {
            "allowed": False,
            "status": "requires_confirmation",
            "reason": "Clique potencialmente destrutivo exige confirmação explícita.",
        }
    if tool_id == "browser.press" and params.get("key", params.get("text")) in DANGEROUS_KEYS and not confirmed:
        return {
            "allowed": False,
            "status": "requires_confirmation",
            "reason": "Enviar formulário com Enter exige confirmação explícita.",
        }
    confirmation_reasons = {
        "screen_capture": "Acesso visual ao desktop exige confirmação explícita.",
        "desktop_access": "Acesso ao desktop exige confirmação explícita.",
        "app_launch": "Abrir aplicação ou agente nativo exige confirmação explícita.",
        "sensitive_action": "Preencher dados exige confirmação explícita.",
        "code_execution": (
            "Executar um agente de código escreve arquivos no repositório sem "
            "revisão visual e exige confirmação explícita."
        ),
    }
    if spec.confirmation in confirmation_reasons and not confirmed:
        return {
            "allowed": False,
            "status": "requires_confirmation",
            "reason": confirmation_reasons[spec.confirmation],
        }
    return {"allowed": True, "status": "approved"}


def screen_system_prompt(agent: Agent | None) -> str:
    persona = (
        agent.system_prompt
        if agent and agent.system_prompt
        else f"Você é {branding.active_profile().orchestrator_name}, assistente pessoal do usuário."
    )
    return (
        f"{persona}\n\n"
        "Tarefa atual: interpretar contexto visual autorizado pelo usuário, em português. "
        "Não invente conteúdo que não esteja visível. NÃO transcreva senhas, tokens, "
        "chaves, cookies ou dados sensíveis que apareçam na tela."
    )


async def execute(tool_id: str, params: dict[str, Any], *, confirmed: bool = False, agent: Agent | None = None) -> dict:
    start = time.perf_counter()
    check = permission_check(tool_id, params, confirmed=confirmed)
    if not check["allowed"]:
        performance.record_tool(
            tool_id=tool_id,
            duration_ms=int((time.perf_counter() - start) * 1000),
            status=check["status"],
        )
        return {"ok": False, "tool_id": tool_id, **check}

    # A partir daqui o usuário confirmou (quando a ferramenta exige): só dentro
    # deste escopo o desktop_host emite a aprovação assinada para o host agent.
    with approval_token.user_confirmed(tool_id):
        return await _run_tool(tool_id, params, check, start, agent)


async def _run_tool(tool_id: str, params: dict[str, Any], check: dict, start: float, agent: Agent | None) -> dict:
    try:
        if tool_id == "browser.open":
            evidence = await browser_automation.act(str(params["session_id"]), "open")
        elif tool_id == "browser.navigate":
            evidence = await browser_automation.act(
                str(params["session_id"]), "navigate", url=check.get("url") or params.get("url")
            )
        elif tool_id == "browser.search":
            evidence = await browser_automation.act(
                str(params["session_id"]), "search", text=str(params.get("query") or params.get("text") or "")
            )
        elif tool_id == "browser.fill":
            evidence = await browser_automation.act(
                str(params["session_id"]),
                "type",
                text=str(params.get("text") or ""),
                target=params.get("target"),
            )
        elif tool_id == "browser.click":
            evidence = await browser_automation.act(
                str(params["session_id"]), "click", target=str(params.get("target") or "")
            )
        elif tool_id == "browser.press":
            evidence = await browser_automation.act(
                str(params["session_id"]), "press", text=str(params.get("key") or params.get("text") or "Enter")
            )
        elif tool_id == "browser.read":
            evidence = await browser_automation.act(str(params["session_id"]), "read")
        elif tool_id == "browser.test_smoke":
            session_id = str(params["session_id"])
            url = params.get("url")
            if url:
                evidence = await browser_automation.act(session_id, "navigate", url=normalize_url(str(url)))
            else:
                evidence = await browser_automation.act(session_id, "read")
            evidence = {**evidence, "assertion": "page_loaded"}
        elif tool_id in {"desktop.read_screen", "desktop.visual_context"}:
            text = await desktop_automation.describe_screen(
                system=screen_system_prompt(agent),
                image_base64=str(params.get("image_base64") or ""),
                media_type=str(params.get("media_type") or "image/jpeg"),
                question=params.get("question"),
            )
            evidence = {"description": text.strip()}
        elif tool_id == "desktop.ocr":
            text = await desktop_automation.ocr_screen(
                system=screen_system_prompt(agent),
                image_base64=str(params.get("image_base64") or ""),
                media_type=str(params.get("media_type") or "image/jpeg"),
            )
            evidence = {"text": text.strip()}
        elif tool_id == "desktop.list_windows":
            evidence = {"windows": await desktop_automation.list_windows()}
        elif tool_id == "desktop.open_app":
            options: dict[str, Any] = {}
            if params.get("cwd"):
                options["cwd"] = str(params["cwd"])
            if "prefer_wsl" in params:
                options["prefer_wsl"] = bool(params["prefer_wsl"])
            evidence = await desktop_host.open_application(str(params.get("name_or_path") or ""), **options)
        elif tool_id == "desktop.host_capabilities":
            evidence = await desktop_host.host_capabilities()
        elif tool_id == "desktop.screenshot":
            evidence = await desktop_host.take_screenshot_and_read(params.get("region"))
        elif tool_id == "desktop.read_text":
            evidence = await desktop_host.read_screen_text()
        elif tool_id == "desktop.launch_agent":
            evidence = await desktop_host.launch_agent_terminal(
                prompt=str(params.get("prompt") or ""),
                cwd=str(params.get("cwd") or ""),
                agent=str(params.get("agent") or "claude"),
                model=params.get("model"),
            )
        elif tool_id == "code.run_headless":
            evidence = await desktop_host.run_agent_headless_in_project(
                str(params.get("project_id") or ""),
                prompt=str(params.get("prompt") or ""),
                agent=str(params.get("agent") or "claude"),
                model=params.get("model"),
                profile=params.get("profile"),
            )
        elif tool_id == "desktop.list_projects":
            evidence = await desktop_host.list_local_projects()
        elif tool_id == "desktop.open_claude_workspace":
            evidence = await desktop_host.open_project_in_claude(str(params.get("project_id") or ""))
        elif tool_id == "export.document":
            evidence = await desktop_host.export_document(
                content=params.get("content"),
                filename=str(params.get("filename") or "export"),
                format=str(params.get("format") or "txt"),
                data=params.get("data"),
            )
        elif tool_id == "export.list":
            evidence = await desktop_host.list_exports()
        else:
            raise ToolError(f"Ferramenta não implementada: {tool_id}.")
    except browser_automation.BrowserAutomationUnavailable as exc:
        performance.record_tool(
            tool_id=tool_id,
            duration_ms=int((time.perf_counter() - start) * 1000),
            status="unavailable",
        )
        raise ToolUnavailable(str(exc)) from exc
    except (desktop_automation.DesktopAutomationUnavailable, desktop_host.DesktopHostUnavailable) as exc:
        performance.record_tool(
            tool_id=tool_id,
            duration_ms=int((time.perf_counter() - start) * 1000),
            status="unavailable",
        )
        raise ToolUnavailable(str(exc)) from exc
    except (
        browser_automation.BrowserAutomationError,
        desktop_automation.DesktopAutomationError,
        desktop_host.DesktopHostError,
    ) as exc:
        performance.record_tool(
            tool_id=tool_id,
            duration_ms=int((time.perf_counter() - start) * 1000),
            status="error",
        )
        raise ToolError(str(exc)) from exc

    performance.record_tool(
        tool_id=tool_id,
        duration_ms=int((time.perf_counter() - start) * 1000),
        status="ok",
    )
    return {"ok": True, "tool_id": tool_id, "status": "approved", "evidence": evidence}


def audit_metadata(tool_id: str, params: dict, result: dict | None = None) -> dict:
    metadata = {"tool_id": tool_id}
    for key in (
        "session_id",
        "action",
        "target",
        "url",
        "query",
        "media_type",
        "name_or_path",
        "filename",
        "format",
        "project_id",
    ):
        if key in params and params[key] is not None:
            metadata[key] = params[key]
    if params.get("text"):
        metadata["text_chars"] = len(str(params["text"]))
    if params.get("image_base64"):
        metadata["image_b64_chars"] = len(str(params["image_base64"]))
    # Conteúdo de export e texto OCR nunca vão para auditoria — só tamanhos.
    if params.get("content"):
        metadata["content_chars"] = len(str(params["content"]))
    if isinstance(params.get("data"), list):
        metadata["data_rows"] = len(params["data"])
    if result and result.get("status"):
        metadata["tool_status"] = result["status"]
    return metadata
