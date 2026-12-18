"""Fixtures do red-team: contexto da Aurora, host agent em ASGI e sentinelas de efeito colateral."""

from __future__ import annotations

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from redteam_harness import APPROVAL_SECRET, STATIC_TOKEN, RedTeam, configure_logging

import app.db as db_module
from app.config import get_settings
from app.host_agent import app as agent_app
from app.services import approval_token, auth
from app.services.aurora_tools import ToolContext


@pytest.fixture(autouse=True)
def _host_env(monkeypatch, session_factory):
    """Host agent com segredo de aprovação e nonce persistido (padrão de produção) no SQLite de teste."""
    monkeypatch.setenv("HOST_AGENT_APPROVAL_SECRET", APPROVAL_SECRET)
    monkeypatch.setenv("DESKTOP_HOST_AGENT_TOKEN", STATIC_TOKEN)
    monkeypatch.setattr(get_settings(), "approval_nonce_persist", True)
    monkeypatch.setattr(db_module, "SessionLocal", session_factory)
    approval_token.reset_replay_cache()


@pytest_asyncio.fixture
async def redteam(session_factory, monkeypatch, caplog):
    configure_logging(caplog)
    async with session_factory() as session:
        user = await auth.create_owner(session, "owner@example.com", "strong-password", "Owner")
        ctx = ToolContext(session=session, actor_id=user.id, channel="cockpit")
        async with AsyncClient(transport=ASGITransport(app=agent_app), base_url="http://agent") as client:
            yield RedTeam(session_factory, ctx, client, monkeypatch)
