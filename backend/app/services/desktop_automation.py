"""Ferramentas seguras de desktop.

Esta camada não controla mouse/teclado do SO. Ela fornece inventário leve de
janelas quando explicitamente habilitado e leitura visual/OCR a partir de uma
captura enviada pelo frontend, já autorizada pelo usuário via browser/SO.
"""

from __future__ import annotations

import asyncio
import base64
import os

from app.services import llm

MAX_SCREEN_IMAGE_B64_CHARS = 8_000_000


class DesktopAutomationError(RuntimeError):
    """Falha operacional específica da camada desktop."""


class DesktopAutomationUnavailable(DesktopAutomationError):
    """Desktop automation indisponível ou desabilitada."""


def desktop_enabled() -> bool:
    return os.environ.get("DESKTOP_AUTOMATION_ENABLED", "false").lower() == "true"


def ensure_desktop_enabled() -> None:
    if not desktop_enabled():
        raise DesktopAutomationUnavailable(
            "Automação desktop nativa está desativada. Defina "
            "DESKTOP_AUTOMATION_ENABLED=true em um ambiente gráfico confiável."
        )


def validate_image(image_base64: str) -> None:
    if len(image_base64) > MAX_SCREEN_IMAGE_B64_CHARS:
        raise DesktopAutomationError("Captura de tela grande demais.")
    try:
        base64.b64decode(image_base64[:100], validate=True)
    except (ValueError, TypeError) as exc:
        raise DesktopAutomationError("Imagem inválida (base64 malformado).") from exc


async def list_windows() -> list[dict]:
    """Lista janelas via wmctrl, somente quando a flag desktop estiver ativa."""
    ensure_desktop_enabled()
    try:
        proc = await asyncio.create_subprocess_exec(
            "wmctrl",
            "-lx",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError as exc:
        raise DesktopAutomationUnavailable(
            "Não encontrei 'wmctrl'. Instale wmctrl ou use captura de tela pelo frontend."
        ) from exc
    stdout, stderr = await proc.communicate()
    if proc.returncode != 0:
        detail = stderr.decode("utf-8", errors="ignore").strip() or "wmctrl falhou"
        raise DesktopAutomationError(detail)

    windows: list[dict] = []
    for line in stdout.decode("utf-8", errors="ignore").splitlines():
        parts = line.split(maxsplit=4)
        if len(parts) < 5:
            continue
        windows.append(
            {
                "window_id": parts[0],
                "desktop": parts[1],
                "class": parts[2],
                "host": parts[3],
                "title": parts[4],
            }
        )
    return windows


async def describe_screen(
    *,
    system: str,
    image_base64: str,
    media_type: str,
    question: str | None = None,
) -> str:
    validate_image(image_base64)
    if not llm.llm_enabled():
        raise DesktopAutomationUnavailable(
            "Leitura de tela indisponível: configure um provedor de LLM com suporte a visão."
        )
    prompt = question or "Descreva o que está visível nesta tela e destaque o contexto operacional."
    return await llm.describe_image(
        system=system,
        prompt=prompt,
        image_base64=image_base64,
        media_type=media_type,
    )


async def ocr_screen(
    *,
    system: str,
    image_base64: str,
    media_type: str,
) -> str:
    validate_image(image_base64)
    if not llm.llm_enabled():
        raise DesktopAutomationUnavailable("OCR visual indisponível: configure um provedor de LLM com suporte a visão.")
    return await llm.describe_image(
        system=system,
        prompt=(
            "Extraia apenas o texto visível da tela. Não transcreva senhas, tokens, "
            "chaves, cookies ou dados sensíveis; substitua por [sensível]."
        ),
        image_base64=image_base64,
        media_type=media_type,
        max_tokens=900,
    )
