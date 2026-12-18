"""Automação de navegador com sessão persistente por conversa.

Camada estruturada (Playwright) — sem coordenadas fixas. A sessão fica viva
entre comandos: abrir → nova janela/aba → navegar → digitar → clicar → validar.
Cada ação devolve EVIDÊNCIA (url/título/valor do campo); sucesso nunca é
presumido. Playwright é dependência opcional (extra "automation"): sem ela,
as ações falham com BrowserAutomationUnavailable e mensagem acionável — os
fluxos existentes (abrir aba/protocolo) continuam como fallback no frontend.

Segurança: apenas http/https; texto digitado nunca é logado (só o tamanho);
uma sessão por conversa (session_id), com lock para evitar corrida.
"""

from __future__ import annotations

import asyncio
import logging
import os
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_MS = 8_000
DEFAULT_SEARCH_URL = os.environ.get("AUTOMATION_SEARCH_URL", "https://www.google.com")

# Campos de busca/texto mais comuns, em ordem de preferência (estrutural, não
# por coordenadas). ":focus" primeiro: respeita o campo ativo do usuário.
FIELD_SELECTORS = [
    "*:focus",
    "textarea[name=q]",
    "input[name=q]",
    "input[type=search]",
    "input[type=text]",
    "textarea",
]


class BrowserAutomationError(RuntimeError):
    """Falha de ação com motivo específico (elemento não achado, timeout…)."""


class BrowserAutomationUnavailable(BrowserAutomationError):
    """Automação indisponível no ambiente (sem Playwright/navegador)."""


def automation_enabled() -> bool:
    return os.environ.get("BROWSER_AUTOMATION_ENABLED", "false").lower() == "true"


def ensure_automation_enabled() -> None:
    if not automation_enabled():
        raise BrowserAutomationUnavailable(
            "Automação de navegador controlada está desativada. Defina "
            "BROWSER_AUTOMATION_ENABLED=true e instale o extra 'automation'."
        )


def validate_web_url(url: str) -> str:
    """Normaliza e valida URL http/https. Lança erro para esquemas proibidos."""
    cleaned = (url or "").strip()
    if cleaned and not urlparse(cleaned).scheme:
        cleaned = f"https://{cleaned}"
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise BrowserAutomationError("Apenas URLs http/https são permitidas.")
    return cleaned


async def _launch_playwright() -> Any:
    """Inicia o Chromium via Playwright. Import lazy: dependência opcional."""
    ensure_automation_enabled()
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise BrowserAutomationUnavailable(
            "Automação de navegador indisponível: instale o extra 'automation' "
            "(pip install -e '.[automation]' e 'playwright install chromium') "
            "no ambiente do backend."
        ) from exc
    headless = os.environ.get("BROWSER_AUTOMATION_HEADLESS", "false").lower() == "true"
    pw = await async_playwright().start()
    try:
        browser = await pw.chromium.launch(headless=headless)
    except Exception as exc:  # noqa: BLE001
        await pw.stop()
        raise BrowserAutomationUnavailable(
            f"Não consegui iniciar o navegador de automação: {type(exc).__name__}."
        ) from exc
    return pw, browser


# Injetável em testes (fake driver) — única fonte de criação de navegador.
_launcher = _launch_playwright


@dataclass
class BrowserSession:
    """Estado de UMA sessão de automação (por conversa)."""

    pw: Any = None
    browser: Any = None
    contexts: list = field(default_factory=list)
    page: Any = None  # aba ativa
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    @property
    def open(self) -> bool:
        return self.page is not None

    async def ensure_open(self) -> None:
        if not self.open:
            raise BrowserAutomationError("Nenhuma sessão de navegador aberta. Peça para abrir o navegador primeiro.")

    async def start(self) -> None:
        if self.open:
            return
        self.pw, self.browser = await _launcher()
        context = await self.browser.new_context()
        self.contexts.append(context)
        self.page = await context.new_page()

    async def new_window(self) -> None:
        await self.ensure_open()
        context = await self.browser.new_context()
        self.contexts.append(context)
        self.page = await context.new_page()

    async def new_tab(self) -> None:
        await self.ensure_open()
        self.page = await self.contexts[-1].new_page()

    async def close_tab(self) -> None:
        await self.ensure_open()
        await self.page.close()
        remaining = [p for ctx in self.contexts for p in ctx.pages if not p.is_closed()]
        self.page = remaining[-1] if remaining else None

    async def close(self) -> None:
        if self.browser:
            await self.browser.close()
        if self.pw:
            await self.pw.stop()
        self.pw = self.browser = self.page = None
        self.contexts = []

    async def state(self) -> dict:
        await self.ensure_open()
        return {"url": self.page.url, "title": await self.page.title()}

    async def navigate(self, url: str) -> dict:
        await self.ensure_open()
        target = validate_web_url(url)
        await self.page.goto(target, timeout=DEFAULT_TIMEOUT_MS, wait_until="domcontentloaded")
        return await self.state()

    async def _find_field(self, target: str | None):
        """Localiza o campo de texto alvo de forma estrutural, com validação."""
        if target:
            for locator in (
                self.page.get_by_placeholder(target),
                self.page.get_by_label(target),
            ):
                if await locator.count() > 0:
                    return locator.first
            raise BrowserAutomationError(f"Não encontrei o campo '{target}' na página atual.")
        for selector in FIELD_SELECTORS:
            locator = self.page.locator(selector)
            if await locator.count() > 0:
                return locator.first
        raise BrowserAutomationError("Não encontrei um campo de texto seguro para digitar nesta página.")

    async def type_text(self, text: str, target: str | None = None) -> dict:
        """Digita e VALIDA que o campo recebeu o texto antes de confirmar."""
        await self.ensure_open()
        if not text:
            raise BrowserAutomationError("Nenhum texto informado para digitar.")
        locator = await self._find_field(target)
        await locator.fill(text, timeout=DEFAULT_TIMEOUT_MS)
        typed = await locator.input_value()
        if typed != text:
            raise BrowserAutomationError("O campo não recebeu o texto esperado — nada foi confirmado.")
        state = await self.state()
        return {**state, "typed_chars": len(text)}

    async def click(self, target: str) -> dict:
        await self.ensure_open()
        if not target:
            raise BrowserAutomationError("Nenhum alvo informado para clicar.")
        locator = self.page.get_by_text(target).first
        try:
            await locator.click(timeout=DEFAULT_TIMEOUT_MS)
        except Exception as exc:  # noqa: BLE001 — timeout/eleme. não encontrado
            raise BrowserAutomationError(f"Não consegui encontrar ou clicar em '{target}'.") from exc
        return await self.state()

    async def press(self, key: str) -> dict:
        await self.ensure_open()
        await self.page.keyboard.press(key)
        return await self.state()

    async def search(self, query: str) -> dict:
        """Busca completa: navega ao buscador, digita e envia, com validação."""
        if not query:
            raise BrowserAutomationError("Nenhum termo de pesquisa informado.")
        await self.ensure_open()
        host = urlparse(self.page.url or "").netloc
        if "google" not in host:
            await self.navigate(DEFAULT_SEARCH_URL)
        result = await self.type_text(query)
        await self.page.keyboard.press("Enter")
        await self.page.wait_for_load_state("domcontentloaded", timeout=DEFAULT_TIMEOUT_MS)
        state = await self.state()
        return {**state, "typed_chars": result["typed_chars"]}

    async def back(self) -> dict:
        await self.ensure_open()
        await self.page.go_back(timeout=DEFAULT_TIMEOUT_MS)
        return await self.state()

    async def reload(self) -> dict:
        await self.ensure_open()
        await self.page.reload(timeout=DEFAULT_TIMEOUT_MS)
        return await self.state()


class BrowserSessionManager:
    """Sessões isoladas por conversa (session_id) — sem mistura de contexto."""

    def __init__(self) -> None:
        self._sessions: dict[str, BrowserSession] = {}
        self._lock = asyncio.Lock()

    async def get(self, session_id: str) -> BrowserSession:
        async with self._lock:
            if session_id not in self._sessions:
                self._sessions[session_id] = BrowserSession()
            return self._sessions[session_id]

    async def discard(self, session_id: str) -> None:
        async with self._lock:
            session = self._sessions.pop(session_id, None)
        if session and session.open:
            await session.close()


manager = BrowserSessionManager()


async def act(
    session_id: str,
    action: str,
    *,
    url: str | None = None,
    text: str | None = None,
    target: str | None = None,
) -> dict:
    """Executa UMA ação na sessão da conversa e devolve evidência real.

    Lança BrowserAutomationError com motivo específico em falha — o chamador
    nunca deve converter isso em resposta genérica.
    """
    if action != "close_session":
        ensure_automation_enabled()
    session = await manager.get(session_id)
    async with session.lock:  # comandos consecutivos sem corrida
        if action == "open":
            await session.start()
            return (
                await session.state()
                if session.page.url != "about:blank"
                else {
                    "url": session.page.url,
                    "title": "",
                }
            )
        if action == "close_session":
            await manager.discard(session_id)
            return {"url": None, "title": None}

        handlers = {
            "new_window": session.new_window,
            "new_tab": session.new_tab,
            "close_tab": session.close_tab,
            "back": session.back,
            "reload": session.reload,
            "read": session.state,
        }
        if action in handlers:
            result = await handlers[action]()
            return result if isinstance(result, dict) else await session.state()
        if action == "navigate":
            return await session.navigate(url or "")
        if action == "type":
            return await session.type_text(text or "", target)
        if action == "click":
            return await session.click(target or "")
        if action == "press":
            return await session.press(text or "Enter")
        if action == "search":
            return await session.search(text or "")
        raise BrowserAutomationError(f"Ação de navegador não suportada: {action}.")
