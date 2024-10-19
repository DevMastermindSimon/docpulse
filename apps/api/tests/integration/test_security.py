"""Security integration tests: cross-org isolation, file-type rejection, API key scope."""

from __future__ import annotations

import uuid

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


async def _register_and_token(client: AsyncClient, suffix: str = "") -> tuple[str, str]:
    """Register and return (access_token, org_id)."""
    email = f"sec-{uuid.uuid4().hex[:8]}{suffix}@example.com"
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "organization_name": f"Org {suffix}",
            "name": "User",
            "email": email,
            "password": "Passw0rd!",
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    return str(data["access_token"]), str(data["user"]["organization"]["id"])


async def _create_active_schema(client: AsyncClient, token: str) -> str:
    """Create + publish a schema, return its ID."""
    resp = await client.post(
        "/api/v1/schemas",
        json={
            "name": "Test Schema",
            "field_definitions": [
                {"name": "vendor", "label": "Vendor", "type": "text", "required": True}
            ],
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201
    schema_id = resp.json()["id"]

    pub = await client.post(
        f"/api/v1/schemas/{schema_id}/publish",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert pub.status_code == 200
    return str(schema_id)


async def test_cross_org_document_access_returns_403(client: AsyncClient) -> None:
    """Org A cannot access Org B's documents."""
    token_a, _org_a = await _register_and_token(client, "a")
    token_b, _org_b = await _register_and_token(client, "b")

    schema_id_a = await _create_active_schema(client, token_a)

    # Org A creates a presigned upload
    from services.storage_service import ensure_bucket_exists

    ensure_bucket_exists()

    presign = await client.post(
        "/api/v1/documents/presign",
        json={
            "schema_id": schema_id_a,
            "files": [{"filename": "test.pdf", "content_type": "application/pdf", "size": 100}],
        },
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert presign.status_code == 201
    doc_id = presign.json()["uploads"][0]["document_id"]

    # Org B tries to access Org A's document
    resp = await client.get(
        f"/api/v1/documents/{doc_id}",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert resp.status_code == 403


async def test_unsupported_file_type_rejected(client: AsyncClient) -> None:
    """Presign should reject unsupported MIME types."""
    token, _ = await _register_and_token(client, "c")
    schema_id = await _create_active_schema(client, token)

    resp = await client.post(
        "/api/v1/documents/presign",
        json={
            "schema_id": schema_id,
            "files": [
                {
                    "filename": "test.docx",
                    "content_type": "application/vnd.openxmlformats",
                    "size": 1000,
                }
            ],
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 422  # Pydantic validation error


async def test_file_over_20mb_rejected(client: AsyncClient) -> None:
    """Files over 20MB should be rejected at presign."""
    token, _ = await _register_and_token(client, "d")
    schema_id = await _create_active_schema(client, token)

    resp = await client.post(
        "/api/v1/documents/presign",
        json={
            "schema_id": schema_id,
            "files": [
                {
                    "filename": "huge.pdf",
                    "content_type": "application/pdf",
                    "size": 21 * 1024 * 1024,
                }
            ],
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 422


async def test_operator_cannot_create_schema(client: AsyncClient) -> None:
    """Operators should get 403 when trying to create a schema."""
    # Register as admin, create operator
    token_admin, _ = await _register_and_token(client, "e")

    # Create operator in same org
    resp = await client.post(
        "/api/v1/settings/team",
        json={
            "name": "Operator",
            "email": f"op-{uuid.uuid4().hex[:6]}@example.com",
            "role": "operator",
            "password": "Passw0rd!",
        },
        headers={"Authorization": f"Bearer {token_admin}"},
    )
    assert resp.status_code == 201
    op_email = resp.json()["member"]["email"]

    # Login as operator
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": op_email, "password": "Passw0rd!"},
    )
    op_token = login.json()["access_token"]

    # Try to create schema
    resp = await client.post(
        "/api/v1/schemas",
        json={"name": "Schema", "field_definitions": [{"name": "f", "label": "F", "type": "text"}]},
        headers={"Authorization": f"Bearer {op_token}"},
    )
    assert resp.status_code == 403


async def test_schema_scoped_api_key_can_presign_only_its_schema(client: AsyncClient) -> None:
    token, _ = await _register_and_token(client, "api-key")
    allowed_schema = await _create_active_schema(client, token)
    other_schema = await _create_active_schema(client, token)
    created = await client.post(
        "/api/v1/api-keys",
        json={"name": "Import integration", "schema_id": allowed_schema},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert created.status_code == 201, created.text
    key = created.json()["key"]
    file_spec = [{"filename": "invoice.pdf", "content_type": "application/pdf", "size": 100}]

    permitted = await client.post(
        "/api/v1/documents/presign",
        json={"schema_id": allowed_schema, "files": file_spec},
        headers={"X-API-Key": key},
    )
    denied = await client.post(
        "/api/v1/documents/presign",
        json={"schema_id": other_schema, "files": file_spec},
        headers={"X-API-Key": key},
    )
    assert permitted.status_code == 201, permitted.text
    assert denied.status_code == 403

    document_id = permitted.json()["uploads"][0]["document_id"]
    visible = await client.get(f"/api/v1/documents/{document_id}", headers={"X-API-Key": key})
    assert visible.status_code == 200
