"""Append-only audit log writer."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from models.database import AuditLog


async def audit(
    session: AsyncSession,
    *,
    org_id: uuid.UUID,
    action: str,
    actor_id: uuid.UUID | None = None,
    document_id: uuid.UUID | None = None,
    schema_id: uuid.UUID | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    """Insert an audit log row.  Callers must commit their own session."""
    session.add(
        AuditLog(
            organization_id=org_id,
            actor_id=actor_id,
            action=action,
            document_id=document_id,
            schema_id=schema_id,
            metadata_=metadata,
        )
    )
