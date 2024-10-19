"""Integration tests: auth register, login, RBAC."""

from __future__ import annotations

import uuid

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


async def test_register_and_login(client: AsyncClient) -> None:
    email = f"int-{uuid.uuid4().hex[:8]}@example.com"
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "organization_name": "Acme Test Co",
            "name": "Alice",
            "email": email,
            "password": "Passw0rd!",
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["user"]["email"] == email
    assert data["user"]["role"] == "admin"
    assert "access_token" in data

    # Login
    resp2 = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "Passw0rd!"},
    )
    assert resp2.status_code == 200
    assert resp2.json()["user"]["email"] == email


async def test_login_wrong_password(client: AsyncClient) -> None:
    email = f"int-{uuid.uuid4().hex[:8]}@example.com"
    await client.post(
        "/api/v1/auth/register",
        json={"organization_name": "Org", "name": "Bob", "email": email, "password": "Passw0rd!"},
    )
    resp = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "wrongpassword"},
    )
    assert resp.status_code == 401


async def test_me_requires_auth(client: AsyncClient) -> None:
    resp = await client.get("/api/v1/auth/me")
    assert resp.status_code == 401


async def test_me_with_token(client: AsyncClient) -> None:
    email = f"int-{uuid.uuid4().hex[:8]}@example.com"
    login = await client.post(
        "/api/v1/auth/register",
        json={
            "organization_name": "Org",
            "name": "Charlie",
            "email": email,
            "password": "Passw0rd!",
        },
    )
    token = login.json()["access_token"]
    resp = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    assert resp.json()["email"] == email


async def test_logout_revokes_refresh_token(client: AsyncClient) -> None:
    email = f"int-{uuid.uuid4().hex[:8]}@example.com"
    registered = await client.post(
        "/api/v1/auth/register",
        json={
            "organization_name": "Org",
            "name": "Logout Test",
            "email": email,
            "password": "Passw0rd!",
        },
    )
    assert registered.status_code == 201
    refresh_token = client.cookies.get("refresh_token")
    assert refresh_token
    logged_out = await client.post("/api/v1/auth/logout")
    assert logged_out.status_code == 200
    assert (
        await client.post("/api/v1/auth/refresh", cookies={"refresh_token": refresh_token})
    ).status_code == 401
