"""FastAPI dependency providers for auth, RBAC, and DB sessions."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Cookie, Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.errors import forbidden
from core.security import api_key_prefix, decode_access_token
from models.database import ApiKey, User, UserRole, UserStatus, get_session

# ──────────────────────────────────────────────────────────────────────────────
# DB session
# ──────────────────────────────────────────────────────────────────────────────


async def db_session() -> AsyncIterator[AsyncSession]:
    async for session in get_session():
        yield session


DbSession = Annotated[AsyncSession, Depends(db_session)]


# ──────────────────────────────────────────────────────────────────────────────
# Current user (JWT)
# ──────────────────────────────────────────────────────────────────────────────


def _extract_token(
    authorization: str | None = Header(None, alias="Authorization"),
    access_token: str | None = Cookie(None, alias="access_token"),
) -> str | None:
    if authorization and authorization.startswith("Bearer "):
        return authorization[7:]
    return access_token


async def get_current_user(
    session: DbSession,
    token: str | None = Depends(_extract_token),
) -> User:
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    payload = decode_access_token(token)
    try:
        user_id = uuid.UUID(str(payload["sub"]))
    except (KeyError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token payload"
        ) from exc

    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    if user.status == UserStatus.LOCKED:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is locked")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


# ──────────────────────────────────────────────────────────────────────────────
# Role guards
# ──────────────────────────────────────────────────────────────────────────────


def require_admin(user: CurrentUser) -> User:
    if user.role != UserRole.ADMIN:
        raise forbidden("Admin role required")
    return user


def require_operator(user: CurrentUser) -> User:
    if user.role not in (UserRole.ADMIN, UserRole.OPERATOR):
        raise forbidden("Operator or admin role required")
    return user


AdminUser = Annotated[User, Depends(require_admin)]
OperatorUser = Annotated[User, Depends(require_operator)]


# ──────────────────────────────────────────────────────────────────────────────
# API key auth (X-API-Key header), returns (org_id, schema_id | None)
# ──────────────────────────────────────────────────────────────────────────────


async def get_api_key_auth(
    session: DbSession,
    x_api_key: str | None = Header(None, alias="X-API-Key"),
) -> tuple[uuid.UUID, uuid.UUID | None]:
    """Validate X-API-Key and return (org_id, schema_id).

    schema_id is None if the key is org-scoped (all schemas allowed).
    Raises 401 if no key or key is invalid/revoked.
    """
    if not x_api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="API key required",
            headers={"X-API-Key": "required"},
        )

    # The random 8-character prefix can contain underscores itself.
    prefix = api_key_prefix(x_api_key)
    if prefix is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key format"
        )

    result = await session.execute(
        select(ApiKey).where(ApiKey.key_prefix == prefix, ApiKey.revoked.is_(False))
    )
    key_row = result.scalars().first()
    if key_row is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or revoked API key"
        )

    import bcrypt

    if not bcrypt.checkpw(x_api_key.encode(), key_row.key_hash.encode()):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or revoked API key"
        )

    # Update last_used_at
    from datetime import UTC, datetime

    from sqlalchemy import update

    await session.execute(
        update(ApiKey).where(ApiKey.id == key_row.id).values(last_used_at=datetime.now(UTC))
    )
    await session.commit()

    return key_row.organization_id, key_row.schema_id


@dataclass(frozen=True)
class DocumentPrincipal:
    organization_id: uuid.UUID
    user_id: uuid.UUID | None
    schema_id: uuid.UUID | None

    def permits(self, schema_id: uuid.UUID) -> bool:
        return self.schema_id is None or self.schema_id == schema_id


async def get_document_principal(
    session: DbSession,
    token: str | None = Depends(_extract_token),
    x_api_key: str | None = Header(None, alias="X-API-Key"),
) -> DocumentPrincipal:
    if x_api_key:
        org_id, schema_id = await get_api_key_auth(session, x_api_key)
        return DocumentPrincipal(org_id, None, schema_id)
    user = await get_current_user(session, token)
    return DocumentPrincipal(user.organization_id, user.id, None)


DocumentAuth = Annotated[DocumentPrincipal, Depends(get_document_principal)]
