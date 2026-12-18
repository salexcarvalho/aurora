"""Leitura somente-leitura de um projeto para a Aurora: pendências (specs/STATUS/BACKLOG) e git.

Nada do repositório é executado: só se lêem arquivos de texto (tamanho limitado, sem
seguir link simbólico para fora da raiz) e rodam-se comandos `git`/`gh` de LEITURA, por
argv (sem shell), com timeout curto e sem rede (git). Falha vira `None`/lista vazia.
Todo texto devolvido vem do repositório e deve ser tratado como dado não confiável.
"""

from __future__ import annotations

import itertools
import json
import os
import re
import shutil
import subprocess
import unicodedata
from pathlib import Path

MAX_FILE_BYTES = 64 * 1024
MAX_ITEM_CHARS = 140
MAX_PER_FILE = 15
MAX_TOTAL = 40
MAX_GLOB_SCAN = 200
MAX_SPEC_FILES = 12
MAX_PLAN_FILES = 5
GIT_TIMEOUT_SECONDS = 5
GH_TIMEOUT_SECONDS = 8

ROOT_DOCS = ("STATUS.md", "BACKLOG.md", "ROADMAP.md")
GLOB_DOCS = (("specs/**/*.md", MAX_SPEC_FILES), ("docs/**/PLANO*.md", MAX_PLAN_FILES))
SECTION_TOKENS = (
    "todo",
    "pendent",
    "pendenc",
    "proximo",
    "a fazer",
    "falta",
    "em aberto",
    "next",
    "backlog",
)

_CHECKBOX = re.compile(r"^(?:[-*+]|\d+[.)])\s+\[ \]\s+(.+)$")
_BULLET = re.compile(r"^(?:[-*+]|\d+[.)])\s+(.+)$")
_DONE = re.compile(r"^\[[xX]\]")
_HEADING = re.compile(r"^(#{1,6})\s+(.+)$")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def _plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _clean(text: str) -> str:
    return _CONTROL.sub("", text).strip()[:MAX_ITEM_CHARS]


def _is_pending_heading(title: str) -> bool:
    plain = _plain(title)
    return any(token in plain for token in SECTION_TOKENS)


def _read_limited(path: Path) -> str | None:
    try:
        with path.open("rb") as handle:
            raw = handle.read(MAX_FILE_BYTES)
    except OSError:
        return None
    return raw.decode("utf-8", errors="replace")


def parse_pending(text: str) -> list[tuple[int, str]]:
    """Itens pendentes de um markdown como (linha, texto): checkbox `[ ]` e bullets de seções de pendência."""
    items: list[tuple[int, str]] = []
    in_fence = False
    section_level: int | None = None
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if line.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence or not line:
            continue
        heading = _HEADING.match(line)
        if heading:
            section_level = _next_section_level(heading, section_level)
            continue
        item = _line_item(line, section_level is not None)
        if item:
            items.append((number, item))
    return items


def _next_section_level(heading: re.Match[str], current: int | None) -> int | None:
    """Nível da seção de pendência em vigor após ler um título (None = fora de seção)."""
    level = len(heading.group(1))
    if _is_pending_heading(heading.group(2)):
        return level
    return None if current is not None and level <= current else current


def _line_item(line: str, in_section: bool) -> str | None:
    box = _CHECKBOX.match(line)
    if box:
        return _clean(box.group(1)) or None
    if not in_section:
        return None
    bullet = _BULLET.match(line)
    if bullet and not _DONE.match(bullet.group(1)):
        return _clean(bullet.group(1)) or None
    return None


def _candidate_files(root: Path) -> list[Path]:
    root_resolved = root.resolve()
    found: list[Path] = []
    for name in ROOT_DOCS:
        found.append(root / name)
    for pattern, limit in GLOB_DOCS:
        found.extend(itertools.islice(sorted(itertools.islice(root.glob(pattern), MAX_GLOB_SCAN)), limit))
    safe: list[Path] = []
    for path in found:
        if path.is_symlink() or not path.is_file():
            continue
        if path.resolve().is_relative_to(root_resolved):
            safe.append(path)
    return safe


def scan_pending(root: Path) -> tuple[list[dict], list[str]]:
    """Varre os documentos de planejamento. Devolve (pendências com fonte arquivo:linha, fontes lidas)."""
    pendencias: list[dict] = []
    fontes: list[str] = []
    seen: set[str] = set()
    for path in _candidate_files(root):
        text = _read_limited(path)
        if text is None:
            continue
        rel = path.relative_to(root).as_posix()
        fontes.append(rel)
        added = 0
        for number, item in parse_pending(text):
            key = _plain(item)
            if key in seen or added >= MAX_PER_FILE or len(pendencias) >= MAX_TOTAL:
                continue
            seen.add(key)
            added += 1
            pendencias.append({"item": item, "fonte": f"{rel}:{number}"})
    return pendencias, fontes


def _git(root: Path, *args: str) -> str | None:
    """`git -C root ...` de leitura. fsmonitor desligado para o repo não executar nada."""
    if shutil.which("git") is None:
        return None
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}
    command = ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", str(root), *args]
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=GIT_TIMEOUT_SECONDS, check=False, env=env, cwd=root
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def _commit_row(line: str) -> dict:
    sha, _, rest = line.partition("\x1f")
    date, _, subject = rest.partition("\x1f")
    return {"sha": sha, "data": date, "assunto": _clean(subject)}


def git_summary(root: Path) -> dict | None:
    """Branch, commits recentes, branches recentes e arquivos não commitados. None se não for repositório git."""
    branch = _git(root, "symbolic-ref", "--short", "-q", "HEAD") or _git(root, "rev-parse", "--abbrev-ref", "HEAD")
    if branch is None:
        return None
    porcelain = _git(root, "status", "--porcelain") or ""
    dirty = [line[3:] for line in porcelain.splitlines() if line.strip()]
    log = _git(root, "log", "-n", "8", "--format=%h%x1f%cs%x1f%s") or ""
    refs = ("for-each-ref", "--count=8", "--sort=-committerdate", "--format=%(refname:short)", "refs/heads")
    branches = _git(root, *refs)
    return {
        "branch": branch,
        "commits_recentes": [_commit_row(line) for line in log.splitlines() if line],
        "branches_recentes": (branches or "").splitlines(),
        "nao_commitados": len(dirty),
        "arquivos_nao_commitados": [_clean(name) for name in dirty[:5]],
    }


def github_prs(root: Path, provider: str | None) -> list[dict] | None:
    """PRs abertos via `gh` quando disponível. None = indisponível (sem gh, sem auth, sem rede, não-GitHub)."""
    gh = shutil.which("gh")
    if provider != "github" or gh is None:
        return None
    env = {**os.environ, "GH_PROMPT_DISABLED": "1", "NO_COLOR": "1"}
    command = [gh, "pr", "list", "--limit", "10", "--json", "number,title,headRefName,url"]
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=GH_TIMEOUT_SECONDS, check=False, env=env, cwd=root
        )
        rows = json.loads(result.stdout) if result.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if not isinstance(rows, list):
        return None
    return [
        {"numero": row.get("number"), "titulo": _clean(str(row.get("title", ""))), "branch": row.get("headRefName")}
        for row in rows
        if isinstance(row, dict)
    ]
