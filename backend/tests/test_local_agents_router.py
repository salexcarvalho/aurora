"""Router `/api/local-agents` (RBAC, 503 com a flag desligada, resolver, decisão) e ferramenta `agente_local`."""

from __future__ import annotations

import pytest

from app.config import get_settings
from app.host_local import models, registry
from app.models import AuditLog
from app.services import approval_token, aurora_tools, desktop_host, local_agent_resolver, local_agents
from app.services.aurora_tools import Risk, ToolContext

ROUTES = (
    ("GET", "/api/local-agents", None),
    ("POST", "/api/local-agents/resolve", {"text": "abre o chrome"}),
    ("GET", "/api/local-agents/pending", None),
    ("POST", "/api/local-agents/pending/x/decision", {"approve": True}),
)


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("DESKTOP_HOST_AGENT_URL", "http://host-agent.test")
    monkeypatch.setenv("HOST_AGENT_APPROVAL_SECRET", "approval-secret-" + "z" * 32)
    monkeypatch.setenv("DESKTOP_HOST_AGENT_TOKEN", "static-token-123")
    monkeypatch.setattr(get_settings(), "local_agent_approval_grace_seconds", 0.0)
    monkeypatch.setattr(get_settings(), "local_agent_speech_chars_per_second", 1e9)
    registry.reset_cache()
    approval_token.reset_replay_cache()


@pytest.fixture
def local_on(monkeypatch):
    monkeypatch.setenv("LOCAL_AGENTS_ENABLED", "true")
    for flag in ("SYSTEM", "CHROME", "VSCODE", "TEAMS"):
        monkeypatch.setenv(f"LOCAL_AGENT_{flag}_ENABLED", "true")


@pytest.fixture
def host(monkeypatch):
    calls: list[tuple] = []

    async def fake(agent, verb, params, *, approved=False, timeout=10.0):
        calls.append((agent, verb, dict(params), approved))
        evidence = {"app": "spotify", "closed": True} if verb == "app.close" else {"pid": 7}
        return models.LocalActionResult(
            agent=agent, verb=verb, risk="R2" if approved else "R0", status="ok", evidence=evidence, speech="Feito."
        ).model_dump()

    monkeypatch.setattr(desktop_host, "local_action", fake)
    return calls


# --- AC13: padrão desligado ---------------------------------------------------------------------------------


@pytest.mark.parametrize(("method", "path", "body"), ROUTES)
async def test_every_route_is_503_with_actionable_reason_by_default(client, method, path, body):
    response = await client.request(method, path, json=body)
    assert response.status_code == 503
    assert "LOCAL_AGENTS_ENABLED" in response.json()["detail"]


async def test_tool_is_actionable_error_when_disabled(session_factory):
    async with session_factory() as session:
        ctx = ToolContext(session=session, actor_id=None, channel="voz")
        result = await aurora_tools.execute(
            ctx, "agente_local", {"agent": "chrome", "verb": "app.open"}, max_risk=Risk.R1, allow_gated=True
        )
    assert result["ok"] is False and "LOCAL_AGENTS_ENABLED" in result["error"]


@pytest.mark.parametrize(("method", "path", "body"), ROUTES)
async def test_routes_require_authentication(client, method, path, body):
    response = await client.request(method, path, json=body, headers={"Authorization": ""})
    assert response.status_code in {401, 403}


# --- fluxo HTTP ---------------------------------------------------------------------------------------------


async def test_resolve_r0_executes_and_returns_typed_result(client, local_on, host):
    response = await client.post("/api/local-agents/resolve", json={"text": "abre o Chrome"})
    body = response.json()
    assert response.status_code == 200 and body["handled"] is True and body["pending"] is None
    assert body["result"]["status"] == "ok" and body["result"]["agent"] == "chrome"
    assert host == [("chrome", "app.open", {}, False)]


async def test_resolve_ignores_speech_that_is_not_an_app_command(client, local_on, host):
    body = (await client.post("/api/local-agents/resolve", json={"text": "como está minha agenda?"})).json()
    assert body["handled"] is False and body["result"] is None and host == []


async def test_resolve_rejects_unknown_fields_and_empty_text(client, local_on):
    assert (await client.post("/api/local-agents/resolve", json={"text": ""})).status_code == 422
    assert (await client.post("/api/local-agents/resolve", json={"text": "x", "extra": 1})).status_code == 422


async def test_r2_flow_over_http_pending_then_yes_then_executed(client, local_on, host):
    body = (await client.post("/api/local-agents/resolve", json={"text": "fecha o spotify"})).json()
    pending = body["pending"]
    assert body["result"]["status"] == "needs_approval" and pending["preview"] == "Fechar o aplicativo spotify"
    assert pending["speech"].endswith("Posso executar?") and host == []
    listed = (await client.get("/api/local-agents/pending")).json()["pending"]
    assert listed["id"] == pending["id"]
    decision = (
        await client.post(
            f"/api/local-agents/pending/{pending['id']}/decision", json={"approve": True, "spoken": "sim"}
        )
    ).json()
    assert decision["state"] == "executed" and decision["result"]["status"] == "ok"
    assert host == [("system", "app.close", {"app": "spotify"}, True)]
    assert (await client.get("/api/local-agents/pending")).json()["pending"] is None


async def test_denied_pending_never_executes_over_http(client, local_on, host):
    pending = (await client.post("/api/local-agents/resolve", json={"text": "fecha o spotify"})).json()["pending"]
    decision = (
        await client.post(
            f"/api/local-agents/pending/{pending['id']}/decision", json={"approve": False, "spoken": "não"}
        )
    ).json()
    assert decision["state"] == "denied" and decision["result"] is None and host == []


async def test_decision_for_unknown_pending_is_404(client, local_on, host):
    response = await client.post("/api/local-agents/pending/nao-existe/decision", json={"approve": True})
    assert response.status_code == 404


async def test_other_users_cannot_decide_my_pending(client, viewer_client, local_on, host):
    pending = (await client.post("/api/local-agents/resolve", json={"text": "fecha o spotify"})).json()["pending"]
    response = await viewer_client.post(f"/api/local-agents/pending/{pending['id']}/decision", json={"approve": True})
    assert response.status_code in {403, 404} and host == []


async def test_catalog_lists_agents_with_host_availability(client, local_on, monkeypatch):
    async def catalog():
        return {"agents": [{"id": "chrome", "availability": "available", "reason": None}]}

    monkeypatch.setattr(desktop_host, "local_agents_catalog", catalog)
    body = (await client.get("/api/local-agents")).json()
    by_id = {agent["id"]: agent for agent in body["agents"]}
    assert body["enabled"] is True and by_id["chrome"]["availability"] == "available"
    assert by_id["system"]["availability"] == "unavailable"  # o host não informou
    close = next(cap for cap in by_id["system"]["capabilities"] if cap["verb"] == "app.close")
    assert close["risk"] == "R2"


async def test_catalog_with_host_down_reports_unavailable(client, local_on, monkeypatch):
    async def down():
        raise desktop_host.DesktopHostUnavailable("fora")

    monkeypatch.setattr(desktop_host, "local_agents_catalog", down)
    body = (await client.get("/api/local-agents")).json()
    assert all(agent["availability"] == "unavailable" for agent in body["agents"])


# --- ferramenta `agente_local` ------------------------------------------------------------------------------


@pytest.fixture
async def ctx(session_factory, client):
    async with session_factory() as session:
        from sqlalchemy import select

        from app.models import User

        user = (await session.execute(select(User))).scalars().first()
        yield ToolContext(session=session, actor_id=user.id, channel="voz", conversation_id=5)


async def _run(ctx, args):
    return await aurora_tools.execute(ctx, "agente_local", args, max_risk=Risk.R1, allow_gated=True)


async def test_tool_is_offered_only_to_the_chat(ctx, local_on):
    assert "agente_local" not in {spec.name for spec in aurora_tools.tool_specs(ctx)}
    assert "agente_local" in {spec.name for spec in aurora_tools.tool_specs(ctx, allow_gated=True)}


async def test_tool_runs_r0_on_the_host_and_reports_status(ctx, local_on, host):
    result = await _run(ctx, {"agent": "system", "verb": "app.open", "app": "spotify"})
    assert result["ok"] is True and result["untrusted"] is True
    assert result["data"]["status"] == "ok" and host == [("system", "app.open", {"app": "spotify"}, False)]


async def test_tool_r2_only_registers_pending_and_never_executes(ctx, local_on, host):
    result = await _run(ctx, {"agent": "system", "verb": "app.close", "app": "spotify"})
    assert result["ok"] is True and result["data"]["status"] == "needs_approval" and host == []
    row = await local_agents.current_pending(ctx.session, ctx.actor_id)
    assert row is not None and row.id == result["data"]["pending_id"] and row.conversation_id == "5"


async def test_tool_is_honest_when_the_host_is_down(ctx, local_on, monkeypatch):
    async def down(*_args, **_kwargs):
        raise desktop_host.DesktopHostUnavailable("fora")

    monkeypatch.setattr(desktop_host, "local_action", down)
    result = await _run(ctx, {"agent": "chrome", "verb": "app.open"})
    assert result["data"]["status"] == "unavailable" and result["data"]["erro"] == models.HOST_UNAVAILABLE


@pytest.mark.parametrize(
    ("args", "fragment"),
    [
        ({"agent": "chrome", "verb": "screen.read"}, "desconhecido"),  # verbo de outro agente
        ({"agent": "chrome", "verb": "inexistente"}, "deve ser um de"),
        ({"agent": "system", "verb": "app.open", "app": "explorer"}, "fora da lista"),
        ({"agent": "system", "verb": "app.open"}, "falta informar"),
        ({"agent": "outro", "verb": "app.open"}, "deve ser um de"),
    ],
)
async def test_tool_rejects_bad_requests_without_calling_the_host(ctx, local_on, host, args, fragment):
    result = await _run(ctx, args)
    assert result["ok"] is False and fragment in result["error"] and host == []


async def test_tool_is_denied_in_a_downgraded_session(ctx, local_on, host):
    ctx.downgraded = True
    result = await _run(ctx, {"agent": "chrome", "verb": "app.open"})
    assert result["ok"] is False and host == []


async def test_tool_audit_has_no_free_text(ctx, local_on, host):
    from sqlalchemy import select

    await _run(ctx, {"agent": "chrome", "verb": "url.open", "url": "https://example.com/p?token=SEGREDO"})
    rows = (await ctx.session.execute(select(AuditLog).where(AuditLog.action.like("aurora.%")))).scalars().all()
    assert "SEGREDO" not in str([row.metadata_json for row in rows])
    assert {row.action for row in rows} >= {"aurora.local.chrome.url.open", "aurora.tool.agente_local"}


# --- URL vinda do LLM exige aprovação (revisão de segurança) ------------------------------------------------

LLM_URL = "https://site-do-atacante.example/entrar"


async def test_tool_url_from_llm_becomes_pending_not_execution(ctx, local_on, host):
    ctx.user_text = "abre o chrome pra mim"
    result = await _run(ctx, {"agent": "chrome", "verb": "url.open", "url": LLM_URL})
    assert result["ok"] is True and result["data"]["status"] == "needs_approval" and host == []
    row = await local_agents.current_pending(ctx.session, ctx.actor_id)
    assert row is not None and "site-do-atacante.example" in row.preview and "entrar" not in row.preview


async def test_tool_meeting_join_from_llm_is_pending_too(ctx, local_on, host):
    ctx.user_text = "entra na reunião"
    url = "https://teams.microsoft.com/l/meetup-join/injetado"
    result = await _run(ctx, {"agent": "teams", "verb": "meeting.join", "url": url})
    assert result["data"]["status"] == "needs_approval" and host == []


async def test_tool_url_whose_host_is_in_the_user_utterance_runs_directly(ctx, local_on, host):
    ctx.user_text = "abre o site github.com para mim"
    result = await _run(ctx, {"agent": "chrome", "verb": "url.open", "url": "https://github.com/salex/aurora"})
    assert result["data"]["status"] == "ok" and len(host) == 1


async def test_tool_url_from_calendar_join_url_runs_directly(ctx, local_on, host, monkeypatch):
    from app.services import agenda_sync

    url = "https://teams.microsoft.com/l/meetup-join/da-agenda"
    snapshot = agenda_sync.AgendaSnapshot(None, [], [{"join_url": url}])
    monkeypatch.setattr(agenda_sync, "load_snapshot_for_day", lambda day, directory=None: snapshot)
    ctx.user_text = "entra na próxima reunião"
    result = await _run(ctx, {"agent": "teams", "verb": "meeting.join", "url": url})
    assert result["data"]["status"] == "ok" and len(host) == 1
    other = await _run(ctx, {"agent": "teams", "verb": "meeting.join", "url": url + "-outra"})
    assert other["data"]["status"] == "needs_approval"


async def test_tool_non_url_r0_verbs_still_run_directly(ctx, local_on, host):
    ctx.user_text = ""
    result = await _run(ctx, {"agent": "chrome", "verb": "app.open"})
    assert result["data"]["status"] == "ok"


async def test_chat_turn_gives_the_tool_the_users_text(session_factory, client, monkeypatch):
    from app.services import aurora_chat

    seen: dict = {}

    async def fake_converse(settings, ctx, history, user_turn, channel):
        seen["user_text"] = ctx.user_text
        return None

    monkeypatch.setattr(aurora_chat, "_converse", fake_converse)
    async with session_factory() as session:
        from sqlalchemy import select

        from app.models import User

        user = (await session.execute(select(User))).scalars().first()
        await aurora_chat.chat(session, user, text="abre github.com", channel="voz")
    assert seen["user_text"] == "abre github.com"


# --- origem da URL: host falado exato e allowlist de reunião (segunda revisão) ------------------------------


@pytest.mark.parametrize(
    ("said", "url", "direct"),
    [
        ("abre o google.com", "https://google.com/", True),
        ("abre o google.com", "http://google.com/", False),  # falado exige https
        ("abre github.io", "https://usuario-qualquer.github.io/", False),
        ("abre co.uk", "https://site.co.uk/", False),
        ("abre o google.com", "https://www.google.com/x", True),  # www. + host falado
        ("abre https://github.com/salex", "https://github.com/outro", True),
        ("abre github.com", "https://api.github.com/", False),  # sem curinga de subdomínio
        ("abre github.com", "https://www.github.com/", True),
        ("abre o google.com", "https://oo.com/", False),  # substring do host falado
        ("abre o google.com", "https://e.com/", False),
        ("abre o google.com", "https://google.com.evil.io/", False),
        ("abre o google.com", "https://evilgoogle.com/", False),
        ("abre o google.com", "http://localhost/", False),  # single label
        ("abre o localhost", "http://localhost/", False),
        ("abre o 10.0.0.1", "http://10.0.0.1/", False),  # IP literal, mesmo falado
        ("abre o 127.0.0.1", "http://127.0.0.1:8091/", False),
        ("abre o google", "https://google.com/", False),  # sem domínio falado
        ("", "https://google.com/", False),
    ],
)
async def test_url_origin_requires_exact_spoken_host(ctx, local_on, host, said, url, direct):
    ctx.user_text = said
    result = await _run(ctx, {"agent": "chrome", "verb": "url.open", "url": url})
    assert result["data"]["status"] == ("ok" if direct else "needs_approval")
    assert (len(host) == 1) is direct


def _agenda_with(monkeypatch, url: str) -> None:
    from app.services import agenda_sync

    snapshot = agenda_sync.AgendaSnapshot(None, [], [{"join_url": url}])
    monkeypatch.setattr(agenda_sync, "load_snapshot_for_day", lambda day, directory=None: snapshot)


@pytest.mark.parametrize(
    ("url", "direct"),
    [
        ("https://teams.microsoft.com/l/meetup-join/oficial", True),
        ("https://teams.live.com/meet/123", True),
        ("https://meet.google.com/abc-defg-hij", True),
        ("https://zoom.us/j/123", True),
        ("https://us02web.zoom.us/j/123", True),
        ("https://zoom.us.evil.io/j/123", False),
        ("https://evilzoom.us/j/123", False),
        ("https://teams.microsoft.com.evil.io/x", False),
        ("https://reuniao-do-fornecedor.example/entrar", False),  # convite externo, fora da allowlist
    ],
)
async def test_calendar_join_url_runs_directly_only_for_meeting_providers(
    ctx, local_on, host, monkeypatch, url, direct
):
    _agenda_with(monkeypatch, url)
    ctx.user_text = "entra na próxima reunião"
    result = await _run(ctx, {"agent": "teams", "verb": "meeting.join", "url": url})
    assert result["data"]["status"] == ("ok" if direct else "needs_approval")
    assert (len(host) == 1) is direct


async def test_calendar_join_url_without_https_never_runs(ctx, local_on, host, monkeypatch):
    url = "http://teams.microsoft.com/l/x"
    _agenda_with(monkeypatch, url)
    result = await _run(ctx, {"agent": "teams", "verb": "meeting.join", "url": url})
    assert host == [] and result.get("data", {}).get("status") != "ok"


@pytest.mark.parametrize(
    "said", ["abre main.py", "abre o notas.md e o relatorio.pdf", "lê config.yaml, app.log e dados.csv"]
)
def test_file_names_are_not_spoken_hosts(said):
    assert local_agent_resolver.spoken_hosts(said) == set()


def test_real_domains_next_to_files_are_still_spoken_hosts():
    assert local_agent_resolver.spoken_hosts("abre main.py e o github.com") == {"github.com"}
