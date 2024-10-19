"""AI provider abstraction.

Two implementations:
  - MockAIProvider  — deterministic, no network.  Uses pypdf text layer.
  - AnthropicAIProvider — real Claude vision calls.

Selected by AI_PROVIDER env var (mock | anthropic).
"""

from __future__ import annotations

import base64
import json
import logging
import random
import re
import time
from abc import ABC, abstractmethod
from typing import Any, Literal, cast

from core.config import get_settings
from models.schemas import FieldDefinition

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Data structures
# ─────────────────────────────────────────────────────────────────────────────


class ExtractionResult:
    """Holds the validated raw response from the AI provider."""

    def __init__(
        self,
        *,
        extracted_fields: dict[str, Any],
        overall_confidence: float,
        notes: str,
        input_tokens: int,
        output_tokens: int,
        model: str,
    ) -> None:
        self.extracted_fields = extracted_fields
        self.overall_confidence = overall_confidence
        self.notes = notes
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.model = model


# ─────────────────────────────────────────────────────────────────────────────
# Abstract interface
# ─────────────────────────────────────────────────────────────────────────────


class AIProvider(ABC):
    @abstractmethod
    def extract_page(
        self,
        image_bytes: bytes,
        image_mime: str,
        field_definitions: list[FieldDefinition],
        extraction_hints: str | None,
    ) -> ExtractionResult:
        """Extract fields from a single page image synchronously."""
        ...

    def merge_pages(
        self,
        pages: list[ExtractionResult],
        field_definitions: list[FieldDefinition],
    ) -> ExtractionResult:
        """Merge per-page results.

        Scalar fields: later pages win (covers running totals on last page).
        Array fields: concatenated (line items may span pages).
        """
        if not pages:
            raise ValueError("No pages to merge")
        if len(pages) == 1:
            return pages[0]

        merged: dict[str, Any] = {}
        total_in = sum(p.input_tokens for p in pages)
        total_out = sum(p.output_tokens for p in pages)
        all_confidences: list[float] = []

        for fdef in field_definitions:
            fname = fdef.name
            if fdef.type == "array":
                # Concatenate non-empty arrays across pages
                combined: list[Any] = []
                for page in pages:
                    entry = page.extracted_fields.get(fname, {})
                    val = entry.get("value") if isinstance(entry, dict) else entry
                    if isinstance(val, list):
                        combined.extend(val)
                # Use highest confidence from any page that had items
                best_conf: float | None = None
                for page in pages:
                    entry = page.extracted_fields.get(fname, {})
                    c = entry.get("confidence") if isinstance(entry, dict) else None
                    if c is not None and (best_conf is None or c > best_conf):
                        best_conf = c
                if best_conf is not None:
                    all_confidences.append(best_conf)
                merged[fname] = {
                    "value": combined if combined else None,
                    "confidence": best_conf,
                    "raw_text": None,
                }
            else:
                # Later page wins when it has a non-null value
                best_entry: dict[str, Any] = {}
                for page in reversed(pages):
                    entry = page.extracted_fields.get(fname, {})
                    if isinstance(entry, dict):
                        v = entry.get("value")
                        if v is not None:
                            best_entry = entry
                            break
                if not best_entry:
                    # Fallback: first page
                    best_entry = pages[0].extracted_fields.get(fname, {})
                merged[fname] = best_entry
                if isinstance(best_entry, dict):
                    c = best_entry.get("confidence")
                    if c is not None:
                        all_confidences.append(c)

        overall = sum(all_confidences) / len(all_confidences) if all_confidences else 0.0
        notes = "; ".join(p.notes for p in pages if p.notes)

        return ExtractionResult(
            extracted_fields=merged,
            overall_confidence=overall,
            notes=notes,
            input_tokens=total_in,
            output_tokens=total_out,
            model=pages[0].model,
        )


# ─────────────────────────────────────────────────────────────────────────────
# Mock provider (deterministic, no network)
# ─────────────────────────────────────────────────────────────────────────────


class MockAIProvider(AIProvider):
    """Returns plausible fake extractions based on the schema field names."""

    _rng = random.Random(42)  # noqa: S311 - deterministic mock

    def extract_page(
        self,
        image_bytes: bytes,
        image_mime: str,
        field_definitions: list[FieldDefinition],
        extraction_hints: str | None,
    ) -> ExtractionResult:
        fields: dict[str, Any] = {}
        confidences: list[float] = []

        for fdef in field_definitions:
            value, confidence = self._fake_value(fdef)
            confidences.append(confidence)
            fields[fdef.name] = {
                "value": value,
                "confidence": round(confidence, 3),
                "raw_text": str(value)[:120] if value is not None else None,
            }

        overall = sum(confidences) / len(confidences) if confidences else 0.5

        return ExtractionResult(
            extracted_fields=fields,
            overall_confidence=round(overall, 3),
            notes="Mock extraction — no real document was analysed.",
            input_tokens=500 + self._rng.randint(0, 200),
            output_tokens=100 + self._rng.randint(0, 50),
            model="mock",
        )

    def _fake_value(self, fdef: FieldDefinition) -> tuple[Any, float]:
        rng = self._rng
        confidence = round(rng.uniform(0.75, 0.99), 3)
        name = fdef.name.lower()

        if fdef.type == "text":
            if "name" in name or "vendor" in name or "party" in name:
                return rng.choice(["Acme Corp", "Global Supplies Ltd", "FastShip Inc"]), confidence
            if "number" in name or "id" in name or "ref" in name:
                return f"INV-{rng.randint(1000, 9999)}", confidence
            if "email" in name:
                return "billing@acmecorp.example", confidence
            if "category" in name:
                return rng.choice(["Office Supplies", "Travel", "Software"]), confidence
            if "terms" in name:
                return "Net 30 days", confidence
            return f"Sample {fdef.label}", confidence
        if fdef.type == "currency":
            return str(round(rng.uniform(50, 9999), 2)), confidence
        if fdef.type == "number":
            return rng.randint(1, 100), confidence
        if fdef.type == "date":
            yr = rng.randint(2024, 2025)
            mo = rng.randint(1, 12)
            dy = rng.randint(1, 28)
            return f"{yr}-{mo:02d}-{dy:02d}", confidence
        if fdef.type == "boolean":
            return rng.choice([True, False]), confidence
        if fdef.type == "array" and fdef.item_schema:
            rows = []
            for _ in range(rng.randint(1, 3)):
                row: dict[str, Any] = {}
                for key, idef in fdef.item_schema.items():
                    if idef.type == "text":
                        row[key] = rng.choice(["Consulting", "Materials", "Shipping"])
                    elif idef.type == "currency":
                        row[key] = str(round(rng.uniform(10, 500), 2))
                    elif idef.type == "number":
                        row[key] = rng.randint(1, 20)
                    else:
                        row[key] = None
                rows.append(row)
            return rows, confidence
        return None, 0.5


# ─────────────────────────────────────────────────────────────────────────────
# Anthropic / Claude provider
# ─────────────────────────────────────────────────────────────────────────────


def _build_schema_prompt(
    field_definitions: list[FieldDefinition],
    extraction_hints: str | None,
) -> tuple[str, str]:
    """Build (system_message, schema_json) for Claude."""
    fields_desc = []
    for fdef in field_definitions:
        desc = f"- {fdef.name} ({fdef.type}"
        if fdef.required:
            desc += ", required"
        desc += ")"
        if fdef.description:
            desc += f": {fdef.description}"
        if fdef.type == "array" and fdef.item_schema:
            sub = ", ".join(f"{k}({v.type})" for k, v in fdef.item_schema.items())
            desc += f" [items: {sub}]"
        fields_desc.append(desc)

    schema_json = json.dumps([f.model_dump() for f in field_definitions], default=str)
    hints = extraction_hints or ""

    system = f"""You are a document data extraction specialist.
Extract specific fields from document images accurately.

Extract ONLY the fields listed in the schema.
Do NOT hallucinate values that are not clearly present in the document.
For each field, provide:
- value: the extracted value (null if not found or unclear)
- confidence: a float 0.0-1.0 representing your certainty
- raw_text: the exact text from the document used to derive this value

Fields to extract:
{chr(10).join(fields_desc)}

{"Additional hints: " + hints if hints else ""}

Return a valid JSON object exactly matching this structure:
{{
  "extracted_fields": {{
    "<field_name>": {{
      "value": <value_or_null>,
      "confidence": <0.0-1.0>,
      "raw_text": <string_or_null>
    }}
  }},
  "overall_confidence": <0.0-1.0>,
  "notes": "<any relevant observations>"
}}"""

    return system, schema_json


class AnthropicAIProvider(AIProvider):
    """Production Claude vision extraction using claude-opus-5-5."""

    def __init__(self) -> None:
        import anthropic

        settings = get_settings()
        self._client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
        self._model = settings.claude_model
        self._effort = settings.claude_effort
        self._timeout = settings.claude_timeout_seconds
        self._max_tokens = settings.claude_max_tokens

    def extract_page(
        self,
        image_bytes: bytes,
        image_mime: str,
        field_definitions: list[FieldDefinition],
        extraction_hints: str | None,
    ) -> ExtractionResult:
        import anthropic
        from anthropic.types import MessageParam

        system_msg, _ = _build_schema_prompt(field_definitions, extraction_hints)
        b64 = base64.b64encode(image_bytes).decode()
        media_type = cast(
            Literal["image/jpeg", "image/png", "image/gif", "image/webp"],
            image_mime,
        )

        t0 = time.monotonic()
        messages: list[MessageParam] = [
            {
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": media_type,
                            "data": b64,
                        },
                    },
                    {
                        "type": "text",
                        "text": "Extract the fields from this document image. "
                        "Return only the JSON structure described.",
                    },
                ],
            }
        ]

        try:
            resp = self._client.messages.create(
                model=self._model,
                max_tokens=self._max_tokens,
                output_config={"effort": self._effort},
                system=system_msg,
                messages=messages,
            )
        except anthropic.APIError as exc:
            logger.error("claude_api_error", extra={"error": str(exc)})
            raise RuntimeError(f"Claude API error: {exc}") from exc

        elapsed = time.monotonic() - t0

        # Check for refusal
        if resp.stop_reason == "refusal":
            category = None
            if resp.stop_details is not None:
                category = resp.stop_details.category
            logger.warning(
                "claude_refusal",
                extra={"category": category, "elapsed_ms": int(elapsed * 1000)},
            )
            raise RuntimeError(f"Claude refused to process document (category: {category})")

        text_content = ""
        for block in resp.content:
            if hasattr(block, "text"):
                text_content = block.text
                break

        parsed = _parse_claude_response(text_content, field_definitions)

        input_tokens = resp.usage.input_tokens if resp.usage else 0
        output_tokens = resp.usage.output_tokens if resp.usage else 0

        logger.info(
            "claude_extraction",
            extra={
                "model": self._model,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "elapsed_ms": int(elapsed * 1000),
            },
        )

        return ExtractionResult(
            extracted_fields=parsed.get("extracted_fields", {}),
            overall_confidence=float(parsed.get("overall_confidence", 0.5)),
            notes=str(parsed.get("notes", "")),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            model=self._model,
        )


def _parse_claude_response(text: str, field_definitions: list[FieldDefinition]) -> dict[str, Any]:
    """Extract JSON from Claude's text response (may be wrapped in markdown)."""
    # Strip markdown code fences
    text = re.sub(r"```(?:json)?\s*", "", text).strip()
    if text.endswith("```"):
        text = text[:-3].strip()
    try:
        data: dict[str, Any] = json.loads(text)
        return data
    except json.JSONDecodeError:
        # Attempt to extract the first JSON object
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if m:
            try:
                return json.loads(m.group())  # type: ignore[no-any-return]
            except json.JSONDecodeError:
                pass
    # Fallback: empty extraction
    logger.warning("claude_response_parse_failed", extra={"snippet": text[:200]})
    return {
        "extracted_fields": {
            f.name: {"value": None, "confidence": 0.0, "raw_text": None} for f in field_definitions
        },
        "overall_confidence": 0.0,
        "notes": "Response could not be parsed as JSON",
    }


# ─────────────────────────────────────────────────────────────────────────────
# Factory
# ─────────────────────────────────────────────────────────────────────────────


_provider: AIProvider | None = None


def get_ai_provider() -> AIProvider:
    global _provider
    if _provider is None:
        settings = get_settings()
        if settings.ai_provider == "anthropic":
            _provider = AnthropicAIProvider()
        else:
            _provider = MockAIProvider()
        logger.info("ai_provider_loaded", extra={"provider": settings.ai_provider})
    return _provider
