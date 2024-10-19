"""Schema-driven validation and type coercion of Claude's extracted JSON.

Currency strings → decimal.Decimal
Dates → ISO 8601 string
Arrays → validated list[dict]
"""

from __future__ import annotations

import logging
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from math import isfinite
from typing import Any

from models.schemas import FieldDefinition, FieldType, ItemFieldType

logger = logging.getLogger(__name__)

_CURRENCY_RE = re.compile(r"[\$€£¥₹,\s]")
_LEADING_ZERO_DATE = re.compile(r"^(\d{1,2})[\/\-\.](\d{1,2})[\/\-\.](\d{2,4})$")


def coerce_currency(raw: Any) -> Decimal | None:
    """Parse a currency value to Decimal.  Returns None if unparseable."""
    if raw is None:
        return None
    if isinstance(raw, bool):
        return None
    if isinstance(raw, Decimal):
        return raw
    if isinstance(raw, (int, float)):
        value = Decimal(str(raw))
        return value if value.is_finite() else None
    s = _CURRENCY_RE.sub("", str(raw))
    if not s:
        return None
    try:
        value = Decimal(s)
        return value if value.is_finite() else None
    except InvalidOperation:
        return None


def coerce_date(raw: Any) -> str | None:
    """Normalise a date to ISO 8601 (YYYY-MM-DD).  Returns None if unparseable."""
    if raw is None:
        return None
    s = str(raw).strip()
    # Already ISO
    if re.match(r"^\d{4}-\d{2}-\d{2}$", s):
        try:
            return date.fromisoformat(s).isoformat()
        except ValueError:
            return None
    # DD/MM/YYYY or MM/DD/YYYY — we default to YYYY-MM-DD with basic heuristics
    m = _LEADING_ZERO_DATE.match(s)
    if m:
        a, b, c = m.groups()
        # If c is 2-digit, assume 2000s
        if len(c) == 2:
            c = "20" + c
        a_int, _b_int = int(a), int(b)
        # If a > 12 it must be day; otherwise ambiguous — assume MM/DD
        candidate = f"{c}-{b:0>2}-{a:0>2}" if a_int > 12 else f"{c}-{a:0>2}-{b:0>2}"
        try:
            return date.fromisoformat(candidate).isoformat()
        except ValueError:
            return None
    # Try dateutil/stdlib as last resort
    try:
        import dateutil.parser as dp  # type: ignore[import-untyped]

        parsed = dp.parse(s)
        return str(parsed.date().isoformat())
    except (ValueError, OverflowError, TypeError):
        return None
    return None


def coerce_number(raw: Any) -> float | int | None:
    if raw is None:
        return None
    if isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        if isinstance(raw, float) and not isfinite(raw):
            return None
        return raw
    s = _CURRENCY_RE.sub("", str(raw))
    try:
        f = float(s)
        if not isfinite(f):
            return None
        return int(f) if f == int(f) else f
    except (ValueError, OverflowError):
        return None


def coerce_boolean(raw: Any) -> bool | None:
    if raw is None:
        return None
    if isinstance(raw, bool):
        return raw
    s = str(raw).lower().strip()
    if s in ("true", "yes", "1"):
        return True
    if s in ("false", "no", "0"):
        return False
    return None


def coerce_value(raw: Any, field_type: FieldType | ItemFieldType) -> Any:
    """Coerce a single extracted value to the correct Python type."""
    if field_type == "currency":
        v = coerce_currency(raw)
        return str(v) if v is not None else None  # JSON-safe string representation
    if field_type == "date":
        return coerce_date(raw)
    if field_type == "number":
        return coerce_number(raw)
    if field_type == "boolean":
        return coerce_boolean(raw)
    if field_type in ("text", "array"):
        return raw
    return raw


def coerce_array_item(item: Any, item_schema: dict[str, Any]) -> dict[str, Any]:
    """Coerce one array row against the item_schema field map."""
    if not isinstance(item, dict):
        return {}
    result: dict[str, Any] = {}
    for key, field_def in item_schema.items():
        raw_val = item.get(key)
        ftype: ItemFieldType = field_def.get("type", "text")
        result[key] = coerce_value(raw_val, ftype)
    return result


# ─────────────────────────────────────────────────────────────────────────────
# Main validation entry point
# ─────────────────────────────────────────────────────────────────────────────


FieldMeta = dict[str, Any]


def validate_and_coerce(
    raw_fields: dict[str, Any],
    field_definitions: list[FieldDefinition],
    confidence_threshold: float = 0.8,
) -> tuple[dict[str, Any], dict[str, FieldMeta], bool]:
    """Validate and coerce extracted fields.

    Returns:
        coerced_fields: type-coerced values
        field_metadata: per-field metadata (confidence, raw_text, low_confidence)
        requires_review: True if any required field is null or any confidence < threshold
    """
    coerced: dict[str, Any] = {}
    meta: dict[str, FieldMeta] = {}
    requires_review = False

    for fdef in field_definitions:
        fname = fdef.name
        field_entry = raw_fields.get(fname, {})

        if isinstance(field_entry, dict):
            raw_value = field_entry.get("value")
            confidence: float | None = field_entry.get("confidence")
            raw_text: str | None = field_entry.get("raw_text")
        else:
            raw_value = field_entry if field_entry != {} else None
            confidence = None
            raw_text = None

        # Coerce
        if fdef.type == "array":
            if isinstance(raw_value, list) and fdef.item_schema:
                coerced_list = [
                    coerce_array_item(
                        item, {k: v.model_dump() for k, v in fdef.item_schema.items()}
                    )
                    for item in raw_value
                ]
                coerced[fname] = coerced_list
            else:
                coerced[fname] = raw_value
        else:
            coerced[fname] = coerce_value(raw_value, fdef.type)

        # Confidence flags
        low_conf = False
        if confidence is not None and confidence < confidence_threshold:
            low_conf = True
            requires_review = True

        if fdef.required and coerced[fname] is None:
            requires_review = True

        meta[fname] = {
            "confidence": confidence,
            "raw_text": raw_text,
            "low_confidence": low_conf,
            "error": None,
        }

    return coerced, meta, requires_review
