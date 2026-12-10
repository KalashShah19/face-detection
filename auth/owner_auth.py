"""Owner password hashing and session authentication."""
import hashlib
import hmac
import secrets

from fastapi import HTTPException, Request

from config import settings
from db import database

_ITERATIONS = 200000


def hash_password(password: str) -> tuple[str, str]:
    salt = secrets.token_bytes(16)
    hash_bytes = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITERATIONS)
    return hash_bytes.hex(), salt.hex()


def verify_password(password: str, hash_hex: str, salt_hex: str) -> bool:
    salt = bytes.fromhex(salt_hex)
    computed = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITERATIONS)
    return hmac.compare_digest(computed.hex(), hash_hex)


def get_session_secret() -> str:
    """Return the session secret, generating and persisting one if it doesn't
    exist yet."""
    if settings.session_secret_file.exists():
        return settings.session_secret_file.read_text(encoding="utf-8").strip()
    secret = secrets.token_hex(32)
    settings.session_secret_file.write_text(secret, encoding="utf-8")
    return secret


def require_owner(request: Request) -> dict:
    owner_id = request.session.get("owner_id")
    if owner_id is None:
        raise HTTPException(status_code=401, detail="not logged in")
    owner = database.get_owner_by_id(owner_id)
    if owner is None:
        raise HTTPException(status_code=401, detail="not logged in")
    return owner
