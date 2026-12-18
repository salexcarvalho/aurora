"""Descoberta limitada de projetos dentro das raízes autorizadas do host.

O catálogo coleta somente metadados. Arquivos de código, ambientes e
credenciais não são lidos nem enviados ao backend/modelo.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path


class ProjectCatalogError(RuntimeError):
    """Configuração ou identificador de projeto inválido."""


IGNORED_DIRECTORIES = {
    ".cache",
    ".idea",
    ".next",
    ".nuxt",
    ".pytest_cache",
    ".tox",
    ".venv",
    ".vscode",
    "__pycache__",
    "bin",
    "build",
    "coverage",
    "dist",
    "node_modules",
    "obj",
    "target",
    "vendor",
}

SENSITIVE_NAMES = {
    ".env",
    ".git-credentials",
    ".npmrc",
    ".pypirc",
    "credentials.json",
    "id_dsa",
    "id_ed25519",
    "id_rsa",
    "secrets.json",
}

PROJECT_MARKERS: dict[str, tuple[str, ...]] = {
    "python": ("pyproject.toml", "requirements.txt", "setup.py"),
    "node": ("package.json",),
    "go": ("go.mod",),
    "java": ("pom.xml", "build.gradle", "build.gradle.kts"),
    "dotnet": ("*.sln", "*.csproj"),
    "php": ("composer.json",),
    "rust": ("Cargo.toml",),
    "docker": ("compose.yml", "compose.yaml", "docker-compose.yml", "Dockerfile"),
}

DOC_NAMES = ("README.md", "README.rst", "README.txt", "README")


@dataclass(frozen=True)
class LocalProject:
    id: str
    name: str
    root: str
    relative_path: str
    project_type: str
    branch: str | None
    modified_at: str
    technologies: tuple[str, ...]
    documentation: str | None

    def as_dict(self) -> dict:
        value = asdict(self)
        value["technologies"] = list(self.technologies)
        return value


def allowed_roots() -> list[Path]:
    raw = os.environ.get("DESKTOP_ALLOWED_ROOTS", "").strip()
    roots: list[Path] = []
    for value in raw.split(os.pathsep):
        if not value.strip():
            continue
        root = Path(value).expanduser().resolve()
        if root.is_dir() and root not in roots:
            roots.append(root)
    if not roots:
        raise ProjectCatalogError("Nenhuma raiz de projetos foi autorizada em DESKTOP_ALLOWED_ROOTS.")
    return roots


def _within(path: Path, root: Path) -> bool:
    return path == root or path.is_relative_to(root)


def validate_project_path(path: Path) -> tuple[Path, Path]:
    resolved = path.expanduser().resolve()
    if not resolved.is_dir():
        raise ProjectCatalogError("Projeto não encontrado no host.")
    for root in allowed_roots():
        if _within(resolved, root):
            return resolved, root
    raise ProjectCatalogError("Projeto fora das raízes autorizadas.")


def _public_id(path: Path) -> str:
    return hashlib.sha256(str(path).encode("utf-8")).hexdigest()[:24]


def _safe_children(path: Path) -> list[Path]:
    try:
        return list(path.iterdir())
    except (OSError, PermissionError):
        return []


def _marker_names(path: Path) -> set[str]:
    names: set[str] = set()
    for child in _safe_children(path):
        if child.is_symlink() or not child.is_file():
            continue
        if child.name.lower() in SENSITIVE_NAMES or child.name.startswith(".env"):
            continue
        names.add(child.name)
    return names


def _technologies(names: set[str]) -> tuple[str, ...]:
    detected: list[str] = []
    for technology, markers in PROJECT_MARKERS.items():
        if any(
            marker in names or (marker.startswith("*.") and any(name.endswith(marker[1:]) for name in names))
            for marker in markers
        ):
            detected.append(technology)
    return tuple(detected)


def _looks_like_project(path: Path, names: set[str]) -> bool:
    if (path / ".git").is_dir() or (path / ".git").is_file():
        return True
    return bool(_technologies(names))


def _resolve_git_dir(path: Path) -> Path | None:
    """Diretório git real: `.git` pode ser pasta (clone) ou arquivo `gitdir:` (worktree)."""
    dot_git = path / ".git"
    try:
        if dot_git.is_symlink():
            return None
        if dot_git.is_dir():
            return dot_git
        if not dot_git.is_file() or dot_git.stat().st_size > 1024:
            return None
        content = dot_git.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None
    prefix = "gitdir:"
    if not content.startswith(prefix):
        return None
    target = Path(content[len(prefix) :].strip())
    return target if target.is_absolute() else (path / target).resolve()


def _git_branch(path: Path) -> str | None:
    git_dir = _resolve_git_dir(path)
    if git_dir is None:
        return None
    head = git_dir / "HEAD"
    try:
        if not head.is_file() or head.is_symlink() or head.stat().st_size > 1024:
            return None
        value = head.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None
    prefix = "ref: refs/heads/"
    return value[len(prefix) :] if value.startswith(prefix) else value[:12] or None


GIT_TIMEOUT_SECONDS = 5


def _run_git(path: Path, *args: str) -> str | None:
    """Executa `git -C <path> ...` (argv, sem shell, sem rede). None em qualquer falha."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0", "LC_ALL": "C"}
    try:
        result = subprocess.run(
            ["git", "-C", str(path), *args],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_SECONDS,
            check=False,
            env=env,
            cwd=path,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def _git_last_commit(path: Path) -> dict | None:
    raw = _run_git(path, "log", "-1", "--format=%H%x1f%s%x1f%cI")
    if not raw:
        return None
    sha, _, rest = raw.partition("\x1f")
    subject, _, date = rest.partition("\x1f")
    return {"sha": sha, "subject": subject, "date": date}


def _git_ahead_behind(path: Path) -> tuple[int | None, int | None]:
    raw = _run_git(path, "rev-list", "--left-right", "--count", "@{upstream}...HEAD")
    parts = raw.split() if raw else []
    if len(parts) != 2 or not all(part.isdigit() for part in parts):
        return None, None
    return int(parts[1]), int(parts[0])


def _worktree_entry(block: str) -> dict | None:
    entry: dict = {"path": None, "branch": None}
    for line in block.splitlines():
        key, _, value = line.partition(" ")
        if key == "worktree":
            entry["path"] = value
        elif key == "branch":
            entry["branch"] = value.removeprefix("refs/heads/")
    return entry if entry["path"] else None


def _git_worktrees(path: Path) -> list[dict]:
    raw = _run_git(path, "worktree", "list", "--porcelain")
    if not raw:
        return []
    entries = (_worktree_entry(block) for block in raw.split("\n\n"))
    return [entry for entry in entries if entry]


def git_status(path: Path) -> dict:
    """Estado git local, sem rede (nunca faz fetch). Nunca levanta exceção."""
    path = Path(path)
    ahead, behind = _git_ahead_behind(path)
    return {
        "branch": _git_branch(path),
        "last_commit": _git_last_commit(path),
        "ahead": ahead,
        "behind": behind,
        "worktrees": _git_worktrees(path),
    }


def _documentation(names: set[str]) -> str | None:
    return next((name for name in DOC_NAMES if name in names), None)


def _modified_at(path: Path, names: set[str]) -> str:
    timestamps = [path.stat().st_mtime]
    for name in names:
        if name in SENSITIVE_NAMES or name.startswith(".env"):
            continue
        try:
            timestamps.append((path / name).stat().st_mtime)
        except OSError:
            continue
    from datetime import datetime, timezone

    return datetime.fromtimestamp(max(timestamps), tz=timezone.utc).isoformat()


def _project(path: Path, root: Path, names: set[str]) -> LocalProject:
    technologies = _technologies(names)
    relative = path.relative_to(root)
    return LocalProject(
        id=_public_id(path),
        name=path.name,
        root=root.name,
        relative_path="." if not relative.parts else relative.as_posix(),
        project_type=technologies[0] if technologies else "git",
        branch=_git_branch(path),
        modified_at=_modified_at(path, names),
        technologies=technologies,
        documentation=_documentation(names),
    )


def discover_projects(*, max_depth: int = 3, max_projects: int = 250) -> list[LocalProject]:
    max_depth = max(1, min(max_depth, 6))
    max_projects = max(1, min(max_projects, 1000))
    projects: list[LocalProject] = []

    for root in allowed_roots():
        queue: list[tuple[Path, int]] = [(root, 0)]
        while queue and len(projects) < max_projects:
            current, depth = queue.pop(0)
            if current.is_symlink():
                continue
            try:
                resolved, _ = validate_project_path(current)
            except ProjectCatalogError:
                continue
            names = _marker_names(resolved)
            if _looks_like_project(resolved, names):
                projects.append(_project(resolved, root, names))
                # Um repositório é unidade de isolamento; não indexe monorepo por
                # completo. Subprojetos permanecem encontráveis por busca manual.
                continue
            if depth >= max_depth:
                continue
            for child in _safe_children(resolved):
                if (
                    child.is_symlink()
                    or not child.is_dir()
                    or child.name in IGNORED_DIRECTORIES
                    or child.name.startswith(".")
                ):
                    continue
                queue.append((child, depth + 1))

    return sorted(projects, key=lambda item: (item.root.lower(), item.name.lower(), item.relative_path))


def _discovered_matches(normalized: str) -> list[tuple[LocalProject, Path]]:
    matches: list[tuple[LocalProject, Path]] = []
    for project in discover_projects():
        if project.id != normalized:
            continue
        for root in allowed_roots():
            path = root if project.relative_path == "." else root / project.relative_path
            try:
                resolved, _ = validate_project_path(path)
            except ProjectCatalogError:
                continue
            # O nome público da raiz não é único. O hash do caminho canônico
            # elimina ambiguidades sem devolver o caminho absoluto pela API.
            if _public_id(resolved) == normalized:
                matches.append((project, resolved))
    return matches


def _scanner_matches(normalized: str) -> list[tuple[LocalProject, Path]]:
    """Índice do scanner novo (descoberta pelo disco), com as mesmas raízes e a mesma allowlist do sync.

    O `project_id` do scanner é o mesmo hash do caminho canônico, então todo repositório listado pelo sync pode ser
    aberto, mesmo fora do critério da descoberta antiga (profundidade 3, teto de 250 projetos).
    """
    from app.services import repo_scan  # import tardio: repo_scan importa este módulo

    allowed = allowed_roots()
    matches: list[tuple[LocalProject, Path]] = []
    for candidate in repo_scan.repo_paths(repo_scan.load_roots(), repo_scan.load_limits(), allowed):
        if _public_id(candidate) != normalized:
            continue
        try:
            resolved, root = validate_project_path(candidate)
        except ProjectCatalogError:
            continue
        if _public_id(resolved) == normalized:
            matches.append((_project(resolved, root, _marker_names(resolved)), resolved))
    return matches


def resolve_project(project_id: str) -> tuple[LocalProject, Path]:
    normalized = (project_id or "").strip().lower()
    if len(normalized) != 24 or any(char not in "0123456789abcdef" for char in normalized):
        raise ProjectCatalogError("Identificador de projeto inválido.")
    # Índice do scanner primeiro (git, 2 níveis, sem ler marcadores); a descoberta antiga (marcadores sem git,
    # profundidade 3) fica de fallback. O id é o mesmo hash do caminho: achado pelos dois, dá o mesmo caminho.
    matches = _scanner_matches(normalized) or _discovered_matches(normalized)
    if not matches:
        raise ProjectCatalogError("Projeto não encontrado ou removido.")
    if len(matches) > 1:
        raise ProjectCatalogError("Identificador de projeto ambíguo.")
    return matches[0]


def summarize_project(project_id: str) -> dict:
    """Resumo determinístico e limitado, gerado sob demanda pelo host."""
    project, path = resolve_project(project_id)
    overview = ""
    if project.documentation:
        readme = path / project.documentation
        try:
            if not readme.is_symlink() and readme.is_file() and readme.stat().st_size <= 131_072:
                content = readme.read_text(encoding="utf-8", errors="replace")
                content = re.sub(r"```.*?```", " ", content, flags=re.DOTALL)
                content = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", content)
                content = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", content)
                content = re.sub(r"<[^>]+>", " ", content)
                content = re.sub(r"^#{1,6}\s*", "", content, flags=re.MULTILINE)
                content = re.sub(r"\s+", " ", content).strip()
                overview = content[:600]
        except OSError:
            overview = ""
    technologies = ", ".join(project.technologies) or project.project_type
    deterministic = (
        f"Projeto {project.name}, tipo {project.project_type}, tecnologias {technologies}. "
        f"Branch {project.branch or 'não detectada'}."
    )
    return {
        "project": project.as_dict(),
        "summary": overview or deterministic,
        "summary_source": "documentation" if overview else "metadata",
    }
