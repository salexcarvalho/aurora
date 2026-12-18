"""Ferramenta `sincronizar_agenda`: host agent mockado, snapshot temporário, banco SQLite de teste."""

from __future__ import annotations

import json
from datetime import datetime

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.host_local import models, registry
from app.models import AuditLog
from app.services import agenda_sync, aurora_identity, aurora_tools, auth, desktop_host, local_agents
from app.services.aurora_tools import Risk, ToolContext

TOOL = "sincronizar_agenda"
CAPTURED = "2026-11-15T10:00:00-03:00"


@pytest.fixture(autouse=True)
def local_on(monkeypatch):
    monkeypatch.setenv("LOCAL_AGENTS_ENABLED", "true")
    monkeypatch.setenv("LOCAL_AGENT_HERMES_ENABLED", "true")
    registry.reset_cache()


@pytest.fixture
def agenda_dir(tmp_path, monkeypatch):
    root = tmp_path / "agenda"
    root.mkdir()
    monkeypatch.setattr(agenda_sync.settings, "agenda_dir", str(root))
    return root


def _write_snapshot(root, captured_at=CAPTURED):
    today = datetime.now(aurora_tools.agenda_view.LOCAL_TZ).date().isoformat()
    event = {"title": "Daily do time", "start": f"{today}T09:00:00-03:00", "end": f"{today}T09:30:00-03:00"}
    payload = {"captured_at": captured_at, "days": [today], "events": [event]}
    (root / "latest.json").write_text(json.dumps(payload), encoding="utf-8")


class FakeHost:
    def __init__(self, monkeypatch):
        self.calls: list[tuple] = []
        self.result: dict | Exception = {}
        monkeypatch.setattr(desktop_host, "local_action", self)

    def reply(self, status="ok", evidence=None, speech="", code=None):
        self.result = models.LocalActionResult(
            agent="hermes",
            verb="agenda.sync",
            risk="R1",
            status=status,
            evidence=evidence if evidence is not None else {},
            speech=speech,
            error_code=code,
        ).model_dump()

    async def __call__(self, agent, verb, params, *, approved=False, timeout=10.0):
        self.calls.append((agent, verb, dict(params), approved, timeout))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


@pytest.fixture
def host(monkeypatch):
    return FakeHost(monkeypatch)


@pytest_asyncio.fixture
async def ctx(session_factory):
    async with session_factory() as session:
        user = await auth.create_owner(session, "owner@example.com", "strong-password", "Owner")
        yield ToolContext(session=session, actor_id=user.id, channel="voz")


async def test_success_reloads_snapshot_and_returns_today_with_captured_at(ctx, host, agenda_dir):
    _write_snapshot(agenda_dir)
    host.reply(evidence={"captured_at": CAPTURED, "job_status": "completed"}, speech="Agenda sincronizada às 10:00.")

    out = await aurora_tools.execute(ctx, TOOL, {})

    assert out["ok"] is True and out["risk"] == "R1"
    data = out["data"]
    assert data["sincronizado"] is True and data["captured_at"] == CAPTURED and data["job_status"] == "completed"
    assert [event["title"] for event in data["agenda_hoje"]["events"]] == ["Daily do time"]
    agent, verb, params, approved, timeout = host.calls[0]
    assert (agent, verb, params, approved) == ("hermes", "agenda.sync", {}, False)
    assert timeout > 180  # espera mais que o verbo (180 s) para não cortar o job
    audit = await ctx.session.execute(
        select(AuditLog.action).where(AuditLog.action == "aurora.local.hermes.agenda.sync")
    )
    assert audit.scalar_one_or_none() == "aurora.local.hermes.agenda.sync"


@pytest.mark.parametrize(
    ("status", "speech", "code", "expected"),
    [
        (
            "unavailable",
            "O gateway do Hermes está parado, então o coletor não roda.",
            models.HOST_UNAVAILABLE,
            "gateway",
        ),
        (
            "unverified",
            "O coletor terminou, mas a agenda não foi atualizada. Confira o login do Outlook.",
            models.UNVERIFIED,
            "Outlook",
        ),
        (
            "error",
            "O coletor falhou. Confira o login do Outlook no perfil Hermes salex.",
            models.INTERNAL,
            "perfil Hermes salex",
        ),
        ("timeout", "O coletor de agenda não terminou a tempo.", models.TIMEOUT, "a tempo"),
        ("started", "Já tem uma sincronização da agenda em andamento.", models.BUSY, "andamento"),
    ],
)
async def test_host_failures_come_back_as_honest_reasons(ctx, host, agenda_dir, status, speech, code, expected):
    host.reply(status=status, speech=speech, code=code)

    out = await aurora_tools.execute(ctx, TOOL, {})

    data = out["data"]
    assert out["ok"] is True and data["sincronizado"] is False and expected in data["motivo"]
    assert data["status"] == status and "agenda_hoje" not in data


async def test_ok_without_captured_at_evidence_is_not_success(ctx, host, agenda_dir):
    host.reply(status="ok", evidence={"job_status": "completed"}, speech="Pronto.")

    data = (await aurora_tools.execute(ctx, TOOL, {}))["data"]

    assert data["sincronizado"] is False and "agenda_hoje" not in data


async def test_host_agent_down_is_reported(ctx, host, agenda_dir):
    host.result = desktop_host.DesktopHostUnavailable("fora do ar")

    data = (await aurora_tools.execute(ctx, TOOL, {}))["data"]

    assert data["sincronizado"] is False and "host agent" in data["motivo"].lower()


async def test_agent_flag_off_says_how_to_enable(ctx, host, agenda_dir, monkeypatch):
    monkeypatch.setenv("LOCAL_AGENT_HERMES_ENABLED", "false")

    data = (await aurora_tools.execute(ctx, TOOL, {}))["data"]

    assert data["sincronizado"] is False and "LOCAL_AGENT_HERMES_ENABLED" in data["motivo"]
    assert host.calls == []


async def test_master_flag_off_says_how_to_enable(ctx, host, agenda_dir, monkeypatch):
    monkeypatch.setenv("LOCAL_AGENTS_ENABLED", "false")

    data = (await aurora_tools.execute(ctx, TOOL, {}))["data"]

    assert data["sincronizado"] is False and "LOCAL_AGENTS_ENABLED" in data["motivo"] and host.calls == []


async def test_stale_file_in_the_container_is_not_reported_as_success(ctx, host, agenda_dir):
    _write_snapshot(agenda_dir, captured_at="2026-11-13T13:51:27-03:00")
    host.reply(evidence={"captured_at": CAPTURED, "job_status": "completed"})

    data = (await aurora_tools.execute(ctx, TOOL, {}))["data"]

    assert data["sincronizado"] is False and "versão antiga" in data["motivo"]


async def test_missing_snapshot_is_reported_as_reload_failure(ctx, host, agenda_dir):
    host.reply(evidence={"captured_at": CAPTURED, "job_status": "completed"})

    data = (await aurora_tools.execute(ctx, TOOL, {}))["data"]

    assert data["sincronizado"] is False and "recarregá-la" in data["motivo"]


async def test_only_the_owner_can_sync(session_factory, host, agenda_dir):
    async with session_factory() as session:
        await auth.create_owner(session, "owner@example.com", "strong-password", "Owner")
        stranger = ToolContext(session=session, actor_id="outro-usuario", channel="voz")

        out = await aurora_tools.execute(stranger, TOOL, {})

    assert out["ok"] is False and host.calls == []


async def test_downgraded_turn_cannot_trigger_the_collector(ctx, host, agenda_dir):
    ctx.downgraded = True

    out = await aurora_tools.execute(ctx, TOOL, {})

    assert out["ok"] is False and host.calls == []


def test_tool_is_r1_closed_schema_and_documented_for_the_model():
    tool = aurora_tools.REGISTRY[TOOL]
    assert tool.risk is Risk.R1 and not tool.approval_gate
    assert tool.input_schema["properties"] == {} and tool.input_schema["additionalProperties"] is False
    assert "1 minuto" in tool.description and "sincronizado" in tool.description
    assert f"`{TOOL}`" in aurora_identity.TOOL_INSTRUCTIONS
    assert aurora_tools.aurora_policy.TOOL_RISK[TOOL].value == "R1"


def test_verb_is_in_the_local_agent_catalog_with_a_slow_timeout():
    spec, capability = local_agents.lookup("hermes", "agenda.sync")
    assert spec.id == "hermes" and capability.risk == "R1" and capability.timeout_ms == 180_000


async def test_endpoint_sync_runs_collector_and_reports_success(client, host, agenda_dir):
    _write_snapshot(agenda_dir)
    host.reply(evidence={"captured_at": CAPTURED, "job_status": "completed"}, speech="Agenda sincronizada às 10:00.")

    response = await client.post("/api/aurora/agenda/sync")

    assert response.status_code == 200
    body = response.json()
    assert body["sincronizado"] is True and body["captured_at"] == CAPTURED
    assert [call[:2] for call in host.calls] == [("hermes", "agenda.sync")]


async def test_endpoint_sync_reports_friendly_reason_when_hermes_is_down(client, host, agenda_dir):
    host.reply(status="unavailable", speech="O gateway do Hermes está parado.", code=models.HOST_UNAVAILABLE)

    response = await client.post("/api/aurora/agenda/sync")

    assert response.status_code == 200
    body = response.json()
    assert body["sincronizado"] is False and "gateway" in body["motivo"]


async def test_endpoint_sync_is_owner_only(viewer_client, host, agenda_dir):
    response = await viewer_client.post("/api/aurora/agenda/sync")

    assert response.status_code == 403
    assert host.calls == []
