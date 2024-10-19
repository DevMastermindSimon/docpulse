"""Extraction schema CRUD endpoints."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status
from sqlalchemy import func, select

from core.deps import AdminUser, CurrentUser, DbSession
from core.errors import bad_request, forbidden, not_found
from models.database import Document, ExtractionSchema, SchemaStatus
from models.schemas import SchemaCreate, SchemaOut, SchemaUpdate
from services.audit_service import audit

router = APIRouter(prefix="/schemas", tags=["schemas"])


def _check_org(schema: ExtractionSchema, user: CurrentUser) -> None:
    if schema.organization_id != user.organization_id:
        raise forbidden()


async def _enrich(schema: ExtractionSchema, session: DbSession) -> SchemaOut:
    doc_count = await session.execute(select(func.count()).where(Document.schema_id == schema.id))
    out = SchemaOut.model_validate(schema)
    out.field_count = len(schema.field_definitions or [])
    out.document_count = doc_count.scalar_one()
    return out


@router.get("", response_model=list[SchemaOut])
async def list_schemas(
    session: DbSession,
    user: CurrentUser,
    status: Annotated[SchemaStatus | None, Query()] = None,
) -> list[SchemaOut]:
    q = select(ExtractionSchema).where(ExtractionSchema.organization_id == user.organization_id)
    if status:
        q = q.where(ExtractionSchema.status == status)
    q = q.order_by(ExtractionSchema.created_at.desc())
    result = await session.execute(q)
    schemas = list(result.scalars())
    return [await _enrich(s, session) for s in schemas]


@router.post("", response_model=SchemaOut, status_code=status.HTTP_201_CREATED)
async def create_schema(body: SchemaCreate, session: DbSession, user: AdminUser) -> SchemaOut:
    schema = ExtractionSchema(
        organization_id=user.organization_id,
        name=body.name,
        description=body.description,
        extraction_hints=body.extraction_hints,
        field_definitions=[f.model_dump() for f in body.field_definitions],
        max_pages=body.max_pages,
        render_dpi=body.render_dpi,
        created_by=user.id,
    )
    session.add(schema)
    await audit(
        session,
        org_id=user.organization_id,
        actor_id=user.id,
        action="SCHEMA_CREATED",
        schema_id=schema.id,
        metadata={"name": schema.name},
    )
    await session.commit()
    await session.refresh(schema)
    return await _enrich(schema, session)


@router.get("/{schema_id}", response_model=SchemaOut)
async def get_schema(schema_id: uuid.UUID, session: DbSession, user: CurrentUser) -> SchemaOut:
    schema = await session.get(ExtractionSchema, schema_id)
    if schema is None:
        raise not_found("Schema", schema_id)
    _check_org(schema, user)
    return await _enrich(schema, session)


@router.patch("/{schema_id}", response_model=SchemaOut)
async def update_schema(
    schema_id: uuid.UUID, body: SchemaUpdate, session: DbSession, user: AdminUser
) -> SchemaOut:
    schema = await session.get(ExtractionSchema, schema_id)
    if schema is None:
        raise not_found("Schema", schema_id)
    _check_org(schema, user)
    if schema.status == SchemaStatus.ARCHIVED:
        raise bad_request("Cannot modify an archived schema.")

    if body.name is not None:
        schema.name = body.name
    if body.description is not None:
        schema.description = body.description
    if body.extraction_hints is not None:
        schema.extraction_hints = body.extraction_hints
    if body.field_definitions is not None:
        schema.field_definitions = [f.model_dump() for f in body.field_definitions]
    if body.max_pages is not None:
        schema.max_pages = body.max_pages
    if body.render_dpi is not None:
        schema.render_dpi = body.render_dpi

    await audit(
        session,
        org_id=user.organization_id,
        actor_id=user.id,
        action="SCHEMA_UPDATED",
        schema_id=schema_id,
    )
    await session.commit()
    await session.refresh(schema)
    return await _enrich(schema, session)


@router.post("/{schema_id}/publish", response_model=SchemaOut)
async def publish_schema(schema_id: uuid.UUID, session: DbSession, user: AdminUser) -> SchemaOut:
    schema = await session.get(ExtractionSchema, schema_id)
    if schema is None:
        raise not_found("Schema", schema_id)
    _check_org(schema, user)
    if schema.status == SchemaStatus.ARCHIVED:
        raise bad_request("Cannot publish an archived schema.")
    schema.status = SchemaStatus.ACTIVE
    await audit(
        session,
        org_id=user.organization_id,
        actor_id=user.id,
        action="SCHEMA_PUBLISHED",
        schema_id=schema_id,
    )
    await session.commit()
    await session.refresh(schema)
    return await _enrich(schema, session)


@router.post("/{schema_id}/archive", response_model=SchemaOut)
async def archive_schema(schema_id: uuid.UUID, session: DbSession, user: AdminUser) -> SchemaOut:
    schema = await session.get(ExtractionSchema, schema_id)
    if schema is None:
        raise not_found("Schema", schema_id)
    _check_org(schema, user)
    schema.status = SchemaStatus.ARCHIVED
    await audit(
        session,
        org_id=user.organization_id,
        actor_id=user.id,
        action="SCHEMA_ARCHIVED",
        schema_id=schema_id,
    )
    await session.commit()
    await session.refresh(schema)
    return await _enrich(schema, session)
