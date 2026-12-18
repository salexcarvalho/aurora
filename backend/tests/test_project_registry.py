"""Catálogo de projetos: aliases, seed idempotente, GET /api/projects e git service."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from app.models import AgentMemory, Project, Task
from app.seed.projects import seed_projects
from app.services import project_git
from app.services.project_aliases import (
    ProjectCatalogFileError,
    expand_path,
    load_catalog,
    normalize,
    normalize_workspace,
    resolve_project,
)

REPO_ROOT = Path(__file__).resolve().parents[2]

CATALOG_YAML = """
version: 1
projects:
  - id: agentsia
    name: Agentsia
    aliases: [Magnetus]
    path: ~/Pessoal/agentsia
    remote: git@github.com:acme/agentsia.git
    provider: github
    default_branch: main
    test_cmd: "pytest -q"
    lint_cmd: null
    risk: normal
    orca_repo: agentsia
    group: pessoal
  - id: financeiro
    name: Financeiro
    aliases: [Bússola]
    path: ~/Pessoal/financeiro
    provider: azure
    risk: restricted
    group: corp
  - id: scoutmanager
    name: ScoutManager
    aliases: [Scout]
  - id: aurora
    name: Aurora
    aliases: [Aurora, Aurora Command Center]
    path: ~/Pessoal/aurora
"""


@pytest.fixture
def catalog_file(tmp_path, monkeypatch):
    monkeypatch.setenv("PROJECTS_HOME", str(tmp_path / "home"))
    path = tmp_path / "projects.yaml"
    path.write_text(CATALOG_YAML, encoding="utf-8")
    return path


@pytest.fixture
def reference_dir(tmp_path):
    configs = tmp_path / "ref" / "configs"
    configs.mkdir(parents=True)
    legacy = [{"name": "ARS Digital"}, {"name": "InfraVision"}, {"name": "Aurora Command Center"}]
    (configs / "projects.json").write_text(json.dumps(legacy), encoding="utf-8")
    return tmp_path / "ref"


# --- aliases ---------------------------------------------------------------


def test_normalize_ignores_case_and_accents():
    assert normalize("  Bússola ") == normalize("BUSSOLA") == "bussola"


def test_resolve_required_aliases(catalog_file):
    entries = load_catalog(catalog_file)

    assert resolve_project("Magnetus", entries).id == "agentsia"
    assert resolve_project("Bússola", entries).name == "Financeiro"
    assert resolve_project("bussola", entries).name == "Financeiro"
    assert resolve_project("Scout", entries).name == "ScoutManager"
    assert resolve_project("Aurora", entries).id == "aurora"
    assert resolve_project("scoutmanager", entries).id == "scoutmanager"
    assert resolve_project("inexistente", entries) is None
    assert resolve_project("", entries) is None


def test_resolve_prefers_id_over_alias():
    class Item:
        def __init__(self, id, name, aliases):
            self.id, self.name, self.aliases = id, name, aliases

    shadow = Item("a", "Alpha", ["beta"])
    real = Item("beta", "Beta", [])

    assert resolve_project("beta", [shadow, real]) is real


def test_catalog_expands_home(catalog_file, tmp_path):
    entries = {entry.id: entry for entry in load_catalog(catalog_file)}

    assert entries["agentsia"].path == str(tmp_path / "home" / "Pessoal" / "agentsia")
    assert entries["scoutmanager"].path is None
    assert entries["financeiro"].risk == "restricted"
    assert expand_path("~") == str(tmp_path / "home")


@pytest.mark.parametrize(
    "content",
    ["projects: nada", "version: 1", "projects:\n  - id: x\n    name: X\n    provider: gitlab\n"],
)
def test_catalog_rejects_malformed(tmp_path, content):
    path = tmp_path / "bad.yaml"
    path.write_text(content, encoding="utf-8")

    with pytest.raises(ProjectCatalogFileError):
        load_catalog(path)


def test_catalog_rejects_duplicate_ids(tmp_path):
    path = tmp_path / "dup.yaml"
    path.write_text("projects:\n  - {id: a, name: A}\n  - {id: A, name: B}\n", encoding="utf-8")

    with pytest.raises(ProjectCatalogFileError):
        load_catalog(path)


def test_real_catalog_aliases_when_present():
    real = REPO_ROOT / "config" / "projects.yaml"
    if not real.exists():
        pytest.skip("config/projects.yaml ainda não existe")
    entries = load_catalog(real)

    def match(name: str) -> set[str]:
        found = resolve_project(name, entries)
        assert found is not None, name
        return {normalize(found.id), normalize(found.name)}

    assert "example-app" in match("exemplo")
    assert "example-api" in match("api de exemplo")
    assert "example-corp-portal" in match("portal corporativo")


# --- workspace (override do .code-workspace, Estúdio v2) -----------------------------------------------------------


@pytest.mark.parametrize(
    ("project_path", "value", "expected"),
    [
        ("/h/Corp/p/api", None, None),
        ("/h/Corp/p/api", "  ", None),
        ("/h/Corp/p/api", "api.code-workspace", "api.code-workspace"),
        ("/h/Corp/p/api", "../produto.CODE-WORKSPACE", "../produto.CODE-WORKSPACE"),
        ("/h/Corp/p/api", "./a/../b.code-workspace", "b.code-workspace"),
        ("/h/Corp/p/api", "..\\produto.code-workspace", "../produto.code-workspace"),
        ("/h/Corp/p/api", "/h/Corp/p/produto.code-workspace", "../produto.code-workspace"),
    ],
)
def test_normalize_workspace_vira_relativo_a_raiz_do_projeto(project_path, value, expected):
    assert normalize_workspace(project_path, value) == expected


@pytest.mark.parametrize(
    ("project_path", "value"),
    [
        ("/h/p", "projeto.json"),
        ("/h/p", "-x.code-workspace"),
        ("/h/p", "a\nb.code-workspace"),
        (None, "/h/p/x.code-workspace"),
        ("/h/p", "/h/" + "d" * 301 + ".code-workspace"),
    ],
)
def test_normalize_workspace_recusa_valor_invalido(project_path, value):
    with pytest.raises(ValueError):
        normalize_workspace(project_path, value)


def test_catalog_workspace_absoluto_com_home_vira_relativo(tmp_path, monkeypatch):
    monkeypatch.setenv("PROJECTS_HOME", str(tmp_path / "home"))
    path = tmp_path / "ws.yaml"
    path.write_text(
        "projects:\n"
        "  - {id: a, name: A, path: ~/Corp/p/api, workspace: ~/Corp/p/p.code-workspace}\n"
        "  - {id: b, name: B, path: ~/Corp/b, workspace: b.code-workspace}\n"
        "  - {id: c, name: C}\n",
        encoding="utf-8",
    )
    entries = {entry.id: entry for entry in load_catalog(path)}

    assert entries["a"].workspace == "../p.code-workspace"
    assert entries["b"].workspace == "b.code-workspace" and entries["c"].workspace is None


def test_catalog_workspace_invalido_invalida_o_arquivo(tmp_path):
    path = tmp_path / "bad-ws.yaml"
    path.write_text("projects:\n  - {id: a, name: A, path: /x, workspace: leia-me.md}\n", encoding="utf-8")

    with pytest.raises(ProjectCatalogFileError):
        load_catalog(path)


async def test_seed_grava_e_limpa_o_workspace(session_factory, tmp_path, reference_dir, monkeypatch):
    monkeypatch.setenv("PROJECTS_HOME", str(tmp_path / "home"))
    path = tmp_path / "ws-seed.yaml"
    path.write_text(
        "projects:\n  - {id: a, name: A, path: ~/m/api, workspace: ../p.code-workspace, group: corp}\n",
        encoding="utf-8",
    )
    async with session_factory() as session:
        await seed_projects(session, reference_dir, path)
        await session.commit()
        assert (await session.get(Project, "a")).workspace == "../p.code-workspace"
    path.write_text("projects:\n  - {id: a, name: A, path: ~/m/api, group: corp}\n", encoding="utf-8")
    async with session_factory() as session:
        await seed_projects(session, reference_dir, path)
        await session.commit()
        assert (await session.get(Project, "a")).workspace is None  # remover do YAML remove o override


# --- seed ------------------------------------------------------------------


async def test_seed_upserts_and_is_idempotent(session_factory, catalog_file, reference_dir):
    async with session_factory() as session:
        first = await seed_projects(session, reference_dir, catalog_file)
        await session.commit()
    async with session_factory() as session:
        second = await seed_projects(session, reference_dir, catalog_file)
        await session.commit()
        rows = {p.id: p for p in (await session.execute(select(Project))).scalars().all()}

    assert first["upserted"] == second["upserted"] == 4
    assert sorted(rows) == ["agentsia", "aurora", "financeiro", "scoutmanager"]
    assert rows["agentsia"].aliases == ["Magnetus"]
    assert rows["agentsia"].provider == "github"
    assert rows["agentsia"].test_cmd == "pytest -q"
    assert rows["agentsia"].project_group == "pessoal"
    assert rows["financeiro"].risk == "restricted"
    assert rows["scoutmanager"].risk == "normal"


async def test_seed_removes_fictitious_and_nulls_fks(session_factory, catalog_file, reference_dir):
    async with session_factory() as session:
        fake = Project(id="fake-1", name="InfraVision", priority="high", status="active")
        kept = Project(id="user-1", name="Projeto do Usuário")
        legacy_aurora = Project(id="uuid-j", name="Aurora Command Center", priority="high", status="mvp")
        session.add_all([fake, kept, legacy_aurora])
        await session.flush()
        session.add_all(
            [
                Task(id="t-fake", title="x", project_id="fake-1", project_name="InfraVision"),
                Task(id="t-aurora", title="y", project_id="uuid-j", project_name="Aurora Command Center"),
                AgentMemory(id="m-fake", content="c", project_id="fake-1"),
            ]
        )
        await session.commit()

    async with session_factory() as session:
        result = await seed_projects(session, reference_dir, catalog_file)
        await session.commit()
        names = {p.name for p in (await session.execute(select(Project))).scalars().all()}
        fake_task = await session.get(Task, "t-fake")
        aurora_task = await session.get(Task, "t-aurora")
        memory = await session.get(AgentMemory, "m-fake")
        aurora = await session.get(Project, "aurora")
        old_aurora = await session.get(Project, "uuid-j")

    assert result["removed"] == ["InfraVision"]
    assert "InfraVision" not in names and "Projeto do Usuário" in names
    assert fake_task.project_id is None and fake_task.project_name == "InfraVision"
    assert memory.project_id is None
    assert aurora_task.project_id == "aurora"
    assert (aurora.priority, aurora.status) == ("high", "mvp")
    assert old_aurora is None


async def test_seed_missing_catalog_changes_nothing(session_factory, tmp_path, reference_dir):
    async with session_factory() as session:
        session.add(Project(id="fake-1", name="InfraVision"))
        await session.commit()
    async with session_factory() as session:
        result = await seed_projects(session, reference_dir, tmp_path / "nao-existe.yaml")
        await session.commit()
        remaining = (await session.execute(select(Project))).scalars().all()

    assert result["skipped"] is True
    assert [p.name for p in remaining] == ["InfraVision"]


# --- git service + endpoint -------------------------------------------------


def _init_repo(path: Path) -> Path:
    path.mkdir(parents=True)
    run = ["git", "-C", str(path), "-c", "user.name=T", "-c", "user.email=t@example.com"]
    subprocess.run([*run, "init", "-q", "-b", "main"], check=True, capture_output=True)
    (path / "a").write_text("a", encoding="utf-8")
    subprocess.run([*run, "add", "a"], check=True, capture_output=True)
    subprocess.run([*run, "commit", "-q", "-m", "init"], check=True, capture_output=True)
    return path


async def test_collect_git_status_local(tmp_path):
    repo = _init_repo(tmp_path / "repo")

    result = await project_git.collect_git_status([str(repo), str(repo)])

    status, error = result[str(repo)]
    assert error is None and status["branch"] == "main"


async def test_collect_git_status_without_host_agent(tmp_path, monkeypatch):
    monkeypatch.delenv("DESKTOP_HOST_AGENT_URL", raising=False)
    missing = str(tmp_path / "nao-existe")

    result = await project_git.collect_git_status([missing])

    assert result[missing] == (None, project_git.LOCAL_UNAVAILABLE)


async def test_collect_git_status_via_host_agent(tmp_path, monkeypatch):
    missing = str(tmp_path / "nao-existe")
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        seen["token"] = request.headers.get("X-Host-Agent-Token")
        return httpx.Response(200, json={"items": {missing: {"branch": "dev", "worktrees": []}}})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        project_git.httpx,
        "AsyncClient",
        lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw),
    )
    monkeypatch.setenv("DESKTOP_HOST_AGENT_URL", "http://host:9/")
    monkeypatch.setenv("DESKTOP_HOST_AGENT_TOKEN", "tok")

    result = await project_git.collect_git_status([missing])

    assert result[missing][0]["branch"] == "dev"
    assert seen == {"url": "http://host:9/host/projects/git-status", "body": {"paths": [missing]}, "token": "tok"}


async def test_collect_git_status_host_agent_failure(tmp_path, monkeypatch):
    missing = str(tmp_path / "nao-existe")

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom")

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        project_git.httpx,
        "AsyncClient",
        lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw),
    )
    monkeypatch.setenv("DESKTOP_HOST_AGENT_URL", "http://host:9")

    status, error = (await project_git.collect_git_status([missing]))[missing]

    assert status is None and "ConnectError" in error


async def test_list_projects_endpoint_includes_catalog_and_git(client, session_factory, tmp_path, monkeypatch):
    repo = _init_repo(tmp_path / "repo")
    monkeypatch.delenv("DESKTOP_HOST_AGENT_URL", raising=False)
    async with session_factory() as session:
        session.add(
            Project(id="repo", name="Repo", aliases=["R"], path=str(repo), provider="github", risk="restricted")
        )
        session.add(Project(id="remoto", name="Remoto", path=str(tmp_path / "nao-existe")))
        session.add(Project(id="semcaminho", name="Sem Caminho"))
        await session.commit()

    body = (await client.get("/api/projects")).json()
    by_id = {item["id"]: item for item in body}

    assert by_id["repo"]["git"]["branch"] == "main"
    assert by_id["repo"]["git"]["last_commit"]["subject"] == "init"
    assert by_id["repo"]["aliases"] == ["R"] and by_id["repo"]["risk"] == "restricted"
    assert by_id["remoto"]["git"] is None and by_id["remoto"]["git_error"]
    assert by_id["semcaminho"]["git"] is None and by_id["semcaminho"]["git_error"] is None
    assert {"id", "name", "priority", "status", "next_action"} <= set(by_id["repo"])

    skipped = (await client.get("/api/projects?git=false")).json()
    assert all(item["git"] is None and item["git_error"] is None for item in skipped)
