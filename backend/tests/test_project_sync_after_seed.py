"""Seed do YAML e sincronização com o disco juntos (Fase 3): os curados casam com os descobertos, sem duplicar."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
from sqlalchemy import select

from app.models import Project
from app.seed.projects import seed_projects
from app.services import project_sync

GIT_ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.com",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.com",
}


def make_repo(path: Path) -> None:
    path.mkdir(parents=True)
    env = {**os.environ, **GIT_ENV}
    subprocess.run(["git", "-C", str(path), "init", "-b", "main"], check=True, capture_output=True, env=env)
    (path / "a.txt").write_text("x\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(path), "add", "a.txt"], check=True, capture_output=True, env=env)
    subprocess.run(["git", "-C", str(path), "commit", "-m", "base"], check=True, capture_output=True, env=env)


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    base = tmp_path / "home"
    pessoal, corp = base / "Pessoal", base / "Corp"
    pessoal.mkdir(parents=True)
    corp.mkdir()
    make_repo(pessoal / "StarLabs")
    make_repo(pessoal / "solto")
    monkeypatch.setenv("HOME", str(base))
    monkeypatch.setenv("DESKTOP_HOST_CONTROL_ENABLED", "true")
    monkeypatch.setenv("DESKTOP_ALLOWED_ROOTS", os.pathsep.join([str(pessoal), str(corp)]))
    monkeypatch.setenv("PROJECT_SCAN_ROOTS", f"pessoal={pessoal}:corp={corp}")
    monkeypatch.delenv("DESKTOP_HOST_AGENT_URL", raising=False)
    monkeypatch.delenv("PROJECT_SCAN_MAX_DEPTH", raising=False)
    return base


@pytest.fixture
def reference_dir(tmp_path: Path) -> Path:
    (tmp_path / "ref" / "configs").mkdir(parents=True)
    (tmp_path / "ref" / "configs" / "projects.json").write_text("[]", encoding="utf-8")
    return tmp_path / "ref"


def write_catalog(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    file = tmp_path / "projects.yaml"
    file.write_text(
        "projects:\n  - {id: StarLabs, name: StarLabs, aliases: [Estrela], path: ~/Pessoal/StarLabs, group: pessoal}\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("PROJECTS_CATALOG_FILE", str(file))
    return file


async def sync(factory) -> project_sync.SyncSummary:
    async with factory() as session:
        return await project_sync.sync_projects(session, trigger="api", actor_id=None)


async def seed(factory, reference_dir: Path, catalog: Path) -> None:
    async with factory() as session:
        await seed_projects(session, reference_dir, catalog)
        await session.commit()


async def rows(factory) -> list[Project]:
    async with factory() as session:
        return list((await session.execute(select(Project).order_by(Project.name))).scalars())


async def test_sync_antes_do_seed_e_o_seed_promove_sem_duplicar(
    session_factory, home, tmp_path, reference_dir, monkeypatch
):
    """Cenário de produção: o 1º sync criou tudo como `descoberto`; o seed corrigido promove os do YAML."""
    monkeypatch.setenv("PROJECTS_CATALOG_FILE", str(tmp_path / "ausente.yaml"))
    assert (await sync(session_factory)).novos == 2
    monkeypatch.setenv("PROJECTS_HOME", str(home))  # como o compose: HOME do host

    await seed(session_factory, reference_dir, write_catalog(tmp_path, monkeypatch))
    second = await sync(session_factory)

    by_name = {row.name: row for row in await rows(session_factory)}
    assert sorted(by_name) == ["StarLabs", "solto"] and second.novos == 0
    assert (by_name["StarLabs"].status, by_name["StarLabs"].discovered_source) == ("active", "yaml")
    assert by_name["StarLabs"].aliases == ["Estrela"] and by_name["StarLabs"].disk_status == "ativo"
    assert by_name["StarLabs"].path_canonical == str(home / "Pessoal" / "StarLabs")
    assert (by_name["solto"].status, by_name["solto"].discovered_source) == ("descoberto", "disco")


async def test_seed_antes_do_sync_nao_duplica_com_o_home_do_host(
    session_factory, home, tmp_path, reference_dir, monkeypatch
):
    monkeypatch.setenv("PROJECTS_HOME", str(home))
    await seed(session_factory, reference_dir, write_catalog(tmp_path, monkeypatch))

    summary = await sync(session_factory)

    by_name = {row.name: row for row in await rows(session_factory)}
    assert sorted(by_name) == ["StarLabs", "solto"] and summary.novos == 1
    assert (by_name["StarLabs"].status, by_name["StarLabs"].disk_status) == ("active", "ativo")
