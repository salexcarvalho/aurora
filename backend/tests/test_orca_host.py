"""Testes da execução via Orca (host agent): validação, estado e endpoints. Sem chamar o orca de verdade."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.host_agent import app as agent_app
from app.services import approval_token, desktop_host, orca_exec, orca_host

FIXTURES = Path(__file__).parent / "fixtures" / "orca"
TOKEN = "test-token-123"
SECRET = "approval-secret-" + "x" * 32
DISPATCH = "/host/orca/dispatch"
STATUS = "/host/orca/status"
WT_PATH = "/home/user/orca/aurora/Aurora-Exemplo"


def _tail(name: str) -> list[str]:
    return (FIXTURES / f"{name}.txt").read_text(encoding="utf-8").splitlines()


def _json(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# infer_state — fixtures com estrutura real do TUI e texto neutro
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fixture", "agent_state", "expected"),
    [
        ("tail_running", None, "running"),
        ("tail_running", "working", "running"),
        ("tail_waiting_bg", "done", "running"),
        ("tail_real_done", "done", "idle_done"),
        ("tail_real_done", None, "idle_done"),
        ("tail_idle_done", "done", "idle_done"),
        ("tail_idle_done", None, "idle_done"),
        ("tail_asking_box", "working", "asking"),
        ("tail_asking_box_plain", None, "asking"),
        ("tail_asking_text", "done", "asking"),
        ("tail_error", "done", "error"),
        ("tail_error_traceback", None, "error"),
        ("tail_error_then_running", None, "running"),
        ("tail_shell", None, "unknown"),
        ("tail_shell", "done", "idle_done"),
    ],
)
def test_infer_state(fixture, agent_state, expected):
    assert orca_exec.infer_state(_tail(fixture), agent_state) == expected


def test_infer_state_empty_and_raw_signals():
    assert orca_exec.infer_state([], None) == "unknown"
    assert orca_exec.infer_state([], "working") == "running"
    assert orca_exec.infer_state([], "blocked") == "asking"
    assert orca_exec.infer_state(["", "  "], "failed") == "error"


def test_old_question_before_spinner_is_not_asking():
    lines = ["Do you want to proceed?", "  ❯ 1. Yes", "    2. No", "✻ Trabalhando… (5s)", "❯"]
    assert orca_exec.infer_state(lines, None) == "running"


def test_is_aurora_branch():
    assert orca_exec.is_aurora_branch("aurora/feat-x")
    assert orca_exec.is_aurora_branch("aurora/feat/x_1.2")
    for bad in ("main", "feat/aurora/x", "aurora/", "aurora/../x", "aurora//x", "aurora/x.lock", "aurora/x y", None):
        assert not orca_exec.is_aurora_branch(bad)


def test_parse_helpers_with_fixtures():
    created = orca_exec.parse_create_result(_json("worktree_create"))
    assert created == {"worktree_path": "/home/user/orca/aurora/Aurora-Novo", "terminal_handle": "term_novo-0001"}
    assert orca_exec.parse_create_result({"result": {}}) == {"worktree_path": None, "terminal_handle": None}
    assert orca_exec.parse_create_result("lixo") == {"worktree_path": None, "terminal_handle": None}
    # prefere o terminal do agente (e o mais recente) ao shell comum
    assert orca_exec.terminal_handle_for(_json("terminal_list"), WT_PATH) == "term_agent-0002"
    assert orca_exec.terminal_handle_for(_json("terminal_list"), "/nao/existe") is None
    tail = orca_exec.terminal_tail(_json("terminal_read"))
    assert tail == ["● Exemplo em andamento.", "✻ Pensando… (3s)", "─" * 20, "❯", "─" * 20]
    assert orca_exec.parse_dirty(" M a.py\n?? b.py\n") == (2, ["a.py", "b.py"])
    rows = orca_exec.worktree_rows(_json("worktree_ps"))
    assert orca_exec.agent_state_of(orca_exec.find_worktree(rows, WT_PATH)) == "working"
    assert orca_exec.pr_url_of(orca_exec.find_worktree(rows, WT_PATH)) == "https://example.invalid/pr/7"


# ---------------------------------------------------------------------------
# endpoints
# ---------------------------------------------------------------------------


class FakeOrca:
    """Substitui `orca_host._exec`: responde por subcomando e registra os argv."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.responses: dict[str, tuple[int, str, str]] = {
            "worktree ps": (0, json.dumps(_json("worktree_ps")), ""),
            "worktree create": (0, json.dumps(_json("worktree_create")), ""),
            "terminal list": (0, json.dumps(_json("terminal_list")), ""),
            "terminal read": (0, json.dumps(_json("terminal_read")), ""),
            "git rev-list": (0, "3\n", ""),
            "git status": (0, " M app/a.py\n?? novo.py\n", ""),
        }

    async def __call__(self, argv, *, timeout, env=None, cwd=None):
        self.calls.append(list(argv))
        if argv[0].endswith("orca-ide"):
            key = " ".join(argv[1:3])
        else:
            key = f"git {argv[3]}"
        return self.responses.get(key, (1, "", "sem resposta"))

    def orca_calls(self) -> list[list[str]]:
        return [c for c in self.calls if c[0].endswith("orca-ide")]


@pytest.fixture
def fake(monkeypatch, tmp_path):
    binary = tmp_path / "orca-ide"
    binary.write_text("#!/bin/sh\n")
    binary.chmod(0o755)
    monkeypatch.setattr(orca_host, "ORCA_BIN", binary)
    fake_orca = FakeOrca()
    monkeypatch.setattr(orca_host, "_exec", fake_orca)
    return fake_orca


@pytest.fixture
def catalog(monkeypatch, tmp_path):
    normal = tmp_path / "normal-repo"
    restricted = tmp_path / "corp-repo"
    normal.mkdir()
    restricted.mkdir()
    yaml_file = tmp_path / "projects.yaml"
    yaml_file.write_text(
        "version: 1\nprojects:\n"
        f"- id: aurora\n  name: aurora\n  path: {normal}\n  default_branch: main\n  risk: normal\n  orca_repo: aurora\n"
        f"- id: cliente\n  name: cliente\n  path: {restricted}\n  default_branch: develop\n  risk: restricted\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("PROJECTS_CATALOG_FILE", str(yaml_file))
    return {"normal": str(normal), "restricted": str(restricted)}


@pytest.fixture(autouse=True)
def secrets(monkeypatch):
    monkeypatch.setenv("HOST_AGENT_APPROVAL_SECRET", SECRET)
    monkeypatch.setenv("DESKTOP_HOST_AGENT_TOKEN", TOKEN)
    approval_token.reset_replay_cache()


@pytest_asyncio.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=agent_app), base_url="http://agent") as c:
        yield c


def _body(repo: str, **over) -> dict:
    body = {
        "repo_path": repo,
        "name": "Aurora-Novo",
        "base_branch": "main",
        "branch": "aurora/novo",
        "prompt": "Ajuste a função de exemplo.",
        "model": "claude-sonnet-4-5",
        "effort": "medium",
    }
    body.update(over)
    return body


def _signed(path: str, body: dict | None) -> dict:
    token = approval_token.issue("orca-dispatch", desktop_host.approval_payload(path, body))
    return {"X-Host-Agent-Token": TOKEN, approval_token.APPROVAL_HEADER: token}


async def _dispatch(client, body: dict, headers: dict | None = None):
    return await client.post(DISPATCH, json=body, headers=_signed(DISPATCH, body) if headers is None else headers)


async def test_dispatch_ok_uses_worktree_create_with_list_argv(client, fake, catalog):
    r = await _dispatch(client, _body(catalog["normal"]))
    assert r.status_code == 200, r.text
    assert r.json() == {
        "ok": True,
        "worktree_path": "/home/user/orca/aurora/Aurora-Novo",
        "branch": "aurora/novo",
        "name": "Aurora-Novo",
        "terminal_handle": "term_novo-0001",
    }
    ps_call, create_call = fake.orca_calls()
    assert ps_call[1:3] == ["worktree", "ps"]
    assert create_call[0] == str(orca_host.ORCA_BIN)
    assert create_call[1:3] == ["worktree", "create"]
    assert create_call[create_call.index("--repo") + 1] == f"path:{catalog['normal']}"
    assert create_call[create_call.index("--branch") + 1] == "aurora/novo"
    assert create_call[create_call.index("--agent") + 1] == "claude"
    assert create_call[create_call.index("--surface") + 1] == "terminal"
    assert create_call[-1] == "--json"


async def test_dispatch_refuses_restricted_project(client, fake, catalog):
    r = await _dispatch(client, _body(catalog["restricted"]))
    assert r.status_code == 403
    assert fake.calls == []


async def test_dispatch_refuses_repo_outside_catalog(client, fake, catalog, tmp_path):
    r = await _dispatch(client, _body(str(tmp_path)))
    assert r.status_code == 403
    assert fake.calls == []


async def test_dispatch_requires_approval_token(client, fake, catalog):
    body = _body(catalog["normal"])
    assert (await _dispatch(client, body, headers={"X-Host-Agent-Token": TOKEN})).status_code == 403
    assert (await _dispatch(client, body, headers={})).status_code == 401
    bad = {"X-Host-Agent-Token": TOKEN, approval_token.APPROVAL_HEADER: "invalido"}
    assert (await _dispatch(client, body, headers=bad)).status_code == 403
    assert fake.calls == []


async def test_dispatch_approval_bound_to_action_and_body(client, fake, catalog):
    body = _body(catalog["normal"])
    other = {**_body(catalog["normal"], prompt="Outro pedido.")}
    assert (await _dispatch(client, body, headers=_signed(DISPATCH, other))).status_code == 403
    wrong_action = approval_token.issue("run-agent", desktop_host.approval_payload(DISPATCH, body))
    headers = {"X-Host-Agent-Token": TOKEN, approval_token.APPROVAL_HEADER: wrong_action}
    assert (await _dispatch(client, body, headers=headers)).status_code == 403
    assert fake.calls == []


@pytest.mark.parametrize(
    "over",
    [
        {"branch": "feat/novo"},
        {"branch": "main"},
        {"branch": "aurora/../x"},
        {"effort": "extreme"},
        {"prompt": "   "},
        {"prompt": "x" * (orca_exec.MAX_PROMPT_CHARS + 1)},
        {"name": "com espaço; rm -rf"},
        {"model": "$(whoami)"},
        {"base_branch": "--upload-pack=x"},
    ],
)
async def test_dispatch_validation_400(client, fake, catalog, over):
    r = await _dispatch(client, _body(catalog["normal"], **over))
    assert r.status_code == 400
    assert fake.calls == []


async def test_dispatch_duplicate_name_409(client, fake, catalog):
    r = await _dispatch(client, _body(catalog["normal"], name="aurora-exemplo"))
    assert r.status_code == 409
    assert [c[2] for c in fake.orca_calls()] == ["ps"]


async def test_dispatch_duplicate_branch_409(client, fake, catalog):
    r = await _dispatch(client, _body(catalog["normal"], branch="aurora/exemplo"))
    assert r.status_code == 409
    assert all(c[2] != "create" for c in fake.orca_calls())


async def test_dispatch_cli_failure_502_and_unavailable_503(client, fake, catalog, monkeypatch, tmp_path):
    fake.responses["worktree create"] = (1, "", "falhou")
    assert (await _dispatch(client, _body(catalog["normal"]))).status_code == 502
    monkeypatch.setattr(orca_host, "ORCA_BIN", tmp_path / "ausente")
    r = await _dispatch(client, _body(catalog["normal"]))
    assert r.status_code == 503
    assert r.json()["detail"] == orca_host.PUBLIC_REASON[orca_host.REASON_CLI_MISSING]
    assert str(tmp_path) not in r.text


async def test_cli_errors_never_leak_paths_or_stderr_through_the_host_routes(
    client, fake, catalog, monkeypatch, tmp_path
):
    secret = "/home/outro/segredo/stderr"
    fake.responses["worktree create"] = (1, "", secret)
    r = await _dispatch(client, _body(catalog["normal"]))
    assert r.status_code == 502 and secret not in r.text
    assert r.json()["detail"] == orca_host.PUBLIC_REASON[orca_host.REASON_CLI_FAILED]

    monkeypatch.setattr(orca_host, "ORCA_BIN", tmp_path / "ausente")
    status = await client.post(STATUS, json={"worktree_path": WT_PATH}, headers={"X-Host-Agent-Token": TOKEN})
    assert status.status_code == 503 and str(tmp_path) not in status.text
    assert status.json()["detail"] == orca_host.PUBLIC_REASON[orca_host.REASON_CLI_MISSING]

    (tmp_path / "quebrado").symlink_to(tmp_path / "apagado")
    monkeypatch.setattr(orca_host, "ORCA_BIN", tmp_path / "quebrado")
    status = await client.post(STATUS, json={"worktree_path": WT_PATH}, headers={"X-Host-Agent-Token": TOKEN})
    assert status.status_code == 503 and str(tmp_path) not in status.text


async def test_validation_errors_keep_their_own_message_on_the_host_routes(client, fake, catalog):
    r = await _dispatch(client, _body(catalog["normal"], branch="aurora/exemplo"))
    assert r.status_code == 409 and r.json()["detail"] == "Já existe worktree com esse nome ou branch."


async def test_status_read_only_without_approval(client, fake, catalog):
    r = await client.post(STATUS, json={"worktree_path": WT_PATH}, headers={"X-Host-Agent-Token": TOKEN})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["branch"] == "aurora/exemplo"
    assert data["ahead"] == 3
    assert data["base_branch"] == "main"
    assert data["dirty_count"] == 2
    assert data["dirty_files"] == ["app/a.py", "novo.py"]
    assert data["agent_state"] == "working"
    assert data["state"] == "running"
    assert data["terminal_handle"] == "term_agent-0002"
    assert data["pr_url"] == "https://example.invalid/pr/7"
    assert data["tail"][-1] == "─" * 20
    assert data["checked_at"]
    # somente leitura: nada além de ps/list/read e git de consulta
    assert {tuple(c[1:3]) for c in fake.orca_calls()} == {
        ("worktree", "ps"),
        ("terminal", "list"),
        ("terminal", "read"),
    }
    assert {c[3] for c in fake.calls if c[0] == "git"} == {"rev-list", "status"}


async def test_status_requires_static_token(client, fake):
    assert (await client.post(STATUS, json={"worktree_path": WT_PATH})).status_code == 401
    wrong = await client.post(STATUS, json={"worktree_path": WT_PATH}, headers={"X-Host-Agent-Token": "x"})
    assert wrong.status_code == 401


async def test_status_unknown_worktree_404(client, fake, catalog):
    r = await client.post(STATUS, json={"worktree_path": "/nao/existe"}, headers={"X-Host-Agent-Token": TOKEN})
    assert r.status_code == 404


async def test_status_degrades_when_terminal_and_git_fail(client, fake, catalog):
    fake.responses["terminal list"] = (1, "", "erro")
    fake.responses["git rev-list"] = (128, "", "erro")
    r = await client.post(STATUS, json={"worktree_path": WT_PATH}, headers={"X-Host-Agent-Token": TOKEN})
    data = r.json()
    assert r.status_code == 200
    assert data["tail"] == [] and data["terminal_handle"] is None and data["ahead"] is None
    assert data["state"] == "running"  # estado cru do Orca ainda decide


# V5: o único push do host é o `git push` de branch aprovado (ver test_git_push.py); não passa pelo Orca.
APPROVED_PUSH_ROUTES = {"/host/git/push", "/host/git/push-preview"}


def test_no_dangerous_orca_operations_exposed():
    paths = {getattr(route, "path", "") for route in agent_app.routes} - APPROVED_PUSH_ROUTES
    assert not [p for p in paths if "send" in p or "rm" in p.split("/") or "push" in p or "merge" in p]
    source = Path(orca_host.__file__).read_text(encoding="utf-8")
    for forbidden in ('"send"', '"rm"', '"push"', '"merge"'):
        assert forbidden not in source


# ---------------------------------------------------------------------------
# cliente do backend (desktop_host)
# ---------------------------------------------------------------------------


async def test_client_calls_use_agent_and_approval(monkeypatch):
    seen: list[tuple] = []

    async def fake_via_agent(method, path, payload=None, *, approval_action=None):
        seen.append((method, path, payload, approval_action))
        return {"ok": True}

    monkeypatch.setattr(desktop_host, "_via_agent", fake_via_agent)
    monkeypatch.setenv("DESKTOP_HOST_AGENT_URL", "http://agent")
    await desktop_host.orca_dispatch(**{k: v for k, v in _body("/r").items()})
    await desktop_host.orca_status(WT_PATH)
    assert seen[0][:2] == ("POST", DISPATCH) and seen[0][3] == "orca-dispatch"
    assert seen[0][2]["branch"] == "aurora/novo"
    assert seen[1] == ("POST", STATUS, {"worktree_path": WT_PATH}, None)


async def test_client_without_agent_url_is_unavailable(monkeypatch):
    monkeypatch.delenv("DESKTOP_HOST_AGENT_URL", raising=False)
    with pytest.raises(desktop_host.DesktopHostUnavailable):
        await desktop_host.orca_status(WT_PATH)


async def test_client_dispatch_refuses_without_user_confirmation(monkeypatch):
    monkeypatch.setenv("DESKTOP_HOST_AGENT_URL", "http://agent")
    with pytest.raises(desktop_host.DesktopHostError):
        await desktop_host.orca_dispatch(**_body("/r"))
