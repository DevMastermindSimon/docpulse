"""Human review endpoints: get extraction, submit corrections, mark reviewed, re-extract."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query
from sqlalchemy import select

from core.deps import (
    AdminUser,
    DbSession,
    DocumentAuth,
    DocumentPrincipal,
    OperatorUser,
)
from core.errors import bad_request, forbidden, not_found
from models.database import (
    Document,
    DocumentExtraction,
    DocumentStatus,
    ExtractionSchema,
)
from models.schemas import (
    BulkReviewRequest,
    BulkReviewResponse,
    CorrectionRequest,
    ExtractionOut,
    FieldDefinition,
    FieldMetadata,
    ReviewQueueItem,
)
from services.audit_service import audit
from services.validation_service import coerce_array_item, coerce_value

router = APIRouter(tags=["review"])


# ─────────────────────────────────────────────────────────────────────────────
# Extraction detail
# ─────────────────────────────────────────────────────────────────────────────


@router.get("/documents/{document_id}/extraction", response_model=ExtractionOut)
async def get_extraction(
    document_id: uuid.UUID, session: DbSession, user: DocumentAuth
) -> ExtractionOut:
    doc, ext = await _load_doc_ext(session, document_id, user.organization_id)
    if not user.permits(doc.schema_id):
        raise forbidden("API key is not authorized for this schema")

    schema = await session.get(ExtractionSchema, doc.schema_id)
    field_defs: list[FieldDefinition] = []
    if schema:
        field_defs = [FieldDefinition.model_validate(f) for f in schema.field_definitions]

    settings_confidence = 0.8
    from core.config import get_settings

    settings_confidence = get_settings().confidence_threshold

    field_meta: dict[str, FieldMetadata] = {}
    if ext:
        for fname, raw_meta in (ext.field_metadata or {}).items():
            if isinstance(raw_meta, dict):
                # Apply corrections
                corrected = False
                if ext.human_corrections and fname in ext.human_corrections:
                    corrected = True
                field_meta[fname] = FieldMetadata(
                    confidence=raw_meta.get("confidence"),
                    raw_text=raw_meta.get("raw_text"),
                    low_confidence=raw_meta.get("low_confidence", False),
                    error=raw_meta.get("error"),
                    corrected=corrected,
                )

    notes = None
    if ext and ext.raw_response:
        notes = ext.raw_response.get("notes")

    return ExtractionOut(
        document_id=document_id,
        document_status=doc.status,
        extraction_version=ext.extraction_version if ext else 0,
        extracted_fields=_merge_corrections(ext) if ext else {},
        field_metadata=field_meta,
        human_corrections=ext.human_corrections if ext else None,
        requires_review=ext.requires_review if ext else False,
        notes=notes,
        model=ext.model if ext else None,
        input_tokens=ext.input_tokens if ext else 0,
        output_tokens=ext.output_tokens if ext else 0,
        fields=field_defs,
        confidence_threshold=settings_confidence,
        created_at=ext.created_at if ext else None,
        updated_at=ext.updated_at if ext else None,
    )


def _merge_corrections(ext: DocumentExtraction) -> dict[str, Any]:
    """Apply human corrections on top of extracted_fields."""
    merged = dict(ext.extracted_fields or {})
    if ext.human_corrections:
        for field_name, correction in ext.human_corrections.items():
            if isinstance(correction, dict) and "corrected" in correction:
                merged[field_name] = correction["corrected"]
            else:
                merged[field_name] = correction
    return merged


# ─────────────────────────────────────────────────────────────────────────────
# Submit corrections
# ─────────────────────────────────────────────────────────────────────────────


@router.patch("/documents/{document_id}/extraction", response_model=ExtractionOut)
async def update_extraction(
    document_id: uuid.UUID,
    body: CorrectionRequest,
    session: DbSession,
    user: OperatorUser,
) -> ExtractionOut:
    doc, ext = await _load_doc_ext(session, document_id, user.organization_id)
    if ext is None:
        raise bad_request("No extraction found for this document.")

    schema = await session.get(ExtractionSchema, doc.schema_id)
    if schema is None:
        raise bad_request("Extraction schema no longer exists.")
    field_definitions = {
        field.name: field
        for field in (FieldDefinition.model_validate(item) for item in schema.field_definitions)
    }

    existing_corrections: dict[str, Any] = dict(ext.human_corrections or {})

    for field_name, new_value in body.corrections.items():
        field = field_definitions.get(field_name)
        if field is None:
            raise bad_request(f"Unknown extraction field: {field_name}")
        if field.type == "array":
            if not isinstance(new_value, list):
                raise bad_request(f"{field_name} must be an array")
            if field.item_schema:
                item_schema = {key: item.model_dump() for key, item in field.item_schema.items()}
                new_value = [coerce_array_item(item, item_schema) for item in new_value]
        elif field.type == "text":
            if new_value is not None and not isinstance(new_value, str):
                raise bad_request(f"{field_name} must be text")
        else:
            normalized = coerce_value(new_value, field.type)
            if new_value not in (None, "") and normalized is None:
                raise bad_request(f"Invalid {field.type} value for {field_name}")
            new_value = normalized
        original = ext.extracted_fields.get(field_name)
        existing_corrections[field_name] = {
            "original": original,
            "corrected": new_value,
            "corrected_by": str(user.id),
            "corrected_at": datetime.now(UTC).isoformat(),
        }

    ext.human_corrections = existing_corrections

    await audit(
        session,
        org_id=user.organization_id,
        actor_id=user.id,
        action="DOCUMENT_CORRECTED",
        document_id=document_id,
        metadata={"fields_corrected": list(body.corrections.keys())},
    )
    await session.commit()
    await session.refresh(ext)
    return await get_extraction(
        document_id, session, DocumentPrincipal(user.organization_id, user.id, None)
    )


# ─────────────────────────────────────────────────────────────────────────────
# Mark reviewed (idempotent)
# ─────────────────────────────────────────────────────────────────────────────


@router.post("/documents/{document_id}/review", response_model=ExtractionOut)
async def mark_reviewed(
    document_id: uuid.UUID,
    session: DbSession,
    user: OperatorUser,
) -> ExtractionOut:
    doc, _ext = await _load_doc_ext(session, document_id, user.organization_id)

    if doc.status == DocumentStatus.REVIEWED:
        # Idempotent: already reviewed
        return await get_extraction(
            document_id, session, DocumentPrincipal(user.organization_id, user.id, None)
        )

    if doc.status not in (
        DocumentStatus.EXTRACTED,
        DocumentStatus.REVIEW_REQUIRED,
        DocumentStatus.REVIEWED,
    ):
        raise bad_request(f"Cannot mark document as reviewed in status '{doc.status.value}'.")

    doc.status = DocumentStatus.REVIEWED
    doc.reviewed_by = user.id
    doc.reviewed_at = datetime.now(UTC)

    await audit(
        session,
        org_id=user.organization_id,
        actor_id=user.id,
        action="DOCUMENT_REVIEWED",
        document_id=document_id,
    )
    await session.commit()
    return await get_extraction(
        document_id, session, DocumentPrincipal(user.organization_id, user.id, None)
    )


# ─────────────────────────────────────────────────────────────────────────────
# Re-extract (admin)
# ─────────────────────────────────────────────────────────────────────────────


@router.post("/documents/{document_id}/reextract")
async def reextract_document(
    document_id: uuid.UUID,
    session: DbSession,
    user: AdminUser,
) -> dict[str, str]:
    doc = await session.get(Document, document_id)
    if doc is None:
        raise not_found("Document", document_id)
    if doc.organization_id != user.organization_id:
        raise forbidden()

    doc.status = DocumentStatus.UPLOADED
    doc.error_message = None
    doc.overall_confidence = None

    await audit(
        session,
        org_id=user.organization_id,
        actor_id=user.id,
        action="DOCUMENT_RE_EXTRACTED",
        document_id=document_id,
    )
    await session.commit()

    from workers.extraction_worker import extract_document

    extract_document.delay(str(document_id))

    return {"status": "queued", "document_id": str(document_id)}


# ─────────────────────────────────────────────────────────────────────────────
# Review queue
# ─────────────────────────────────────────────────────────────────────────────


@router.get("/review-queue", response_model=list[ReviewQueueItem])
async def review_queue(
    session: DbSession,
    user: OperatorUser,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> list[ReviewQueueItem]:
    result = await session.execute(
        select(Document)
        .where(
            Document.organization_id == user.organization_id,
            Document.status == DocumentStatus.REVIEW_REQUIRED,
        )
        .order_by(Document.created_at.asc())
        .limit(limit)
    )
    docs = list(result.scalars())
    now = datetime.now(UTC)
    items = []
    for doc in docs:
        age_hours = (now - doc.created_at).total_seconds() / 3600
        overdue: Literal["none", "warning", "overdue"]
        if age_hours < 24:
            overdue = "none"
        elif age_hours < 72:
            overdue = "warning"
        else:
            overdue = "overdue"

        processing_seconds = None
        if doc.processing_started_at and doc.processing_completed_at:
            processing_seconds = (
                doc.processing_completed_at - doc.processing_started_at
            ).total_seconds()

        items.append(
            ReviewQueueItem(
                id=doc.id,
                schema_id=doc.schema_id,
                schema_name=doc.schema.name if doc.schema else "",
                batch_id=doc.batch_id,
                filename=doc.filename,
                file_size=doc.file_size,
                mime_type=doc.mime_type,
                page_count=doc.page_count,
                status=doc.status,
                overall_confidence=float(doc.overall_confidence)
                if doc.overall_confidence
                else None,
                uploaded_by=doc.uploaded_by,
                reviewed_by=doc.reviewed_by,
                reviewed_at=doc.reviewed_at,
                error_message=doc.error_message,
                processing_started_at=doc.processing_started_at,
                processing_completed_at=doc.processing_completed_at,
                processing_seconds=processing_seconds,
                created_at=doc.created_at,
                updated_at=doc.updated_at,
                age_hours=round(age_hours, 1),
                overdue=overdue,
            )
        )
    return items


@router.post("/review-queue/bulk-review", response_model=BulkReviewResponse)
async def bulk_review(
    body: BulkReviewRequest,
    session: DbSession,
    user: OperatorUser,
) -> BulkReviewResponse:
    reviewed: list[uuid.UUID] = []
    skipped: list[uuid.UUID] = []

    for doc_id in body.document_ids:
        doc = await session.get(Document, doc_id)
        if doc is None or doc.organization_id != user.organization_id:
            skipped.append(doc_id)
            continue
        if doc.status == DocumentStatus.REVIEWED:
            reviewed.append(doc_id)
            continue
        if doc.status not in (DocumentStatus.EXTRACTED, DocumentStatus.REVIEW_REQUIRED):
            skipped.append(doc_id)
            continue
        doc.status = DocumentStatus.REVIEWED
        doc.reviewed_by = user.id
        doc.reviewed_at = datetime.now(UTC)
        reviewed.append(doc_id)

    await audit(
        session,
        org_id=user.organization_id,
        actor_id=user.id,
        action="DOCUMENT_REVIEWED",
        metadata={"count": len(reviewed)},
    )
    await session.commit()
    return BulkReviewResponse(reviewed=reviewed, skipped=skipped)


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────


async def _load_doc_ext(
    session: DbSession,
    document_id: uuid.UUID,
    org_id: uuid.UUID,
) -> tuple[Document, DocumentExtraction | None]:
    doc = await session.get(Document, document_id)
    if doc is None:
        raise not_found("Document", document_id)
    if doc.organization_id != org_id:
        raise forbidden()

    result = await session.execute(
        select(DocumentExtraction).where(DocumentExtraction.document_id == document_id)
    )
    ext = result.scalars().first()
    return doc, ext
