"""Password hashing and login tokens, standard library only.

Passwords are stored as scrypt(salt, password), both as hex. A token is `base64url(account_id).expiry.signature`,
signed with HMAC-SHA256: nothing is kept on the server, so a token cannot be revoked before it expires.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time

from kone_api import config
from kone_api.store import save, store

TOKEN_TTL = 30 * 24 * 3600  # seconds


def hash_password(password: str, salt: bytes | None = None) -> tuple[str, str]:
    """(salt, hash) as hex; a fresh 16-byte salt unless one is given."""
    salt = salt or secrets.token_bytes(16)
    return salt.hex(), hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32).hex()


def check_password(password: str, salt_hex: str, hash_hex: str) -> bool:
    return hmac.compare_digest(hash_password(password, bytes.fromhex(salt_hex))[1], hash_hex)


def _secret() -> bytes:
    """AUTH_SECRET, or a random secret made once and kept in the store (artifacts/store.json, git-ignored)."""
    if config.AUTH_SECRET:
        return config.AUTH_SECRET.encode()
    if not store["auth"].get("secret"):
        store["auth"]["secret"] = secrets.token_hex(32)
        save()
    return bytes.fromhex(store["auth"]["secret"])


def _sign(payload: str) -> str:
    return hmac.new(_secret(), payload.encode(), hashlib.sha256).hexdigest()


def make_token(account_id: str, ttl: int = TOKEN_TTL) -> str:
    payload = f"{base64.urlsafe_b64encode(account_id.encode()).decode().rstrip('=')}.{int(time.time()) + ttl}"
    return f"{payload}.{_sign(payload)}"


def read_token(token: str) -> str | None:
    """The account id of a token that is well formed, signed by us and not expired; otherwise None."""
    try:
        payload, signature = token.rsplit(".", 1)
        encoded, expiry = payload.split(".")
        if not hmac.compare_digest(_sign(payload).encode(), signature.encode()) or int(expiry) <= time.time():
            return None
        return base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)).decode()
    except ValueError:  # wrong number of parts, a non-numeric expiry, bad base64 or bad UTF-8
        return None
