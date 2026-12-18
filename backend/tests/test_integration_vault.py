from __future__ import annotations

import pytest

from app.services import integration_vault


def test_integration_vault_round_trip_and_aad(monkeypatch):
    monkeypatch.setattr(
        integration_vault._settings,
        "integration_credential_master_key",
        "test-integration-key-with-more-than-32-characters",
    )
    encrypted = integration_vault.encrypt_json(
        {"access_token": "secret", "refresh_token": "refresh"}, context="account:a:google"
    )
    assert "secret" not in encrypted
    assert integration_vault.decrypt_json(encrypted, context="account:a:google")["access_token"] == "secret"
    with pytest.raises(integration_vault.IntegrationVaultError):
        integration_vault.decrypt_json(encrypted, context="account:b:google")


def test_integration_vault_requires_external_key(monkeypatch):
    monkeypatch.setattr(integration_vault._settings, "integration_credential_master_key", "short")
    with pytest.raises(integration_vault.IntegrationVaultError, match="32 caracteres"):
        integration_vault.encrypt_text("secret", context="flow:test")
