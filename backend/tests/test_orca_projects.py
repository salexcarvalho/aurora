"""Sessão/worktree do Orca -> projeto do banco (spec descoberta-projetos-disco, Fase 5, AC23)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.models import Project
from app.services import orca_exec, orca_host, orca_projects

PATH_A = "/srv/fixture/alfapainel"
PATH_WT = "/srv/fixture/alfapainel-wt-7"


def _project(pid, name, *, aliases=(), orca_repo=None):
    return SimpleNamespace(id=pid, name=name, aliases=list(aliases), orca_repo=orca_repo)


def test_path_key_is_stable_short_and_never_the_path():
    key = orca_exec.path_key(PATH_A)
    assert key == orca_exec.path_key(PATH_A + "/") == orca_exec.path_key("/srv/fixture//alfapainel")
    assert len(key) == 16 and "fixture" not in key
    assert key != orca_exec.path_key(PATH_WT)


@pytest.mark.parametrize("value", [None, "", "   ", 5, ["x"]])
def test_path_key_ignores_non_paths(value):
    assert orca_exec.path_key(value) is None


def test_active_sessions_carry_the_key_but_not_the_path():
    ps = {"result": {"worktrees": [{"repo": "alfa", "displayName": "main", "path": PATH_A, "liveTerminalCount": 1}]}}

    (session,) = orca_exec.active_sessions(ps)

    assert session[orca_exec.K_PATH_KEY] == orca_exec.path_key(PATH_A, resolve=True)
    assert "fixture" not in str(session)


def test_row_without_path_has_no_key():
    ps = {"result": {"worktrees": [{"repo": "alfa", "displayName": "main", "liveTerminalCount": 1}]}}

    assert orca_exec.K_PATH_KEY not in orca_exec.active_sessions(ps)[0]


def test_project_for_row_keeps_the_old_keys_first():
    projects = [_project("p1", "Alfa", orca_repo="alfa-orca"), _project("p2", "Beta", aliases=["alfa-orca"])]

    assert orca_host.project_for_row({"repo": "alfa-orca"}, projects).id == "p1"
    assert orca_host.project_for_row({"repo": "ALFA"}, projects).id == "p1"
    assert orca_host.project_for_row({"repo": "p2"}, projects).id == "p2"


def test_project_for_row_uses_the_repo_folder_and_aliases():
    projects = [_project("p1", "Alfa", aliases=["alfa painel"]), _project("p2", "Beta")]

    assert orca_host.project_for_row({"repo": "Alfa Painel"}, projects).id == "p1"
    assert orca_host.project_for_row({"repo": "/srv/fixture/beta/"}, projects).id == "p2"
    assert orca_host.project_for_row({"repo": "C:\\work\\beta"}, projects).id == "p2"
    assert orca_host.project_for_row({"repo": "desconhecido"}, projects) is None


def test_ambiguous_alias_does_not_resolve():
    projects = [_project("p1", "Alfa", aliases=["comum"]), _project("p2", "Beta", aliases=["comum"])]

    assert orca_host.project_for_row({"repo": "comum"}, projects) is None


def test_project_for_row_falls_back_to_the_worktree_path():
    parent = _project("p1", "Alfa")
    index = {orca_exec.path_key(PATH_WT): parent}

    assert orca_host.project_for_row({"repo": "pasta-x", "path": PATH_WT}, [parent], index) is parent
    assert orca_host.project_for_row({"path": PATH_WT}, [parent], index) is parent
    assert orca_host.project_for_row({"repo": "pasta-x", "path": "/srv/fixture/outra"}, [parent], index) is None
    assert orca_host.project_for_row({"repo": "pasta-x", "path": PATH_WT}, [parent]) is None
    key_only = {"repo": "pasta-x", orca_exec.K_PATH_KEY: orca_exec.path_key(PATH_WT)}
    assert orca_host.project_for_row(key_only, [parent], index) is parent


def test_project_for_row_name_wins_over_path():
    named = _project("p1", "Alfa")
    other = _project("p2", "Beta")
    index = {orca_exec.path_key(PATH_WT): other}

    assert orca_host.project_for_row({"repo": "alfa", "path": PATH_WT}, [named, other], index) is named


def _real(name, group=None, risk="normal"):
    return Project(name=name, risk=risk, project_group=group, aliases=[])


@pytest.mark.parametrize(
    ("group", "risk", "expected"),
    [
        ("pessoal", "normal", False),
        (None, "normal", False),
        ("corp", "normal", True),
        ("pessoal", "restricted", True),
    ],
)
def test_is_restricted_by_group_or_risk(group, risk, expected):
    assert orca_projects.is_restricted(_real("X", group, risk)) is expected


def test_enrich_hides_restricted_and_renames_the_rest():
    alfa = _real("AlfaPainel", "pessoal")
    zeta = _real("SegredoZeta", "corp")
    key = orca_exec.path_key(PATH_WT)
    index = orca_projects.ProjectIndex([alfa, zeta], {key: alfa}, frozenset({key}))
    sessions = [
        {"project": "segredozeta", "worktree": "w", "branch": "b", "state": "running"},
        {"project": "x", "worktree": "wt", "branch": "b", "state": "running", "path_key": key},
        {"project": "livre", "worktree": "m", "branch": "b", "state": "running"},
    ]

    found = orca_projects.enrich(sessions, index)

    assert found.hidden == 1 and found.renamed is True
    assert [s["project"] for s in found.sessions] == ["AlfaPainel", "livre"]
    assert found.sessions[0]["worktree_associada"] is True
    assert all("path_key" not in s for s in found.sessions)


def test_enrich_without_matches_changes_nothing_but_the_key():
    found = orca_projects.enrich([{"project": "livre", "path_key": "abc"}], orca_projects.ProjectIndex())

    assert found.sessions == [{"project": "livre"}] and found.hidden == 0 and found.renamed is False


def test_session_speech_counts_restricted_without_naming():
    sessions = [{"project": "AlfaPainel", "worktree": "main", "branch": "main", "state": "running"}]

    text = orca_exec.session_speech(sessions, terminals_ok=True, truncated=False, hidden=2, total=3)

    assert text == (
        "Há 3 sessões ativas no Orca. AlfaPainel: main (main, trabalhando). 2 de projetos restritos (só contagem)."
    )
    only_hidden = orca_exec.session_speech([], terminals_ok=True, truncated=False, hidden=1, total=1)
    assert only_hidden.startswith("Há 1 sessão ativa")
    assert "nenhuma sessão" in orca_exec.session_speech([], terminals_ok=True, truncated=False)
