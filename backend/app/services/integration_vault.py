"""Cofre AES-GCM segregado para tokens e verificadores OAuth."""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
from typing import Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.config import get_settings

_settings = get_settings()


class IntegrationVaultError(RuntimeError):
    pass


def _key() -> bytes:
    master = _settings.integration_credential_master_key.strip()
    if len(master) < 32:
        raise IntegrationVaultError("INTEGRATION_CREDENTIAL_MASTER_KEY deve ter pelo menos 32 caracteres.")
    return hashlib.sha256(master.encode("utf-8")).digest()


def _aad(context: str) -> bytes:
    clean = context.strip()
    if not clean or len(clean) > 500:
        raise IntegrationVaultError("Contexto de cifra inválido.")
    return f"aurora-integration-v1:{clean}".encode("utf-8")


def encrypt_text(value: str, *, context: str) -> str:
    if not value:
        raise IntegrationVaultError("O segredo não pode ser vazio.")
    nonce = secrets.token_bytes(12)
    ciphertext = AESGCM(_key()).encrypt(nonce, value.encode("utf-8"), _aad(context))
    return "v1." + base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")


def decrypt_text(payload: str, *, context: str) -> str:
    try:
        version, encoded = payload.split(".", 1)
        if version != "v1":
            raise ValueError("versão desconhecida")
        raw = base64.urlsafe_b64decode(encoded.encode("ascii"))
        return AESGCM(_key()).decrypt(raw[:12], raw[12:], _aad(context)).decode("utf-8")
    except IntegrationVaultError:
        raise
    except Exception as exc:  # noqa: BLE001 - resposta deliberadamente genérica
        raise IntegrationVaultError("Não foi possível decifrar a credencial da integração.") from exc


def encrypt_json(value: dict[str, Any], *, context: str) -> str:
    return encrypt_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")), context=context)


def decrypt_json(payload: str, *, context: str) -> dict[str, Any]:
    try:
        value = json.loads(decrypt_text(payload, context=context))
        if not isinstance(value, dict):
            raise ValueError("payload não é objeto")
        return value
    except IntegrationVaultError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise IntegrationVaultError("Credencial de integração inválida.") from exc
