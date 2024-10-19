#!/usr/bin/env python3
"""Seed DocPulse demo data.

Creates:
  - Organization "DocPulse Demo"
  - Admin user:    admin@docpulse.dev    / Demo1234!
  - Operator user: operator@docpulse.dev / Demo1234!
  - 3 extraction schemas (Vendor Invoice, Employment Contract, Expense Receipt)
  - 30 documents with pre-baked extraction results (no Claude calls)
  - Synthetic PDFs uploaded to MinIO

Run from the repo root:
    python scripts/seed.py
Or from apps/api:
    python ../../scripts/seed.py
"""

from __future__ import annotations

import asyncio
import sys
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from random import Random

# Resolve paths so we can import from apps/api
SCRIPT_DIR = Path(__file__).parent
REPO_ROOT = SCRIPT_DIR.parent
API_DIR = REPO_ROOT / "apps" / "api"
sys.path.insert(0, str(API_DIR))

rng = Random(2025)  # noqa: S311 - deterministic demo data, not security-sensitive


# ─────────────────────────────────────────────────────────────────────────────
# Schema definitions
# ─────────────────────────────────────────────────────────────────────────────

VENDOR_INVOICE_FIELDS = [
    {
        "id": str(uuid.uuid4()),
        "name": "vendor_name",
        "label": "Vendor Name",
        "type": "text",
        "required": True,
        "description": "The company or person who issued this invoice",
    },
    {
        "id": str(uuid.uuid4()),
        "name": "invoice_number",
        "label": "Invoice Number",
        "type": "text",
        "required": True,
        "description": "Unique invoice identifier",
    },
    {
        "id": str(uuid.uuid4()),
        "name": "invoice_date",
        "label": "Invoice Date",
        "type": "date",
        "required": True,
        "description": "Date the invoice was issued",
    },
    {
        "id": str(uuid.uuid4()),
        "name": "due_date",
        "label": "Due Date",
        "type": "date",
        "required": False,
        "description": "Payment due date",
    },
    {
        "id": str(uuid.uuid4()),
        "name": "subtotal",
        "label": "Subtotal",
        "type": "currency",
        "required": True,
        "description": "Pre-tax total",
    },
    {
        "id": str(uuid.uuid4()),
        "name": "tax_amount",
        "label": "Tax Amount",
        "type": "currency",
        "required": False,
        "description": "Tax applied",
    },
    {
        "id": str(uuid.uuid4()),
        "name": "total_amount",
        "label": "Total Amount",
        "type": "currency",
        "required": True,
        "description": "Final total including tax",
    },
    {
        "id": str(uuid.uuid4()),
        "name": "line_items",
        "label": "Line Items",
        "type": "array",
        "required": False,
        "description": "Individual line items",
        "item_schema": {
            "description": {"type": "text", "required": True},
            "quantity": {"type": "number", "required": True},
            "unit_price": {"type": "currency", "required": True},
            "amount": {"type": "currency", "required": True},
        },
    },
]

CONTRACT_FIELDS = [
    {
        "id": str(uuid.uuid4()),
        "name": "service_provider",
        "label": "Service Provider",
        "type": "text",
        "required": True,
    },
    {
        "id": str(uuid.uuid4()),
        "name": "client",
        "label": "Client",
        "type": "text",
        "required": True,
    },
    {
        "id": str(uuid.uuid4()),
        "name": "effective_date",
        "label": "Effective Date",
        "type": "date",
        "required": True,
    },
    {
        "id": str(uuid.uuid4()),
        "name": "end_date",
        "label": "End Date",
        "type": "date",
        "required": False,
    },
    {
        "id": str(uuid.uuid4()),
        "name": "contract_value",
        "label": "Contract Value",
        "type": "currency",
        "required": True,
    },
    {
        "id": str(uuid.uuid4()),
        "name": "payment_terms",
        "label": "Payment Terms",
        "type": "text",
        "required": False,
    },
    {
        "id": str(uuid.uuid4()),
        "name": "governing_law",
        "label": "Governing Law",
        "type": "text",
        "required": False,
    },
    {
        "id": str(uuid.uuid4()),
        "name": "signed_by_provider",
        "label": "Signed by Provider",
        "type": "boolean",
        "required": False,
    },
]

RECEIPT_FIELDS = [
    {
        "id": str(uuid.uuid4()),
        "name": "vendor",
        "label": "Vendor",
        "type": "text",
        "required": True,
    },
    {
        "id": str(uuid.uuid4()),
        "name": "amount",
        "label": "Amount",
        "type": "currency",
        "required": True,
    },
    {
        "id": str(uuid.uuid4()),
        "name": "category",
        "label": "Category",
        "type": "text",
        "required": False,
    },
    {"id": str(uuid.uuid4()), "name": "date", "label": "Date", "type": "date", "required": True},
    {
        "id": str(uuid.uuid4()),
        "name": "receipt_number",
        "label": "Receipt Number",
        "type": "text",
        "required": False,
    },
]


# ─────────────────────────────────────────────────────────────────────────────
# Fake extraction helpers
# ─────────────────────────────────────────────────────────────────────────────


def _fake_invoice_extraction(
    doc_meta: dict[str, object], status_hint: str
) -> tuple[dict, dict, bool]:
    """Return (extracted_fields, field_metadata, requires_review)."""
    base_conf = 0.95
    if status_hint == "review_required":
        base_conf = 0.55  # low confidence triggers review
    elif status_hint == "failed":
        return {}, {}, False

    line_items = doc_meta.get("line_items", [])
    extracted: dict = {
        "vendor_name": doc_meta["vendor_name"],
        "invoice_number": doc_meta["invoice_number"],
        "invoice_date": doc_meta["invoice_date"],
        "due_date": doc_meta.get("due_date"),
        "subtotal": str(doc_meta["subtotal"]),
        "tax_amount": str(doc_meta.get("tax_amount", "0.00")),
        "total_amount": str(doc_meta["total_amount"]) if status_hint != "review_required" else None,
        "line_items": [
            {k: str(v) if isinstance(v, Decimal) else v for k, v in item.items()}
            for item in (line_items or [])
        ],
    }
    threshold = 0.8
    meta: dict = {}
    requires_review = False
    for fname, fval in extracted.items():
        if fname == "total_amount" and status_hint == "review_required":
            conf = 0.0
            low = True
            requires_review = True
        elif fname == "invoice_date" and status_hint == "review_required":
            conf = 0.62
            low = True
            requires_review = True
        else:
            conf = base_conf + rng.uniform(-0.02, 0.02)
            conf = round(max(0.0, min(1.0, conf)), 3)
            low = conf < threshold

        if low:
            requires_review = True
        meta[fname] = {
            "confidence": conf,
            "raw_text": str(fval)[:80] if fval else None,
            "low_confidence": low,
        }

    return extracted, meta, requires_review


def _fake_contract_extraction(
    doc_meta: dict[str, object], status_hint: str
) -> tuple[dict, dict, bool]:
    if status_hint == "failed":
        return {}, {}, False
    base_conf = 0.93 if status_hint != "review_required" else 0.6
    extracted: dict = {
        "service_provider": doc_meta["service_provider"],
        "client": doc_meta["client"],
        "effective_date": doc_meta["effective_date"],
        "end_date": doc_meta.get("end_date"),
        "contract_value": str(doc_meta["contract_value"]),
        "payment_terms": "Monthly installments",
        "governing_law": "State of New York",
        "signed_by_provider": True,
    }
    threshold = 0.8
    meta: dict = {}
    requires_review = False
    for fname, fval in extracted.items():
        if fname == "contract_value" and status_hint == "review_required":
            conf = 0.55
            low = True
            requires_review = True
        else:
            conf = round(base_conf + rng.uniform(-0.03, 0.03), 3)
            conf = max(0.0, min(1.0, conf))
            low = conf < threshold
        if low:
            requires_review = True
        meta[fname] = {
            "confidence": conf,
            "raw_text": str(fval)[:80] if fval else None,
            "low_confidence": low,
        }
    return extracted, meta, requires_review


def _fake_receipt_extraction(doc_meta: dict[str, object]) -> tuple[dict, dict, bool]:
    extracted: dict = {
        "vendor": doc_meta["vendor"],
        "amount": str(doc_meta["amount"]),
        "category": doc_meta["category"],
        "date": doc_meta["date"],
        "receipt_number": f"RCP-{rng.randint(10000, 99999)}",
    }
    meta: dict = {}
    for fname, fval in extracted.items():
        conf = round(0.92 + rng.uniform(-0.03, 0.03), 3)
        meta[fname] = {"confidence": conf, "raw_text": str(fval)[:80], "low_confidence": False}
    return extracted, meta, False


# ─────────────────────────────────────────────────────────────────────────────
# Main seed logic
# ─────────────────────────────────────────────────────────────────────────────


async def seed() -> None:
    from core.security import hash_password
    from models.database import (
        Document,
        DocumentExtraction,
        DocumentStatus,
        ExtractionSchema,
        Organization,
        SchemaStatus,
        User,
        UserRole,
        UserStatus,
        create_engine,
        make_session_factory,
    )
    from services.storage_service import ensure_bucket_exists

    ensure_bucket_exists()

    engine = create_engine()
    session_factory = make_session_factory(engine)

    # Import synthetic doc generators
    try:
        from devtools.synthetic_docs import generate_contract, generate_invoice, generate_receipt
    except Exception as e:
        print(f"Warning: could not import synthetic_docs: {e}")

        def generate_invoice(i: int) -> tuple[bytes, dict]:  # type: ignore[misc]
            return b"%PDF-1.4 fake", {}

        def generate_contract(i: int) -> tuple[bytes, dict]:  # type: ignore[misc]
            return b"%PDF-1.4 fake", {}

        def generate_receipt(i: int) -> tuple[bytes, dict]:  # type: ignore[misc]
            return b"%PDF-1.4 fake", {}

    import boto3
    from botocore.config import Config

    from core.config import get_settings

    settings = get_settings()

    s3 = boto3.client(
        "s3",
        region_name=settings.aws_region,
        aws_access_key_id=settings.aws_access_key_id,
        aws_secret_access_key=settings.aws_secret_access_key,
        endpoint_url=settings.s3_endpoint_url,
        config=Config(signature_version="s3v4"),
    )

    async with session_factory() as session:
        from sqlalchemy import select

        # Check if already seeded
        existing_org = await session.execute(
            select(Organization).where(Organization.slug == "docpulse-demo")
        )
        if existing_org.scalars().first():
            print("Demo data already exists. Skipping seed.")
            await engine.dispose()
            return

        # Organization
        org = Organization(name="DocPulse Demo", slug="docpulse-demo")
        session.add(org)
        await session.flush()
        print(f"Created org: {org.id}")

        # Users
        admin = User(
            email="admin@docpulse.dev",
            password_hash=hash_password("Demo1234!"),
            name="Admin User",
            organization_id=org.id,
            role=UserRole.ADMIN,
            email_verified=True,
            status=UserStatus.ACTIVE,
        )
        operator = User(
            email="operator@docpulse.dev",
            password_hash=hash_password("Demo1234!"),
            name="Operator User",
            organization_id=org.id,
            role=UserRole.OPERATOR,
            email_verified=True,
            status=UserStatus.ACTIVE,
        )
        session.add(admin)
        session.add(operator)
        await session.flush()
        print(f"Created users: {admin.email}, {operator.email}")

        # Schemas
        invoice_schema = ExtractionSchema(
            organization_id=org.id,
            name="Vendor Invoice",
            description="Extract key fields from vendor invoices",
            extraction_hints=(
                "Currency is USD unless otherwise stated. Line items appear in a table."
            ),
            status=SchemaStatus.ACTIVE,
            field_definitions=VENDOR_INVOICE_FIELDS,
            max_pages=5,
            render_dpi=150,
            created_by=admin.id,
        )
        contract_schema = ExtractionSchema(
            organization_id=org.id,
            name="Employment Contract",
            description="Extract key terms from service agreements",
            extraction_hints="Look for party names, dates, and contract value in the document.",
            status=SchemaStatus.ACTIVE,
            field_definitions=CONTRACT_FIELDS,
            max_pages=10,
            render_dpi=150,
            created_by=admin.id,
        )
        receipt_schema = ExtractionSchema(
            organization_id=org.id,
            name="Expense Receipt",
            description="Extract fields from expense receipts",
            extraction_hints="Amount may appear as total, grand total, or amount due.",
            status=SchemaStatus.ACTIVE,
            field_definitions=RECEIPT_FIELDS,
            max_pages=2,
            render_dpi=150,
            created_by=admin.id,
        )
        session.add(invoice_schema)
        session.add(contract_schema)
        session.add(receipt_schema)
        await session.flush()
        print(f"Created schemas: {invoice_schema.id}, {contract_schema.id}, {receipt_schema.id}")

        # Documents: 15 invoices, 10 contracts, 5 receipts
        # Status distribution: 12 extracted, 2 review_required, 1 failed (invoices)
        #                       8 extracted, 2 review_required (contracts)
        #                       5 extracted (receipts)
        doc_specs = []

        # Invoices
        for i in range(15):
            if i < 12:
                hint = "extracted"
            elif i < 14:
                hint = "review_required"
            else:
                hint = "failed"
            doc_specs.append(("invoice", i, invoice_schema.id, hint))

        # Contracts
        for i in range(10):
            hint = "review_required" if i >= 8 else "extracted"
            doc_specs.append(("contract", i, contract_schema.id, hint))

        # Receipts
        for i in range(5):
            doc_specs.append(("receipt", i, receipt_schema.id, "extracted"))

        for dtype, idx, schema_id, status_hint in doc_specs:
            if dtype == "invoice":
                pdf_bytes, doc_meta = generate_invoice(idx)
                filename = f"invoice-{idx + 1:03d}.pdf"
            elif dtype == "contract":
                pdf_bytes, doc_meta = generate_contract(idx)
                filename = f"contract-{idx + 1:03d}.pdf"
            else:
                pdf_bytes, doc_meta = generate_receipt(idx)
                filename = f"receipt-{idx + 1:03d}.pdf"

            doc_id = uuid.uuid4()
            s3_key = f"{org.id}/{schema_id}/{doc_id}/{filename}"

            # Upload to MinIO
            s3.put_object(
                Bucket=settings.s3_bucket,
                Key=s3_key,
                Body=pdf_bytes,
                ContentType="application/pdf",
            )

            # Determine final DB status
            if status_hint == "failed":
                db_status = DocumentStatus.FAILED
            elif status_hint == "review_required":
                db_status = DocumentStatus.REVIEW_REQUIRED
            else:
                db_status = DocumentStatus.EXTRACTED

            created_at = datetime.now(UTC) - timedelta(days=rng.randint(1, 30))
            processing_started = created_at + timedelta(seconds=rng.randint(2, 10))
            processing_completed = processing_started + timedelta(seconds=rng.randint(5, 45))

            doc = Document(
                id=doc_id,
                organization_id=org.id,
                schema_id=schema_id,
                filename=filename,
                file_size=len(pdf_bytes),
                mime_type="application/pdf",
                page_count=1,
                s3_key=s3_key,
                status=db_status,
                overall_confidence=Decimal(str(round(rng.uniform(0.78, 0.97), 3)))
                if status_hint != "failed"
                else None,
                uploaded_by=operator.id,
                error_message="Claude API timeout" if status_hint == "failed" else None,
                processing_started_at=processing_started,
                processing_completed_at=processing_completed if status_hint != "failed" else None,
                created_at=created_at,
                updated_at=processing_completed,
            )
            session.add(doc)
            await session.flush()

            # Create extraction record for non-failed docs
            if status_hint != "failed":
                if dtype == "invoice":
                    extracted, meta, req_review = _fake_invoice_extraction(doc_meta, status_hint)
                elif dtype == "contract":
                    extracted, meta, req_review = _fake_contract_extraction(doc_meta, status_hint)
                else:
                    extracted, meta, req_review = _fake_receipt_extraction(doc_meta)

                ext = DocumentExtraction(
                    document_id=doc_id,
                    raw_response={
                        "extracted_fields": {
                            k: {
                                "value": v,
                                "confidence": meta.get(k, {}).get("confidence", 0.9),
                                "raw_text": str(v)[:80] if v else None,
                            }
                            for k, v in extracted.items()
                        },
                        "overall_confidence": float(doc.overall_confidence or 0),
                        "notes": f"Mock extraction — {dtype} document",
                    },
                    extracted_fields=extracted,
                    field_metadata=meta,
                    requires_review=req_review,
                    model="mock",
                    input_tokens=rng.randint(400, 800),
                    output_tokens=rng.randint(80, 200),
                )
                session.add(ext)

        await session.commit()
        print(f"Created {len(doc_specs)} documents with extractions")
        print("\nSeed complete!")
        print("  Admin:    admin@docpulse.dev    / Demo1234!")
        print("  Operator: operator@docpulse.dev / Demo1234!")

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(seed())
