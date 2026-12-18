from __future__ import annotations

from pathlib import Path

import pytest

from app.services import project_catalog


def _project(path: Path, *, marker: str = "package.json") -> Path:
    path.mkdir(parents=True)
    (path / marker).write_text("{}", encoding="utf-8")
    return path


def test_discovers_only_metadata_inside_authorized_roots(monkeypatch, tmp_path):
    personal = tmp_path / "Personal"
    corp = tmp_path / "Corp"
    aurora = _project(personal / "aurora")
    api = _project(corp / "api", marker="pyproject.toml")
    (aurora / ".env").write_text("NEVER_READ=this", encoding="utf-8")
    _project(personal / "node_modules" / "ignored")
    monkeypatch.setenv("DESKTOP_ALLOWED_ROOTS", f"{personal}{project_catalog.os.pathsep}{corp}")

    projects = project_catalog.discover_projects()

    assert [item.name for item in projects] == ["api", "aurora"]
    assert all(len(item.id) == 24 for item in projects)
    assert all("/" not in item.root for item in projects)
    assert {item.project_type for item in projects} == {"node", "python"}
    assert all(".env" not in str(item.as_dict()) for item in projects)
    assert all(str(tmp_path) not in str(item.as_dict()) for item in projects)
    assert api.exists()


def test_skips_symlink_escape(monkeypatch, tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    outside = _project(tmp_path / "outside")
    (root / "linked").symlink_to(outside, target_is_directory=True)
    monkeypatch.setenv("DESKTOP_ALLOWED_ROOTS", str(root))

    assert project_catalog.discover_projects() == []


def test_resolves_opaque_id_with_duplicate_root_names(monkeypatch, tmp_path):
    first = tmp_path / "one" / "projects"
    second = tmp_path / "two" / "projects"
    alpha = _project(first / "alpha")
    beta = _project(second / "beta")
    monkeypatch.setenv("DESKTOP_ALLOWED_ROOTS", f"{first}{project_catalog.os.pathsep}{second}")
    catalog = project_catalog.discover_projects()

    alpha_item = next(item for item in catalog if item.name == "alpha")
    beta_item = next(item for item in catalog if item.name == "beta")
    assert alpha_item.root == beta_item.root == "projects"
    assert project_catalog.resolve_project(alpha_item.id)[1] == alpha.resolve()
    assert project_catalog.resolve_project(beta_item.id)[1] == beta.resolve()


@pytest.mark.parametrize("project_id", ["", "../alpha", "g" * 24, "a" * 23])
def test_rejects_invalid_project_ids(monkeypatch, tmp_path, project_id):
    root = tmp_path / "root"
    root.mkdir()
    monkeypatch.setenv("DESKTOP_ALLOWED_ROOTS", str(root))

    with pytest.raises(project_catalog.ProjectCatalogError, match="inválido"):
        project_catalog.resolve_project(project_id)


def test_missing_roots_fail_closed(monkeypatch):
    monkeypatch.delenv("DESKTOP_ALLOWED_ROOTS", raising=False)

    with pytest.raises(project_catalog.ProjectCatalogError, match="Nenhuma raiz"):
        project_catalog.allowed_roots()


def test_summarizes_readme_without_code_blocks(monkeypatch, tmp_path):
    root = tmp_path / "root"
    project = _project(root / "aurora")
    (project / "README.md").write_text(
        "# Aurora\n\nCockpit pessoal seguro.\n\n```env\nTOKEN=never-expose\n```",
        encoding="utf-8",
    )
    monkeypatch.setenv("DESKTOP_ALLOWED_ROOTS", str(root))
    item = project_catalog.discover_projects()[0]

    result = project_catalog.summarize_project(item.id)

    assert result["summary_source"] == "documentation"
    assert "Cockpit pessoal seguro" in result["summary"]
    assert "never-expose" not in result["summary"]
    assert str(root) not in str(result)


# --- git: worktrees e git_status -------------------------------------------


def _git(cwd: Path, *args: str) -> None:
    import subprocess

    subprocess.run(
        ["git", "-C", str(cwd), "-c", "user.name=T", "-c", "user.email=t@example.com", *args],
        check=True,
        capture_output=True,
    )


def _repo_with_commit(path: Path) -> Path:
    path.mkdir(parents=True)
    _git(path, "init", "-q", "-b", "main")
    (path / "a.txt").write_text("a", encoding="utf-8")
    _git(path, "add", "a.txt")
    _git(path, "commit", "-q", "-m", "primeiro commit")
    return path


def test_git_branch_reads_clone_head(tmp_path):
    repo = _repo_with_commit(tmp_path / "repo")

    assert project_catalog._git_branch(repo) == "main"


def test_git_branch_resolves_real_worktree(tmp_path):
    repo = _repo_with_commit(tmp_path / "repo")
    worktree = tmp_path / "wt"
    _git(repo, "worktree", "add", "-q", "-b", "feat/x", str(worktree))

    assert (worktree / ".git").is_file()
    assert project_catalog._git_branch(worktree) == "feat/x"


def test_git_branch_resolves_synthetic_gitdir_file(tmp_path):
    gitdir = tmp_path / "meta" / "wt-a"
    gitdir.mkdir(parents=True)
    (gitdir / "HEAD").write_text("ref: refs/heads/feature/abs\n", encoding="utf-8")
    absolute = tmp_path / "absolute"
    absolute.mkdir()
    (absolute / ".git").write_text(f"gitdir: {gitdir}\n", encoding="utf-8")
    relative = tmp_path / "relative"
    relative.mkdir()
    (relative / ".git").write_text("gitdir: ../meta/wt-a\n", encoding="utf-8")

    assert project_catalog._git_branch(absolute) == "feature/abs"
    assert project_catalog._git_branch(relative) == "feature/abs"


def test_git_branch_ignores_invalid_dot_git_file(tmp_path):
    (tmp_path / ".git").write_text("lixo sem prefixo", encoding="utf-8")

    assert project_catalog._git_branch(tmp_path) is None


def test_git_status_full_shape_without_upstream(tmp_path):
    repo = _repo_with_commit(tmp_path / "repo")
    worktree = tmp_path / "wt"
    _git(repo, "worktree", "add", "-q", "-b", "feat/y", str(worktree))

    status = project_catalog.git_status(repo)

    assert set(status) == {"branch", "last_commit", "ahead", "behind", "worktrees"}
    assert status["branch"] == "main"
    assert status["last_commit"]["subject"] == "primeiro commit"
    assert len(status["last_commit"]["sha"]) == 40
    assert "T" in status["last_commit"]["date"]
    assert status["ahead"] is None and status["behind"] is None
    branches = {item["branch"] for item in status["worktrees"]}
    assert branches == {"main", "feat/y"}


def test_git_status_ahead_behind_against_upstream(tmp_path):
    origin = _repo_with_commit(tmp_path / "origin")
    clone = tmp_path / "clone"
    _git(tmp_path, "clone", "-q", str(origin), str(clone))
    (clone / "b.txt").write_text("b", encoding="utf-8")
    _git(clone, "add", "b.txt")
    _git(clone, "commit", "-q", "-m", "local")

    status = project_catalog.git_status(clone)

    assert status["ahead"] == 1
    assert status["behind"] == 0


def test_git_status_outside_repo_does_not_raise(tmp_path):
    status = project_catalog.git_status(tmp_path / "inexistente")

    assert status == {"branch": None, "last_commit": None, "ahead": None, "behind": None, "worktrees": []}
