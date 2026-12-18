"""Scanner somente leitura de repositórios git nas raízes autorizadas do host.

Roda no host agent (rota R0 ``POST /host/projects/scan``) e devolve só metadados:
nome, caminho canônico, branch, último commit (data e sha curto), remote
sanitizado e se é worktree. Nada de conteúdo de arquivo é aberto: as únicas
leituras são nomes de diretório, o arquivo ``.git`` (se arquivo, até 1 KB),
``HEAD`` (até 1 KB) e a saída de dois comandos git endurecidos
(``log -1`` e ``config --get``). Nenhum log leva caminho absoluto ou nome de
projeto: só contagens, rótulo de raiz e tempo.

Segurança (spec ``descoberta-projetos-disco``):
- raiz precisa estar dentro de ``DESKTOP_ALLOWED_ROOTS`` e cada candidato é
  re-resolvido e checado contra a raiz; symlink de diretório nunca é seguido;
- git hostil: argv em lista, sem shell, ``core.fsmonitor=false``,
  ``core.hooksPath=/dev/null``, ambiente mínimo sem ``GIT_*`` herdado, timeout;
- ``known_paths`` fora das raízes respondem ``present=false`` sem eco do caminho
  resolvido e sem distinguir "não existe" de "fora da raiz".
"""

from __future__ import annotations

import json
import logging
import os
import stat
import subprocess
import time
from collections import deque
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from app.services import project_catalog

logger = logging.getLogger(__name__)

DEFAULT_ROOTS = "pessoal=~/Pessoal:corp=~/Corp"
DEFAULT_MAX_DEPTH = 2
MAX_DEPTH_CEILING = 4
DEFAULT_MAX_REPOS = 400
MAX_REPOS_CEILING = 1000
DEFAULT_MAX_DIRS = 20_000
MAX_DIRS_CEILING = 50_000
DEFAULT_TIME_BUDGET_SECONDS = 45.0
TIME_BUDGET_CEILING_SECONDS = 90.0
GIT_TIMEOUT_SECONDS = 5
GIT_WORKERS = 8
MAX_RESPONSE_BYTES = 1_000_000
MAX_KNOWN_PATHS = 300
MAX_ROOTS = 10
MAX_LABEL_CHARS = 32
MAX_REMOTE_CHARS = 300
MAX_BRANCH_CHARS = 200
MAX_GITFILE_BYTES = 1024
MAX_GIT_OUTPUT_CHARS = 4096

DOT_GIT = ".git"
GIT_BINARY = "git"
SCHEME_GIT = "git"
KEY_NAME = "name"
KEY_PATH = "path"
KEY_REPOS = "repos"
KEY_TRUNCATED = "truncated"
KIND_DIR = "dir"
KIND_FILE = "file"
WORKTREES_DIR = "worktrees"
FIELD_SEPARATOR = "\x1f"
GITDIR_PREFIX = "gitdir:"

# Pastas que nunca são percorridas, além das ocultas (começam com ".") e de `IGNORED_DIRECTORIES`.
EXTRA_IGNORED_DIRECTORIES = frozenset({"venv", "site-packages"})
# Pares (pai, filho) bloqueados por caminho: worktrees do Orca e do Claude Code (D-U4).
BLOCKED_PATH_PAIRS = frozenset({("orca", "workspaces"), (".claude", WORKTREES_DIR)})

_URL_SCHEMES = frozenset({"https", "http", "ssh", SCHEME_GIT})
_SCP_ALLOWED_USER = SCHEME_GIT
_HOST_EXTRA_CHARS = frozenset(".-_")
_GIT_FLAGS = (
    "-c",
    "core.fsmonitor=false",
    "-c",
    "core.hooksPath=/dev/null",
    "-c",
    "log.showSignature=false",
)
_INHERITED_ENV = ("PATH", "HOME", "LANG")  # nada de GIT_* herdado (GIT_DIR, GIT_SSH_COMMAND, GIT_CONFIG_*...)
_GIT_ENV = {"GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1", "GIT_OPTIONAL_LOCKS": "0", "LC_ALL": "C"}
_REMOTE_URL_PATTERN = r"remote\..*\.url"  # padrão do `git config --get-regexp`, não é regex do Python


# --------------------------------------------------------------------------- configuração


@dataclass(frozen=True)
class ScanRoot:
    """Raiz configurada (`grupo=caminho`). O rótulo vira o `project_group` no backend."""

    label: str
    name: str
    raw_path: str


@dataclass(frozen=True)
class ScanLimits:
    max_depth: int = DEFAULT_MAX_DEPTH
    max_repos: int = DEFAULT_MAX_REPOS
    max_dirs_per_root: int = DEFAULT_MAX_DIRS
    time_budget_seconds: float = DEFAULT_TIME_BUDGET_SECONDS
    extra_ignore: frozenset[str] = frozenset()
    git_workers: int = GIT_WORKERS

    def clamped(self) -> ScanLimits:
        """Aplica os tetos fixos do código, qualquer que seja a origem dos valores."""
        return replace(
            self,
            max_depth=_clamp(self.max_depth, 1, MAX_DEPTH_CEILING),
            max_repos=_clamp(self.max_repos, 1, MAX_REPOS_CEILING),
            max_dirs_per_root=_clamp(self.max_dirs_per_root, 1, MAX_DIRS_CEILING),
            time_budget_seconds=min(max(self.time_budget_seconds, 0.0), TIME_BUDGET_CEILING_SECONDS),
            git_workers=_clamp(self.git_workers, 1, GIT_WORKERS),
        )

    @property
    def ignored_names(self) -> frozenset[str]:
        base = {name.casefold() for name in project_catalog.IGNORED_DIRECTORIES}
        return frozenset(base | EXTRA_IGNORED_DIRECTORIES | {name.casefold() for name in self.extra_ignore})


def _clamp(value: int, low: int, high: int) -> int:
    return max(low, min(high, value))


def _env_int(name: str, default: int, low: int, high: int) -> int:
    try:
        return _clamp(int(os.environ.get(name, "").strip() or default), low, high)
    except ValueError:
        return default


def _valid_label(value: str) -> bool:
    return 0 < len(value) <= MAX_LABEL_CHARS and all(ch.isascii() and (ch.isalnum() or ch in "_-") for ch in value)


def parse_roots(raw: str | None) -> list[ScanRoot]:
    """`grupo=caminho` separados por `os.pathsep`. Sem `=`, o rótulo vem do nome da pasta."""
    roots: list[ScanRoot] = []
    for item in (raw or "").split(os.pathsep):
        label_part, sep, path_part = item.partition("=")
        raw_path = (path_part if sep else item).strip()
        if not raw_path or len(roots) >= MAX_ROOTS:
            continue
        name = Path(raw_path).name
        label = (label_part if sep else name).strip().casefold()
        roots.append(ScanRoot(label if _valid_label(label) else f"raiz{len(roots) + 1}", name, raw_path))
    return roots


def load_roots() -> list[ScanRoot]:
    return parse_roots(os.environ.get("PROJECT_SCAN_ROOTS", "").strip() or DEFAULT_ROOTS)


def load_limits(max_depth: int | None = None) -> ScanLimits:
    """Limites do ambiente do host agent; `max_depth` da chamada vence a env (sempre 1..4)."""
    depth = max_depth if max_depth is not None else _env_int("PROJECT_SCAN_MAX_DEPTH", DEFAULT_MAX_DEPTH, 1, 4)
    extra = {part.strip() for part in os.environ.get("PROJECT_SCAN_EXTRA_IGNORE", "").split(",") if part.strip()}
    return ScanLimits(
        max_depth=depth,
        max_repos=_env_int("PROJECT_SCAN_MAX_REPOS", DEFAULT_MAX_REPOS, 1, MAX_REPOS_CEILING),
        extra_ignore=frozenset(extra),
    ).clamped()


# --------------------------------------------------------------------------- sanitização do remote


def _clean_remote_input(raw: object) -> str | None:
    if not isinstance(raw, str):
        return None
    value = raw.strip()
    bad = not value or len(value) > MAX_REMOTE_CHARS * 4 or any(ch.isspace() or ord(ch) < 32 for ch in value)
    return None if bad else value


def _sanitize_url(value: str) -> str | None:
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        return None
    host = parts.hostname
    if parts.scheme.lower() not in _URL_SCHEMES or not host:
        return None
    host_text = f"[{host}]" if ":" in host else host
    netloc = f"{host_text}:{port}" if port else host_text
    return f"{parts.scheme.lower()}://{netloc}{parts.path}"


def _valid_scp_host(host: str) -> bool:
    return bool(host) and host[0].isalnum() and all(ch.isalnum() or ch in _HOST_EXTRA_CHARS for ch in host)


def _sanitize_scp(value: str) -> str | None:
    """`usuario@host:caminho`. Só mantém o usuário `git`; sem `@` antes do primeiro `:` não é scp."""
    user_host, sep, path = value.partition(":")
    if not sep or "@" not in user_host:
        return None
    user, _, host = user_host.rpartition("@")
    path = path.partition("?")[0].partition("#")[0]
    if not _valid_scp_host(host) or not path or path.startswith(":"):
        return None
    return f"{_SCP_ALLOWED_USER}@{host}:{path}" if user == _SCP_ALLOWED_USER else f"{host}:{path}"


def sanitize_remote(raw: object) -> str | None:
    """Remote sem credencial e só em esquemas conhecidos; qualquer outra coisa vira `None`.

    Aceita https/http/ssh/git (remove usuário, senha, token, query e fragmento) e a forma scp
    `git@host:caminho`. `file://`, `ext::`, caminho local e URL acima de 300 caracteres viram `None`.
    """
    value = _clean_remote_input(raw)
    if value is None:
        return None
    result = _sanitize_url(value) if "://" in value else _sanitize_scp(value)
    return result if result and len(result) <= MAX_REMOTE_CHARS else None


# --------------------------------------------------------------------------- caminhos e layout do .git


@dataclass(frozen=True)
class _Layout:
    """Onde ficam os dados git de um repositório. `git_dir=None` = nada de git deve ser executado."""

    git_dir: Path | None
    config_dir: Path | None
    is_worktree: bool = False
    parent: Path | None = None


@dataclass(frozen=True)
class _Candidate:
    path: Path
    depth: int
    label: str
    layout: _Layout


def _within(path: Path, root: Path) -> bool:
    return path == root or path.is_relative_to(root)


def _within_any(path: Path, roots: Sequence[Path]) -> bool:
    return any(_within(path, root) for root in roots)


def _git_kind(dot_git: Path) -> str | None:
    """`dir` ou `file` (arquivo regular). Symlink, ausente ou outro tipo => `None`."""
    try:
        mode = os.lstat(dot_git).st_mode
    except OSError:
        return None
    if stat.S_ISDIR(mode):
        return KIND_DIR
    return KIND_FILE if stat.S_ISREG(mode) else None


def _read_gitfile(dot_git: Path) -> Path | None:
    """Alvo resolvido de um `.git` arquivo (`gitdir: <caminho>`), com no máximo 1 KB lido."""
    try:
        if dot_git.stat().st_size > MAX_GITFILE_BYTES:
            return None
        text = dot_git.read_text(encoding="utf-8", errors="replace").strip()
        if not text.startswith(GITDIR_PREFIX):
            return None
        raw = text[len(GITDIR_PREFIX) :].strip()
        if not raw or "\x00" in raw:
            return None
        target = Path(raw)
        return (target if target.is_absolute() else dot_git.parent / target).resolve()
    except (OSError, RuntimeError, ValueError):
        return None


def _is_submodule_gitdir(parts: Sequence[str]) -> bool:
    return any(first == DOT_GIT and second == "modules" for first, second in zip(parts, parts[1:], strict=False))


def _worktree_layout(target: Path, allowed: Sequence[Path]) -> _Layout:
    """`target` = `<pai>/.git/worktrees/<nome>`. Pai inválido ou fora das raízes => órfã (sem git)."""
    parent = target.parents[2]
    parent_git = parent / DOT_GIT
    valid = _git_kind(parent_git) == KIND_DIR and target.is_dir() and _within_any(parent, allowed)
    if not valid:
        return _Layout(git_dir=None, config_dir=None, is_worktree=True)
    return _Layout(git_dir=target, config_dir=parent_git, is_worktree=True, parent=parent)


def _linked_layout(target: Path, allowed: Sequence[Path]) -> _Layout | None:
    if target.parent.name == WORKTREES_DIR and target.parent.parent.name == DOT_GIT:
        return _worktree_layout(target, allowed)
    # Submódulo vira repositório normal; outro `gitdir` (ex.: --separate-git-dir) é ignorado.
    if _is_submodule_gitdir(target.parts) and target.is_dir() and _within_any(target, allowed):
        return _Layout(git_dir=target, config_dir=target)
    return None


def _layout(repo: Path, kind: str, allowed: Sequence[Path]) -> _Layout | None:
    dot_git = repo / DOT_GIT
    if kind == KIND_DIR:
        return _Layout(git_dir=dot_git, config_dir=dot_git)
    target = _read_gitfile(dot_git)
    return _linked_layout(target, allowed) if target is not None else None


# --------------------------------------------------------------------------- varredura de pastas


class _Deadline:
    def __init__(self, seconds: float) -> None:
        self._end = time.monotonic() + seconds

    def expired(self) -> bool:
        return time.monotonic() >= self._end


@dataclass
class _Walk:
    limits: ScanLimits
    deadline: _Deadline
    budget: int
    seen: set[Path]
    found: list[_Candidate] = field(default_factory=list)
    dirs_visited: int = 0
    truncated: bool = False

    def over_limit(self) -> bool:
        if self.deadline.expired() or self.dirs_visited >= self.limits.max_dirs_per_root:
            self.truncated = True
        return self.truncated

    def add(self, candidate: _Candidate) -> bool:
        """False = parar a varredura desta raiz (teto de repositórios)."""
        if candidate.path in self.seen:
            return True
        if len(self.found) >= self.budget:
            self.truncated = True
            return False
        self.seen.add(candidate.path)
        self.found.append(candidate)
        return True


def _is_candidate_dir(entry: os.DirEntry[str], parent_name: str, root_dev: int, ignored: frozenset[str]) -> bool:
    name = entry.name
    folded = name.casefold()
    if name.startswith(".") or folded in ignored or (parent_name.casefold(), folded) in BLOCKED_PATH_PAIRS:
        return False
    try:
        if not entry.is_dir(follow_symlinks=False):
            return False
        return entry.stat(follow_symlinks=False).st_dev == root_dev
    except OSError:
        return False


def _child_dirs(current: Path, root_dev: int, ignored: frozenset[str]) -> list[Path]:
    """Subpastas candidatas em ordem estável: sem symlink, ocultas, ignoradas ou de outro sistema de arquivos."""
    try:
        with os.scandir(current) as entries:
            names = sorted(e.name for e in entries if _is_candidate_dir(e, current.name, root_dev, ignored))
    except OSError:
        return []
    return [current / name for name in names]


def _resolve_inside(child: Path, root: Path) -> Path | None:
    try:
        resolved = child.resolve()
    except (OSError, RuntimeError):
        return None
    return resolved if resolved != root and resolved.is_relative_to(root) else None


@dataclass(frozen=True)
class _RootContext:
    root: Path
    label: str
    allowed: Sequence[Path]
    ignored: frozenset[str]
    root_dev: int


def _visit(child: Path, depth: int, ctx: _RootContext, walk: _Walk, queue: deque[tuple[Path, int]]) -> bool:
    """Examina uma subpasta. False = parar esta raiz."""
    resolved = _resolve_inside(child, ctx.root)
    if resolved is None:
        return True
    kind = _git_kind(resolved / DOT_GIT)
    if kind is None:
        if depth < walk.limits.max_depth:
            queue.append((resolved, depth))
        return True
    layout = _layout(resolved, kind, ctx.allowed)
    if layout is None:
        return True
    return walk.add(_Candidate(resolved, depth, ctx.label, layout))


def _walk_root(ctx: _RootContext, walk: _Walk) -> None:
    """BFS: um repositório é a unidade; não se desce nele (monorepo e submódulos não são indexados por dentro)."""
    queue: deque[tuple[Path, int]] = deque([(ctx.root, 0)])
    while queue:
        current, depth = queue.popleft()
        for child in _child_dirs(current, ctx.root_dev, ctx.ignored):
            if walk.over_limit():
                return
            walk.dirs_visited += 1
            if not _visit(child, depth + 1, ctx, walk, queue):
                return


def _prepare_root(root: ScanRoot, allowed: Sequence[Path]) -> Path | None:
    try:
        resolved = Path(root.raw_path).expanduser().resolve()
        usable = resolved.is_dir() and _within_any(resolved, allowed)
    except (OSError, RuntimeError, ValueError):
        return None
    return resolved if usable else None


def _scan_roots(
    roots: Sequence[ScanRoot], limits: ScanLimits, allowed: Sequence[Path], deadline: _Deadline
) -> tuple[list[_Candidate], list[dict]]:
    seen: set[Path] = set()
    candidates: list[_Candidate] = []
    summaries: list[dict] = []
    for root in roots:
        resolved = _prepare_root(root, allowed)
        summary = {"label": root.label, KEY_NAME: root.name, "ok": resolved is not None}
        if resolved is None:
            summaries.append({**summary, KEY_TRUNCATED: False, "dirs_visited": 0, KEY_REPOS: 0})
            continue
        walk = _Walk(limits, deadline, max(limits.max_repos - len(seen), 0), seen)
        ctx = _RootContext(resolved, root.label, allowed, limits.ignored_names, resolved.stat().st_dev)
        _walk_root(ctx, walk)
        candidates.extend(walk.found)
        summaries.append(
            {**summary, KEY_TRUNCATED: walk.truncated, "dirs_visited": walk.dirs_visited, KEY_REPOS: len(walk.found)}
        )
    return candidates, summaries


def repo_paths(roots: Sequence[ScanRoot], limits: ScanLimits, allowed_roots: Sequence[Path]) -> list[Path]:
    """Caminhos canônicos dos repositórios achados nas raízes, sem rodar git (índice leve para resolver ids)."""
    limits = limits.clamped()
    candidates, _ = _scan_roots(roots, limits, allowed_roots, _Deadline(limits.time_budget_seconds))
    return [candidate.path for candidate in candidates]


# --------------------------------------------------------------------------- git endurecido


def _git_env() -> dict[str, str]:
    env = {key: os.environ[key] for key in _INHERITED_ENV if key in os.environ}
    env.update(_GIT_ENV)
    return env


def _run_git(args: Sequence[str], cwd: Path) -> str | None:
    """`git <flags endurecidas> <args>` em argv, sem shell e sem rede. `None` em qualquer falha."""
    try:
        result = subprocess.run(
            [GIT_BINARY, *_GIT_FLAGS, *args],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=GIT_TIMEOUT_SECONDS,
            check=False,
            env=_git_env(),
            cwd=cwd,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return result.stdout[:MAX_GIT_OUTPUT_CHARS].strip() if result.returncode == 0 else None


def _last_commit(git_dir: Path) -> tuple[str | None, str | None]:
    """(data ISO, sha curto) do HEAD. Sem assunto de commit (texto de terceiros)."""
    # `--` no fim: a pasta do git contém um arquivo `HEAD`, o que tornaria o argumento ambíguo.
    out = _run_git([f"--git-dir={git_dir}", "log", "-1", f"--format=%h{FIELD_SEPARATOR}%cI", "HEAD", "--"], git_dir)
    sha, sep, date = (out or "").partition(FIELD_SEPARATOR)
    if not sep or not sha or not all(ch in "0123456789abcdef" for ch in sha.lower()):
        return None, None
    try:
        datetime.fromisoformat(date)
    except ValueError:
        return None, sha
    return date, sha


def _config_lookup(config_file: Path, *args: str) -> str | None:
    return _run_git(["config", "--file", str(config_file), "--no-includes", *args], config_file.parent)


def _remote(config_dir: Path) -> str | None:
    """Remote `origin` (ou o primeiro), lido do arquivo de config sem includes e sanitizado."""
    config_file = config_dir / "config"
    value = _config_lookup(config_file, "--get", "remote.origin.url")
    if not value:
        listing = _config_lookup(config_file, "--get-regexp", _REMOTE_URL_PATTERN)
        first = (listing or "").splitlines()[0] if listing else ""
        value = first.partition(" ")[2]
    return sanitize_remote(value)


def _describe(candidate: _Candidate, deadline: _Deadline) -> tuple[dict, bool]:
    """Registro público do repositório e se os metadados git foram pulados por falta de tempo."""
    layout = candidate.layout
    branch = date = sha = remote = None
    skipped = False
    if layout.git_dir is not None and layout.config_dir is not None:
        branch = (project_catalog._git_branch(candidate.path) or "")[:MAX_BRANCH_CHARS] or None
        if deadline.expired():
            skipped = True
        else:
            date, sha = _last_commit(layout.git_dir)
            remote = _remote(layout.config_dir)
    record = {
        "project_id": project_catalog._public_id(candidate.path),
        KEY_NAME: candidate.path.name,
        KEY_PATH: str(candidate.path),
        "root": candidate.label,
        "depth": candidate.depth,
        "branch": branch,
        "last_commit_at": date,
        "last_commit_sha": sha,
        "remote": remote,
        "is_worktree": layout.is_worktree,
        "parent_path": str(layout.parent) if layout.parent else None,
    }
    return record, skipped


def _describe_all(candidates: Sequence[_Candidate], limits: ScanLimits, deadline: _Deadline) -> tuple[list[dict], bool]:
    if not candidates:
        return [], False
    with ThreadPoolExecutor(max_workers=limits.git_workers) as pool:
        results = list(pool.map(lambda item: _describe(item, deadline), candidates))
    records = sorted((record for record, _ in results), key=lambda r: (r["root"], r[KEY_NAME], r[KEY_PATH]))
    return records, any(skipped for _, skipped in results)


# --------------------------------------------------------------------------- known_paths


def _known_entry(raw: str, canonical: Path | None = None, is_repo: bool = False) -> dict:
    return {
        KEY_PATH: raw,
        "canonical": str(canonical) if canonical else None,
        "present": canonical is not None,
        "is_repo": is_repo,
    }


def check_known_path(raw: str, allowed: Sequence[Path]) -> dict:
    """Presença de um caminho já conhecido pelo backend, independente da profundidade.

    Fora das raízes, inexistente e não-diretório dão a mesma resposta (`present=false`, sem `canonical`).
    """
    try:
        resolved = Path(raw).expanduser().resolve(strict=False)
        present = _within_any(resolved, allowed) and resolved.is_dir()
    except (OSError, RuntimeError, ValueError):
        return _known_entry(raw)
    if not present:
        return _known_entry(raw)
    return _known_entry(raw, resolved, is_repo=_git_kind(resolved / DOT_GIT) is not None)


# --------------------------------------------------------------------------- resposta


def _fit_response(payload: dict) -> dict:
    """Garante o teto de 1 MB cortando repositórios do fim (e marcando `truncated`)."""
    size = len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    repos = payload[KEY_REPOS]
    if size <= MAX_RESPONSE_BYTES or not repos:
        return payload
    keep = int(len(repos) * MAX_RESPONSE_BYTES / size * 0.95)
    return {**payload, KEY_REPOS: repos[:keep], KEY_TRUNCATED: True}


def scan(
    roots: Sequence[ScanRoot],
    limits: ScanLimits,
    allowed_roots: Sequence[Path],
    known_paths: Iterable[str] = (),
) -> dict:
    """Varre as raízes e devolve o payload do RF-1. Nunca levanta por falha de disco ou de git."""
    started = time.monotonic()
    limits = limits.clamped()
    deadline = _Deadline(limits.time_budget_seconds)
    candidates, summaries = _scan_roots(roots, limits, allowed_roots, deadline)
    repos, skipped = _describe_all(candidates, limits, deadline)
    known = [check_known_path(raw, allowed_roots) for raw in list(dict.fromkeys(known_paths))[:MAX_KNOWN_PATHS]]
    elapsed_ms = int((time.monotonic() - started) * 1000)
    truncated = skipped or any(summary[KEY_TRUNCATED] for summary in summaries)
    payload = _fit_response(
        {
            "status": "ok",
            "scanned_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "elapsed_ms": elapsed_ms,
            "max_depth": limits.max_depth,
            KEY_TRUNCATED: truncated,
            "roots": summaries,
            KEY_REPOS: repos,
            "known": known,
        }
    )
    logger.info(
        "repo_scan: raizes_ok=%d/%d repos=%d known=%d truncado=%s elapsed_ms=%d",
        sum(1 for summary in summaries if summary["ok"]),
        len(summaries),
        len(payload[KEY_REPOS]),
        len(known),
        payload[KEY_TRUNCATED],
        elapsed_ms,
    )
    return payload
