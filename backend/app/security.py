from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from typing import Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.config import settings

SESSION_COOKIE_NAME = "vaultflow_session"
SESSION_TTL_SECONDS = 60 * 60 * 24 * 7  # 7 days


def _derive_key_32(purpose: str) -> bytes:
    return hashlib.sha256(f"{settings.vaultflow_secret_key}:{purpose}".encode("utf-8")).digest()


def hash_passphrase(passphrase: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.scrypt(passphrase.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_passphrase(passphrase: str, stored_hash: str) -> bool:
    try:
        scheme, salt_b64, dk_b64 = stored_hash.split("$", 2)
        if scheme != "scrypt":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(dk_b64)
        candidate = hashlib.scrypt(
            passphrase.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32
        )
        return hmac.compare_digest(candidate, expected)
    except Exception:
        return False


def create_session_token(extra: dict[str, Any] | None = None) -> str:
    payload = {
        "sub": "local-owner",
        "iat": int(time.time()),
        "exp": int(time.time()) + SESSION_TTL_SECONDS,
        **(extra or {}),
    }
    raw = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode()
    sig = hmac.new(_derive_key_32("session"), raw.encode(), hashlib.sha256).hexdigest()
    return f"{raw}.{sig}"


def verify_session_token(token: str | None) -> dict[str, Any] | None:
    if not token or "." not in token:
        return None
    try:
        raw, sig = token.rsplit(".", 1)
        expected_sig = hmac.new(_derive_key_32("session"), raw.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected_sig):
            return None
        payload = json.loads(base64.urlsafe_b64decode(raw.encode()).decode())
        if payload.get("exp", 0) < int(time.time()):
            return None
        return payload
    except Exception:
        return None


def encrypt_secret(plaintext: str) -> bytes:
    """Encrypt sensitive local values using AES-256-GCM."""
    aes = AESGCM(_derive_key_32("vault-aes256"))
    nonce = os.urandom(12)
    ciphertext = aes.encrypt(nonce, plaintext.encode("utf-8"), None)
    return nonce + ciphertext


def decrypt_secret(blob: bytes) -> str:
    aes = AESGCM(_derive_key_32("vault-aes256"))
    nonce, ciphertext = blob[:12], blob[12:]
    return aes.decrypt(nonce, ciphertext, None).decode("utf-8")
