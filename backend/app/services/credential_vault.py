"""Cifra credenciais de provedores com chave-mestra externa ao banco."""

from __future__ import annotations

import base64
import hashlib
import secrets

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.config import get_settings

_settings = get_settings()
_AAD = b"aurora-ai-provider-credential-v1"


class CredentialVaultError(RuntimeError):
    pass


def _key() -> bytes:
    master = _settings.ai_credential_master_key.strip()
    if len(master) < 32:
        raise CredentialVaultError("AI_CREDENTIAL_MASTER_KEY deve ter pelo menos 32 caracteres para cadastrar chaves.")
    return hashlib.sha256(master.encode("utf-8")).digest()


def encrypt(secret: str) -> str:
    value = secret.strip()
    if not value:
        raise CredentialVaultError("A credencial não pode ser vazia.")
    nonce = secrets.token_bytes(12)
    ciphertext = AESGCM(_key()).encrypt(nonce, value.encode("utf-8"), _AAD)
    encoded = base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")
    return f"v1.{encoded}"


def decrypt(payload: str) -> str:
    try:
        version, encoded = payload.split(".", 1)
        if version != "v1":
            raise ValueError("versão desconhecida")
        raw = base64.urlsafe_b64decode(encoded.encode("ascii"))
        return AESGCM(_key()).decrypt(raw[:12], raw[12:], _AAD).decode("utf-8")
    except CredentialVaultError:
        raise
    except Exception as exc:  # noqa: BLE001 - não expõe detalhes criptográficos
        raise CredentialVaultError("Não foi possível decifrar a credencial; verifique a chave-mestra.") from exc


def hint(secret: str) -> str:
    value = secret.strip()
    return f"••••{value[-4:]}" if value else ""
