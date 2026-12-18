"""Catálogo transparente de referências pesquisadas para o primeiro workspace."""

from __future__ import annotations

import json
from functools import lru_cache

from app.config import get_settings


class InstagramReferenceCatalogError(RuntimeError):
    pass


@lru_cache(maxsize=1)
def list_candidates() -> list[dict]:
    path = get_settings().reference_path / "configs" / "instagram-reference-candidates.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise InstagramReferenceCatalogError("Catálogo de referências indisponível.") from exc
    if not isinstance(raw, list) or not 5 <= len(raw) <= 15:
        raise InstagramReferenceCatalogError("Catálogo de referências inválido.")
    handles: set[str] = set()
    for item in raw:
        if not isinstance(item, dict) or not item.get("handle") or not item.get("source_url"):
            raise InstagramReferenceCatalogError("Referência incompleta no catálogo.")
        handle = str(item["handle"]).lower()
        if handle in handles:
            raise InstagramReferenceCatalogError("Handle repetido no catálogo.")
        handles.add(handle)
    return raw
