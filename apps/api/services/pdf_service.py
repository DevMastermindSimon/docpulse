"""PDF → JPEG conversion via pdf2image (Poppler) and Pillow resize."""

from __future__ import annotations

import io
import logging

import pypdf
from pdf2image import convert_from_bytes
from PIL import Image

logger = logging.getLogger(__name__)


def get_page_count(pdf_bytes: bytes) -> int:
    """Return the page count of a PDF without rendering it."""
    try:
        reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
        return len(reader.pages)
    except Exception:
        return 0


def pdf_to_images(
    pdf_bytes: bytes,
    *,
    dpi: int = 150,
    max_pages: int = 10,
    max_dimension: int = 2000,
) -> list[bytes]:
    """Convert the first `max_pages` pages of a PDF to resized JPEG bytes.

    Returns a list of JPEG-encoded image bytes, one per page.
    The images are resized so that neither dimension exceeds `max_dimension`.
    """
    try:
        pil_images: list[Image.Image] = convert_from_bytes(
            pdf_bytes,
            dpi=dpi,
            first_page=1,
            last_page=max_pages,
            fmt="jpeg",
            thread_count=1,
        )
    except Exception as exc:
        logger.error("pdf_conversion_failed", extra={"error": str(exc)})
        raise RuntimeError(f"PDF conversion failed: {exc}") from exc

    jpegs: list[bytes] = []
    for img in pil_images:
        img = _resize(img, max_dimension)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=90, optimize=True)
        jpegs.append(buf.getvalue())

    logger.debug(
        "pdf_converted",
        extra={"page_count": len(jpegs), "dpi": dpi, "max_dimension": max_dimension},
    )
    return jpegs


def image_to_jpeg(
    image_bytes: bytes,
    *,
    max_dimension: int = 2000,
) -> bytes:
    """Convert/resize an image (PNG, JPEG, TIFF) to JPEG bytes."""
    img: Image.Image = Image.open(io.BytesIO(image_bytes))
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    img = _resize(img, max_dimension)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90, optimize=True)
    return buf.getvalue()


def _resize(img: Image.Image, max_dimension: int) -> Image.Image:
    w, h = img.size
    if w <= max_dimension and h <= max_dimension:
        return img
    ratio = min(max_dimension / w, max_dimension / h)
    new_w, new_h = int(w * ratio), int(h * ratio)
    return img.resize((new_w, new_h), Image.LANCZOS)  # type: ignore[attr-defined]
