from __future__ import annotations

from app.services import external_obsidian


def _configure(monkeypatch, path):
    monkeypatch.setattr(external_obsidian.settings, "obsidian_external_vault_dir", str(path))
    monkeypatch.setattr(external_obsidian.settings, "obsidian_external_max_notes", 20)
    monkeypatch.setattr(external_obsidian.settings, "obsidian_external_max_file_bytes", 16_384)


def test_external_vault_is_unconfigured_by_default(monkeypatch):
    monkeypatch.setattr(external_obsidian.settings, "obsidian_external_vault_dir", "")

    result = external_obsidian.status()

    assert result["configured"] is False
    assert result["available"] is False
    assert result["read_only"] is True


def test_external_vault_search_returns_summary_without_absolute_path(monkeypatch, tmp_path):
    vault = tmp_path / "Personal Vault"
    folder = vault / "Projetos"
    folder.mkdir(parents=True)
    (folder / "Aurora.md").write_text(
        "---\ntitle: Evolução Aurora\ntags:\n  - arquitetura\n---\n"
        "# Evolução Aurora\n\nDecisão sobre o cockpit e a arquitetura segura.",
        encoding="utf-8",
    )
    _configure(monkeypatch, vault)

    status = external_obsidian.status()
    results = external_obsidian.search("arquitetura")

    assert status["available"] is True
    assert status["notes"] == 1
    assert results[0]["path"] == "Projetos/Aurora.md"
    assert results[0]["title"] == "Evolução Aurora"
    assert str(tmp_path) not in str(results)
    assert "Decisão" in results[0]["summary"]


def test_external_vault_skips_symlinks_and_oversized_files(monkeypatch, tmp_path):
    vault = tmp_path / "vault"
    outside = tmp_path / "outside.md"
    vault.mkdir()
    outside.write_text("segredo fora do vault", encoding="utf-8")
    (vault / "linked.md").symlink_to(outside)
    (vault / "large.md").write_text("x" * 20_000, encoding="utf-8")
    _configure(monkeypatch, vault)

    assert external_obsidian.search("segredo") == []


async def test_external_vault_api_requires_config_and_searches(client, monkeypatch, tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "Nota.md").write_text("# Nota\n\nMemória operacional.", encoding="utf-8")
    _configure(monkeypatch, vault)

    status = await client.get("/api/knowledge/external/status")
    response = await client.get("/api/knowledge/external/search?query=operacional")

    assert status.status_code == 200
    assert status.json()["read_only"] is True
    assert response.status_code == 200
    assert response.json()[0]["path"] == "Nota.md"
