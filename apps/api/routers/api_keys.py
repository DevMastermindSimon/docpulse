"""API key management (admin only)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, status
from sqlalchemy import select

from core.deps import AdminUser, DbSession
from core.errors import not_found
from core.security import generate_api_key
from models.database import ApiKey, ExtractionSchema
from models.schemas import ApiKeyCreate, ApiKeyCreated, ApiKeyOut
from services.audit_service import audit

router = APIRouter(prefix="/api-keys", tags=["api-keys"])


@router.get("", response_model=list[ApiKeyOut])
async def list_api_keys(session: DbSession, user: AdminUser) -> list[ApiKeyOut]:
    result = await session.execute(
        select(ApiKey)
        .where(
            ApiKey.organization_id == user.organization_id,
            ApiKey.revoked.is_(False),
        )
        .order_by(ApiKey.created_at.desc())
    )
    keys = list(result.scalars())
    out = []
    for key in keys:
        schema_name = None
        if key.schema_id:
            schema = await session.get(ExtractionSchema, key.schema_id)
            schema_name = schema.name if schema else None
        out.append(
            ApiKeyOut(
                id=key.id,
                name=key.name,
                key_prefix=key.key_prefix,
                schema_id=key.schema_id,
                schema_name=schema_name,
                revoked=key.revoked,
                last_used_at=key.last_used_at,
                created_at=key.created_at,
            )
        )
    return out


@router.post("", response_model=ApiKeyCreated, status_code=status.HTTP_201_CREATED)
async def create_api_key(body: ApiKeyCreate, session: DbSession, user: AdminUser) -> ApiKeyCreated:
    if body.schema_id:
        schema = await session.get(ExtractionSchema, body.schema_id)
        if schema is None or schema.organization_id != user.organization_id:
            raise not_found("Schema", body.schema_id)

    full_key, prefix, key_hash = generate_api_key()

    key_row = ApiKey(
        organization_id=user.organization_id,
        schema_id=body.schema_id,
        name=body.name,
        key_hash=key_hash,
        key_prefix=prefix,
        created_by=user.id,
    )
    session.add(key_row)
    await audit(
        session,
        org_id=user.organization_id,
        actor_id=user.id,
        action="API_KEY_CREATED",
        schema_id=body.schema_id,
        metadata={"name": body.name, "prefix": prefix},
    )
    await session.commit()
    await session.refresh(key_row)

    schema_name = None
    if body.schema_id:
        schema = await session.get(ExtractionSchema, body.schema_id)
        schema_name = schema.name if schema else None

    return ApiKeyCreated(
        api_key=ApiKeyOut(
            id=key_row.id,
            name=key_row.name,
            key_prefix=prefix,
            schema_id=key_row.schema_id,
            schema_name=schema_name,
            revoked=False,
            last_used_at=None,
            created_at=key_row.created_at,
        ),
        key=full_key,
    )


@router.delete("/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_api_key(key_id: uuid.UUID, session: DbSession, user: AdminUser) -> None:
    key_row = await session.get(ApiKey, key_id)
    if key_row is None or key_row.organization_id != user.organization_id:
        raise not_found("API key", key_id)

    key_row.revoked = True
    await audit(
        session,
        org_id=user.organization_id,
        actor_id=user.id,
        action="API_KEY_REVOKED",
        metadata={"name": key_row.name, "prefix": key_row.key_prefix},
    )
    await session.commit()
