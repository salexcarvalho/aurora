"""Adaptador somente leitura para um vault Obsidian externo opcional.

O vault interno do Aurora continua em ``obsidian_kb`` e pode receber exports.
Este módulo nunca cria diretórios, nunca escreve arquivos e nunca devolve o
caminho absoluto ou o corpo integral das notas pela API.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

from app.config import get_settings
from app.services import obsidian_kb

settings = get_settings()

_IGNORED_DIRS = {
    ".git",
    ".obsidian",
    ".trash",
    ".stfolder",
    "node_modules",
}


class ExternalObsidianError(RuntimeError):
    """Vault ausente, inacessível ou com configuração insegura."""


def _root() -> Path:
    configured = settings.obsidian_external_vault_path
    if configured is None:
        raise ExternalObsidianError("Vault Obsidian externo não configurado.")
    if configured.is_symlink():
        raise ExternalObsidianError("A raiz do vault externo não pode ser um symlink.")
    try:
        root = configured.resolve(strict=True)
    except OSError as exc:
        raise ExternalObsidianError("Vault Obsidian externo não está acessível.") from exc
    if not root.is_dir():
        raise ExternalObsidianError("Vault Obsidian externo não é um diretório.")
    return root


def _markdown_files(root: Path) -> tuple[list[Path], bool]:
    limit = settings.obsidian_external_max_notes
    files: list[Path] = []
    stack = [root]
    truncated = False
    while stack:
        current = stack.pop()
        try:
            children = sorted(current.iterdir(), key=lambda item: item.name.lower())
        except (OSError, PermissionError):
            continue
        for child in children:
            if child.is_symlink():
                continue
            if child.is_dir():
                if child.name not in _IGNORED_DIRS and not child.name.startswith("."):
                    stack.append(child)
                continue
            if child.is_file() and child.suffix.lower() == ".md":
                if len(files) >= limit:
                    truncated = True
                    return files, truncated
                files.append(child)
    return files, truncated


def status() -> dict:
    if settings.obsidian_external_vault_path is None:
        return {
            "configured": False,
            "available": False,
            "read_only": True,
            "name": None,
            "notes": 0,
            "truncated": False,
            "message": "Configure OBSIDIAN_EXTERNAL_VAULT_DIR para habilitar a consulta.",
        }
    try:
        root = _root()
        files, truncated = _markdown_files(root)
    except ExternalObsidianError as exc:
        return {
            "configured": True,
            "available": False,
            "read_only": True,
            "name": settings.obsidian_external_vault_path.name,
            "notes": 0,
            "truncated": False,
            "message": str(exc),
        }
    return {
        "configured": True,
        "available": True,
        "read_only": True,
        "name": root.name,
        "notes": len(files),
        "truncated": truncated,
        "message": "Vault externo disponível em modo somente leitura.",
    }


def _read_note(path: Path) -> tuple[dict, str] | None:
    try:
        stat = path.stat()
        if stat.st_size > settings.obsidian_external_max_file_bytes:
            return None
        markdown = path.read_text(encoding="utf-8", errors="replace")
    except (OSError, PermissionError):
        return None
    return obsidian_kb.parse_frontmatter(markdown)


def _tokens(value: str) -> set[str]:
    return {token for token in re.findall(r"[a-z0-9À-ÿ_-]{2,}", value.lower()) if len(token) > 1}


def search(query: str, *, limit: int = 12) -> list[dict]:
    normalized = (query or "").strip()
    if not normalized:
        raise ExternalObsidianError("Informe um termo para consultar o vault externo.")
    if len(normalized) > 200:
        raise ExternalObsidianError("A consulta excede 200 caracteres.")
    limit = max(1, min(limit, 50))
    root = _root()
    query_tokens = _tokens(normalized)
    results: list[dict] = []
    files, _truncated = _markdown_files(root)
    for path in files:
        parsed = _read_note(path)
        if parsed is None:
            continue
        frontmatter, body = parsed
        title = str(frontmatter.get("title") or obsidian_kb._extract_title(body, path.stem))
        tags_value = frontmatter.get("tags") or []
        tags = [str(value)[:80] for value in tags_value] if isinstance(tags_value, list) else []
        haystack = " ".join((title, body, " ".join(tags)))
        haystack_tokens = _tokens(haystack)
        overlap = len(query_tokens & haystack_tokens)
        if query_tokens and overlap == 0 and normalized.lower() not in haystack.lower():
            continue
        score = 1.0 + (overlap / max(len(query_tokens), 1)) * 10
        try:
            modified = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat()
        except OSError:
            modified = datetime.fromtimestamp(0, tz=timezone.utc).isoformat()
        results.append(
            {
                "path": path.relative_to(root).as_posix(),
                "title": title[:200],
                "summary": obsidian_kb.summarize(body, max_chars=420),
                "tags": tags[:20],
                "score": round(score, 3),
                "modified_at": modified,
            }
        )
    return sorted(
        results,
        key=lambda item: (item["score"], item["modified_at"]),
        reverse=True,
    )[:limit]
