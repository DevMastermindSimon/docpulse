"""Unit tests for validation_service: coercion, confidence flagging, review routing."""

from __future__ import annotations

from decimal import Decimal

from models.schemas import FieldDefinition
from services.validation_service import (
    coerce_boolean,
    coerce_currency,
    coerce_date,
    coerce_number,
    validate_and_coerce,
)

# ─── Currency coercion ────────────────────────────────────────────────────────


def test_currency_dollar_string() -> None:
    assert coerce_currency("$1,234.56") == Decimal("1234.56")


def test_currency_plain_float() -> None:
    assert coerce_currency(1234.56) == Decimal("1234.56")


def test_currency_int() -> None:
    assert coerce_currency(1000) == Decimal("1000")


def test_currency_euro() -> None:
    assert coerce_currency("€ 9,999.99") == Decimal("9999.99")


def test_currency_none() -> None:
    assert coerce_currency(None) is None


def test_currency_unparseable() -> None:
    assert coerce_currency("N/A") is None


def test_currency_non_finite_and_boolean_rejected() -> None:
    assert coerce_currency("NaN") is None
    assert coerce_currency(float("inf")) is None
    assert coerce_currency(True) is None


# ─── Date coercion ────────────────────────────────────────────────────────────


def test_date_iso() -> None:
    assert coerce_date("2025-11-01") == "2025-11-01"


def test_date_us_format() -> None:
    result = coerce_date("11/01/2025")
    assert result is not None
    assert "2025" in result


def test_date_two_digit_year() -> None:
    result = coerce_date("01/15/25")
    assert result is not None
    assert "2025" in result


def test_date_none() -> None:
    assert coerce_date(None) is None


def test_date_invalid_calendar_date_rejected() -> None:
    assert coerce_date("2025-02-30") is None
    assert coerce_date("13/40/2025") is None


# ─── Number coercion ─────────────────────────────────────────────────────────


def test_number_int() -> None:
    assert coerce_number(42) == 42


def test_number_float() -> None:
    v = coerce_number(3.14)
    assert abs(v - 3.14) < 0.001  # type: ignore[operator]


def test_number_string() -> None:
    assert coerce_number("100") == 100


def test_number_none() -> None:
    assert coerce_number(None) is None


def test_number_non_finite_and_boolean_rejected() -> None:
    assert coerce_number(float("inf")) is None
    assert coerce_number("NaN") is None
    assert coerce_number(True) is None


# ─── Boolean coercion ─────────────────────────────────────────────────────────


def test_boolean_true_variants() -> None:
    for val in [True, "true", "yes", "1"]:
        assert coerce_boolean(val) is True


def test_boolean_false_variants() -> None:
    for val in [False, "false", "no", "0"]:
        assert coerce_boolean(val) is False


def test_boolean_none() -> None:
    assert coerce_boolean(None) is None


# ─── validate_and_coerce ──────────────────────────────────────────────────────


def _make_field(name: str, ftype: str, required: bool = True) -> FieldDefinition:
    return FieldDefinition.model_validate(
        {
            "id": "x",
            "name": name,
            "label": name.replace("_", " ").title(),
            "type": ftype,
            "required": required,
        }
    )


def test_validate_high_confidence_no_review() -> None:
    fields = [_make_field("vendor_name", "text"), _make_field("total_amount", "currency")]
    raw = {
        "vendor_name": {"value": "Acme Corp", "confidence": 0.98, "raw_text": "Acme Corp"},
        "total_amount": {"value": "1234.56", "confidence": 0.95, "raw_text": "$1,234.56"},
    }
    coerced, _meta, requires_review = validate_and_coerce(raw, fields, confidence_threshold=0.8)
    assert coerced["vendor_name"] == "Acme Corp"
    assert not requires_review


def test_validate_low_confidence_triggers_review() -> None:
    fields = [_make_field("invoice_date", "date")]
    raw = {"invoice_date": {"value": "2025-11-01", "confidence": 0.62, "raw_text": "Nov 1, 2025"}}
    _, meta, requires_review = validate_and_coerce(raw, fields, confidence_threshold=0.8)
    assert requires_review
    assert meta["invoice_date"]["low_confidence"] is True


def test_validate_missing_required_triggers_review() -> None:
    fields = [_make_field("total_amount", "currency", required=True)]
    raw = {"total_amount": {"value": None, "confidence": 0.0, "raw_text": None}}
    coerced, _, requires_review = validate_and_coerce(raw, fields)
    assert requires_review
    assert coerced["total_amount"] is None


def test_validate_currency_coercion() -> None:
    fields = [_make_field("total_amount", "currency")]
    raw = {"total_amount": {"value": "$9,999.99", "confidence": 0.95, "raw_text": "$9,999.99"}}
    coerced, _, _ = validate_and_coerce(raw, fields)
    assert coerced["total_amount"] == "9999.99"  # stored as string


def test_validate_date_coercion_iso() -> None:
    fields = [_make_field("invoice_date", "date")]
    raw = {"invoice_date": {"value": "2025-11-01", "confidence": 0.96, "raw_text": "2025-11-01"}}
    coerced, _, _ = validate_and_coerce(raw, fields)
    assert coerced["invoice_date"] == "2025-11-01"
