"""Executor do agente `orca`: `orca_host.run_orca_json` mockado (nenhum `orca-ide` roda de verdade)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.host_local import dispatch, models, registry
from app.host_local.executors import orca
from app.services import orca_host

PROJECT_ID = "a" * 24
ROOT = "/home/u/Pessoal/aurora"
REPO = "repo-1"


def _row(path, name, repo=REPO, archived=False):
    return {"path": path, "displayName": name, "repoId": repo, "isArchived": archived}


class FakeOrca:
    def __init__(self):
        self.calls: list[list[str]] = []
        self.rows = [
            _row(ROOT, "aurora"),
            _row("/home/u/orca/aurora/feat-a", "feat-a"),
            _row("/home/u/orca/aurora/velha", "velha", archived=True),
            _row("/home/u/Pessoal/outro", "outro", repo="repo-2"),
        ]
        self.runtime_state = "ready"
        self.activated = True
        self.error: orca_host.OrcaHostError | None = None

    async def __call__(self, args):
        self.calls.append(args)
        if self.error:
            raise self.error
        if args[:2] == ["worktree", "ps"]:
            return {"ok": True, "result": {"worktrees": self.rows}}
        if args[:2] == ["worktree", "activate"]:
            return {"ok": True, "result": {"activated": self.activated}}
        return {"ok": True, "result": {"runtime": {"state": self.runtime_state}}}


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setenv("LOCAL_AGENTS_ENABLED", "true")
    monkeypatch.setenv("LOCAL_AGENT_ORCA_ENABLED", "true")
    registry.reset_cache()
    fake_orca = FakeOrca()
    monkeypatch.setattr(orca.orca_host, "run_orca_json", fake_orca)
    monkeypatch.setattr(orca, "resolve_project", lambda pid: (SimpleNamespace(name="aurora"), ROOT_PATH))
    return fake_orca


class _Path(str):
    """`str(path)` é o que o executor usa; basta um objeto que imprime o caminho."""


ROOT_PATH = _Path(ROOT)


async def _run(verb, params):
    spec, capability = dispatch.resolve("orca", verb)
    return await dispatch.execute(spec, capability, dispatch.check_params(capability, params))


async def test_app_open_ok_only_when_runtime_is_ready(fake):
    result = await _run("app.open", {})
    assert result.status == "ok" and result.risk == "R1" and result.evidence == {"app": "orca", "runtime": "ready"}
    assert fake.calls == [["open"]]
    fake.runtime_state = "starting"
    assert (await _run("app.open", {})).status == "unverified"


async def test_project_open_activates_the_path_orca_reported(fake):
    result = await _run("project.open", {"project_id": PROJECT_ID})
    assert result.status == "ok" and result.evidence == {"project": "aurora", "worktree": "aurora"}
    assert fake.calls[-1] == ["worktree", "activate", "--worktree", f"path:{ROOT}"]
    assert "Abri aurora no Orca" in result.speech


async def test_project_open_without_confirmation_is_unverified(fake):
    fake.activated = False
    result = await _run("project.open", {"project_id": PROJECT_ID})
    assert result.status == "unverified" and result.error_code == models.UNVERIFIED


async def test_project_not_registered_in_orca(fake):
    fake.rows = [_row("/home/u/Pessoal/outro", "outro", repo="repo-2")]
    result = await _run("project.open", {"project_id": PROJECT_ID})
    assert result.status == "error" and result.error_code == models.APP_NOT_FOUND
    assert "não está registrado no Orca" in result.speech
    assert all(call[:2] != ["worktree", "activate"] for call in fake.calls)


async def test_worktree_list_counts_same_repo_without_archived(fake):
    result = await _run("worktree.list", {"project_id": PROJECT_ID})
    assert result.status == "ok" and result.untrusted is True
    assert result.evidence["count"] == 2 and result.evidence["worktrees"] == ["aurora", "feat-a"]
    assert result.speech == "aurora tem 2 worktrees no Orca: aurora, feat-a."
    assert all(call[0] != "worktree" or call[1] == "ps" for call in fake.calls)  # somente leitura


async def test_worktree_list_speech_truncates_long_lists(fake):
    fake.rows = [_row(ROOT, "aurora")] + [_row(f"/w/{i}", f"w{i}") for i in range(6)]
    result = await _run("worktree.list", {"project_id": PROJECT_ID})
    assert result.evidence["count"] == 7 and "e mais 2" in result.speech


@pytest.mark.parametrize(
    ("status_code", "expected", "code"),
    [(503, "unavailable", models.HOST_UNAVAILABLE), (502, "error", models.INTERNAL)],
)
async def test_orca_errors_become_typed_results_without_leaking_cli_output(fake, status_code, expected, code):
    fake.error = orca_host.OrcaHostError(status_code, "stderr secreto /home/u/segredo")
    result = await _run("worktree.list", {"project_id": PROJECT_ID})
    assert result.status == expected and result.error_code == code
    assert "segredo" not in result.speech


@pytest.mark.parametrize("body", [{}, {"project_id": "x"}, {"project_id": PROJECT_ID, "worktree": "a;b"}])
async def test_project_open_rejects_invalid_params(fake, body):
    with pytest.raises(dispatch.RouteError):
        await _run("project.open", body)
    assert fake.calls == []


async def test_disabled_flag_gives_actionable_503(fake, monkeypatch):
    monkeypatch.setenv("LOCAL_AGENT_ORCA_ENABLED", "false")
    with pytest.raises(dispatch.RouteError) as info:
        dispatch.resolve("orca", "app.open")
    assert info.value.status_code == 503 and "LOCAL_AGENT_ORCA_ENABLED" in info.value.detail
