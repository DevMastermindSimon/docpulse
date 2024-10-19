"""Extraction pipeline orchestrator.

Called by the Celery worker (sync) via asyncio.run().
Steps:
  1. Load document + schema from DB
  2. Download file from S3
  3. Convert to page images
  4. Per-page AI extraction (bounded concurrency)
  5. Merge pages
  6. Validate + coerce
  7. Persist extraction result
  8. Update document status
  9. Notify batch completion if all docs in batch are done
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import get_settings
from models.database import (
    Document,
    DocumentExtraction,
    DocumentStatus,
    ExtractionSchema,
    Notification,
    UploadBatch,
)
from services import ai_service, pdf_service, storage_service, validation_service
from services.ai_service import AIProvider, ExtractionResult
from services.audit_service import audit

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Main entry point (sync wrapper used by Celery)
# ─────────────────────────────────────────────────────────────────────────────


def run_extraction(document_id: str) -> None:
    """Sync wrapper.  Celery tasks are sync; they call asyncio.run() on a
    NullPool engine so we don't share connections across event loops."""
    asyncio.run(_extract_async(uuid.UUID(document_id)))


# ─────────────────────────────────────────────────────────────────────────────
# Async pipeline
# ─────────────────────────────────────────────────────────────────────────────


async def _extract_async(document_id: uuid.UUID) -> None:
    from models.database import create_engine, make_session_factory

    settings = get_settings()
    engine = create_engine(null_pool=True)
    session_factory = make_session_factory(engine)

    async with session_factory() as session:
        await _pipeline(session, document_id, settings)

    await engine.dispose()


async def _pipeline(
    session: AsyncSession,
    document_id: uuid.UUID,
    settings: Any,
) -> None:
    # 1. Load document
    doc = await session.get(Document, document_id)
    if doc is None:
        logger.error("extraction_document_not_found", extra={"document_id": str(document_id)})
        return

    if doc.status not in (DocumentStatus.UPLOADED, DocumentStatus.PROCESSING):
        logger.info(
            "extraction_skipped",
            extra={"document_id": str(document_id), "status": doc.status},
        )
        return

    # Mark as processing
    doc.status = DocumentStatus.PROCESSING
    doc.processing_started_at = datetime.now(UTC)
    await session.commit()

    try:
        # 2. Load schema
        schema = await session.get(ExtractionSchema, doc.schema_id)
        if schema is None:
            raise RuntimeError(f"Schema {doc.schema_id} not found")

        from models.schemas import FieldDefinition

        field_definitions = [FieldDefinition.model_validate(f) for f in schema.field_definitions]

        # 3. Download file
        logger.info(
            "extraction_download",
            extra={"document_id": str(document_id), "s3_key": doc.s3_key},
        )
        file_bytes = storage_service.get_object_bytes(doc.s3_key)

        # 4. Convert to page images
        dpi = schema.render_dpi
        max_pages = schema.max_pages

        if doc.mime_type == "application/pdf":
            page_count = pdf_service.get_page_count(file_bytes)
            if page_count and doc.page_count is None:
                doc.page_count = page_count
            jpegs = pdf_service.pdf_to_images(
                file_bytes,
                dpi=dpi,
                max_pages=max_pages,
                max_dimension=settings.max_image_dimension,
            )
            image_mime = "image/jpeg"
        else:
            # Single image file
            jpegs = [
                pdf_service.image_to_jpeg(file_bytes, max_dimension=settings.max_image_dimension)
            ]
            image_mime = "image/jpeg"

        if not jpegs:
            raise RuntimeError("No pages produced from document")

        # 5. Per-page extraction (bounded concurrency)
        provider = ai_service.get_ai_provider()
        page_results = await _extract_pages(
            provider,
            jpegs,
            image_mime,
            field_definitions,
            schema.extraction_hints,
            max_concurrent=settings.claude_max_concurrent_pages,
        )

        # 6. Merge
        merged = provider.merge_pages(page_results, field_definitions)

        # 7. Validate + coerce
        coerced, meta, requires_review = validation_service.validate_and_coerce(
            merged.extracted_fields,
            field_definitions,
            confidence_threshold=settings.confidence_threshold,
        )

        # Compute overall_confidence from metadata averages
        confidences = [v["confidence"] for v in meta.values() if v.get("confidence") is not None]
        overall_conf = (
            Decimal(str(round(sum(confidences) / len(confidences), 3))) if confidences else None
        )

        # 8. Persist extraction
        existing = await session.execute(
            select(DocumentExtraction).where(DocumentExtraction.document_id == document_id)
        )
        ext_row = existing.scalars().first()

        raw_response: dict[str, Any] = {
            "extracted_fields": merged.extracted_fields,
            "overall_confidence": merged.overall_confidence,
            "notes": merged.notes,
        }

        if ext_row is None:
            ext_row = DocumentExtraction(
                document_id=document_id,
                raw_response=raw_response,
                extracted_fields=coerced,
                field_metadata=meta,
                requires_review=requires_review,
                model=merged.model,
                input_tokens=merged.input_tokens,
                output_tokens=merged.output_tokens,
            )
            session.add(ext_row)
        else:
            ext_row.raw_response = raw_response
            ext_row.extracted_fields = coerced
            ext_row.field_metadata = meta
            ext_row.requires_review = requires_review
            ext_row.model = merged.model
            ext_row.input_tokens = merged.input_tokens
            ext_row.output_tokens = merged.output_tokens
            ext_row.extraction_version = (ext_row.extraction_version or 1) + 1
            ext_row.human_corrections = None  # reset on re-extraction

        # 9. Update document status
        doc.status = DocumentStatus.REVIEW_REQUIRED if requires_review else DocumentStatus.EXTRACTED
        doc.overall_confidence = overall_conf
        doc.processing_completed_at = datetime.now(UTC)
        doc.error_message = None

        await audit(
            session,
            org_id=doc.organization_id,
            action="DOCUMENT_EXTRACTED",
            document_id=document_id,
            schema_id=doc.schema_id,
            metadata={
                "model": merged.model,
                "input_tokens": merged.input_tokens,
                "output_tokens": merged.output_tokens,
                "requires_review": requires_review,
            },
        )
        await session.commit()

        # 10. Check batch completion
        if doc.batch_id:
            await _maybe_notify_batch(session, doc.batch_id, doc.organization_id)

        logger.info(
            "extraction_complete",
            extra={
                "document_id": str(document_id),
                "status": doc.status,
                "requires_review": requires_review,
                "input_tokens": merged.input_tokens,
                "output_tokens": merged.output_tokens,
            },
        )

    except Exception as exc:
        logger.exception(
            "extraction_failed",
            extra={"document_id": str(document_id), "error": str(exc)},
        )
        doc.status = DocumentStatus.FAILED
        doc.error_message = str(exc)[:500]
        doc.processing_completed_at = datetime.now(UTC)
        await session.commit()
        raise


async def _extract_pages(
    provider: AIProvider,
    jpegs: list[bytes],
    image_mime: str,
    field_definitions: list[Any],
    extraction_hints: str | None,
    max_concurrent: int,
) -> list[ExtractionResult]:
    """Run per-page extractions with bounded concurrency using asyncio."""
    semaphore = asyncio.Semaphore(max_concurrent)

    async def _one_page(page_bytes: bytes) -> ExtractionResult:
        async with semaphore:
            loop = asyncio.get_running_loop()
            return await loop.run_in_executor(
                None,
                provider.extract_page,
                page_bytes,
                image_mime,
                field_definitions,
                extraction_hints,
            )

    return await asyncio.gather(*[_one_page(jpg) for jpg in jpegs])


async def _maybe_notify_batch(
    session: AsyncSession, batch_id: uuid.UUID, org_id: uuid.UUID
) -> None:
    """Send an in-app notification when all documents in a batch are done."""
    # Check if already notified
    batch = await session.get(UploadBatch, batch_id)
    if batch is None or batch.completed_notified_at is not None:
        return

    # Check if all documents are terminal
    from sqlalchemy import and_

    result = await session.execute(
        select(func.count()).where(
            and_(
                Document.batch_id == batch_id,
                Document.status.in_(
                    [
                        DocumentStatus.UPLOADED,
                        DocumentStatus.PROCESSING,
                    ]
                ),
            )
        )
    )
    pending = result.scalar_one()
    if pending > 0:
        return

    # Count outcomes
    outcomes = await session.execute(
        select(Document.status, func.count())
        .where(Document.batch_id == batch_id)
        .group_by(Document.status)
    )
    counts: dict[str, int] = {str(row[0].value): row[1] for row in outcomes}

    extracted = counts.get("extracted", 0)
    review_req = counts.get("review_required", 0)
    failed = counts.get("failed", 0)
    reviewed = counts.get("reviewed", 0)
    total = sum(counts.values())

    # Mark batch notified
    batch.completed_notified_at = datetime.now(UTC)

    # Notify the batch creator
    if batch.created_by:
        session.add(
            Notification(
                organization_id=org_id,
                user_id=batch.created_by,
                type="batch_complete",
                title="Batch extraction complete",
                body=(
                    f"Batch of {total} documents: {extracted + reviewed} extracted, "
                    f"{review_req} need review, {failed} failed."
                ),
                link=f"/documents?batch={batch_id}",
            )
        )

    await session.commit()
