"""Pydantic v2 request/response models (the API contract)."""

from __future__ import annotations

import re
import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
    model_validator,
)

from core.config import ALLOWED_MIME_TYPES, MAX_BATCH_FILES, MAX_UPLOAD_BYTES
from models.database import DocumentStatus, SchemaStatus, UserRole, UserStatus

SLUG_RE = re.compile(r"^[a-z][a-z0-9_]{0,62}$")

FieldType = Literal["text", "number", "currency", "date", "boolean", "array"]
ItemFieldType = Literal["text", "number", "currency", "date", "boolean"]


class ApiModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --------------------------------------------------------------------------------------
# Auth / users
# --------------------------------------------------------------------------------------


def _validate_password(value: str) -> str:
    if len(value) < 8:
        raise ValueError("Password must be at least 8 characters")
    if not re.search(r"[A-Za-z]", value) or not re.search(r"\d", value):
        raise ValueError("Password must contain letters and numbers")
    return value


class RegisterRequest(BaseModel):
    organization_name: str = Field(min_length=2, max_length=100)
    name: str = Field(min_length=1, max_length=100)
    email: EmailStr
    password: str = Field(max_length=128)

    _pw = field_validator("password")(_validate_password)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class VerifyEmailRequest(BaseModel):
    token: str = Field(min_length=10, max_length=2000)


class OrganizationOut(ApiModel):
    id: uuid.UUID
    name: str
    slug: str


class UserOut(ApiModel):
    id: uuid.UUID
    email: str
    name: str
    role: UserRole
    email_verified: bool
    status: UserStatus
    created_at: datetime
    organization: OrganizationOut


class AuthResponse(BaseModel):
    user: UserOut
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105 - OAuth token type, not a secret
    expires_in: int


class TeamMemberOut(ApiModel):
    id: uuid.UUID
    email: str
    name: str
    role: UserRole
    email_verified: bool
    status: UserStatus
    failed_logins: int
    locked_until: datetime | None
    created_at: datetime


class TeamMemberCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: EmailStr
    role: UserRole = UserRole.OPERATOR
    password: str | None = Field(default=None, max_length=128)

    @field_validator("password")
    @classmethod
    def _pw(cls, value: str | None) -> str | None:
        return None if value is None else _validate_password(value)


class TeamMemberCreated(BaseModel):
    member: TeamMemberOut
    temporary_password: str | None = None


class TeamMemberUpdate(BaseModel):
    role: UserRole | None = None
    unlock: bool = False


# --------------------------------------------------------------------------------------
# Extraction schemas
# --------------------------------------------------------------------------------------


class ItemFieldDefinition(BaseModel):
    model_config = ConfigDict(extra="ignore")

    type: ItemFieldType
    required: bool = False
    label: str | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=500)


class FieldDefinition(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str = Field(default_factory=lambda: str(uuid.uuid4()), max_length=64)
    name: str
    label: str = Field(min_length=1, max_length=100)
    type: FieldType
    required: bool = False
    description: str | None = Field(default=None, max_length=500)
    item_schema: dict[str, ItemFieldDefinition] | None = None

    @field_validator("name")
    @classmethod
    def _slug(cls, value: str) -> str:
        if not SLUG_RE.match(value):
            raise ValueError(
                "Field name must be a lowercase slug (letters, digits, underscores; "
                "starting with a letter)"
            )
        return value

    @model_validator(mode="after")
    def _item_schema(self) -> FieldDefinition:
        if self.type == "array":
            if not self.item_schema:
                raise ValueError(f"Array field '{self.name}' needs at least one item field")
            if len(self.item_schema) > 20:
                raise ValueError("Array item schemas support at most 20 fields")
            for key in self.item_schema:
                if not SLUG_RE.match(key):
                    raise ValueError(f"Item field name '{key}' must be a lowercase slug")
        else:
            self.item_schema = None
        return self


def _validate_fields(fields: list[FieldDefinition]) -> list[FieldDefinition]:
    names = [f.name for f in fields]
    duplicates = {n for n in names if names.count(n) > 1}
    if duplicates:
        raise ValueError(f"Duplicate field names: {', '.join(sorted(duplicates))}")
    return fields


class SchemaCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    extraction_hints: str | None = Field(default=None, max_length=4000)
    field_definitions: list[FieldDefinition] = Field(min_length=1, max_length=50)
    max_pages: int = Field(default=10, ge=1, le=50)
    render_dpi: int = Field(default=150, ge=72, le=300)

    _fields = field_validator("field_definitions")(_validate_fields)


class SchemaUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    extraction_hints: str | None = Field(default=None, max_length=4000)
    field_definitions: list[FieldDefinition] | None = Field(
        default=None, min_length=1, max_length=50
    )
    max_pages: int | None = Field(default=None, ge=1, le=50)
    render_dpi: int | None = Field(default=None, ge=72, le=300)

    @field_validator("field_definitions")
    @classmethod
    def _fields(cls, value: list[FieldDefinition] | None) -> list[FieldDefinition] | None:
        return None if value is None else _validate_fields(value)


class SchemaOut(ApiModel):
    id: uuid.UUID
    name: str
    description: str | None
    extraction_hints: str | None
    status: SchemaStatus
    field_definitions: list[FieldDefinition]
    max_pages: int
    render_dpi: int
    created_at: datetime
    updated_at: datetime
    field_count: int = 0
    document_count: int = 0


# --------------------------------------------------------------------------------------
# Documents & uploads
# --------------------------------------------------------------------------------------


class UploadFileSpec(BaseModel):
    filename: str = Field(min_length=1, max_length=300)
    content_type: str
    size: int = Field(gt=0)

    @field_validator("content_type")
    @classmethod
    def _type(cls, value: str) -> str:
        normalized = value.lower().split(";")[0].strip()
        if normalized == "image/jpg":
            normalized = "image/jpeg"
        if normalized not in ALLOWED_MIME_TYPES:
            raise ValueError("Unsupported file type. Allowed: PDF, PNG, JPEG, TIFF")
        return normalized

    @field_validator("size")
    @classmethod
    def _size(cls, value: int) -> int:
        if value > MAX_UPLOAD_BYTES:
            raise ValueError("File exceeds the 20 MB limit")
        return value


class PresignRequest(BaseModel):
    schema_id: uuid.UUID
    files: list[UploadFileSpec] = Field(min_length=1, max_length=MAX_BATCH_FILES)


class PresignedUpload(BaseModel):
    index: int
    filename: str
    document_id: uuid.UUID
    upload_url: str
    method: Literal["PUT"] = "PUT"
    headers: dict[str, str]
    upload_token: str
    expires_at: datetime


class PresignResponse(BaseModel):
    batch_id: uuid.UUID
    uploads: list[PresignedUpload]


class ConfirmRequest(BaseModel):
    upload_tokens: list[str] = Field(min_length=1, max_length=MAX_BATCH_FILES)


class RejectedUpload(BaseModel):
    filename: str
    reason: str


class DocumentOut(ApiModel):
    id: uuid.UUID
    schema_id: uuid.UUID
    schema_name: str
    batch_id: uuid.UUID | None
    filename: str
    file_size: int
    mime_type: str
    page_count: int | None
    status: DocumentStatus
    overall_confidence: float | None
    low_confidence_count: int | None = None
    uploaded_by: uuid.UUID | None
    uploaded_by_name: str | None = None
    reviewed_by: uuid.UUID | None
    reviewed_by_name: str | None = None
    reviewed_at: datetime | None
    error_message: str | None
    processing_started_at: datetime | None
    processing_completed_at: datetime | None
    processing_seconds: float | None = None
    created_at: datetime
    updated_at: datetime


class ConfirmResponse(BaseModel):
    batch_id: uuid.UUID | None
    documents: list[DocumentOut]
    rejected: list[RejectedUpload]


class DocumentListResponse(BaseModel):
    items: list[DocumentOut]
    total: int
    page: int
    page_size: int


class BatchStatusResponse(BaseModel):
    batch_id: uuid.UUID
    total: int
    counts: dict[str, int]
    completed: int
    done: bool
    documents: list[DocumentOut]


class DownloadResponse(BaseModel):
    url: str
    expires_at: datetime
    filename: str
    mime_type: str


class FieldMetadata(BaseModel):
    confidence: float | None = None
    raw_text: str | None = None
    low_confidence: bool = False
    error: str | None = None
    corrected: bool = False


class ExtractionOut(BaseModel):
    document_id: uuid.UUID
    document_status: DocumentStatus
    extraction_version: int
    extracted_fields: dict[str, Any]
    field_metadata: dict[str, FieldMetadata]
    human_corrections: dict[str, Any] | None
    requires_review: bool
    notes: str | None
    model: str | None
    input_tokens: int
    output_tokens: int
    fields: list[FieldDefinition]
    confidence_threshold: float
    created_at: datetime | None
    updated_at: datetime | None


class CorrectionRequest(BaseModel):
    corrections: dict[str, Any] = Field(min_length=1, max_length=100)


class BulkReviewRequest(BaseModel):
    document_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)


class BulkReviewResponse(BaseModel):
    reviewed: list[uuid.UUID]
    skipped: list[uuid.UUID]


class ReviewQueueItem(DocumentOut):
    age_hours: float
    overdue: Literal["none", "warning", "overdue"]


class ActivityItem(BaseModel):
    id: uuid.UUID
    action: str
    actor_name: str | None
    metadata: dict[str, Any] | None
    created_at: datetime


# --------------------------------------------------------------------------------------
# Export
# --------------------------------------------------------------------------------------


class ExportRequest(BaseModel):
    format: Literal["csv", "json"] = "csv"
    document_ids: list[uuid.UUID] | None = Field(default=None, max_length=5000)
    schema_id: uuid.UUID | None = None
    status: DocumentStatus | None = None
    date_from: date | None = None
    date_to: date | None = None
    fields: list[str] | None = None
    line_items_mode: Literal["rows", "json"] = "json"
    include_metadata: bool = True
    include_confidence: bool = False

    @model_validator(mode="after")
    def _selection(self) -> ExportRequest:
        if self.document_ids is not None and len(self.document_ids) == 0:
            raise ValueError("Select at least one document to export.")
        if self.document_ids is None and self.schema_id is None:
            raise ValueError("Provide document_ids or a schema_id filter")
        return self


# --------------------------------------------------------------------------------------
# API keys & notifications
# --------------------------------------------------------------------------------------


class ApiKeyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    schema_id: uuid.UUID | None = None


class ApiKeyOut(ApiModel):
    id: uuid.UUID
    name: str
    key_prefix: str
    schema_id: uuid.UUID | None
    schema_name: str | None = None
    revoked: bool
    last_used_at: datetime | None
    created_at: datetime


class ApiKeyCreated(BaseModel):
    api_key: ApiKeyOut
    key: str


class NotificationOut(ApiModel):
    id: uuid.UUID
    type: str
    title: str
    body: str
    link: str | None
    read_at: datetime | None
    created_at: datetime


class NotificationList(BaseModel):
    items: list[NotificationOut]
    unread: int


# --------------------------------------------------------------------------------------
# Dashboard & analytics
# --------------------------------------------------------------------------------------


class SchemaSummary(BaseModel):
    id: uuid.UUID
    name: str
    status: SchemaStatus
    document_count: int
    field_count: int


class DashboardResponse(BaseModel):
    documents_total: int
    processed_today: int
    processed_this_month: int
    review_queue: int
    processing: int
    failed: int
    success_rate_30d: float | None
    avg_extraction_seconds: float | None
    recent_documents: list[DocumentOut]
    schemas: list[SchemaSummary]


class VolumePoint(BaseModel):
    date: date
    total: int
    extracted: int
    review_required: int
    reviewed: int
    failed: int


class SchemaAnalytics(BaseModel):
    schema_id: uuid.UUID
    schema_name: str
    documents: int
    success_rate: float | None
    avg_confidence: float | None
    avg_processing_seconds: float | None
    corrections: int


class FailingField(BaseModel):
    schema_name: str
    field_name: str
    field_label: str
    low_confidence_count: int
    correction_count: int
    correction_rate: float


class AnalyticsResponse(BaseModel):
    days: int
    total_documents: int
    success_rate: float | None
    avg_processing_seconds: float | None
    total_input_tokens: int
    total_output_tokens: int
    volume: list[VolumePoint]
    by_schema: list[SchemaAnalytics]
    failing_fields: list[FailingField]
