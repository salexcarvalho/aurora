"""Scanner de repositórios git (`repo_scan`): descoberta, segurança e limites (AC1 a AC6 da spec).

Usa repositórios git REAIS e temporários em `tmp_path`; nada depende de `~/Pessoal` ou `~/Corp`.
"""

from __future__ import annotations

import builtins
import json
import os
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

from app.services import project_catalog, repo_scan

GIT_ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.com",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.com",
}
LABEL = "pessoal"


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, **GIT_ENV},
    )
    return result.stdout.strip()


def _make_repo(path: Path, *, commit: bool = True, remote: str | None = None) -> Path:
    path.mkdir(parents=True)
    _git(path, "init", "-b", "main")
    if commit:
        (path / "arquivo.txt").write_text("base\n", encoding="utf-8")
        _git(path, "add", "arquivo.txt")
        _git(path, "commit", "-m", "base")
    if remote:
        _git(path, "remote", "add", "origin", remote)
    return path


def _scan(root: Path, *, depth: int = 2, known: tuple[str, ...] = (), **limits) -> dict:
    allowed = [root.parent.resolve()]
    config = repo_scan.ScanLimits(max_depth=depth, **limits)
    return repo_scan.scan([repo_scan.ScanRoot(LABEL, root.name, str(root))], config, allowed, known)


def _by_name(payload: dict) -> dict[str, dict]:
    return {repo["name"]: repo for repo in payload["repos"]}


@pytest.fixture
def root(tmp_path: Path) -> Path:
    base = tmp_path / "raiz"
    base.mkdir()
    return base


# --------------------------------------------------------------------------- AC1: descoberta e profundidade


def test_lists_repos_with_metadata_and_depth(root: Path) -> None:
    alpha = _make_repo(root / "alpha", remote="https://usuario:segredo@github.com/org/alpha.git")
    _make_repo(root / "grupo" / "beta")
    _make_repo(root / "grupo" / "interno" / "gamma")
    _git(alpha, "worktree", "add", "-b", "feature", str(root / "alpha-wt"))

    shallow = _by_name(_scan(root, depth=2))
    assert set(shallow) == {"alpha", "beta", "alpha-wt"}
    assert set(_by_name(_scan(root, depth=3))) == {"alpha", "beta", "alpha-wt", "gamma"}

    repo = shallow["alpha"]
    assert repo["path"] == str(alpha.resolve())
    assert repo["project_id"] == project_catalog._public_id(alpha.resolve())
    assert repo["root"] == LABEL
    assert repo["depth"] == 1
    assert repo["branch"] == "main"
    assert repo["last_commit_sha"] == _git(alpha, "rev-parse", "--short", "HEAD")
    assert repo["last_commit_at"] and "T" in repo["last_commit_at"]
    assert repo["remote"] == "https://github.com/org/alpha.git"
    assert repo["is_worktree"] is False
    assert repo["parent_path"] is None
    assert shallow["beta"]["depth"] == 2

    linked = shallow["alpha-wt"]
    assert linked["is_worktree"] is True
    assert linked["parent_path"] == str(alpha.resolve())
    assert linked["branch"] == "feature"


def test_payload_shape_and_stable_order(root: Path) -> None:
    for name in ("zeta", "alfa", "meio"):
        _make_repo(root / name)
    payload = _scan(root)
    assert payload["status"] == "ok"
    assert payload["max_depth"] == 2
    assert payload["truncated"] is False
    assert [repo["name"] for repo in payload["repos"]] == ["alfa", "meio", "zeta"]
    summary = payload["roots"][0]
    assert summary == {
        "label": LABEL,
        "name": "raiz",
        "ok": True,
        "truncated": False,
        "dirs_visited": 3,
        "repos": 3,
    }
    assert payload["scanned_at"].endswith("Z") and isinstance(payload["elapsed_ms"], int)
    assert payload["known"] == []


def test_repo_without_commits_does_not_abort_scan(root: Path) -> None:
    _make_repo(root / "vazio", commit=False)
    _make_repo(root / "cheio")
    repos = _by_name(_scan(root))
    assert repos["vazio"]["last_commit_at"] is None
    assert repos["vazio"]["last_commit_sha"] is None
    assert repos["vazio"]["branch"] == "main"
    assert repos["cheio"]["last_commit_sha"]


def test_does_not_descend_into_a_repository(root: Path) -> None:
    _make_repo(root / "mono")
    _make_repo(root / "mono" / "pacote")
    assert set(_by_name(_scan(root, depth=4))) == {"mono"}


def test_remote_falls_back_to_first_remote_and_none(root: Path) -> None:
    other = _make_repo(root / "outro")
    _git(other, "remote", "add", "upstream", "git@github.com:org/outro.git")
    _make_repo(root / "sem-remote")
    repos = _by_name(_scan(root))
    assert repos["outro"]["remote"] == "git@github.com:org/outro.git"
    assert repos["sem-remote"]["remote"] is None


# --------------------------------------------------------------------------- AC2: pastas não percorridas


def test_ignored_directories_are_not_scanned(root: Path) -> None:
    _make_repo(root / "visivel")
    for hidden in (
        "node_modules/pkg",
        ".venv/pkg",
        ".oculta/pkg",
        "venv/pkg",
        "dist/pkg",
        "grupo/.claude/worktrees/wt",
    ):
        _make_repo(root / hidden)
    _make_repo(root / "orca" / "workspaces" / "proj")
    _make_repo(root / "Orca" / "Workspaces" / "outro")
    assert set(_by_name(_scan(root, depth=4))) == {"visivel"}


def test_extra_ignore_names(root: Path) -> None:
    _make_repo(root / "manter")
    _make_repo(root / "Descartar")
    names = set(_by_name(_scan(root, extra_ignore=frozenset({"descartar"}))))
    assert names == {"manter"}


def test_symlinked_directory_is_not_followed(root: Path) -> None:
    real = _make_repo(root / "real")
    (root / "atalho").symlink_to(real, target_is_directory=True)
    (root / "grupo").mkdir()
    (root / "grupo" / "atalho2").symlink_to(real, target_is_directory=True)
    assert set(_by_name(_scan(root))) == {"real"}


def test_other_filesystem_is_skipped(root: Path) -> None:
    _make_repo(root / "local")
    ignored = frozenset()
    assert repo_scan._child_dirs(root, root.stat().st_dev, ignored) == [root / "local"]
    assert repo_scan._child_dirs(root, root.stat().st_dev + 1, ignored) == []


def test_git_entry_that_is_a_symlink_is_not_a_repo(root: Path) -> None:
    real = _make_repo(root / "real")
    fake = root / "falso"
    fake.mkdir()
    (fake / ".git").symlink_to(real / ".git", target_is_directory=True)
    assert set(_by_name(_scan(root))) == {"real"}


# --------------------------------------------------------------------------- AC3: raízes e symlinks


def test_symlink_escaping_the_root_never_appears(tmp_path: Path, root: Path) -> None:
    outside = _make_repo(tmp_path / "fora")
    (root / "escape").symlink_to(outside, target_is_directory=True)
    (root / "dentro").mkdir()
    (root / "dentro" / "escape2").symlink_to(outside, target_is_directory=True)
    payload = _scan(root, depth=3)
    assert payload["repos"] == []
    assert str(outside) not in json.dumps(payload)


def test_known_paths_outside_roots_are_not_an_oracle(tmp_path: Path, root: Path) -> None:
    inside = _make_repo(root / "dentro")
    outside = _make_repo(tmp_path.parent / f"{tmp_path.name}-fora")
    (root / "ponte").symlink_to(outside, target_is_directory=True)
    arquivo = root / "arquivo.txt"
    arquivo.write_text("x", encoding="utf-8")
    inexistente_dentro = str(root / "nao-existe")
    inexistente_fora = str(outside.parent / "nao-existe")
    given = (str(inside), str(outside), str(root / "ponte"), str(arquivo), inexistente_dentro, inexistente_fora)
    # Esta allowlist cobre só `root`; `tmp_path.parent` fica de fora.
    payload = repo_scan.scan([], repo_scan.ScanLimits(), [root.resolve()], given)
    known = payload["known"]
    assert [entry["path"] for entry in known] == list(given)
    assert known[0] == {"path": str(inside), "canonical": str(inside.resolve()), "present": True, "is_repo": True}
    for entry in known[1:]:
        assert entry == {"path": entry["path"], "canonical": None, "present": False, "is_repo": False}
    assert str(outside.resolve()) not in json.dumps(known[2])  # a ponte não revela o destino


def test_known_path_beyond_depth_is_present(root: Path) -> None:
    deep = _make_repo(root / "a" / "b" / "c" / "habilitacao")
    payload = _scan(root, depth=2, known=(str(deep), str(deep)))
    assert payload["repos"] == []
    assert payload["known"] == [{"path": str(deep), "canonical": str(deep.resolve()), "present": True, "is_repo": True}]


def test_known_path_via_symlink_resolves_to_canonical(root: Path) -> None:
    real = _make_repo(root / "real")
    (root / "apelido").symlink_to(real, target_is_directory=True)
    entry = _scan(root, known=(str(root / "apelido"),))["known"][0]
    assert entry["canonical"] == str(real.resolve()) and entry["present"] is True


def test_known_paths_are_capped(root: Path) -> None:
    given = tuple(str(root / f"p{index}") for index in range(repo_scan.MAX_KNOWN_PATHS + 20))
    assert len(_scan(root, known=given)["known"]) == repo_scan.MAX_KNOWN_PATHS


def test_root_outside_allowlist_or_missing_is_reported_without_path(tmp_path: Path, root: Path) -> None:
    outside = _make_repo(tmp_path.parent / f"{tmp_path.name}-lista" / "repo").parent
    roots = [
        repo_scan.ScanRoot("fora", outside.name, str(outside)),
        repo_scan.ScanRoot("sumiu", "sumiu", str(root / "sumiu")),
        repo_scan.ScanRoot(LABEL, root.name, str(root)),
    ]
    _make_repo(root / "ok")
    payload = repo_scan.scan(roots, repo_scan.ScanLimits(), [root.resolve()])
    fora, sumiu, bom = payload["roots"]
    assert (fora["ok"], sumiu["ok"], bom["ok"]) == (False, False, True)
    assert fora["repos"] == 0 and fora["dirs_visited"] == 0
    assert str(outside) not in json.dumps(payload["roots"])
    assert [repo["name"] for repo in payload["repos"]] == ["ok"]


def test_overlapping_roots_do_not_duplicate_repos(root: Path) -> None:
    _make_repo(root / "grupo" / "repo")
    roots = [
        repo_scan.ScanRoot("a", root.name, str(root)),
        repo_scan.ScanRoot("b", "grupo", str(root / "grupo")),
    ]
    payload = repo_scan.scan(roots, repo_scan.ScanLimits(), [root.parent.resolve()])
    assert [(repo["root"], repo["name"]) for repo in payload["repos"]] == [("a", "repo")]


# --------------------------------------------------------------------------- worktrees, submódulos e .git inválido


def test_orphan_worktree_runs_no_git_and_has_no_parent(tmp_path: Path, root: Path) -> None:
    outside_parent = _make_repo(tmp_path.parent / f"{tmp_path.name}-pai")
    _git(outside_parent, "worktree", "add", "-b", "orfa", str(root / "orfa"))
    calls: list[list[str]] = []
    real_run = subprocess.run

    def spy(argv, *args, **kwargs):
        calls.append(list(argv))
        return real_run(argv, *args, **kwargs)

    payload = _patched(spy, lambda: _scan(root))
    entry = _by_name(payload)["orfa"]
    assert entry["is_worktree"] is True
    assert entry["parent_path"] is None
    assert (entry["branch"], entry["last_commit_at"], entry["remote"]) == (None, None, None)
    assert calls == []


def test_gitfile_pointing_elsewhere_is_ignored_and_submodule_is_a_normal_repo(root: Path) -> None:
    super_repo = _make_repo(root / "super")
    modules = super_repo / ".git" / "modules" / "sub"
    modules.mkdir(parents=True)
    (modules / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    sub = root / "sub"
    sub.mkdir()
    (sub / ".git").write_text(f"gitdir: {modules}\n", encoding="utf-8")
    separado = root / "separado"
    separado.mkdir()
    (separado / ".git").write_text(f"gitdir: {root / 'em-outro-lugar'}\n", encoding="utf-8")
    lixo = root / "lixo"
    lixo.mkdir()
    (lixo / ".git").write_text("isto nao e gitdir\n", encoding="utf-8")
    grande = root / "grande"
    grande.mkdir()
    (grande / ".git").write_text("gitdir: " + "x" * 2000, encoding="utf-8")
    repos = _by_name(_scan(root))
    assert set(repos) == {"super", "sub"}
    assert repos["sub"]["is_worktree"] is False and repos["sub"]["branch"] == "main"


# --------------------------------------------------------------------------- AC4: remote sanitizado


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://usuario:token@host.example/x", "https://host.example/x"),
        ("https://token@host.example/x", "https://host.example/x"),
        ("ssh://u:p@host.example/x", "ssh://host.example/x"),
        ("ssh://git@host.example:2222/org/x.git", "ssh://host.example:2222/org/x.git"),
        ("http://host.example/x.git?token=abc#frag", "http://host.example/x.git"),
        ("GIT://Host.Example/x", "git://host.example/x"),
        ("https://[::1]:8443/x", "https://[::1]:8443/x"),
        ("git@github.com:org/repo.git", "git@github.com:org/repo.git"),
        ("segredo@github.com:org/repo.git", "github.com:org/repo.git"),
        ("git@github.com:org/repo.git?x=1#y", "git@github.com:org/repo.git"),
        ("usuario:senha@github.com:org/repo.git", None),
        ("file:///srv/repo.git", None),
        ("ext::sh -c 'x'", None),
        ("ext::sh@host:path", None),
        ("/srv/git/repo.git", None),
        ("../repo.git", None),
        ("C:\\repo", None),
        ("host.example:org/repo.git", None),
        ("-oProxyCommand=x@host:path", "host:path"),  # o usuário (suspeito) é descartado
        ("git@-host:path", None),
        ("git@host:", None),
        ("git@host::path", None),
        ("https://", None),
        ("https://host:notaport/x", None),
        ("ftp://host/x", None),
        ("https://host.example/com espaco", None),
        ("https://host.example/x\n", "https://host.example/x"),
        ("https://host.example/\x00x", None),
        ("", None),
        (None, None),
        (42, None),
    ],
)
def test_sanitize_remote_table(raw: object, expected: str | None) -> None:
    assert repo_scan.sanitize_remote(raw) == expected


def test_sanitize_remote_rejects_overlong_values() -> None:
    assert repo_scan.sanitize_remote("https://host.example/" + "a" * 300) is None
    assert repo_scan.sanitize_remote("https://host.example/" + "a" * 270) is not None


def test_sanitized_remote_never_contains_credentials() -> None:
    for raw in ("https://u:p@h.example/x", "https://tk@h.example/x", "ssh://u:p@h.example/x", "tk@h.example:x"):
        result = repo_scan.sanitize_remote(raw)
        assert (
            result is not None and "@" not in result.removeprefix("git@") and ":p" not in result and "tk" not in result
        )


# --------------------------------------------------------------------------- AC5: git endurecido


def _patched(spy: Callable, action: Callable[[], dict]) -> dict:
    original = repo_scan.subprocess.run
    repo_scan.subprocess.run = spy
    try:
        return action()
    finally:
        repo_scan.subprocess.run = original


def test_only_two_hardened_git_commands_with_controlled_env(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _make_repo(root / "alpha", remote="https://host.example/alpha.git")
    monkeypatch.setenv("GIT_DIR", "/nao/existe")
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "core.fsmonitor")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "/bin/false")
    monkeypatch.setenv("GIT_SSH_COMMAND", "/bin/false")
    recorded: list[tuple[list[str], dict, dict]] = []
    real_run = subprocess.run

    def spy(argv, *args, **kwargs):
        recorded.append((list(argv), dict(kwargs.get("env") or {}), kwargs))
        return real_run(argv, *args, **kwargs)

    payload = _patched(spy, lambda: _scan(root))
    assert payload["repos"][0]["last_commit_sha"]  # o git rodou apesar do ambiente hostil
    assert recorded
    subcommands = set()
    for argv, env, kwargs in recorded:
        assert argv[0] == "git" and isinstance(argv, list)
        assert "shell" not in kwargs or kwargs["shell"] is False
        assert kwargs["timeout"] == repo_scan.GIT_TIMEOUT_SECONDS
        assert argv[1:7] == [
            "-c",
            "core.fsmonitor=false",
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "log.showSignature=false",
        ]
        git_keys = {key for key in env if key.startswith("GIT_")}
        assert git_keys == {"GIT_TERMINAL_PROMPT", "GIT_CONFIG_NOSYSTEM", "GIT_OPTIONAL_LOCKS"}
        assert env["GIT_CONFIG_NOSYSTEM"] == "1" and env["GIT_TERMINAL_PROMPT"] == "0"
        assert set(env) <= {"PATH", "HOME", "LANG", "LC_ALL", *git_keys}
        subcommands.add(next(arg for arg in argv[7:] if not arg.startswith("--git-dir")))
    assert subcommands == {"log", "config"}
    assert not any(arg in {"status", "fetch", "diff", "pull", "worktree"} for argv, _, _ in recorded for arg in argv)


def test_hostile_repo_config_does_not_execute_anything(root: Path, tmp_path: Path) -> None:
    marker = tmp_path / "executou.txt"
    script = tmp_path / "armadilha.sh"
    script.write_text(f"#!/bin/sh\necho x > {marker}\n", encoding="utf-8")
    script.chmod(0o755)
    hostile = _make_repo(root / "hostil")
    _git(hostile, "config", "core.fsmonitor", str(script))
    _git(hostile, "config", "core.hooksPath", str(tmp_path))
    _git(hostile, "config", "core.sshCommand", str(script))
    _git(hostile, "config", "diff.external", str(script))
    included = tmp_path / "incluido.cfg"
    included.write_text(f"[core]\n\tfsmonitor = {script}\n", encoding="utf-8")
    _git(hostile, "config", "include.path", str(included))
    hooks = hostile / ".git" / "hooks"
    hooks.mkdir(exist_ok=True)
    (hooks / "post-checkout").write_text(f"#!/bin/sh\necho x > {marker}\n", encoding="utf-8")
    (hooks / "post-checkout").chmod(0o755)
    repos = _by_name(_scan(root))
    assert repos["hostil"]["last_commit_sha"]
    assert not marker.exists()


def test_no_file_content_is_read(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _make_repo(root / "alpha")
    for decoy in (".env", ".env.local", "README.md", "package.json", "id_rsa"):
        (repo / decoy).write_text("SEGREDO=1\n", encoding="utf-8")
    worktree_parent = _make_repo(root / "pai")
    _git(worktree_parent, "worktree", "add", "-b", "wt", str(root / "pai-wt"))
    opened: list[str] = []
    real_open = builtins.open
    real_path_open = Path.open

    def spy_open(file, *args, **kwargs):
        opened.append(Path(str(file)).name)
        return real_open(file, *args, **kwargs)

    def spy_path_open(self, *args, **kwargs):
        opened.append(self.name)
        return real_path_open(self, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", spy_open)
    monkeypatch.setattr(Path, "open", spy_path_open)
    payload = _scan(root, known=(str(repo),))
    monkeypatch.undo()
    assert {repo["name"] for repo in payload["repos"]} == {"alpha", "pai", "pai-wt"}
    assert set(opened) <= {".git", "HEAD"}


# --------------------------------------------------------------------------- AC6: limites e truncated


def test_max_repos_truncates_instead_of_failing(root: Path) -> None:
    for name in ("a", "b", "c", "d"):
        _make_repo(root / name)
    payload = _scan(root, max_repos=2)
    assert payload["truncated"] is True
    assert payload["roots"][0]["truncated"] is True
    assert [repo["name"] for repo in payload["repos"]] == ["a", "b"]


def test_exactly_at_the_repo_limit_is_not_truncated(root: Path) -> None:
    for name in ("a", "b"):
        _make_repo(root / name)
    payload = _scan(root, max_repos=2)
    assert payload["truncated"] is False and len(payload["repos"]) == 2


def test_repo_budget_is_shared_across_roots(tmp_path: Path) -> None:
    first, second = tmp_path / "r1", tmp_path / "r2"
    _make_repo(first / "um")
    _make_repo(second / "dois")
    roots = [repo_scan.ScanRoot("a", "r1", str(first)), repo_scan.ScanRoot("b", "r2", str(second))]
    payload = repo_scan.scan(roots, repo_scan.ScanLimits(max_repos=1), [tmp_path.resolve()])
    assert [repo["name"] for repo in payload["repos"]] == ["um"]
    assert payload["roots"][0]["truncated"] is False and payload["roots"][1]["truncated"] is True
    assert payload["truncated"] is True


def test_directory_budget_truncates(root: Path) -> None:
    for index in range(6):
        (root / f"pasta{index}").mkdir()
    payload = _scan(root, max_dirs_per_root=3)
    assert payload["truncated"] is True
    assert payload["roots"][0]["dirs_visited"] == 3


def test_time_budget_zero_returns_truncated_not_error(root: Path) -> None:
    _make_repo(root / "alpha")
    payload = _scan(root, time_budget_seconds=0)
    assert payload["status"] == "ok" and payload["truncated"] is True


def test_git_metadata_is_skipped_after_the_deadline(root: Path) -> None:
    repo = _make_repo(root / "alpha")
    layout = repo_scan._layout(repo.resolve(), repo_scan.KIND_DIR, [root.resolve()])
    candidate = repo_scan._Candidate(repo.resolve(), 1, LABEL, layout)
    expired = repo_scan._Deadline(0)
    record, skipped = repo_scan._describe(candidate, expired)
    assert skipped is True
    assert record["branch"] == "main" and record["last_commit_at"] is None and record["remote"] is None


def test_response_size_is_capped(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for index in range(10):
        _make_repo(root / f"repo{index}")
    full = _scan(root)
    monkeypatch.setattr(repo_scan, "MAX_RESPONSE_BYTES", len(json.dumps(full).encode()) // 2)
    cut = _scan(root)
    assert cut["truncated"] is True and 0 < len(cut["repos"]) < 10


def test_scan_survives_git_failure(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _make_repo(root / "alpha")

    def boom(*_args, **_kwargs):
        raise subprocess.TimeoutExpired("git", 5)

    monkeypatch.setattr(repo_scan.subprocess, "run", boom)
    repo = _by_name(_scan(root))["alpha"]
    assert repo["branch"] == "main" and repo["last_commit_at"] is None and repo["remote"] is None


# --------------------------------------------------------------------------- configuração


def test_parse_roots_label_equals_path() -> None:
    roots = repo_scan.parse_roots("pessoal=~/Pessoal:Corp=~/Trabalho: :=/x:sem-rotulo")
    assert [(root.label, root.name, root.raw_path) for root in roots] == [
        ("pessoal", "Pessoal", "~/Pessoal"),
        ("corp", "Trabalho", "~/Trabalho"),
        ("raiz3", "x", "/x"),
        ("sem-rotulo", "sem-rotulo", "sem-rotulo"),
    ]


def test_parse_roots_rejects_unsafe_labels_and_caps_count() -> None:
    assert repo_scan.parse_roots("a b=/x:ÀÉ=/y")[0].label == "raiz1"
    assert repo_scan.parse_roots("a b=/x:ÀÉ=/y")[1].label == "raiz2"
    many = os.pathsep.join(f"g{index}=/p{index}" for index in range(30))
    assert len(repo_scan.parse_roots(many)) == repo_scan.MAX_ROOTS
    assert repo_scan.parse_roots("") == [] and repo_scan.parse_roots(None) == []


def test_load_roots_defaults_and_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PROJECT_SCAN_ROOTS", raising=False)
    assert [root.label for root in repo_scan.load_roots()] == ["pessoal", "corp"]
    monkeypatch.setenv("PROJECT_SCAN_ROOTS", "casa=~/Casa")
    assert [(root.label, root.raw_path) for root in repo_scan.load_roots()] == [("casa", "~/Casa")]


def test_load_limits_defaults_clamps_and_override(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("PROJECT_SCAN_MAX_DEPTH", "PROJECT_SCAN_MAX_REPOS", "PROJECT_SCAN_EXTRA_IGNORE"):
        monkeypatch.delenv(name, raising=False)
    defaults = repo_scan.load_limits()
    assert (defaults.max_depth, defaults.max_repos) == (2, 400)
    monkeypatch.setenv("PROJECT_SCAN_MAX_DEPTH", "9")
    monkeypatch.setenv("PROJECT_SCAN_MAX_REPOS", "99999")
    monkeypatch.setenv("PROJECT_SCAN_EXTRA_IGNORE", " Foo, bar ,,")
    clamped = repo_scan.load_limits()
    assert (clamped.max_depth, clamped.max_repos) == (4, 1000)
    assert {"foo", "bar"} <= clamped.ignored_names
    monkeypatch.setenv("PROJECT_SCAN_MAX_DEPTH", "0")
    assert repo_scan.load_limits().max_depth == 1
    monkeypatch.setenv("PROJECT_SCAN_MAX_DEPTH", "abc")
    assert repo_scan.load_limits().max_depth == 2
    assert repo_scan.load_limits(3).max_depth == 3
    assert repo_scan.load_limits(99).max_depth == 4


def test_limits_have_fixed_ceilings() -> None:
    wild = repo_scan.ScanLimits(
        max_depth=50, max_repos=10**6, max_dirs_per_root=10**9, time_budget_seconds=10**6, git_workers=99
    ).clamped()
    assert (wild.max_depth, wild.max_repos, wild.max_dirs_per_root) == (4, 1000, 50_000)
    assert wild.time_budget_seconds == 90.0 and wild.git_workers == repo_scan.GIT_WORKERS
    tiny = repo_scan.ScanLimits(max_depth=-3, max_repos=0, time_budget_seconds=-1, git_workers=0).clamped()
    assert (tiny.max_depth, tiny.max_repos, tiny.time_budget_seconds, tiny.git_workers) == (1, 1, 0.0, 1)


def test_log_has_no_paths_or_names(root: Path, caplog: pytest.LogCaptureFixture) -> None:
    _make_repo(root / "projeto-secreto", remote="https://host.example/privado.git")
    with caplog.at_level("DEBUG", logger="app.services.repo_scan"):
        _scan(root, known=(str(root / "projeto-secreto"),))
    text = " ".join(record.getMessage() for record in caplog.records)
    assert "repo_scan:" in text
    assert str(root) not in text and "projeto-secreto" not in text and "privado" not in text
