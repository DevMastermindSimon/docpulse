"""Analytics and dashboard endpoints."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import case, cast, func, select
from sqlalchemy.types import Date

from core.deps import CurrentUser, DbSession
from models.database import (
    Document,
    DocumentExtraction,
    DocumentStatus,
    ExtractionSchema,
)
from models.schemas import (
    AnalyticsResponse,
    DashboardResponse,
    DocumentOut,
    SchemaAnalytics,
    SchemaSummary,
    VolumePoint,
)

router = APIRouter(tags=["analytics"])


@router.get("/dashboard", response_model=DashboardResponse)
async def dashboard(session: DbSession, user: CurrentUser) -> DashboardResponse:
    org = user.organization_id
    now = datetime.now(UTC)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    thirty_ago = now - timedelta(days=30)

    # Counts
    counts_q = await session.execute(
        select(Document.status, func.count())
        .where(Document.organization_id == org)
        .group_by(Document.status)
    )
    counts: dict[str, int] = {str(row[0].value): row[1] for row in counts_q}

    today_q = await session.execute(
        select(func.count()).where(
            Document.organization_id == org,
            Document.created_at >= today_start,
        )
    )
    month_q = await session.execute(
        select(func.count()).where(
            Document.organization_id == org,
            Document.created_at >= month_start,
        )
    )

    # Success rate last 30 days
    sr_q = await session.execute(
        select(
            func.count(),
            func.sum(
                case(
                    (Document.status == DocumentStatus.EXTRACTED, 1),
                    (Document.status == DocumentStatus.REVIEWED, 1),
                    else_=0,
                )
            ),
        ).where(
            Document.organization_id == org,
            Document.created_at >= thirty_ago,
            Document.status.not_in([DocumentStatus.UPLOADED, DocumentStatus.PROCESSING]),
        )
    )
    sr_row = sr_q.first()
    total_30d = sr_row[0] if sr_row else 0
    ok_30d = sr_row[1] if sr_row else 0
    success_rate = round(ok_30d / total_30d, 3) if total_30d else None

    # Average processing seconds
    avg_q = await session.execute(
        select(
            func.avg(
                func.extract(
                    "epoch",
                    Document.processing_completed_at - Document.processing_started_at,
                )
            )
        ).where(
            Document.organization_id == org,
            Document.processing_completed_at.is_not(None),
            Document.processing_started_at.is_not(None),
        )
    )
    avg_secs_raw = avg_q.scalar_one_or_none()
    avg_secs: float | None = float(avg_secs_raw) if avg_secs_raw else None

    # Recent documents
    recent_q = await session.execute(
        select(Document)
        .where(Document.organization_id == org)
        .order_by(Document.created_at.desc())
        .limit(5)
    )
    recent_docs = list(recent_q.scalars())

    # Schemas
    schemas_q = await session.execute(
        select(ExtractionSchema, func.count(Document.id).label("doc_count"))
        .outerjoin(Document, Document.schema_id == ExtractionSchema.id)
        .where(ExtractionSchema.organization_id == org)
        .group_by(ExtractionSchema.id)
        .order_by(ExtractionSchema.created_at.desc())
        .limit(10)
    )
    schema_summaries = [
        SchemaSummary(
            id=row[0].id,
            name=row[0].name,
            status=row[0].status,
            document_count=row[1],
            field_count=len(row[0].field_definitions or []),
        )
        for row in schemas_q
    ]

    def _doc_out(doc: Document) -> DocumentOut:
        processing_seconds = None
        if doc.processing_started_at and doc.processing_completed_at:
            processing_seconds = (
                doc.processing_completed_at - doc.processing_started_at
            ).total_seconds()
        return DocumentOut(
            id=doc.id,
            schema_id=doc.schema_id,
            schema_name=doc.schema.name if doc.schema else "",
            batch_id=doc.batch_id,
            filename=doc.filename,
            file_size=doc.file_size,
            mime_type=doc.mime_type,
            page_count=doc.page_count,
            status=doc.status,
            overall_confidence=float(doc.overall_confidence) if doc.overall_confidence else None,
            uploaded_by=doc.uploaded_by,
            reviewed_by=doc.reviewed_by,
            reviewed_at=doc.reviewed_at,
            error_message=doc.error_message,
            processing_started_at=doc.processing_started_at,
            processing_completed_at=doc.processing_completed_at,
            processing_seconds=processing_seconds,
            created_at=doc.created_at,
            updated_at=doc.updated_at,
        )

    return DashboardResponse(
        documents_total=sum(counts.values()),
        processed_today=today_q.scalar_one(),
        processed_this_month=month_q.scalar_one(),
        review_queue=counts.get("review_required", 0),
        processing=counts.get("processing", 0) + counts.get("uploaded", 0),
        failed=counts.get("failed", 0),
        success_rate_30d=success_rate,
        avg_extraction_seconds=avg_secs,
        recent_documents=[_doc_out(d) for d in recent_docs],
        schemas=schema_summaries,
    )


@router.get("/analytics", response_model=AnalyticsResponse)
async def analytics(
    session: DbSession,
    user: CurrentUser,
    days: Annotated[int, Query(ge=7, le=90)] = 30,
) -> AnalyticsResponse:
    org = user.organization_id
    since = datetime.now(UTC) - timedelta(days=days)

    # Volume per day
    vol_q = await session.execute(
        select(
            cast(Document.created_at, Date).label("day"),
            func.count().label("total"),
            func.sum(case((Document.status == DocumentStatus.EXTRACTED, 1), else_=0)).label(
                "extracted"
            ),
            func.sum(case((Document.status == DocumentStatus.REVIEW_REQUIRED, 1), else_=0)).label(
                "review_required"
            ),
            func.sum(case((Document.status == DocumentStatus.REVIEWED, 1), else_=0)).label(
                "reviewed"
            ),
            func.sum(case((Document.status == DocumentStatus.FAILED, 1), else_=0)).label("failed"),
        )
        .where(Document.organization_id == org, Document.created_at >= since)
        .group_by("day")
        .order_by("day")
    )
    volume = [
        VolumePoint(
            date=row.day,
            total=row.total,
            extracted=row.extracted or 0,
            review_required=row.review_required or 0,
            reviewed=row.reviewed or 0,
            failed=row.failed or 0,
        )
        for row in vol_q
    ]

    # Overall stats
    stats_q = await session.execute(
        select(
            func.count(),
            func.sum(
                case(
                    (Document.status.in_([DocumentStatus.EXTRACTED, DocumentStatus.REVIEWED]), 1),
                    else_=0,
                )
            ),
            func.avg(
                func.extract(
                    "epoch",
                    Document.processing_completed_at - Document.processing_started_at,
                )
            ),
        ).where(
            Document.organization_id == org,
            Document.created_at >= since,
            Document.status.not_in([DocumentStatus.UPLOADED, DocumentStatus.PROCESSING]),
        )
    )
    stats_row = stats_q.first()
    total_docs = stats_row[0] if stats_row else 0
    ok_docs = stats_row[1] if stats_row else 0
    avg_proc = float(stats_row[2]) if stats_row and stats_row[2] else None
    success_rate = round(ok_docs / total_docs, 3) if total_docs else None

    # Token usage
    tokens_q = await session.execute(
        select(
            func.sum(DocumentExtraction.input_tokens),
            func.sum(DocumentExtraction.output_tokens),
        )
        .join(Document, Document.id == DocumentExtraction.document_id)
        .where(
            Document.organization_id == org,
            Document.created_at >= since,
        )
    )
    tok_row = tokens_q.first()
    total_input_tokens = (tok_row[0] or 0) if tok_row else 0
    total_output_tokens = (tok_row[1] or 0) if tok_row else 0

    # Per-schema analytics
    by_schema_q = await session.execute(
        select(
            ExtractionSchema.id,
            ExtractionSchema.name,
            func.count(Document.id).label("documents"),
            func.avg(
                case(
                    (
                        Document.status.in_([DocumentStatus.EXTRACTED, DocumentStatus.REVIEWED]),
                        1.0,
                    ),
                    else_=0.0,
                )
            ).label("success_rate"),
            func.avg(Document.overall_confidence).label("avg_confidence"),
            func.avg(
                func.extract(
                    "epoch",
                    Document.processing_completed_at - Document.processing_started_at,
                )
            ).label("avg_processing"),
        )
        .join(Document, Document.schema_id == ExtractionSchema.id)
        .where(
            Document.organization_id == org,
            Document.created_at >= since,
        )
        .group_by(ExtractionSchema.id, ExtractionSchema.name)
        .order_by(func.count(Document.id).desc())
    )
    by_schema = [
        SchemaAnalytics(
            schema_id=row.id,
            schema_name=row.name,
            documents=row.documents,
            success_rate=round(float(row.success_rate), 3)
            if row.success_rate is not None
            else None,
            avg_confidence=round(float(row.avg_confidence), 3) if row.avg_confidence else None,
            avg_processing_seconds=round(float(row.avg_processing), 1)
            if row.avg_processing
            else None,
            corrections=0,  # simplified
        )
        for row in by_schema_q
    ]

    return AnalyticsResponse(
        days=days,
        total_documents=total_docs,
        success_rate=success_rate,
        avg_processing_seconds=avg_proc,
        total_input_tokens=total_input_tokens,
        total_output_tokens=total_output_tokens,
        volume=volume,
        by_schema=by_schema,
        failing_fields=[],  # simplified — full implementation would query field_metadata JSONB
    )
