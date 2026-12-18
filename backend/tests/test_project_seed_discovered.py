"""Seed do YAML sobre linhas já descobertas pelo disco (Fase 3): promove sem duplicar e preserva a descoberta.

Causa do banco vazio em produção: no container o YAML não era achado (`catalog_path`), então o seed era ignorado e
os projetos curados nunca entraram; o primeiro sync os criou como `descoberto`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import func, select

import app.services.project_aliases as project_aliases
from app.models import AgentMemory, Project, ProjectWorktree, Task
from app.seed.projects import seed_projects

HOME = "/home/usuario"
SEEN = datetime(2026, 11, 18, 12, 0, tzinfo=UTC)
YAML = """version: 1
projects:
  - id: StarLabs
    name: StarLabs
    aliases: [Estrela]
    path: ~/Pessoal/StarLabs
    group: pessoal
    test_cmd: pytest -q
  - id: agentsia
    name: Magnetus
    aliases: [Agentsia]
    path: ~/Pessoal/agentsia
    group: pessoal
    orca_repo: agentsia
  - id: financeiro
    name: Financeiro
    path: ~/Corp/financeiro
    risk: restricted
    group: corp
"""


def discovered(row_id: str, name: str, path: str, group: str = "pessoal", **extra) -> Project:
    return Project(
        id=row_id,
        name=name,
        status="descoberto",
        priority="medium",
        path=path,
        path_canonical=path,
        host_project_id=row_id[:24],
        disk_status="ativo",
        discovered_source="disco",
        first_seen_at=SEEN,
        last_seen_at=SEEN,
        missing_scans=0,
        git_branch="main",
        remote="https://github.com/org/repo.git",
        project_group=group,
        aliases=[name],
        **extra,
    )


@pytest.fixture
def catalog(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("PROJECTS_HOME", HOME)
    file = tmp_path / "projects.yaml"
    file.write_text(YAML, encoding="utf-8")
    return file


@pytest.fixture
def reference_dir(tmp_path: Path) -> Path:
    (tmp_path / "ref" / "configs").mkdir(parents=True)
    (tmp_path / "ref" / "configs" / "projects.json").write_text('[{"name": "Financeiro"}]', encoding="utf-8")
    return tmp_path / "ref"


async def all_rows(factory) -> dict[str, Project]:
    async with factory() as session:
        return {row.id: row for row in (await session.execute(select(Project))).scalars()}


async def run_seed(factory, reference_dir: Path, catalog: Path) -> dict:
    async with factory() as session:
        result = await seed_projects(session, reference_dir, catalog)
        await session.commit()
        return result


async def test_yaml_promove_descoberto_de_mesmo_id_sem_duplicar(session_factory, catalog, reference_dir):
    async with session_factory() as session:
        session.add(discovered("agentsia", "agentsia", f"{HOME}/Pessoal/agentsia", last_commit_at=SEEN))
        await session.commit()

    await run_seed(session_factory, reference_dir, catalog)
    rows = await all_rows(session_factory)

    row = rows["agentsia"]
    assert (row.status, row.discovered_source, row.name, row.orca_repo) == ("active", "yaml", "Magnetus", "agentsia")
    assert (row.disk_status, row.path_canonical, row.git_branch, row.last_seen_at) == (
        "ativo",
        f"{HOME}/Pessoal/agentsia",
        "main",
        SEEN.replace(tzinfo=None),
    )
    assert row.remote == "https://github.com/org/repo.git"  # o YAML sem remote não apaga o que o sync achou
    assert sum(1 for item in rows.values() if item.path == row.path) == 1


async def test_yaml_adota_descoberto_de_id_diferente_e_reaponta_vinculos(session_factory, catalog, reference_dir):
    async with session_factory() as session:
        session.add(discovered("starlabs", "StarLabs", f"{HOME}/Pessoal/StarLabs", last_commit_at=SEEN))
        await session.flush()
        session.add_all(
            [
                Task(id="t1", title="x", project_id="starlabs", project_name="StarLabs"),
                AgentMemory(id="m1", content="c", project_id="starlabs"),
                ProjectWorktree(id="w1", project_id="starlabs", path_canonical=f"{HOME}/Pessoal/StarLabs-wt"),
            ]
        )
        await session.commit()

    await run_seed(session_factory, reference_dir, catalog)

    async with session_factory() as session:
        rows = {row.id: row for row in (await session.execute(select(Project))).scalars()}
        task, memory, worktree = (
            await session.get(Task, "t1"),
            await session.get(AgentMemory, "m1"),
            await session.get(ProjectWorktree, "w1"),
        )
    assert "starlabs" not in rows and "StarLabs" in rows
    row = rows["StarLabs"]
    assert (row.status, row.discovered_source, row.test_cmd, row.aliases) == (
        "active",
        "yaml",
        "pytest -q",
        ["Estrela"],
    )
    assert (row.path_canonical, row.host_project_id, row.disk_status, row.git_branch) == (
        f"{HOME}/Pessoal/StarLabs",
        "starlabs",
        "ativo",
        "main",
    )
    assert row.last_commit_at is not None and row.first_seen_at is not None
    assert (task.project_id, memory.project_id, worktree.project_id) == ("StarLabs", "StarLabs", "StarLabs")


async def test_seed_repetido_e_idempotente_e_nao_mexe_em_descoberto_fora_do_yaml(
    session_factory, catalog, reference_dir
):
    async with session_factory() as session:
        session.add_all(
            [
                discovered("starlabs", "StarLabs", f"{HOME}/Pessoal/StarLabs"),
                discovered("outro", "Outro", f"{HOME}/Pessoal/outro"),
                # Nome do seed antigo (fictício) mas é um repositório real descoberto: nunca é apagado.
                discovered("financeiro-disco", "Financeiro", f"{HOME}/Pessoal/Financeiro-copia"),
            ]
        )
        await session.commit()

    first = await run_seed(session_factory, reference_dir, catalog)
    snapshot = {row_id: (row.name, row.status, row.path) for row_id, row in (await all_rows(session_factory)).items()}
    second = await run_seed(session_factory, reference_dir, catalog)
    again = {row_id: (row.name, row.status, row.path) for row_id, row in (await all_rows(session_factory)).items()}

    assert first["removed"] == second["removed"] == []
    assert snapshot == again
    assert snapshot["outro"] == ("Outro", "descoberto", f"{HOME}/Pessoal/outro")
    assert snapshot["financeiro-disco"][1] == "descoberto"
    assert snapshot["financeiro-disco"][0] == "pessoal/Financeiro"  # cedeu o nome (único) ao do YAML
    assert snapshot["financeiro"][0] == "Financeiro" and snapshot["financeiro"][1] == "active"
    async with session_factory() as session:
        assert (await session.execute(select(func.count()).select_from(Project))).scalar_one() == 5


async def test_yaml_novo_nasce_curado_e_nao_rastreado(session_factory, catalog, reference_dir):
    await run_seed(session_factory, reference_dir, catalog)
    rows = await all_rows(session_factory)

    assert sorted(rows) == ["StarLabs", "agentsia", "financeiro"]
    assert {(row.status, row.discovered_source, row.disk_status) for row in rows.values()} == {("active", "yaml", None)}
    assert rows["financeiro"].risk == "restricted"


async def test_yaml_ausente_do_caminho_nao_adota_descoberto_so_por_nome(
    session_factory, tmp_path, reference_dir, monkeypatch
):
    monkeypatch.setenv("PROJECTS_HOME", HOME)
    file = tmp_path / "so-nome.yaml"
    file.write_text("projects:\n  - {id: StarLabs, name: StarLabs, path: ~/Pessoal/StarLabs}\n", encoding="utf-8")
    async with session_factory() as session:
        session.add(discovered("starlabs-outro", "StarLabs", f"{HOME}/Corp/StarLabs", group="corp"))
        await session.commit()

    await run_seed(session_factory, reference_dir, file)
    rows = await all_rows(session_factory)

    assert rows["starlabs-outro"].status == "descoberto"
    assert rows["starlabs-outro"].path_canonical == f"{HOME}/Corp/StarLabs"
    assert rows["StarLabs"].name == "StarLabs" and rows["starlabs-outro"].name == "corp/StarLabs"


# ------------------------------------------------------------------ localização do YAML (causa raiz)


def test_catalog_path_acha_config_pelo_diretorio_de_trabalho(tmp_path, monkeypatch):
    """No container o código fica em /app/app (PROJECT_ROOT vira `/`) e `config/` está em /app/config."""
    (tmp_path / "workdir" / "config").mkdir(parents=True)
    (tmp_path / "workdir" / "config" / "projects.yaml").write_text("projects: []\n", encoding="utf-8")
    monkeypatch.delenv(project_aliases.CATALOG_ENV, raising=False)
    monkeypatch.setattr(project_aliases, "PROJECT_ROOT", tmp_path / "raiz-sem-config")
    monkeypatch.chdir(tmp_path / "workdir")

    assert project_aliases.catalog_path() == Path.cwd() / "config" / "projects.yaml"


def test_catalog_path_prefere_override_e_depois_a_raiz_do_codigo(tmp_path, monkeypatch):
    (tmp_path / "raiz" / "config").mkdir(parents=True)
    (tmp_path / "raiz" / "config" / "projects.yaml").write_text("projects: []\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(project_aliases, "PROJECT_ROOT", tmp_path / "raiz")
    monkeypatch.delenv(project_aliases.CATALOG_ENV, raising=False)
    assert project_aliases.catalog_path() == tmp_path / "raiz" / "config" / "projects.yaml"

    monkeypatch.setenv(project_aliases.CATALOG_ENV, str(tmp_path / "outro.yaml"))
    assert project_aliases.catalog_path() == tmp_path / "outro.yaml"


def test_catalog_path_sem_arquivo_mantem_o_padrao_da_raiz(tmp_path, monkeypatch):
    monkeypatch.delenv(project_aliases.CATALOG_ENV, raising=False)
    monkeypatch.setattr(project_aliases, "PROJECT_ROOT", tmp_path / "raiz")
    monkeypatch.chdir(tmp_path)

    assert project_aliases.catalog_path() == tmp_path / "raiz" / "config" / "projects.yaml"
