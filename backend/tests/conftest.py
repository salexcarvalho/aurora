"""Fixtures de teste. Usa SQLite em memória (aiosqlite) para isolar do Postgres.

JSONB do Postgres é mapeado para JSON genérico no SQLite via type coercion do
SQLAlchemy quando criamos as tabelas a partir do metadata.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.db as db_module
from app.config import get_settings
from app.db import Base, get_session
from app.main import app
from app.models import User, UserRole
from app.services import auth

_DISK_IO_PASSTHROUGH = {"test_obsidian_kb", "test_agent_runtime"}


@pytest_asyncio.fixture(autouse=True)
async def _no_disk_io(request):
    """Impede que serviços de I/O escrevam em disco durante testes.

    Ignorado em test_obsidian_kb e test_agent_runtime, que testam o I/O diretamente.
    """
    module = request.module.__name__.split(".")[-1]
    if module in _DISK_IO_PASSTHROUGH:
        yield
        return

    from app.services import obsidian_kb, report_generator

    _noop_note = obsidian_kb.Note(
        path="Tests/noop.md",
        kind="noop",
        title="noop",
        body="",
        frontmatter={},
        backlinks=[],
    )

    with (
        patch.object(report_generator, "write_to_disk", return_value="storage/reports/test.md"),
        patch.object(obsidian_kb, "export_report", new=AsyncMock(return_value=_noop_note)),
        patch.object(obsidian_kb, "export_memories", new=AsyncMock(return_value=[])),
        patch.object(obsidian_kb, "export_memory", new=AsyncMock(return_value=_noop_note)),
        patch.object(obsidian_kb, "export_task", new=AsyncMock(return_value=_noop_note)),
        patch.object(obsidian_kb, "export_project", new=AsyncMock(return_value=_noop_note)),
        patch.object(obsidian_kb, "sync_all", new=AsyncMock(return_value=None)),
    ):
        yield


@pytest_asyncio.fixture(autouse=True)
async def _isolate_orca_cli(tmp_path, monkeypatch):
    """Nenhum teste executa o CLI real do Orca: launcher, env e shim apontam para o nada."""
    from app.services import orca_host

    monkeypatch.setattr(orca_host, "ORCA_BIN", tmp_path / "sem-launcher")
    monkeypatch.delenv(orca_host.CLI_COMMAND_ENV, raising=False)
    monkeypatch.setattr(orca_host, "ORCA_SHIM", tmp_path / "sem-shim" / "orca")
    yield


@pytest_asyncio.fixture(autouse=True)
async def _isolate_llm_usage(tmp_path, monkeypatch):
    """Contabilidade de LLM e alertas fora do banco/arquivos reais.

    Os testes leem o .env real (DATABASE_URL do Postgres de desenvolvimento e
    storage/alerts do host). Testes do cérebro Claude religam a gravação com
    o banco SQLite de teste.
    """
    from app.services import llm_usage

    monkeypatch.setattr(llm_usage, "_recording_enabled", False)
    monkeypatch.setattr(get_settings(), "alerts_dir", str(tmp_path / "alerts"))
    monkeypatch.setattr(get_settings(), "aurora_alert_script", "")
    # Agenda interna: nunca lê o storage/agenda real (a Aurora injeta hoje/amanhã em todo turno).
    monkeypatch.setattr(get_settings(), "agenda_dir", str(tmp_path / "agenda-isolada"))
    # V5: nonce só em memória nos testes (nunca toca o Postgres real).
    monkeypatch.setattr(get_settings(), "approval_nonce_persist", False)
    yield


@pytest_asyncio.fixture
async def session_factory(tmp_path):
    # Arquivo temporário (não :memory:): cada sessão ganha a própria conexão.
    # Com :memory: a conexão única era compartilhada e o rollback de uma sessão
    # (ex.: a de uma requisição GET) descartava a escrita pendente do job de
    # briefing em segundo plano, gerando falhas intermitentes.
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'test.db'}", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    # Aponta o SessionLocal global (usado pela engine de briefing) para o de teste.
    db_module.SessionLocal = factory
    yield factory
    await engine.dispose()


@pytest_asyncio.fixture
async def client(session_factory):
    async def _override():
        async with session_factory() as s:
            yield s

    async with session_factory() as s:
        user = await auth.create_owner(s, "owner@example.com", "strong-password", "Owner")
        token = auth.create_access_token(user, await auth.user_permissions(s, user.id))

    app.dependency_overrides[get_session] = _override
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://test",
        headers={"Authorization": f"Bearer {token}"},
    ) as c:
        yield c
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def viewer_client(client, session_factory):
    """Usuário logado com `integrations.read` (viewer), mas que não é o dono da Aurora."""
    async with session_factory() as s:
        other = User(email="viewer@example.com", name="Viewer", password_hash=auth.hash_password("strong-password"))
        s.add(other)
        await s.flush()
        s.add(UserRole(user_id=other.id, role_id="viewer"))
        await s.commit()
        token = auth.create_access_token(other, await auth.user_permissions(s, other.id))
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"Authorization": f"Bearer {token}"},
    ) as c:
        yield c
