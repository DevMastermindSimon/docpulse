"""S3 / MinIO storage provider.

Uses boto3 (sync) because presigned URL generation is synchronous and
the async boto3 aioboto3 package is not in requirements.  For download
operations in the async context, we run the blocking call in a thread pool.
"""

from __future__ import annotations

import io
import logging
import uuid
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from core.config import get_settings

logger = logging.getLogger(__name__)


@lru_cache
def _s3_client() -> Any:
    settings = get_settings()
    kwargs: dict[str, Any] = {
        "region_name": settings.aws_region,
        "config": Config(signature_version="s3v4"),
    }
    if settings.aws_access_key_id:
        kwargs["aws_access_key_id"] = settings.aws_access_key_id
        kwargs["aws_secret_access_key"] = settings.aws_secret_access_key
    if settings.s3_endpoint_url:
        kwargs["endpoint_url"] = settings.s3_endpoint_url
    return boto3.client("s3", **kwargs)


def _public_client() -> Any:
    """Client whose endpoint is the browser-visible URL (for presigned GET/PUT)."""
    settings = get_settings()
    public_ep = settings.s3_public_endpoint_url or settings.s3_endpoint_url
    kwargs: dict[str, Any] = {
        "region_name": settings.aws_region,
        "config": Config(signature_version="s3v4"),
    }
    if settings.aws_access_key_id:
        kwargs["aws_access_key_id"] = settings.aws_access_key_id
        kwargs["aws_secret_access_key"] = settings.aws_secret_access_key
    if public_ep:
        kwargs["endpoint_url"] = public_ep
    return boto3.client("s3", **kwargs)


def build_s3_key(
    org_id: uuid.UUID, schema_id: uuid.UUID, document_id: uuid.UUID, filename: str
) -> str:
    """Org-scoped S3 key: {org_id}/{schema_id}/{document_id}/{filename}."""
    return f"{org_id}/{schema_id}/{document_id}/{filename}"


def generate_presigned_put(
    s3_key: str, content_type: str, file_size: int
) -> tuple[str, dict[str, str]]:
    """Return (upload_url, required_headers) for a direct PUT from the browser."""
    settings = get_settings()
    client = _public_client()
    url: str = client.generate_presigned_url(
        "put_object",
        Params={
            "Bucket": settings.s3_bucket,
            "Key": s3_key,
            "ContentType": content_type,
            "ContentLength": file_size,
        },
        ExpiresIn=settings.presigned_put_ttl_seconds,
    )
    headers: dict[str, str] = {
        "Content-Type": content_type,
    }
    expires_at = datetime.now(UTC).replace(
        second=0, microsecond=0
    )  # approximate; sign included in URL
    logger.debug(
        "presigned_put",
        extra={"s3_key": s3_key, "expires_at": expires_at.isoformat()},
    )
    return url, headers


def generate_presigned_get(s3_key: str, filename: str) -> tuple[str, datetime]:
    """Return (download_url, expires_at)."""
    settings = get_settings()
    client = _public_client()
    url: str = client.generate_presigned_url(
        "get_object",
        Params={
            "Bucket": settings.s3_bucket,
            "Key": s3_key,
            "ResponseContentDisposition": f'attachment; filename="{filename}"',
        },
        ExpiresIn=settings.presigned_get_ttl_seconds,
    )
    from datetime import timedelta

    expires_at = datetime.now(UTC) + timedelta(seconds=settings.presigned_get_ttl_seconds)
    return url, expires_at


def object_exists(s3_key: str) -> bool:
    """Return True if the object exists in S3 (used in confirm step)."""
    settings = get_settings()
    try:
        _s3_client().head_object(Bucket=settings.s3_bucket, Key=s3_key)
        return True
    except ClientError as exc:
        code = exc.response["Error"]["Code"]
        if code in ("404", "NoSuchKey"):
            return False
        logger.warning("s3_head_error", extra={"s3_key": s3_key, "code": code})
        return False


def get_object_bytes(s3_key: str) -> bytes:
    """Download an object and return its bytes."""
    settings = get_settings()
    buf = io.BytesIO()
    _s3_client().download_fileobj(settings.s3_bucket, s3_key, buf)
    return buf.getvalue()


def delete_object(s3_key: str) -> None:
    settings = get_settings()
    try:
        _s3_client().delete_object(Bucket=settings.s3_bucket, Key=s3_key)
    except ClientError:
        logger.warning("s3_delete_failed", extra={"s3_key": s3_key})


def ensure_bucket_exists() -> None:
    """Create the bucket if it doesn't exist (idempotent, dev/test only)."""
    settings = get_settings()
    client = _s3_client()
    try:
        client.head_bucket(Bucket=settings.s3_bucket)
    except ClientError:
        try:
            client.create_bucket(Bucket=settings.s3_bucket)
            logger.info("s3_bucket_created", extra={"bucket": settings.s3_bucket})
        except ClientError as exc:
            if exc.response["Error"]["Code"] != "BucketAlreadyOwnedByYou":
                logger.warning("s3_bucket_create_failed", extra={"error": str(exc)})
