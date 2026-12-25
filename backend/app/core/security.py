import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError

from app.core.config import settings
from app.core.errors import Unauthorized

_hasher = PasswordHasher()  # Argon2id with the library's current recommended cost
_DUMMY = _hasher.hash("no such user")


def now() -> datetime:
    return datetime.now(UTC)


def hash_password(p: str) -> str:
    return _hasher.hash(p)


def verify_password(p: str, hashed: str | None) -> bool:
    """Takes as long for an unknown user as for a known one."""
    try:
        return _hasher.verify(hashed or _DUMMY, p) and hashed is not None
    except (Argon2Error, InvalidHashError):
        return False


def random_token() -> tuple[str, str]:
    """A token to hand out and the hash to store."""
    raw = secrets.token_urlsafe(32)
    return raw, sha256(raw)


def sha256(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def sign(purpose: str, ttl: timedelta, **claims) -> str:
    payload = {k: str(v) if isinstance(v, uuid.UUID) else v for k, v in claims.items()}
    payload |= {"purpose": purpose, "exp": now() + ttl, "iat": now(), "jti": secrets.token_hex(8)}
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm="HS256")


def unsign(purpose: str, token: str) -> dict:
    try:
        claims = jwt.decode(token, settings.JWT_SECRET_KEY, algorithms=["HS256"], options={"require": ["exp"]})
    except jwt.PyJWTError:
        raise Unauthorized("Your session has ended. Sign in again.") from None
    if claims.get("purpose") != purpose:
        raise Unauthorized("This token cannot be used here.")
    return claims
