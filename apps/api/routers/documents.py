"""Document upload, list, detail, download, delete endpoints."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import func, select

from core.config import get_settings
from core.deps import AdminUser, CurrentUser, DbSession, DocumentAuth
from core.errors import bad_request, forbidden, not_found
from core.logging import get_logger
from core.security import create_upload_token, decode_upload_token
from models.database import (
    Document,
    DocumentStatus,
    ExtractionSchema,
    SchemaStatus,
    UploadBatch,
)
from models.schemas import (
    BatchStatusResponse,
    ConfirmRequest,
    ConfirmResponse,
    DocumentListResponse,
    DocumentOut,
    DownloadResponse,
    PresignedUpload,
    PresignRequest,
    PresignResponse,
    RejectedUpload,
)
from services import storage_service
from services.audit_service import audit

router = APIRouter(prefix="/documents", tags=["documents"])
logger = get_logger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Presign (step 1: get PUT URLs)
# ─────────────────────────────────────────────────────────────────────────────


@router.post("/presign", response_model=PresignResponse, status_code=status.HTTP_201_CREATED)
async def presign_upload(
    body: PresignRequest,
    session: DbSession,
    user: DocumentAuth,
) -> PresignResponse:
    schema = await session.get(ExtractionSchema, body.schema_id)
    if schema is None:
        raise not_found("Schema", body.schema_id)
    if schema.organization_id != user.organization_id:
        raise forbidden()
    if not user.permits(body.schema_id):
        raise forbidden("API key is not authorized for this schema")
    if schema.status != SchemaStatus.ACTIVE:
        raise bad_request("Schema must be active to upload documents.")

    get_settings()
    batch = UploadBatch(
        organization_id=user.organization_id,
        schema_id=body.schema_id,
        created_by=user.user_id,
        total_files=len(body.files),
    )
    session.add(batch)
    await session.flush()

    uploads: list[PresignedUpload] = []
    for i, file_spec in enumerate(body.files):
        doc_id = uuid.uuid4()
        s3_key = storage_service.build_s3_key(
            user.organization_id, body.schema_id, doc_id, file_spec.filename
        )
        doc = Document(
            id=doc_id,
            organization_id=user.organization_id,
            schema_id=body.schema_id,
            batch_id=batch.id,
            filename=file_spec.filename,
            file_size=file_spec.size,
            mime_type=file_spec.content_type,
            s3_key=s3_key,
            status=DocumentStatus.UPLOADED,
            uploaded_by=user.user_id,
        )
        session.add(doc)

        upload_url, headers = storage_service.generate_presigned_put(
            s3_key, file_spec.content_type, file_spec.size
        )
        token = create_upload_token(doc_id, s3_key, user.organization_id, file_spec.filename)
        expires_at = datetime.now(UTC).replace(microsecond=0)

        uploads.append(
            PresignedUpload(
                index=i,
                filename=file_spec.filename,
                document_id=doc_id,
                upload_url=upload_url,
                headers=headers,
                upload_token=token,
                expires_at=expires_at,
            )
        )

    await session.commit()
    return PresignResponse(batch_id=batch.id, uploads=uploads)


# ─────────────────────────────────────────────────────────────────────────────
# Confirm (step 2: verify upload + enqueue jobs)
# ─────────────────────────────────────────────────────────────────────────────


@router.post("/confirm", response_model=ConfirmResponse)
async def confirm_upload(
    body: ConfirmRequest,
    session: DbSession,
    user: DocumentAuth,
) -> ConfirmResponse:
    get_settings()
    confirmed_docs: list[DocumentOut] = []
    rejected: list[RejectedUpload] = []
    batch_id: uuid.UUID | None = None

    from workers.extraction_worker import extract_document

    for token_str in body.upload_tokens:
        try:
            payload = decode_upload_token(token_str)
        except HTTPException as exc:
            rejected.append(RejectedUpload(filename="unknown", reason=exc.detail))
            continue

        doc_id = uuid.UUID(payload["doc"])
        s3_key: str = payload["key"]
        org_id = uuid.UUID(payload["org"])
        filename: str = payload["fn"]

        if org_id != user.organization_id:
            rejected.append(RejectedUpload(filename=filename, reason="Organization mismatch"))
            continue

        # Verify object exists in S3
        if not storage_service.object_exists(s3_key):
            rejected.append(RejectedUpload(filename=filename, reason="File not found in storage"))
            continue

        doc = await session.get(Document, doc_id)
        if doc is None:
            rejected.append(RejectedUpload(filename=filename, reason="Document record not found"))
            continue

        if doc.organization_id != user.organization_id:
            rejected.append(RejectedUpload(filename=filename, reason="Organization mismatch"))
            continue
        if not user.permits(doc.schema_id):
            rejected.append(
                RejectedUpload(
                    filename=filename, reason="API key is not authorized for this schema"
                )
            )
            continue

        # Detect page count for PDFs
        if doc.mime_type == "application/pdf" and doc.page_count is None:
            try:
                from services.pdf_service import get_page_count

                # Only count pages — don't download the whole file just for this
                file_bytes = storage_service.get_object_bytes(s3_key)
                doc.page_count = get_page_count(file_bytes)
            except Exception as exc:
                # A corrupt page count should not block extraction; the worker will
                # surface a precise conversion failure if the file is unreadable.
                logger.warning(
                    "document_page_count_failed",
                    extra={"document_id": str(doc_id), "error": str(exc)},
                )

        if batch_id is None:
            batch_id = doc.batch_id

        await audit(
            session,
            org_id=doc.organization_id,
            actor_id=user.user_id,
            action="DOCUMENT_UPLOADED",
            document_id=doc_id,
            schema_id=doc.schema_id,
            metadata={"filename": filename, "mime_type": doc.mime_type},
        )
        await session.commit()

        # Enqueue extraction
        extract_document.delay(str(doc_id))

        await session.refresh(doc)
        doc_out = _doc_out(doc, user)
        confirmed_docs.append(doc_out)

    return ConfirmResponse(
        batch_id=batch_id,
        documents=confirmed_docs,
        rejected=rejected,
    )


# ─────────────────────────────────────────────────────────────────────────────
# List
# ─────────────────────────────────────────────────────────────────────────────


@router.get("", response_model=DocumentListResponse)
async def list_documents(
    session: DbSession,
    user: CurrentUser,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
    status: Annotated[DocumentStatus | None, Query()] = None,
    schema_id: Annotated[uuid.UUID | None, Query()] = None,
    search: Annotated[str | None, Query(max_length=200)] = None,
    batch_id: Annotated[uuid.UUID | None, Query()] = None,
) -> DocumentListResponse:
    q = select(Document).where(Document.organization_id == user.organization_id)
    if status:
        q = q.where(Document.status == status)
    if schema_id:
        q = q.where(Document.schema_id == schema_id)
    if search:
        q = q.where(Document.filename.ilike(f"%{search}%"))
    if batch_id:
        q = q.where(Document.batch_id == batch_id)

    total_q = select(func.count()).select_from(q.subquery())
    total = (await session.execute(total_q)).scalar_one()

    q = q.order_by(Document.created_at.desc())
    q = q.offset((page - 1) * page_size).limit(page_size)
    docs = list((await session.execute(q)).scalars())

    items = [_doc_out(d, user) for d in docs]
    return DocumentListResponse(items=items, total=total, page=page, page_size=page_size)


@router.get("/batch/{batch_id}", response_model=BatchStatusResponse)
async def get_batch_status(
    batch_id: uuid.UUID, session: DbSession, user: DocumentAuth
) -> BatchStatusResponse:
    batch = await session.get(UploadBatch, batch_id)
    if batch is None or batch.organization_id != user.organization_id:
        raise not_found("Batch", batch_id)
    if not user.permits(batch.schema_id):
        raise forbidden("API key is not authorized for this schema")

    result = await session.execute(select(Document).where(Document.batch_id == batch_id))
    docs = list(result.scalars())
    counts: dict[str, int] = {}
    for d in docs:
        counts[d.status.value] = counts.get(d.status.value, 0) + 1

    terminal = {
        DocumentStatus.EXTRACTED,
        DocumentStatus.REVIEW_REQUIRED,
        DocumentStatus.REVIEWED,
        DocumentStatus.FAILED,
    }
    completed = sum(1 for d in docs if d.status in terminal)
    done = completed == batch.total_files

    items = [_doc_out(d, user) for d in docs]
    return BatchStatusResponse(
        batch_id=batch_id,
        total=batch.total_files,
        counts=counts,
        completed=completed,
        done=done,
        documents=items,
    )


# ─────────────────────────────────────────────────────────────────────────────
# Single document
# ─────────────────────────────────────────────────────────────────────────────


@router.get("/{document_id}", response_model=DocumentOut)
async def get_document(
    document_id: uuid.UUID, session: DbSession, user: DocumentAuth
) -> DocumentOut:
    doc = await session.get(Document, document_id)
    if doc is None:
        raise not_found("Document", document_id)
    if doc.organization_id != user.organization_id:
        raise forbidden()
    if not user.permits(doc.schema_id):
        raise forbidden("API key is not authorized for this schema")
    return _doc_out(doc, user)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(document_id: uuid.UUID, session: DbSession, user: AdminUser) -> None:
    doc = await session.get(Document, document_id)
    if doc is None:
        raise not_found("Document", document_id)
    if doc.organization_id != user.organization_id:
        raise forbidden()

    s3_key = doc.s3_key
    await audit(
        session,
        org_id=doc.organization_id,
        actor_id=user.id,
        action="DOCUMENT_DELETED",
        document_id=document_id,
    )
    await session.delete(doc)
    await session.commit()
    storage_service.delete_object(s3_key)


@router.get("/{document_id}/download", response_model=DownloadResponse)
async def download_document(
    document_id: uuid.UUID, session: DbSession, user: CurrentUser
) -> DownloadResponse:
    doc = await session.get(Document, document_id)
    if doc is None:
        raise not_found("Document", document_id)
    if doc.organization_id != user.organization_id:
        raise forbidden()

    url, expires_at = storage_service.generate_presigned_get(doc.s3_key, doc.filename)
    return DownloadResponse(
        url=url, expires_at=expires_at, filename=doc.filename, mime_type=doc.mime_type
    )


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────


def _doc_out(doc: Document, user: object | None = None) -> DocumentOut:
    processing_seconds: float | None = None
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
