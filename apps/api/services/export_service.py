"""CSV and JSON export generation."""

from __future__ import annotations

import csv
import io
import json
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.database import Document, DocumentExtraction, ExtractionSchema
from models.schemas import FieldDefinition


def _json_default(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, uuid.UUID):
        return str(obj)
    raise TypeError(f"Not serializable: {type(obj)}")


def _effective_fields(ext: DocumentExtraction) -> dict[str, Any]:
    """Export the values a reviewer sees, including saved human corrections."""
    values = dict(ext.extracted_fields or {})
    for name, correction in (ext.human_corrections or {}).items():
        if isinstance(correction, dict) and "corrected" in correction:
            values[name] = correction["corrected"]
    return values


async def export_documents(
    session: AsyncSession,
    *,
    org_id: uuid.UUID,
    document_ids: list[uuid.UUID],
    fmt: str = "csv",
    include_metadata: bool = True,
    include_confidence: bool = False,
    line_items_mode: str = "json",
    fields: list[str] | None = None,
) -> tuple[bytes, str, str]:
    """Return (content_bytes, media_type, filename)."""

    # Load documents
    result = await session.execute(
        select(Document)
        .where(
            Document.id.in_(document_ids),
            Document.organization_id == org_id,
        )
        .order_by(Document.created_at)
    )
    docs = list(result.scalars())

    if not docs:
        if fmt == "json":
            return b"[]", "application/json", "export.json"
        return b"", "text/csv", "export.csv"

    # Load all extractions in one query
    ext_result = await session.execute(
        select(DocumentExtraction).where(DocumentExtraction.document_id.in_([d.id for d in docs]))
    )
    exts_by_doc: dict[uuid.UUID, DocumentExtraction] = {
        e.document_id: e for e in ext_result.scalars()
    }

    # Determine schema fields (use first document's schema)
    schema = await session.get(ExtractionSchema, docs[0].schema_id)
    all_field_defs: list[FieldDefinition] = []
    if schema:
        all_field_defs = [FieldDefinition.model_validate(f) for f in schema.field_definitions]

    active_field_defs = (
        [f for f in all_field_defs if f.name in fields] if fields else all_field_defs
    )
    array_fields = {f.name for f in active_field_defs if f.type == "array"}

    if fmt == "json":
        return _as_json(docs, exts_by_doc, active_field_defs, include_metadata, include_confidence)
    return _as_csv(
        docs,
        exts_by_doc,
        active_field_defs,
        array_fields,
        include_metadata,
        include_confidence,
        line_items_mode,
    )


def _as_json(
    docs: list[Document],
    exts: dict[uuid.UUID, DocumentExtraction],
    field_defs: list[FieldDefinition],
    include_metadata: bool,
    include_confidence: bool,
) -> tuple[bytes, str, str]:
    rows = []
    for doc in docs:
        ext = exts.get(doc.id)
        row: dict[str, Any] = {}
        if include_metadata:
            row["document_id"] = str(doc.id)
            row["filename"] = doc.filename
            row["status"] = doc.status.value
        if ext:
            values = _effective_fields(ext)
            for fdef in field_defs:
                row[fdef.name] = values.get(fdef.name)
            if include_confidence and ext.field_metadata:
                row["_confidence"] = {k: v.get("confidence") for k, v in ext.field_metadata.items()}
        rows.append(row)
    content = json.dumps(rows, default=_json_default, indent=2).encode("utf-8")
    return content, "application/json", "docpulse-export.json"


def _as_csv(
    docs: list[Document],
    exts: dict[uuid.UUID, DocumentExtraction],
    field_defs: list[FieldDefinition],
    array_fields: set[str],
    include_metadata: bool,
    include_confidence: bool,
    line_items_mode: str,
) -> tuple[bytes, str, str]:
    buf = io.StringIO()

    if line_items_mode == "rows" and array_fields:
        # Flatten: one row per line item
        scalar_fields = [f for f in field_defs if f.name not in array_fields]
        array_field = next(iter(array_fields))  # first array field
        array_def = next((f for f in field_defs if f.name == array_field), None)

        # Build column list
        meta_cols: list[str] = ["document_id", "filename", "status"] if include_metadata else []
        scalar_cols = [f.name for f in scalar_fields]
        item_cols: list[str] = []
        if array_def and array_def.item_schema:
            item_cols = list(array_def.item_schema.keys())

        header = meta_cols + scalar_cols + item_cols
        writer = csv.writer(buf)
        writer.writerow(header)

        for doc in docs:
            ext = exts.get(doc.id)
            values = _effective_fields(ext) if ext else {}
            meta_vals: list[Any] = (
                [str(doc.id), doc.filename, doc.status.value] if include_metadata else []
            )
            scalar_vals = (
                [values.get(f.name) for f in scalar_fields] if ext else [""] * len(scalar_fields)
            )
            items: list[Any] = values.get(array_field) or []

            if not items:
                writer.writerow(meta_vals + scalar_vals + [""] * len(item_cols))
            else:
                for item in items:
                    item_vals = [item.get(c) for c in item_cols]
                    writer.writerow(meta_vals + scalar_vals + item_vals)
    else:
        # Standard: one row per document, arrays as JSON strings
        meta_cols = (
            ["document_id", "filename", "status", "overall_confidence"] if include_metadata else []
        )
        field_cols = [f.name for f in field_defs]
        conf_cols = [f"{f.name}_confidence" for f in field_defs] if include_confidence else []
        header = meta_cols + field_cols + conf_cols
        writer = csv.writer(buf)
        writer.writerow(header)

        for doc in docs:
            ext = exts.get(doc.id)
            values = _effective_fields(ext) if ext else {}
            meta_vals = (
                [
                    str(doc.id),
                    doc.filename,
                    doc.status.value,
                    float(doc.overall_confidence) if doc.overall_confidence else "",
                ]
                if include_metadata
                else []
            )
            field_vals: list[Any] = []
            conf_vals: list[Any] = []
            for fdef in field_defs:
                val = values.get(fdef.name)
                if isinstance(val, list):
                    val = json.dumps(val, default=_json_default)
                elif isinstance(val, Decimal):
                    val = str(val)
                field_vals.append(val)
                if include_confidence and ext and ext.field_metadata:
                    c = ext.field_metadata.get(fdef.name, {})
                    conf_vals.append(c.get("confidence") if isinstance(c, dict) else "")
            writer.writerow(meta_vals + field_vals + conf_vals)

    content = buf.getvalue().encode("utf-8-sig")  # UTF-8 BOM for Excel compatibility
    return content, "text/csv; charset=utf-8-sig", "docpulse-export.csv"
