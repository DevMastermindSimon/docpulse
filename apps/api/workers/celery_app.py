"""Celery application factory."""

from __future__ import annotations

from celery import Celery

from core.config import get_settings


def make_celery() -> Celery:
    settings = get_settings()
    app = Celery(
        "docpulse",
        broker=settings.celery_broker_url,
        backend=settings.redis_url,
    )
    app.conf.update(
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",
        timezone="UTC",
        enable_utc=True,
        task_acks_late=True,
        task_default_queue="extraction",
        worker_prefetch_multiplier=1,  # one task at a time per worker for I/O bound extraction
        task_soft_time_limit=300,  # 5 min
        task_time_limit=360,  # 6 min hard
        task_routes={
            "workers.extraction_worker.extract_document": {"queue": "extraction"},
        },
    )
    return app


celery_app = make_celery()
