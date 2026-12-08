"""API key encryption at rest (Fernet, key derived from data-dir secret)."""

from __future__ import annotations

import base64
import secrets

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from .config import SETTINGS

_SALT = b"squillachat-fernet-v1"


def _get_key_file() -> bytes:
    key_path = SETTINGS.data_dir / ".secret_key"
    if key_path.exists():
        data = key_path.read_bytes()
        if data:
            return data
    raw = secrets.token_bytes(32)
    key_path.write_bytes(raw)
    try:
        key_path.chmod(0o600)
    except OSError:
        pass
    return raw


def _fernet() -> Fernet:
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=_SALT, iterations=200_000)
    key = base64.urlsafe_b64encode(kdf.derive(_get_key_file()))
    return Fernet(key)


def encrypt_secret(plain: str) -> str:
    if not plain:
        return ""
    return _fernet().encrypt(plain.encode()).decode()


def decrypt_secret(token: str) -> str:
    if not token:
        return ""
    try:
        return _fernet().decrypt(token.encode()).decode()
    except (InvalidToken, ValueError):
        return ""
