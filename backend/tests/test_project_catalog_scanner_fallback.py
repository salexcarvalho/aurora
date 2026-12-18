"""`project_catalog.resolve_project` com o índice do scanner e a descoberta antiga de fallback (Fase 3)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.services import project_catalog


def git_dir(path: Path) -> Path:
    (path / ".git").mkdir(parents=True)
    return path


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    base = tmp_path / "Pessoal"
    base.mkdir()
    monkeypatch.setenv("DESKTOP_ALLOWED_ROOTS", str(base))
    monkeypatch.setenv("PROJECT_SCAN_ROOTS", f"pessoal={base}")
    monkeypatch.delenv("PROJECT_SCAN_MAX_DEPTH", raising=False)
    return base


def test_id_atual_continua_resolvendo_para_o_mesmo_caminho(root):
    repo = git_dir(root / "alpha")
    project_id = project_catalog._public_id(repo.resolve())

    project, path = project_catalog.resolve_project(project_id)

    assert path == repo.resolve() and project.name == "alpha" and project.id == project_id


def test_repositorio_fora_da_descoberta_antiga_abre_pelo_scanner(root, monkeypatch):
    deep = git_dir(root / "a" / "b" / "c" / "profundo")  # nível 4: a descoberta antiga (profundidade 3) não vê
    project_id = project_catalog._public_id(deep.resolve())
    assert all(item.id != project_id for item in project_catalog.discover_projects())
    with pytest.raises(project_catalog.ProjectCatalogError):
        project_catalog.resolve_project(project_id)  # padrão do scanner é 2: também não acha

    monkeypatch.setenv("PROJECT_SCAN_MAX_DEPTH", "4")
    project, path = project_catalog.resolve_project(project_id)

    assert path == deep.resolve() and project.name == "profundo" and project.relative_path == "a/b/c/profundo"


def test_projeto_so_com_marcador_sem_git_cai_no_fallback_antigo(root):
    """A descoberta antiga também considera `package.json` sem git: o scanner não o lista, o fallback abre."""
    app = root / "so-node"
    app.mkdir()
    (app / "package.json").write_text("{}", encoding="utf-8")
    project_id = project_catalog._public_id(app.resolve())

    project, path = project_catalog.resolve_project(project_id)

    assert path == app.resolve() and project.project_type == "node"


def test_scanner_tem_precedencia_e_o_fallback_antigo_nao_roda(root, monkeypatch):
    repo = git_dir(root / "alpha")
    project_id = project_catalog._public_id(repo.resolve())
    monkeypatch.setattr(project_catalog, "_discovered_matches", lambda _id: pytest.fail("fallback não deveria rodar"))

    assert project_catalog.resolve_project(project_id)[1] == repo.resolve()


def test_id_invalido_ou_desconhecido_continua_recusado(root):
    git_dir(root / "alpha")

    with pytest.raises(project_catalog.ProjectCatalogError, match="inválido"):
        project_catalog.resolve_project("nao-e-hash")
    with pytest.raises(project_catalog.ProjectCatalogError, match="não encontrado"):
        project_catalog.resolve_project("0" * 24)


def test_scanner_nao_abre_repositorio_fora_das_raizes_nem_symlink(root, tmp_path, monkeypatch):
    outside = git_dir(tmp_path / "fora" / "segredo")
    os.symlink(outside, root / "atalho", target_is_directory=True)
    monkeypatch.setenv("PROJECT_SCAN_MAX_DEPTH", "4")

    with pytest.raises(project_catalog.ProjectCatalogError):
        project_catalog.resolve_project(project_catalog._public_id(outside.resolve()))
