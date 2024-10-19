"""Integration test fixtures — real Postgres + MinIO, mocked Claude."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any, cast

import pytest
import pytest_asyncio
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from alembic import command
from core.config import API_ROOT, get_settings
from models.database import make_session_factory


@pytest.fixture(scope="session")
def event_loop_policy() -> Any:
    return asyncio.DefaultEventLoopPolicy()


@pytest_asyncio.fixture(scope="session")
async def engine() -> AsyncIterator[AsyncEngine]:
    settings = get_settings()
    database_name = make_url(settings.database_url).database or ""
    if not database_name.endswith("_test"):
        raise RuntimeError("Integration tests require a database name ending in _test")
    await asyncio.to_thread(command.upgrade, Config(str(API_ROOT / "alembic.ini")), "head")
    _engine = create_async_engine(settings.database_url, echo=False)
    yield _engine
    await _engine.dispose()


@pytest_asyncio.fixture(scope="session")
async def session_factory(
    engine: AsyncEngine,
) -> async_sessionmaker[AsyncSession]:
    return make_session_factory(engine)


@pytest_asyncio.fixture
async def db(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    async with session_factory() as session:
        yield session


@pytest_asyncio.fixture
async def client(engine: AsyncEngine) -> AsyncIterator[AsyncClient]:
    """HTTP test client against the FastAPI app with a real DB."""
    # Override the DB engine used by deps
    import models.database as db_mod

    original = db_mod._engine
    db_mod._engine = engine
    db_mod._session_factory = make_session_factory(engine)

    from main import create_app

    app = create_app()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac

    db_mod._engine = original
    db_mod._session_factory = None


# ─────────────────────────────────────────────────────────────────────────────
# Auth helpers
# ─────────────────────────────────────────────────────────────────────────────


async def _register(client: AsyncClient, email: str = "test@example.com") -> dict[str, Any]:
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "organization_name": f"Test Org {uuid.uuid4().hex[:6]}",
            "name": "Test User",
            "email": email,
            "password": "Passw0rd!",
        },
    )
    assert resp.status_code == 201, resp.text
    return cast(dict[str, Any], resp.json())


@pytest.fixture
def register(
    client: AsyncClient,
) -> Callable[[str], Awaitable[dict[str, Any]]]:
    async def _inner(
        email: str = f"user-{uuid.uuid4().hex[:6]}@example.com",
    ) -> dict[str, Any]:
        return await _register(client, email)

    return _inner
