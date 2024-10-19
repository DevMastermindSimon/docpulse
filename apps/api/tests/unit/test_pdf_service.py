"""Unit tests for PDF service (page count + image conversion)."""

from __future__ import annotations

import io


def _make_simple_pdf(num_pages: int = 3) -> bytes:
    """Build a minimal multi-page PDF with reportlab."""
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Flowable, PageBreak, Paragraph, SimpleDocTemplate

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter)
    styles = getSampleStyleSheet()
    story: list[Flowable] = []
    for i in range(num_pages):
        story.append(Paragraph(f"Page {i + 1} content. Invoice #INV-2025-001.", styles["Normal"]))
        if i < num_pages - 1:
            story.append(PageBreak())
    doc.build(story)
    return buf.getvalue()


def test_get_page_count_three_pages() -> None:
    from services.pdf_service import get_page_count

    pdf = _make_simple_pdf(3)
    assert get_page_count(pdf) == 3


def test_get_page_count_single_page() -> None:
    from services.pdf_service import get_page_count

    pdf = _make_simple_pdf(1)
    assert get_page_count(pdf) == 1


def test_pdf_to_images_returns_jpegs() -> None:
    from services.pdf_service import pdf_to_images

    pdf = _make_simple_pdf(3)
    images = pdf_to_images(pdf, dpi=72, max_pages=3, max_dimension=500)
    assert len(images) == 3
    for img in images:
        assert img[:3] == b"\xff\xd8\xff", "Expected JPEG magic bytes"


def test_pdf_to_images_respects_max_pages() -> None:
    from services.pdf_service import pdf_to_images

    pdf = _make_simple_pdf(3)
    images = pdf_to_images(pdf, dpi=72, max_pages=2, max_dimension=500)
    assert len(images) == 2


def test_image_to_jpeg_rgb_png() -> None:
    from PIL import Image

    from services.pdf_service import image_to_jpeg

    img = Image.new("RGB", (200, 200), color=(128, 64, 32))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    png_bytes = buf.getvalue()

    jpeg = image_to_jpeg(png_bytes, max_dimension=100)
    assert jpeg[:3] == b"\xff\xd8\xff"


def test_image_to_jpeg_resize() -> None:
    from PIL import Image

    from services.pdf_service import image_to_jpeg

    img = Image.new("RGB", (3000, 2000))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    jpeg = image_to_jpeg(buf.getvalue(), max_dimension=500)

    result_img = Image.open(io.BytesIO(jpeg))
    w, h = result_img.size
    assert w <= 500
    assert h <= 500
