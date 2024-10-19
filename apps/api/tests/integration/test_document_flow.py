"""The real database and object store support the full document lifecycle."""

from __future__ import annotations

import asyncio
import io
import uuid

import httpx
import pytest
from httpx import AsyncClient
from PIL import Image

from services.extraction_service import run_extraction
from workers.extraction_worker import extract_document

pytestmark = pytest.mark.asyncio


async def test_upload_extract_review_export(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    email = f"flow-{uuid.uuid4().hex[:8]}@example.com"
    registered = await client.post(
        "/api/v1/auth/register",
        json={
            "organization_name": "Flow Test",
            "name": "Reviewer",
            "email": email,
            "password": "Passw0rd!",
        },
    )
    assert registered.status_code == 201
    headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}

    created = await client.post(
        "/api/v1/schemas",
        json={
            "name": "Flow Schema",
            "field_definitions": [
                {"name": "vendor", "label": "Vendor", "type": "text", "required": True}
            ],
        },
        headers=headers,
    )
    assert created.status_code == 201
    schema_id = created.json()["id"]
    assert (
        await client.post(f"/api/v1/schemas/{schema_id}/publish", headers=headers)
    ).status_code == 200

    image = io.BytesIO()
    Image.new("RGB", (16, 16), "white").save(image, format="PNG")
    payload = image.getvalue()
    presigned = await client.post(
        "/api/v1/documents/presign",
        json={
            "schema_id": schema_id,
            "files": [{"filename": "flow.png", "content_type": "image/png", "size": len(payload)}],
        },
        headers=headers,
    )
    assert presigned.status_code == 201, presigned.text
    upload = presigned.json()["uploads"][0]
    async with httpx.AsyncClient() as storage_client:
        put = await storage_client.put(
            upload["upload_url"], content=payload, headers=upload["headers"]
        )
    assert put.status_code == 200

    queued: list[str] = []
    monkeypatch.setattr(extract_document, "delay", queued.append)
    confirmed = await client.post(
        "/api/v1/documents/confirm",
        json={"upload_tokens": [upload["upload_token"]]},
        headers=headers,
    )
    assert confirmed.status_code == 200, confirmed.text
    doc_id = upload["document_id"]
    assert queued == [doc_id]

    await asyncio.to_thread(run_extraction, doc_id)
    document = await client.get(f"/api/v1/documents/{doc_id}", headers=headers)
    assert document.status_code == 200
    assert document.json()["status"] in ("extracted", "review_required")

    corrected = await client.patch(
        f"/api/v1/documents/{doc_id}/extraction",
        json={"corrections": {"vendor": "Verified Vendor"}},
        headers=headers,
    )
    assert corrected.status_code == 200, corrected.text
    assert corrected.json()["human_corrections"]["vendor"]["corrected"] == "Verified Vendor"
    reviewed = await client.post(f"/api/v1/documents/{doc_id}/review", headers=headers)
    assert reviewed.status_code == 200

    exported = await client.post(
        "/api/v1/export",
        json={"document_ids": [doc_id], "format": "csv"},
        headers=headers,
    )
    assert exported.status_code == 200
    assert "Verified Vendor" in exported.text
