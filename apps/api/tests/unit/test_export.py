"""Unit tests for export_service: CSV column correctness."""

from __future__ import annotations

import csv
import io
import uuid
from decimal import Decimal
from typing import Any, cast
from unittest.mock import MagicMock

from models.database import Document, DocumentExtraction


def _make_mock_document(
    doc_id: uuid.UUID,
    schema_id: uuid.UUID,
    filename: str = "test.pdf",
    status: str = "extracted",
    confidence: float = 0.95,
) -> Document:
    doc = MagicMock()
    doc.id = doc_id
    doc.schema_id = schema_id
    doc.filename = filename
    doc.status.value = status
    doc.overall_confidence = Decimal(str(confidence))
    doc.created_at = None
    return cast(Document, doc)


def _make_mock_extraction(doc_id: uuid.UUID, fields: dict[str, Any]) -> DocumentExtraction:
    ext = MagicMock()
    ext.document_id = doc_id
    ext.extracted_fields = fields
    ext.field_metadata = {k: {"confidence": 0.95} for k in fields}
    ext.human_corrections = None
    return cast(DocumentExtraction, ext)


def test_csv_columns_match_schema_fields() -> None:
    """CSV should have a column per schema field."""
    from models.schemas import FieldDefinition
    from services.export_service import _as_csv

    doc_id = uuid.uuid4()
    schema_id = uuid.uuid4()
    field_defs = [
        FieldDefinition(id="1", name="vendor_name", label="Vendor Name", type="text"),
        FieldDefinition(id="2", name="total_amount", label="Total Amount", type="currency"),
        FieldDefinition(id="3", name="invoice_date", label="Invoice Date", type="date"),
    ]
    docs = [_make_mock_document(doc_id, schema_id)]
    exts = {
        doc_id: _make_mock_extraction(
            doc_id,
            {"vendor_name": "Acme Corp", "total_amount": "1234.56", "invoice_date": "2025-11-01"},
        )
    }

    content, media_type, _filename = _as_csv(docs, exts, field_defs, set(), True, False, "json")

    assert media_type.startswith("text/csv")
    reader = csv.reader(io.StringIO(content.decode("utf-8-sig")))
    header = next(reader)
    rows = list(reader)

    assert "vendor_name" in header
    assert "total_amount" in header
    assert "invoice_date" in header
    assert len(rows) == 1
    # Find column indices
    vi = header.index("vendor_name")
    assert rows[0][vi] == "Acme Corp"


def test_csv_line_items_json_mode() -> None:
    """Array fields should be JSON-serialized in 'json' mode."""
    from models.schemas import FieldDefinition
    from services.export_service import _as_csv

    doc_id = uuid.uuid4()
    schema_id = uuid.uuid4()
    field_defs = [
        FieldDefinition(id="1", name="vendor_name", label="Vendor", type="text"),
        FieldDefinition(
            id="2",
            name="line_items",
            label="Line Items",
            type="array",
            item_schema={
                "description": {"type": "text", "required": True},
                "amount": {"type": "currency", "required": True},
            },
        ),
    ]
    docs = [_make_mock_document(doc_id, schema_id)]
    exts = {
        doc_id: _make_mock_extraction(
            doc_id,
            {"vendor_name": "Acme", "line_items": [{"description": "Service", "amount": "100.00"}]},
        )
    }

    content, _, _ = _as_csv(docs, exts, field_defs, {"line_items"}, False, False, "json")
    reader = csv.reader(io.StringIO(content.decode("utf-8-sig")))
    header = next(reader)
    row = next(reader)
    li_idx = header.index("line_items")
    # Should be a JSON string
    assert "[" in row[li_idx]


def test_csv_include_confidence() -> None:
    """Confidence columns should appear when include_confidence=True."""
    from models.schemas import FieldDefinition
    from services.export_service import _as_csv

    doc_id = uuid.uuid4()
    schema_id = uuid.uuid4()
    field_defs = [
        FieldDefinition(id="1", name="vendor_name", label="Vendor", type="text"),
    ]
    docs = [_make_mock_document(doc_id, schema_id)]
    ext = _make_mock_extraction(doc_id, {"vendor_name": "Acme"})
    ext.field_metadata = {"vendor_name": {"confidence": 0.97}}

    content, _, _ = _as_csv(docs, {doc_id: ext}, field_defs, set(), False, True, "json")
    reader = csv.reader(io.StringIO(content.decode("utf-8-sig")))
    header = next(reader)
    assert "vendor_name_confidence" in header


def test_csv_and_json_export_use_human_corrections() -> None:
    from models.schemas import FieldDefinition
    from services.export_service import _as_csv, _as_json

    doc_id = uuid.uuid4()
    docs = [_make_mock_document(doc_id, uuid.uuid4())]
    ext = _make_mock_extraction(doc_id, {"vendor_name": "Original Vendor"})
    ext.human_corrections = {
        "vendor_name": {"original": "Original Vendor", "corrected": "Corrected Vendor"}
    }
    defs = [FieldDefinition(id="1", name="vendor_name", label="Vendor", type="text")]

    csv_content, _, _ = _as_csv(docs, {doc_id: ext}, defs, set(), False, False, "json")
    json_content, _, _ = _as_json(docs, {doc_id: ext}, defs, False, False)

    assert "Corrected Vendor" in csv_content.decode("utf-8-sig")
    assert "Original Vendor" not in csv_content.decode("utf-8-sig")
    assert "Corrected Vendor" in json_content.decode()
