"""Cobertura do catálogo de referências do Analista de Instagram (Spec 22)."""

from __future__ import annotations

import json

import pytest

from app.services import instagram_references
from app.services.instagram_references import InstagramReferenceCatalogError


def _catalog(entries: int = 6) -> list[dict]:
    return [{"handle": f"perfil{index}", "source_url": f"https://example.com/{index}"} for index in range(entries)]


@pytest.fixture(autouse=True)
def _clear_cache():
    """`list_candidates` é lru_cache; sem limpar, um teste contamina o próximo."""
    instagram_references.list_candidates.cache_clear()
    yield
    instagram_references.list_candidates.cache_clear()


@pytest.fixture
def catalog_path(tmp_path, monkeypatch):
    configs = tmp_path / "configs"
    configs.mkdir()
    path = configs / "instagram-reference-candidates.json"

    class _Settings:
        reference_path = tmp_path

    monkeypatch.setattr(instagram_references, "get_settings", lambda: _Settings())
    return path


def test_returns_catalog_when_valid(catalog_path):
    catalog_path.write_text(json.dumps(_catalog()), encoding="utf-8")
    result = instagram_references.list_candidates()
    assert len(result) == 6
    assert result[0]["handle"] == "perfil0"


def test_result_is_cached_between_calls(catalog_path):
    catalog_path.write_text(json.dumps(_catalog()), encoding="utf-8")
    first = instagram_references.list_candidates()
    catalog_path.unlink()
    # Sem cache isto levantaria OSError; o lru_cache preserva a leitura anterior.
    assert instagram_references.list_candidates() is first


def test_raises_when_file_missing(catalog_path):
    with pytest.raises(InstagramReferenceCatalogError, match="indisponível"):
        instagram_references.list_candidates()


def test_raises_on_malformed_json(catalog_path):
    catalog_path.write_text("{isto não é json}", encoding="utf-8")
    with pytest.raises(InstagramReferenceCatalogError, match="indisponível"):
        instagram_references.list_candidates()


def test_raises_when_not_a_list(catalog_path):
    catalog_path.write_text(json.dumps({"handle": "x"}), encoding="utf-8")
    with pytest.raises(InstagramReferenceCatalogError, match="inválido"):
        instagram_references.list_candidates()


@pytest.mark.parametrize("entries", [4, 16])
def test_enforces_five_to_fifteen_references(catalog_path, entries):
    """A Spec 22 exige de cinco a quinze referências."""
    catalog_path.write_text(json.dumps(_catalog(entries)), encoding="utf-8")
    with pytest.raises(InstagramReferenceCatalogError, match="inválido"):
        instagram_references.list_candidates()


@pytest.mark.parametrize("entries", [5, 15])
def test_accepts_the_boundaries(catalog_path, entries):
    catalog_path.write_text(json.dumps(_catalog(entries)), encoding="utf-8")
    assert len(instagram_references.list_candidates()) == entries


@pytest.mark.parametrize(
    "broken",
    [
        "não é dict",
        {"source_url": "https://example.com/x"},
        {"handle": "semfonte"},
        {"handle": "", "source_url": "https://example.com/x"},
    ],
)
def test_rejects_incomplete_reference(catalog_path, broken):
    catalog = _catalog(5) + [broken]
    catalog_path.write_text(json.dumps(catalog), encoding="utf-8")
    with pytest.raises(InstagramReferenceCatalogError, match="incompleta"):
        instagram_references.list_candidates()


def test_rejects_duplicate_handle_case_insensitively(catalog_path):
    catalog = _catalog(5) + [{"handle": "PERFIL0", "source_url": "https://example.com/dup"}]
    catalog_path.write_text(json.dumps(catalog), encoding="utf-8")
    with pytest.raises(InstagramReferenceCatalogError, match="repetido"):
        instagram_references.list_candidates()
