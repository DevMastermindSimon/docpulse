"""DocPulse FastAPI application entry point."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from core.config import get_settings
from core.logging import configure_logging, get_logger, request_id_var

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level)
    logger.info("docpulse_startup", extra={"environment": settings.environment})

    # Ensure MinIO bucket exists in dev
    if settings.s3_endpoint_url:
        from services.storage_service import ensure_bucket_exists

        try:
            ensure_bucket_exists()
        except Exception as exc:
            logger.warning("minio_bucket_ensure_failed", extra={"error": str(exc)})

    yield
    logger.info("docpulse_shutdown")


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title="DocPulse API",
        description="Document intelligence extraction platform",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        openapi_url="/api/openapi.json",
    )

    # ── CORS ─────────────────────────────────────────────────────────────────
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ── Request ID middleware ─────────────────────────────────────────────────
    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next: Any) -> Any:
        rid = request.headers.get("X-Request-ID") or str(uuid.uuid4())[:8]
        request_id_var.set(rid)
        response = await call_next(request)
        response.headers["X-Request-ID"] = rid
        return response

    # ── Routers ───────────────────────────────────────────────────────────────
    from routers import (
        analytics,
        api_keys,
        auth,
        documents,
        export,
        notifications,
        review,
        schemas,
    )
    from routers import (
        settings as settings_router,
    )

    prefix = "/api/v1"
    app.include_router(auth.router, prefix=prefix)
    app.include_router(schemas.router, prefix=prefix)
    app.include_router(documents.router, prefix=prefix)
    app.include_router(review.router, prefix=prefix)
    app.include_router(export.router, prefix=prefix)
    app.include_router(analytics.router, prefix=prefix)
    app.include_router(api_keys.router, prefix=prefix)
    app.include_router(settings_router.router, prefix=prefix)
    app.include_router(notifications.router, prefix=prefix)

    # ── Health check ──────────────────────────────────────────────────────────
    @app.get("/health", tags=["health"])
    async def health() -> JSONResponse:
        from sqlalchemy import text

        from models.database import get_engine

        db_ok = False
        try:
            async with get_engine().connect() as conn:
                await conn.execute(text("SELECT 1"))
            db_ok = True
        except Exception as exc:
            logger.warning("health_db_fail", extra={"error": str(exc)})

        redis_ok = False
        try:
            from redis.asyncio import Redis

            r = Redis.from_url(settings.redis_url, socket_timeout=2)
            await r.ping()
            await r.aclose()
            redis_ok = True
        except Exception as exc:
            logger.warning("health_redis_fail", extra={"error": str(exc)})

        storage_ok = False
        try:
            from services.storage_service import _s3_client

            _s3_client().list_buckets()
            storage_ok = True
        except Exception as exc:
            logger.warning("health_storage_fail", extra={"error": str(exc)})

        ok = db_ok and redis_ok
        return JSONResponse(
            status_code=200 if ok else 503,
            content={
                "status": "ok" if ok else "degraded",
                "db": "ok" if db_ok else "error",
                "redis": "ok" if redis_ok else "error",
                "storage": "ok" if storage_ok else "error",
            },
        )

    return app


app = create_app()
