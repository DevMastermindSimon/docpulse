"""Celery extraction task with exponential-backoff retries."""

from __future__ import annotations

import logging
from typing import Any

from celery.exceptions import MaxRetriesExceededError

from workers.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(
    bind=True,
    name="workers.extraction_worker.extract_document",
    max_retries=3,
    queue="extraction",
)
def extract_document(self: Any, document_id: str) -> None:
    """Extract a document by ID.  Retries up to 3x with exponential backoff."""
    from services.extraction_service import run_extraction

    try:
        logger.info("extraction_task_start", extra={"document_id": document_id})
        run_extraction(document_id)
        logger.info("extraction_task_done", extra={"document_id": document_id})
    except Exception as exc:
        logger.warning(
            "extraction_task_retry",
            extra={
                "document_id": document_id,
                "attempt": self.request.retries + 1,
                "error": str(exc),
            },
        )
        try:
            from core.config import get_settings

            settings = get_settings()
            backoff = settings.extraction_retry_base_seconds * (2**self.request.retries)
            raise self.retry(exc=exc, countdown=backoff)
        except MaxRetriesExceededError:
            logger.error(
                "extraction_task_exhausted",
                extra={"document_id": document_id, "error": str(exc)},
            )
            # Mark the document as failed permanently
            _mark_failed(document_id, str(exc))


def _mark_failed(document_id: str, error_message: str) -> None:
    """Sync fallback: mark document as failed in the DB."""
    import asyncio
    import uuid
    from datetime import UTC, datetime

    from sqlalchemy import update

    from models.database import Document, DocumentStatus, create_engine, make_session_factory

    async def _run() -> None:
        engine = create_engine(null_pool=True)
        factory = make_session_factory(engine)
        async with factory() as session:
            await session.execute(
                update(Document)
                .where(Document.id == uuid.UUID(document_id))
                .values(
                    status=DocumentStatus.FAILED,
                    error_message=error_message[:500],
                    processing_completed_at=datetime.now(UTC),
                )
            )
            await session.commit()
        await engine.dispose()

    asyncio.run(_run())
