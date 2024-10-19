"""Application settings loaded from environment variables (and the repo-level `.env`)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

API_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = API_ROOT.parent.parent

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_BATCH_FILES = 50
ALLOWED_MIME_TYPES: frozenset[str] = frozenset(
    {"application/pdf", "image/png", "image/jpeg", "image/tiff"}
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(REPO_ROOT / ".env"), str(API_ROOT / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    environment: Literal["development", "test", "production"] = "development"
    database_url: str = "postgresql+asyncpg://docpulse:docpulse@localhost:5409/docpulse"
    redis_url: str = "redis://localhost:6309/0"
    celery_broker_url: str = "redis://localhost:6309/1"
    app_url: str = "http://localhost:3009"
    api_url: str = "http://localhost:8009"
    log_level: str = "INFO"

    # Auth
    jwt_secret: str = Field(default="dev-insecure-secret-change-me", min_length=16)
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 15
    refresh_token_days: int = 7
    cookie_secure: bool = False
    max_failed_logins: int = 5
    lockout_minutes: int = 15
    bcrypt_rounds: int = 12

    # AI
    ai_provider: Literal["mock", "anthropic"] = "mock"
    anthropic_api_key: str = ""
    claude_model: str = "claude-opus-5-5"
    claude_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    claude_timeout_seconds: float = 120.0
    claude_max_concurrent_pages: int = 3
    claude_max_tokens: int = 16000
    confidence_threshold: float = Field(default=0.8, ge=0.0, le=1.0)

    # Extraction defaults
    default_max_pages: int = 10
    default_render_dpi: int = 150
    max_image_dimension: int = 2000
    extraction_max_retries: int = 3
    extraction_retry_base_seconds: float = 5.0
    temp_dir: str | None = None

    # Storage
    aws_region: str = "us-east-1"
    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""
    s3_bucket: str = "docpulse-documents"
    s3_endpoint_url: str | None = None
    s3_public_endpoint_url: str | None = None
    presigned_put_ttl_seconds: int = 300
    presigned_get_ttl_seconds: int = 900

    # Email
    email_provider: Literal["console", "smtp"] = "console"
    email_from: str = "DocPulse <no-reply@docpulse.dev>"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""

    @field_validator("s3_endpoint_url", "s3_public_endpoint_url", "temp_dir", mode="before")
    @classmethod
    def _empty_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def cors_origins(self) -> list[str]:
        origins = {self.app_url.rstrip("/")}
        if "localhost" in self.app_url:
            origins.add(self.app_url.replace("localhost", "127.0.0.1").rstrip("/"))
        return sorted(origins)


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    if settings.is_production and settings.jwt_secret.startswith("dev-insecure"):
        raise RuntimeError("JWT_SECRET must be set in production")
    return settings
