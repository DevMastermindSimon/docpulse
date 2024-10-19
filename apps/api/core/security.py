"""JWT creation/validation, bcrypt helpers, and signed upload tokens.

Upload tokens are short-lived JWTs that bind (document_id, s3_key, org_id) so the
confirm endpoint never has to trust client-supplied paths.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import bcrypt
import jwt
from fastapi import HTTPException, status

from core.config import get_settings

# ---------------------------------------------------------------------------
# Password helpers
# ---------------------------------------------------------------------------


def hash_password(plain: str) -> str:
    settings = get_settings()
    return bcrypt.hashpw(plain.encode(), bcrypt.gensalt(settings.bcrypt_rounds)).decode()


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode(), hashed.encode())
    except Exception:
        return False


# ---------------------------------------------------------------------------
# JWT — access tokens
# ---------------------------------------------------------------------------


def create_access_token(user_id: uuid.UUID, org_id: uuid.UUID, role: str) -> tuple[str, int]:
    settings = get_settings()
    exp = int((datetime.now(UTC) + timedelta(minutes=settings.access_token_minutes)).timestamp())
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "org": str(org_id),
        "role": role,
        "exp": exp,
        "iat": int(datetime.now(UTC).timestamp()),
        "jti": secrets.token_urlsafe(16),
    }
    token = jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)
    return token, exp


def decode_access_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    try:
        return jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token expired",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


# ---------------------------------------------------------------------------
# JWT — refresh tokens  (hashed in DB, value only returned once)
# ---------------------------------------------------------------------------


def generate_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ---------------------------------------------------------------------------
# Signed upload tokens
# (short-lived JWT that binds document_id + s3_key so confirm is safe)
# ---------------------------------------------------------------------------

_UPLOAD_TOKEN_MINUTES = 10


def create_upload_token(
    document_id: uuid.UUID, s3_key: str, org_id: uuid.UUID, filename: str
) -> str:
    settings = get_settings()
    exp = int((datetime.now(UTC) + timedelta(minutes=_UPLOAD_TOKEN_MINUTES)).timestamp())
    payload: dict[str, Any] = {
        "sub": "upload",
        "doc": str(document_id),
        "key": s3_key,
        "org": str(org_id),
        "fn": filename,
        "exp": exp,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_upload_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        if payload.get("sub") != "upload":
            raise ValueError("not an upload token")
        return payload
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Upload token has expired; start a new upload.",
        ) from exc
    except (jwt.PyJWTError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid upload token.",
        ) from exc


# ---------------------------------------------------------------------------
# API key generation (raw key only returned once; bcrypt hash stored)
# ---------------------------------------------------------------------------

API_KEY_PREFIX_LEN = 8
_KEY_SECRET_LEN = 32


def generate_api_key() -> tuple[str, str, str]:
    """Return (full_key, prefix, bcrypt_hash)."""
    prefix = "dp_" + secrets.token_urlsafe(API_KEY_PREFIX_LEN)[:API_KEY_PREFIX_LEN]
    secret = secrets.token_urlsafe(_KEY_SECRET_LEN)
    full = f"{prefix}_{secret}"
    key_hash = bcrypt.hashpw(full.encode(), bcrypt.gensalt(12)).decode()
    return full, prefix, key_hash


def api_key_prefix(full_key: str) -> str | None:
    """Read the fixed-length prefix, which may itself contain underscores."""
    prefix_end = 3 + API_KEY_PREFIX_LEN
    if not full_key.startswith("dp_") or len(full_key) <= prefix_end + 1:
        return None
    if full_key[prefix_end] != "_":
        return None
    return full_key[:prefix_end]


def verify_api_key(plain: str, hashed: str) -> bool:
    return verify_password(plain, hashed)


# ---------------------------------------------------------------------------
# Constant-time comparison
# ---------------------------------------------------------------------------


def constant_time_equal(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())
