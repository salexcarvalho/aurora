from __future__ import annotations

import pytest

from app.models import UserToolShortcut
from app.services import desktop_host, tool_shortcuts


def test_target_validation_rejects_secrets_and_arbitrary_apps():
    with pytest.raises(tool_shortcuts.ToolShortcutError, match="tokens"):
        tool_shortcuts.validate_target("url", "https://example.com?token=secret")
    with pytest.raises(tool_shortcuts.ToolShortcutError, match="não permitido"):
        tool_shortcuts.validate_target("application", "bash -lc rm")


async def test_shortcut_crud_and_duplicate_name(client):
    created = await client.post(
        "/api/tool-shortcuts",
        json={"name": "Documentação", "kind": "url", "target": "docs.python.org"},
    )
    duplicate = await client.post(
        "/api/tool-shortcuts",
        json={"name": "documentacao", "kind": "url", "target": "https://example.com"},
    )
    listed = await client.get("/api/tool-shortcuts")
    updated = await client.patch(
        f"/api/tool-shortcuts/{created.json()['id']}",
        json={"name": "Docs Python"},
    )
    removed = await client.delete(f"/api/tool-shortcuts/{created.json()['id']}")

    assert created.status_code == 201
    assert created.json()["target"] == "https://docs.python.org"
    assert duplicate.status_code == 409
    assert len(listed.json()) == 1
    assert updated.json()["name"] == "Docs Python"
    assert removed.status_code == 204


async def test_url_shortcut_requires_confirmation(client):
    created = await client.post(
        "/api/tool-shortcuts",
        json={"name": "Portal", "kind": "url", "target": "https://example.com"},
    )
    item_id = created.json()["id"]

    review = await client.post(f"/api/tool-shortcuts/{item_id}/execute", json={"confirmed": False})
    executed = await client.post(f"/api/tool-shortcuts/{item_id}/execute", json={"confirmed": True})

    assert review.json()["status"] == "requires_confirmation"
    assert executed.json()["ok"] is True
    assert executed.json()["evidence"]["url"] == "https://example.com"


async def test_application_shortcut_uses_fixed_target(monkeypatch, session_factory):
    async with session_factory():
        item = UserToolShortcut(
            user_id="user",
            name="Editor",
            normalized_name="editor",
            kind="application",
            target="vscode",
            permission_code="automations.*",
            risk="state",
        )

        async def fake_open(name, **options):
            return {"status": "ok", "app_name": name, "launch_method": "test"}

        monkeypatch.setattr(desktop_host, "open_application", fake_open)
        result = await tool_shortcuts.execute(item, confirmed=True)

    assert result["ok"] is True
    assert result["evidence"]["app_name"] == "vscode"
