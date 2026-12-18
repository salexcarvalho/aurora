"""Automação de navegador: sessão persistente, ações com evidência, falhas
específicas. Usa driver fake (sem Playwright/SO real) — padrão para CI."""

import pytest

from app.services import browser_automation as ba


# ---------------------------------------------------------------------------
# Driver fake com a mesma superfície usada do Playwright
# ---------------------------------------------------------------------------
class FakeKeyboard:
    def __init__(self):
        self.pressed: list[str] = []

    async def press(self, key):
        self.pressed.append(key)


class FakeHandle:
    def __init__(self, element):
        self.element = element

    async def fill(self, text, timeout=None):
        self.element["value"] = self.element.get("force_value", text)

    async def input_value(self):
        return self.element["value"]

    async def click(self, timeout=None):
        if not self.element.get("clickable", True):
            raise TimeoutError("element not clickable")
        self.element["clicked"] = True


class FakeLocator:
    def __init__(self, matches):
        self.matches = matches

    async def count(self):
        return len(self.matches)

    @property
    def first(self):
        element = self.matches[0] if self.matches else {"value": "", "clickable": False}
        return FakeHandle(element)


class FakePage:
    def __init__(self, fields=None):
        self.url = "about:blank"
        self._title = ""
        self.closed = False
        self.fields = fields if fields is not None else [{"selector": "input[name=q]", "value": ""}]
        self.texts: list[dict] = []
        self.keyboard = FakeKeyboard()

    async def title(self):
        return self._title

    async def goto(self, url, timeout=None, wait_until=None):
        self.url = url
        self._title = f"Página {url}"

    def locator(self, selector):
        return FakeLocator([f for f in self.fields if f.get("selector") == selector])

    def get_by_text(self, text):
        return FakeLocator([t for t in self.texts if text in t.get("text", "")])

    def get_by_placeholder(self, text):
        return FakeLocator([f for f in self.fields if f.get("placeholder") == text])

    def get_by_label(self, text):
        return FakeLocator([])

    async def wait_for_load_state(self, *args, **kwargs):
        return None

    async def go_back(self, timeout=None):
        self.url = "https://anterior.example"

    async def reload(self, timeout=None):
        return None

    async def close(self):
        self.closed = True

    def is_closed(self):
        return self.closed


class FakeContext:
    def __init__(self):
        self.pages: list[FakePage] = []

    async def new_page(self):
        page = FakePage()
        self.pages.append(page)
        return page


class FakeBrowser:
    def __init__(self):
        self.contexts_created: list[FakeContext] = []
        self.closed = False

    async def new_context(self):
        ctx = FakeContext()
        self.contexts_created.append(ctx)
        return ctx

    async def close(self):
        self.closed = True


class FakePW:
    async def stop(self):
        return None


@pytest.fixture
def fake_launcher(monkeypatch):
    monkeypatch.setenv("BROWSER_AUTOMATION_ENABLED", "true")
    launches = {"count": 0, "browsers": []}

    async def launcher():
        launches["count"] += 1
        browser = FakeBrowser()
        launches["browsers"].append(browser)
        return FakePW(), browser

    monkeypatch.setattr(ba, "_launcher", launcher)
    return launches


# ---------------------------------------------------------------------------
# Sessão e sequência de comandos
# ---------------------------------------------------------------------------
async def test_sequence_reuses_same_session(fake_launcher):
    sid = "sess-sequencia-1"
    opened = await ba.act(sid, "open")
    assert opened["url"] == "about:blank"

    nav = await ba.act(sid, "navigate", url="google.com")
    assert nav["url"] == "https://google.com"
    assert nav["title"]  # evidência real (título da página)

    result = await ba.act(sid, "search", text="previsão do tempo")
    assert result["typed_chars"] == len("previsão do tempo")

    # toda a sequência usou UM navegador — sessão persistente, não recriada
    assert fake_launcher["count"] == 1
    await ba.act(sid, "close_session")


async def test_search_navigates_types_and_submits(fake_launcher):
    sid = "sess-pesquisa-1"
    await ba.act(sid, "open")
    result = await ba.act(sid, "search", text="restaurantes próximos")

    session = await ba.manager.get(sid)
    page = session.page
    # digitou exatamente o texto no campo de busca e enviou
    field = next(f for f in page.fields if f["selector"] == "input[name=q]")
    assert field["value"] == "restaurantes próximos"
    assert "Enter" in page.keyboard.pressed
    assert "google" in result["url"]
    await ba.act(sid, "close_session")


async def test_new_window_and_new_tab(fake_launcher):
    sid = "sess-janelas-1"
    await ba.act(sid, "open")
    await ba.act(sid, "new_window")
    await ba.act(sid, "new_tab")

    browser = fake_launcher["browsers"][0]
    # nova janela = novo contexto; nova aba = nova página no último contexto
    assert len(browser.contexts_created) == 2
    assert len(browser.contexts_created[-1].pages) == 2
    await ba.act(sid, "close_session")


async def test_close_tab_returns_to_previous(fake_launcher):
    sid = "sess-fechar-aba"
    await ba.act(sid, "open")
    await ba.act(sid, "navigate", url="https://primeira.example")
    await ba.act(sid, "new_tab")
    await ba.act(sid, "close_tab")
    state = await ba.act(sid, "read")
    assert state["url"] == "https://primeira.example"
    await ba.act(sid, "close_session")


async def test_sessions_are_isolated(fake_launcher):
    await ba.act("conversa-a", "open")
    await ba.act("conversa-b", "open")
    await ba.act("conversa-a", "navigate", url="https://a.example")
    state_b = await ba.act("conversa-b", "read")
    assert state_b["url"] == "about:blank"  # sessão B não viu navegação da A
    assert fake_launcher["count"] == 2
    await ba.act("conversa-a", "close_session")
    await ba.act("conversa-b", "close_session")


# ---------------------------------------------------------------------------
# Validação e falhas específicas
# ---------------------------------------------------------------------------
async def test_feature_flag_blocks_actions_when_disabled(monkeypatch):
    monkeypatch.delenv("BROWSER_AUTOMATION_ENABLED", raising=False)
    await ba.manager.discard("sess-flag-off")

    with pytest.raises(ba.BrowserAutomationUnavailable, match="desativada"):
        await ba.act("sess-flag-off", "navigate", url="https://x.example")


async def test_action_without_open_session_fails_clearly(fake_launcher):
    with pytest.raises(ba.BrowserAutomationError, match="abrir o navegador primeiro"):
        await ba.act("sess-sem-abrir", "navigate", url="https://x.example")


async def test_navigate_blocks_non_http_schemes(fake_launcher):
    sid = "sess-url-invalida"
    await ba.act(sid, "open")
    with pytest.raises(ba.BrowserAutomationError, match="http/https"):
        await ba.act(sid, "navigate", url="javascript:alert(1)")
    await ba.act(sid, "close_session")


async def test_type_validates_field_received_text(fake_launcher):
    sid = "sess-digitar-validado"
    await ba.act(sid, "open")
    session = await ba.manager.get(sid)
    # campo sabotado: aceita fill mas guarda outro valor → não pode confirmar
    session.page.fields = [{"selector": "input[name=q]", "value": "", "force_value": "outro texto"}]
    with pytest.raises(ba.BrowserAutomationError, match="não recebeu o texto"):
        await ba.act(sid, "type", text="relatório mensal")
    await ba.act(sid, "close_session")


async def test_type_without_any_field_reports_limitation(fake_launcher):
    sid = "sess-sem-campo"
    await ba.act(sid, "open")
    session = await ba.manager.get(sid)
    session.page.fields = []
    with pytest.raises(ba.BrowserAutomationError, match="campo de texto seguro"):
        await ba.act(sid, "type", text="qualquer coisa")
    await ba.act(sid, "close_session")


async def test_type_success_returns_evidence(fake_launcher):
    sid = "sess-digitar-ok"
    await ba.act(sid, "open")
    result = await ba.act(sid, "type", text="relatório mensal")
    assert result["typed_chars"] == len("relatório mensal")
    session = await ba.manager.get(sid)
    assert session.page.fields[0]["value"] == "relatório mensal"
    await ba.act(sid, "close_session")


async def test_click_element_not_found(fake_launcher):
    sid = "sess-clique-inexistente"
    await ba.act(sid, "open")
    with pytest.raises(ba.BrowserAutomationError, match="Botão Fantasma"):
        await ba.act(sid, "click", target="Botão Fantasma")
    await ba.act(sid, "close_session")


async def test_click_visible_element(fake_launcher):
    sid = "sess-clique-ok"
    await ba.act(sid, "open")
    session = await ba.manager.get(sid)
    element = {"text": "Primeiro resultado", "clickable": True}
    session.page.texts = [element]
    await ba.act(sid, "click", target="Primeiro resultado")
    assert element.get("clicked") is True
    await ba.act(sid, "close_session")


async def test_back_and_unsupported_action(fake_launcher):
    sid = "sess-voltar"
    await ba.act(sid, "open")
    await ba.act(sid, "navigate", url="https://x.example")
    state = await ba.act(sid, "back")
    assert state["url"] == "https://anterior.example"
    with pytest.raises(ba.BrowserAutomationError, match="não suportada"):
        await ba.act(sid, "dancar")
    await ba.act(sid, "close_session")


# ---------------------------------------------------------------------------
# Endpoint /automations/browser/act
# ---------------------------------------------------------------------------
async def test_act_endpoint_success_with_evidence(client, fake_launcher):
    r = await client.post(
        "/api/automations/browser/act",
        json={"session_id": "conversa-http-1", "action": "open"},
    )
    assert r.status_code == 200
    assert r.json()["ok"] is True

    r = await client.post(
        "/api/automations/browser/act",
        json={"session_id": "conversa-http-1", "action": "navigate", "url": "google.com"},
    )
    body = r.json()
    assert body["ok"] is True
    assert body["url"] == "https://google.com"
    await client.post(
        "/api/automations/browser/act",
        json={"session_id": "conversa-http-1", "action": "close_session"},
    )


async def test_act_endpoint_failure_is_specific_not_generic(client, fake_launcher):
    r = await client.post(
        "/api/automations/browser/act",
        json={"session_id": "conversa-http-2", "action": "click", "target": "x"},
    )
    body = r.json()
    assert body["ok"] is False
    assert "abrir o navegador primeiro" in body["detail"]
    # jamais resposta genérica de tarefas
    assert "tarefa" not in body["detail"].lower()


async def test_act_endpoint_unavailable_returns_actionable_503(client, monkeypatch):
    async def unavailable_launcher():
        raise ba.BrowserAutomationUnavailable("instale o extra 'automation'")

    monkeypatch.setattr(ba, "_launcher", unavailable_launcher)
    r = await client.post(
        "/api/automations/browser/act",
        json={"session_id": "conversa-http-3", "action": "open"},
    )
    assert r.status_code == 503
    assert "automation" in r.json()["detail"]
    await ba.manager.discard("conversa-http-3")


async def test_act_endpoint_audit_never_stores_typed_text(client, session_factory, fake_launcher):
    from sqlalchemy import select

    from app.models import AuditLog

    sid = "conversa-http-4"
    await client.post("/api/automations/browser/act", json={"session_id": sid, "action": "open"})
    secret = "minha senha super secreta"
    r = await client.post(
        "/api/automations/browser/act",
        json={"session_id": sid, "action": "type", "text": secret},
    )
    assert r.json()["ok"] is True

    async with session_factory() as s:
        logs = (await s.execute(select(AuditLog))).scalars().all()
    act_logs = [log for log in logs if log.action == "automations.browser.act"]
    assert act_logs
    for log in act_logs:
        assert secret not in str(log.metadata_json)
        assert secret not in (log.resource or "")
    # tamanho registrado para diagnóstico
    assert any(log.metadata_json.get("text_chars") == len(secret) for log in act_logs)
    await client.post("/api/automations/browser/act", json={"session_id": sid, "action": "close_session"})
