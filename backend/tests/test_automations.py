"""Testes das automações: abrir apps, abrir URL e leitura de tela."""

import base64

from sqlalchemy import select

from app.models import AuditLog, AutomationExecution

FAKE_IMAGE_B64 = base64.b64encode(b"fake-jpeg-bytes").decode()


# ---- apps/open ----
async def test_open_app_vscode_approved(client, session_factory):
    r = await client.post("/api/automations/apps/open", json={"app_id": "vscode"})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "approved"
    assert body["url"] == "vscode://"

    # auditoria registrada
    async with session_factory() as s:
        logs = (await s.execute(select(AuditLog))).scalars().all()
    assert any(log.action == "automations.apps.open" and log.status == "ok" for log in logs)


async def test_open_app_browser_approved(client):
    r = await client.post("/api/automations/apps/open", json={"app_id": "browser"})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "approved"
    assert body["url"].startswith("https://")


async def test_open_app_unknown_blocked_with_clear_reason(client):
    r = await client.post("/api/automations/apps/open", json={"app_id": "photoshop"})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "blocked"
    assert "não suportado" in body["reason"].lower() or "nao suportado" in body["reason"].lower()
    assert "vscode" in body["reason"]  # diz quais são suportados


# ---- browser/open-url ----
async def test_open_url_approved_when_confirmed(client):
    r = await client.post(
        "/api/automations/browser/open-url",
        json={"url": "exemplo.com", "confirmed": True},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "approved"
    assert body["url"] == "https://exemplo.com"


async def test_open_url_external_requires_confirmation(client):
    r = await client.post(
        "/api/automations/browser/open-url",
        json={"url": "https://exemplo.com", "confirmed": False},
    )
    assert r.json()["status"] == "requires_confirmation"


async def test_open_url_blocks_non_http_schemes(client):
    r = await client.post(
        "/api/automations/browser/open-url",
        json={"url": "javascript:alert(1)", "confirmed": True},
    )
    assert r.json()["status"] == "blocked"


# ---- screen/describe ----
async def test_screen_describe_rejects_oversized_image(client):
    r = await client.post(
        "/api/automations/screen/describe",
        json={"image_base64": "A" * 8_000_001},
    )
    assert r.status_code == 413


async def test_screen_describe_llm_disabled_returns_clear_503(client, monkeypatch):
    from app.services import llm

    monkeypatch.setattr(llm, "llm_enabled", lambda: False)
    r = await client.post(
        "/api/automations/screen/describe",
        json={"image_base64": FAKE_IMAGE_B64, "agent_id": "atlas"},
    )
    assert r.status_code == 503
    assert "indisponível" in r.json()["detail"].lower()


async def test_screen_describe_success_uses_requested_agent(client, monkeypatch):
    from app.services import llm

    captured: dict = {}

    async def fake_describe_image(**kwargs):
        captured.update(kwargs)
        return "A tela mostra o navegador aberto na documentação."

    monkeypatch.setattr(llm, "llm_enabled", lambda: True)
    monkeypatch.setattr(llm, "describe_image", fake_describe_image)

    r = await client.post(
        "/api/automations/screen/describe",
        json={"image_base64": FAKE_IMAGE_B64, "agent_id": "atlas"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["agent_id"] == "atlas"
    assert "navegador" in body["description"]
    assert captured["image_base64"] == FAKE_IMAGE_B64
    # o prompt nunca deve vazar instruções sensíveis: pede explicitamente para
    # não transcrever segredos
    assert "senha" in captured["system"].lower()


async def test_screen_describe_invalid_base64_rejected(client, monkeypatch):
    from app.services import llm

    monkeypatch.setattr(llm, "llm_enabled", lambda: True)
    r = await client.post(
        "/api/automations/screen/describe",
        json={"image_base64": "not-valid-base64!!!"},
    )
    assert r.status_code == 422


async def test_screen_describe_audit_has_no_image_content(client, session_factory, monkeypatch):
    from app.services import llm

    async def fake_describe_image(**kwargs):
        return "Descrição segura."

    monkeypatch.setattr(llm, "llm_enabled", lambda: True)
    monkeypatch.setattr(llm, "describe_image", fake_describe_image)

    r = await client.post(
        "/api/automations/screen/describe",
        json={"image_base64": FAKE_IMAGE_B64, "agent_id": "aurora"},
    )
    assert r.status_code == 200

    async with session_factory() as s:
        logs = (await s.execute(select(AuditLog))).scalars().all()
    screen_logs = [log for log in logs if log.action == "automations.screen.describe"]
    assert screen_logs
    for log in screen_logs:
        meta = str(log.metadata_json)
        assert FAKE_IMAGE_B64 not in meta
        assert "image_base64" not in meta
        assert log.resource in (None, "")


async def test_screen_describe_llm_failure_returns_clear_error(client, monkeypatch):
    from app.services import llm

    async def failing_describe_image(**kwargs):
        raise llm.LLMUnavailable("modelo sem suporte a visão")

    monkeypatch.setattr(llm, "llm_enabled", lambda: True)
    monkeypatch.setattr(llm, "describe_image", failing_describe_image)

    r = await client.post(
        "/api/automations/screen/describe",
        json={"image_base64": FAKE_IMAGE_B64},
    )
    assert r.status_code == 503
    assert "tela" in r.json()["detail"].lower()


# ---- unified operational tools ----
async def test_tools_status_lists_browser_and_desktop_capabilities(client):
    r = await client.get("/api/automations/tools/status")
    assert r.status_code == 200
    ids = {item["id"] for item in r.json()}
    assert "browser.navigate" in ids
    assert "browser.fill" in ids
    assert "desktop.ocr" in ids
    assert "desktop.list_windows" in ids
    assert "desktop.mouse" in ids


async def test_tools_execute_external_navigation_requires_confirmation(client):
    r = await client.post(
        "/api/automations/tools/execute",
        json={
            "tool_id": "browser.navigate",
            "params": {"session_id": "sess-confirmacao", "url": "https://example.com"},
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is False
    assert body["status"] == "requires_confirmation"
    assert "confirme" in body["reason"].lower()


async def test_tools_execute_dangerous_click_requires_confirmation(client):
    r = await client.post(
        "/api/automations/tools/execute",
        json={
            "tool_id": "browser.click",
            "params": {"session_id": "sess-click", "target": "Excluir conta"},
        },
    )
    assert r.status_code == 200
    assert r.json()["status"] == "requires_confirmation"


async def test_launch_agent_requires_explicit_confirmation(client):
    r = await client.post(
        "/api/automations/tools/execute",
        json={
            "tool_id": "desktop.launch_agent",
            "params": {"prompt": "analise", "cwd": "/home/user/project"},
            "confirmed": False,
        },
    )
    assert r.status_code == 200
    assert r.json()["status"] == "requires_confirmation"


async def test_browser_fill_requires_explicit_confirmation(client):
    r = await client.post(
        "/api/automations/tools/execute",
        json={
            "tool_id": "browser.fill",
            "params": {"session_id": "sess-fill", "text": "dado"},
            "confirmed": False,
        },
    )
    assert r.status_code == 200
    assert r.json()["status"] == "requires_confirmation"


async def test_tools_execute_browser_search_delegates_to_browser_layer(client, monkeypatch):
    from app.services import operational_tools

    captured = {}

    async def fake_act(session_id, action, **kwargs):
        captured.update({"session_id": session_id, "action": action, **kwargs})
        return {"url": "https://www.google.com/search?q=aurora", "title": "aurora - Pesquisa Google"}

    monkeypatch.setattr(operational_tools.browser_automation, "act", fake_act)
    r = await client.post(
        "/api/automations/tools/execute",
        json={
            "tool_id": "browser.search",
            "params": {"session_id": "sess-pesquisa", "query": "aurora"},
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["evidence"]["title"]
    assert captured == {"session_id": "sess-pesquisa", "action": "search", "text": "aurora"}


async def test_screen_ocr_success_has_no_image_content_in_audit(client, session_factory, monkeypatch):
    from app.services import llm

    async def fake_describe_image(**kwargs):
        return "Texto visível seguro"

    monkeypatch.setattr(llm, "llm_enabled", lambda: True)
    monkeypatch.setattr(llm, "describe_image", fake_describe_image)

    r = await client.post(
        "/api/automations/screen/ocr",
        json={"image_base64": FAKE_IMAGE_B64, "agent_id": "aurora"},
    )
    assert r.status_code == 200
    assert r.json()["evidence"]["text"] == "Texto visível seguro"

    async with session_factory() as s:
        logs = (await s.execute(select(AuditLog))).scalars().all()
    ocr_logs = [log for log in logs if log.action == "automations.screen.ocr"]
    assert ocr_logs
    for log in ocr_logs:
        assert FAKE_IMAGE_B64 not in str(log.metadata_json)
        assert "image_base64" not in str(log.metadata_json)


async def test_desktop_windows_requires_confirmation_then_reports_unavailable(client, monkeypatch):
    monkeypatch.delenv("DESKTOP_AUTOMATION_ENABLED", raising=False)
    r = await client.get("/api/automations/desktop/windows")
    assert r.status_code == 200
    assert r.json()["status"] == "requires_confirmation"

    r = await client.get("/api/automations/desktop/windows?confirmed=true")
    assert r.status_code == 503
    assert "desativada" in r.json()["detail"].lower()


async def test_tools_execute_idempotency_replays_without_second_action(client, session_factory, monkeypatch):
    from app.services import operational_tools

    calls = 0

    async def fake_execute(tool_id, params, **_kwargs):
        nonlocal calls
        calls += 1
        return {
            "ok": True,
            "tool_id": tool_id,
            "status": "approved",
            "evidence": {"url": params["url"], "title": "Exemplo"},
        }

    monkeypatch.setattr(operational_tools, "execute", fake_execute)
    body = {
        "tool_id": "browser.navigate",
        "params": {"session_id": "sess-idempotente", "url": "https://example.com"},
        "confirmed": True,
        "idempotency_key": "idem-navigation-001",
    }
    first = await client.post("/api/automations/tools/execute", json=body)
    second = await client.post("/api/automations/tools/execute", json=body)

    assert first.status_code == 200
    assert second.status_code == 200
    assert calls == 1
    assert first.json()["execution_id"] == second.json()["execution_id"]
    assert first.json()["replayed"] is False
    assert second.json()["replayed"] is True

    async with session_factory() as session:
        rows = (await session.execute(select(AutomationExecution))).scalars().all()
        assert len(rows) == 1
        assert rows[0].status == "approved"


async def test_idempotency_key_conflicts_with_different_operation(client, monkeypatch):
    from app.services import operational_tools

    async def fake_execute(tool_id, params, **_kwargs):
        return {"ok": True, "tool_id": tool_id, "status": "approved", "evidence": {}}

    monkeypatch.setattr(operational_tools, "execute", fake_execute)
    base = {
        "tool_id": "browser.search",
        "params": {"session_id": "sess-conflict", "query": "primeira"},
        "idempotency_key": "idem-conflict-001",
    }
    assert (await client.post("/api/automations/tools/execute", json=base)).status_code == 200
    changed = {**base, "params": {"session_id": "sess-conflict", "query": "segunda"}}
    response = await client.post("/api/automations/tools/execute", json=changed)
    assert response.status_code == 409


async def test_execution_ledger_never_persists_sensitive_payload(client, session_factory, monkeypatch):
    from app.services import operational_tools

    secret_image = "c2Vuc2l0aXZlLWltYWdl"

    async def fake_execute(tool_id, params, **_kwargs):
        return {
            "ok": True,
            "tool_id": tool_id,
            "status": "approved",
            "evidence": {"text": "conteúdo privado reconhecido"},
        }

    monkeypatch.setattr(operational_tools, "execute", fake_execute)
    response = await client.post(
        "/api/automations/tools/execute",
        json={
            "tool_id": "desktop.ocr",
            "params": {"image_base64": secret_image, "media_type": "image/jpeg"},
            "confirmed": True,
            "idempotency_key": "idem-sensitive-001",
        },
    )
    assert response.status_code == 200

    async with session_factory() as session:
        execution = (await session.execute(select(AutomationExecution))).scalars().one()
        persisted = f"{execution.params_metadata_json} {execution.result_json}"
        assert secret_image not in persisted
        assert "conteúdo privado reconhecido" not in persisted
        assert execution.result_json["evidence"]["text_chars"] > 0


async def test_startup_marks_running_execution_interrupted(session_factory):
    from app.services import automation_runs

    async with session_factory() as session:
        execution = AutomationExecution(
            request_fingerprint="a" * 64,
            tool_id="desktop.open_app",
            status="running",
        )
        session.add(execution)
        await session.commit()
        execution_id = execution.id

    async with session_factory() as session:
        assert await automation_runs.mark_interrupted(session) == 1

    async with session_factory() as session:
        recovered = await session.get(AutomationExecution, execution_id)
        assert recovered.status == "interrupted"
        assert recovered.error_type == "ProcessRestarted"
        assert recovered.finished_at is not None
