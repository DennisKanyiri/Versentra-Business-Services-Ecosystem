"""Encryption helpers for provider credentials persisted by UOMS."""

import json
import importlib.util

from flask import current_app


class CredentialStorageUnavailable(RuntimeError):
    pass


def encryption_available():
    return bool(current_app.config.get("INTEGRATION_ENCRYPTION_KEY")) and importlib.util.find_spec("cryptography") is not None


def _fernet():
    key = current_app.config.get("INTEGRATION_ENCRYPTION_KEY", "")
    if not key:
        raise CredentialStorageUnavailable(
            "Set INTEGRATION_ENCRYPTION_KEY before saving provider credentials."
        )
    try:
        from cryptography.fernet import Fernet, InvalidToken
    except ImportError as exc:
        raise CredentialStorageUnavailable(
            "Install the cryptography dependency from requirements-integrations.txt."
        ) from exc
    try:
        return Fernet(key.encode("ascii")), InvalidToken
    except (ValueError, UnicodeEncodeError) as exc:
        raise CredentialStorageUnavailable(
            "INTEGRATION_ENCRYPTION_KEY must be a Fernet key."
        ) from exc


def encrypt_secret(value):
    fernet, _ = _fernet()
    return fernet.encrypt(str(value).encode("utf-8")).decode("ascii")


def decrypt_secret(value):
    fernet, invalid_token = _fernet()
    try:
        return fernet.decrypt(str(value).encode("ascii")).decode("utf-8")
    except (invalid_token, UnicodeEncodeError, ValueError) as exc:
        raise CredentialStorageUnavailable(
            "Stored provider credentials could not be decrypted. Verify the configured encryption key."
        ) from exc


def encrypt_credentials(credentials):
    return encrypt_secret(json.dumps(credentials, separators=(",", ":"), sort_keys=True))


def decrypt_credentials(value):
    try:
        result = json.loads(decrypt_secret(value))
    except json.JSONDecodeError as exc:
        raise CredentialStorageUnavailable("Stored provider credentials are invalid.") from exc
    if not isinstance(result, dict):
        raise CredentialStorageUnavailable("Stored provider credentials are invalid.")
    return result
