"""Executor `hermes.agenda.sync`: CLI mockado, `executions.db` e `latest.json` temporários (nada roda de verdade)."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import stat
from datetime import datetime, timedelta

import pytest

from app.host_local import dispatch, models, registry
from app.host_local.executors import hermes

OLD_CAPTURED = "2026-11-13T13:51:27-03:00"
NEW_CAPTURED = "2026-11-15T18:20:00-03:00"
STATUS_UP = "Gateway is running - cron jobs will fire automatically\n"
STATUS_DOWN = "Gateway is not running\n"


class FakeHermes:
    """Faz as vezes do CLI e do gateway: `cron run` agenda um job que grava a execução e o snapshot."""

    def __init__(self, profile, latest):
        self.profile, self.latest = profile, latest
        self.calls: list[tuple[str, ...]] = []
        self.status_output = STATUS_UP
        self.run_code = 0
        self.job_status: str | None = "completed"  # None = o gateway nunca pega o job
        self.write_snapshot = True
        self.job_delay = 0.02
        self.tasks: list[asyncio.Task] = []

    async def run_cli(self, binary, *args):
        self.calls.append(args)
        if args == ("cron", "status"):
            return 0, self.status_output
        if args == ("cron", "run", hermes.AGENDA_JOB_ID) and self.run_code == 0 and self.job_status:
            self.tasks.append(asyncio.create_task(self._job()))
        return self.run_code, ""

    async def _job(self):
        await asyncio.sleep(self.job_delay)
        if self.write_snapshot:
            moment = datetime.fromisoformat(NEW_CAPTURED) + timedelta(minutes=self.triggers - 1)
            self.latest.write_text(json.dumps({"captured_at": moment.isoformat(), "events": []}), encoding="utf-8")
        self.add_execution(self.job_status)

    def add_execution(self, status, claimed_at=None):
        claimed = claimed_at or datetime.now().astimezone().isoformat()
        with sqlite3.connect(self.profile / "cron" / "executions.db") as conn:
            conn.execute(
                "INSERT INTO executions (id, job_id, status, claimed_at) VALUES (?, ?, ?, ?)",
                (f"e{len(self.calls)}{claimed}", hermes.AGENDA_JOB_ID, status, claimed),
            )

    @property
    def triggers(self) -> int:
        return self.calls.count(("cron", "run", hermes.AGENDA_JOB_ID))


@pytest.fixture
def fake(tmp_path, monkeypatch):
    profile = tmp_path / "profile"
    (profile / "cron").mkdir(parents=True)
    with sqlite3.connect(profile / "cron" / "executions.db") as conn:
        conn.execute("CREATE TABLE executions (id TEXT PRIMARY KEY, job_id TEXT, status TEXT, claimed_at TEXT)")
    latest = tmp_path / "latest.json"
    latest.write_text(json.dumps({"captured_at": OLD_CAPTURED, "events": []}), encoding="utf-8")
    binary = tmp_path / "hermes"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    binary.chmod(binary.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("LOCAL_AGENTS_ENABLED", "true")
    monkeypatch.setenv("LOCAL_AGENT_HERMES_ENABLED", "true")
    monkeypatch.setenv(hermes.ENV_BIN, str(binary))
    monkeypatch.setenv(hermes.ENV_PROFILE_DIR, str(profile))
    monkeypatch.setattr(hermes, "latest_path", lambda: latest)
    monkeypatch.setattr(hermes, "POLL_SECONDS", 0.01)
    monkeypatch.setattr(hermes, "WAIT_SECONDS", 1.0)
    monkeypatch.setattr(hermes, "GRACE_SECONDS", 0.05)
    registry.reset_cache()
    hermes.reset_state()
    helper = FakeHermes(profile, latest)
    monkeypatch.setattr(hermes, "_run_cli", helper.run_cli)
    yield helper
    hermes.reset_state()


async def _sync() -> models.LocalActionResult:
    spec, capability = dispatch.resolve("hermes", "agenda.sync")
    return await dispatch.execute(spec, capability, dispatch.check_params(capability, {}))


async def test_success_needs_completed_job_and_newer_captured_at(fake):
    result = await _sync()

    assert result.status == "ok" and result.risk == "R1"
    assert result.evidence == {"captured_at": NEW_CAPTURED, "job_status": "completed"}
    assert "18:20" in result.speech
    assert fake.calls == [("cron", "status"), ("cron", "run", hermes.AGENDA_JOB_ID)]


async def test_job_failed_is_an_honest_error_with_outlook_hint(fake):
    fake.job_status, fake.write_snapshot = "failed", False

    result = await _sync()

    assert result.status == "error" and result.error_code == models.INTERNAL
    assert "Outlook" in result.speech and "failed" in result.speech


async def test_completed_without_new_captured_at_is_unverified(fake):
    fake.write_snapshot = False

    result = await _sync()

    assert result.status == "unverified" and result.error_code == models.UNVERIFIED
    assert "Outlook" in result.speech


async def test_timeout_when_the_gateway_never_runs_the_job(monkeypatch, fake):
    monkeypatch.setattr(hermes, "WAIT_SECONDS", 0.15)
    fake.job_status = None

    result = await _sync()

    assert result.status == "timeout" and result.error_code == models.TIMEOUT
    assert fake.triggers == 1


async def test_old_executions_before_the_trigger_are_ignored(monkeypatch, fake):
    monkeypatch.setattr(hermes, "WAIT_SECONDS", 0.15)
    fake.job_status = None
    fake.add_execution("completed", (datetime.now().astimezone() - timedelta(hours=3)).isoformat())

    assert (await _sync()).status == "timeout"


async def test_new_captured_at_still_counts_when_the_job_is_slow(monkeypatch, fake):
    monkeypatch.setattr(hermes, "WAIT_SECONDS", 0.2)
    fake.job_status = "running"

    result = await _sync()

    assert result.status == "ok" and result.evidence["job_status"] == "running"
    assert result.evidence["captured_at"] == NEW_CAPTURED


async def test_gateway_down_does_not_trigger(fake):
    fake.status_output = STATUS_DOWN

    result = await _sync()

    assert result.status == "unavailable" and result.error_code == models.HOST_UNAVAILABLE
    assert "gateway" in result.speech.lower() and fake.triggers == 0


async def test_refused_trigger_is_an_error(fake):
    fake.run_code = 1

    result = await _sync()

    assert result.status == "error" and fake.triggers == 1


async def test_missing_binary_and_missing_db_are_unavailable(monkeypatch, fake, tmp_path):
    monkeypatch.setenv(hermes.ENV_PROFILE_DIR, str(tmp_path / "sem-perfil"))
    db = await _sync()
    monkeypatch.setenv(hermes.ENV_BIN, str(tmp_path / "nao-existe"))
    binary = await _sync()

    assert (db.status, binary.status) == ("unavailable", "unavailable")
    assert fake.calls == []


async def test_concurrent_call_reports_in_progress_and_triggers_once(fake):
    fake.job_delay = 0.2

    first, second = await asyncio.gather(_sync(), _sync())

    assert {first.status, second.status} == {"ok", "started"}
    busy = first if first.status == "started" else second
    assert busy.error_code == models.BUSY and "andamento" in busy.speech
    assert fake.triggers == 1


async def test_cooldown_reuses_the_recent_result_without_triggering_again(monkeypatch, fake):
    assert (await _sync()).status == "ok"

    again = await _sync()

    assert again.status == "ok" and again.evidence == {"captured_at": NEW_CAPTURED, "job_status": hermes.RECENT}
    assert fake.triggers == 1
    monkeypatch.setattr(hermes, "COOLDOWN_SECONDS", 0.0)
    assert (await _sync()).status == "ok" and fake.triggers == 2


async def test_failure_does_not_start_a_cooldown(fake):
    fake.job_status, fake.write_snapshot = "failed", False
    assert (await _sync()).status == "error"
    fake.job_status, fake.write_snapshot = "completed", True

    assert (await _sync()).status == "ok" and fake.triggers == 2


async def test_real_subprocess_uses_fixed_argv_without_shell(tmp_path, monkeypatch):
    log = tmp_path / "argv.log"
    script = tmp_path / "fake-hermes"
    script.write_text(f'#!/bin/sh\necho "$@" >> {log}\necho "Gateway is running"\n', encoding="utf-8")
    script.chmod(0o755)

    code, out = await hermes._run_cli(str(script), "cron", "status")

    assert code == 0 and hermes.gateway_is_running(out)
    assert log.read_text(encoding="utf-8").strip() == "cron status"


async def test_cli_timeout_kills_the_process(tmp_path, monkeypatch):
    script = tmp_path / "slow-hermes"
    script.write_text("#!/bin/sh\nsleep 5\n", encoding="utf-8")
    script.chmod(0o755)
    monkeypatch.setattr(hermes.desktop_host, "_POWERSHELL_TIMEOUT", 0.1)

    with pytest.raises(models.LocalActionError) as caught:
        await hermes._run_cli(str(script))

    assert caught.value.status == "timeout"


@pytest.mark.parametrize(
    ("output", "expected"),
    [
        ("✓ Gateway is running — cron jobs will fire automatically\n  PID: 2854", True),
        ("Gateway is not running", False),
        ("Gateway is running\nGateway stopped", False),
        ("", False),
    ],
)
def test_gateway_status_parsing(output, expected):
    assert hermes.gateway_is_running(output) is expected


def test_read_captured_at_ignores_missing_big_or_invalid_files(tmp_path):
    path = tmp_path / "latest.json"
    assert hermes.read_captured_at(path) is None
    path.write_text("{not json", encoding="utf-8")
    assert hermes.read_captured_at(path) is None
    path.write_text(json.dumps({"captured_at": "ontem"}), encoding="utf-8")
    assert hermes.read_captured_at(path) is None
    path.write_text(json.dumps({"captured_at": NEW_CAPTURED}), encoding="utf-8")
    assert hermes.read_captured_at(path) == NEW_CAPTURED


def test_job_id_is_a_constant_and_params_are_closed(fake):
    spec, capability = dispatch.resolve("hermes", "agenda.sync")
    assert spec.id == "hermes" and hermes.AGENDA_JOB_ID == "e70bf027cefe"
    with pytest.raises(dispatch.RouteError) as caught:
        dispatch.check_params(capability, {"job_id": "outro"})
    assert caught.value.status_code == 422


def test_disabled_by_default(monkeypatch):
    monkeypatch.delenv("LOCAL_AGENT_HERMES_ENABLED", raising=False)
    monkeypatch.setenv("LOCAL_AGENTS_ENABLED", "true")
    registry.reset_cache()
    with pytest.raises(dispatch.RouteError) as caught:
        dispatch.resolve("hermes", "agenda.sync")
    assert caught.value.status_code == 503 and "LOCAL_AGENT_HERMES_ENABLED" in caught.value.detail
