"""Export endpoint: POST /api/v1/export → CSV or JSON download."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import Response
from sqlalchemy import select

from core.deps import DbSession, OperatorUser
from core.errors import bad_request
from models.database import Document
from models.schemas import ExportRequest
from services import export_service
from services.audit_service import audit

router = APIRouter(tags=["export"])


@router.post("/export")
async def export_documents(
    body: ExportRequest,
    session: DbSession,
    user: OperatorUser,
) -> Response:
    # Resolve document IDs
    if body.document_ids is not None:
        doc_ids = body.document_ids
    else:
        # Filter query
        q = select(Document.id).where(
            Document.organization_id == user.organization_id,
        )
        if body.schema_id:
            q = q.where(Document.schema_id == body.schema_id)
        if body.status:
            q = q.where(Document.status == body.status)
        if body.date_from:
            from datetime import datetime

            q = q.where(
                Document.created_at >= datetime.combine(body.date_from, datetime.min.time())
            )
        if body.date_to:
            from datetime import datetime, timedelta

            q = q.where(
                Document.created_at
                < datetime.combine(body.date_to + timedelta(days=1), datetime.min.time())
            )
        result = await session.execute(q)
        doc_ids = [row[0] for row in result.all()]

    if not doc_ids:
        raise bad_request("No documents match the export criteria.")

    content, media_type, filename = await export_service.export_documents(
        session,
        org_id=user.organization_id,
        document_ids=doc_ids,
        fmt=body.format,
        include_metadata=body.include_metadata,
        include_confidence=body.include_confidence,
        line_items_mode=body.line_items_mode,
        fields=body.fields,
    )

    await audit(
        session,
        org_id=user.organization_id,
        actor_id=user.id,
        action="EXPORT_CREATED",
        metadata={"format": body.format, "document_count": len(doc_ids)},
    )
    await session.commit()

    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
