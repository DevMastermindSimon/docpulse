"""Generate synthetic PDF files with realistic content using reportlab."""

from __future__ import annotations

import io
import random
from decimal import Decimal

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Flowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

_RNG = random.Random(2025)

_VENDORS = [
    "Acme Corporation",
    "Global Supplies Ltd",
    "TechParts Inc.",
    "FastShip Logistics",
    "Premium Materials Co.",
]
_CATEGORIES = [
    "Office Supplies",
    "Travel & Accommodation",
    "Software Licenses",
    "Professional Services",
    "Equipment",
]
_CITIES = ["New York, NY", "San Francisco, CA", "Chicago, IL", "Austin, TX", "Seattle, WA"]


def _fake_invoice(
    vendor: str, inv_num: str, date: str, due: str, lines: list[dict[str, object]], total: Decimal
) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, topMargin=0.75 * inch, bottomMargin=0.75 * inch)
    styles = getSampleStyleSheet()
    story: list[Flowable] = []

    story.append(Paragraph("<b>INVOICE</b>", styles["Title"]))
    story.append(Spacer(1, 0.1 * inch))
    story.append(Paragraph(f"<b>{vendor}</b>", styles["Normal"]))
    story.append(Paragraph("123 Business Ave, " + _RNG.choice(_CITIES), styles["Normal"]))
    story.append(Spacer(1, 0.2 * inch))

    meta = [
        ["Invoice #:", inv_num, "Invoice Date:", date],
        ["Bill To:", "DocPulse Demo Corp", "Due Date:", due],
    ]
    t = Table(meta, colWidths=[1.2 * inch, 2.5 * inch, 1.2 * inch, 1.5 * inch])
    t.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 10)]))
    story.append(t)
    story.append(Spacer(1, 0.2 * inch))

    line_data = [["Description", "Qty", "Unit Price", "Amount"]]
    for line in lines:
        line_data.append(
            [
                str(line["description"]),
                str(line["quantity"]),
                f"${line['unit_price']:.2f}",
                f"${line['amount']:.2f}",
            ]
        )
    subtotal = sum(Decimal(str(line["amount"])) for line in lines)
    tax = (subtotal * Decimal("0.08")).quantize(Decimal("0.01"))
    line_data.append(["", "", "Subtotal:", f"${subtotal:.2f}"])
    line_data.append(["", "", "Tax (8%):", f"${tax:.2f}"])
    line_data.append(["", "", "<b>Total:</b>", f"<b>${total:.2f}</b>"])

    lt = Table(line_data, colWidths=[3.5 * inch, 0.75 * inch, 1.25 * inch, 1 * inch])
    lt.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.grey),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.lightgrey),
                ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
            ]
        )
    )
    story.append(lt)
    story.append(Spacer(1, 0.2 * inch))
    story.append(Paragraph("Payment Terms: Net 30. Thank you for your business!", styles["Normal"]))

    doc.build(story)
    return buf.getvalue()


def _fake_contract(party_a: str, party_b: str, date: str, end_date: str, value: Decimal) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, topMargin=0.75 * inch, bottomMargin=0.75 * inch)
    styles = getSampleStyleSheet()
    story: list[Flowable] = []

    story.append(Paragraph("<b>SERVICE AGREEMENT</b>", styles["Title"]))
    story.append(Spacer(1, 0.2 * inch))
    story.append(
        Paragraph(
            f'This Service Agreement ("Agreement") is entered into as of <b>{date}</b> '
            f'between <b>{party_a}</b> ("Service Provider") and <b>{party_b}</b> ("Client").',
            styles["Normal"],
        )
    )
    story.append(Spacer(1, 0.15 * inch))
    story.append(Paragraph("<b>1. Services</b>", styles["Heading2"]))
    story.append(
        Paragraph(
            "Service Provider agrees to provide professional consulting and technical services "
            "as mutually agreed upon by both parties.",
            styles["Normal"],
        )
    )
    story.append(Spacer(1, 0.1 * inch))
    story.append(Paragraph("<b>2. Term</b>", styles["Heading2"]))
    story.append(
        Paragraph(
            f"This Agreement commences on {date} and terminates on {end_date}, "
            "unless terminated earlier in accordance with the terms herein.",
            styles["Normal"],
        )
    )
    story.append(Spacer(1, 0.1 * inch))
    story.append(Paragraph("<b>3. Compensation</b>", styles["Heading2"]))
    story.append(
        Paragraph(
            f"Client shall pay Service Provider a total contract value of <b>${value:,.2f}</b> "
            "payable in monthly installments.",
            styles["Normal"],
        )
    )
    story.append(Spacer(1, 0.3 * inch))
    story.append(Paragraph("Agreed and accepted by authorized representatives:", styles["Normal"]))
    story.append(Spacer(1, 0.3 * inch))
    sig = [
        ["___________________", "___________________"],
        [f"{party_a}", f"{party_b}"],
        ["Service Provider", "Client"],
    ]
    t = Table(sig, colWidths=[3 * inch, 3 * inch])
    story.append(t)

    doc.build(story)
    return buf.getvalue()


def _fake_receipt(vendor: str, amount: Decimal, category: str, date: str) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, topMargin=0.75 * inch, bottomMargin=0.75 * inch)
    styles = getSampleStyleSheet()
    story: list[Flowable] = []

    story.append(Paragraph("<b>RECEIPT</b>", styles["Title"]))
    story.append(Spacer(1, 0.15 * inch))
    story.append(Paragraph(f"<b>{vendor}</b>", styles["Normal"]))
    story.append(Paragraph(f"Date: {date}", styles["Normal"]))
    story.append(Paragraph(f"Category: {category}", styles["Normal"]))
    story.append(Spacer(1, 0.2 * inch))
    story.append(Paragraph(f"<b>Amount: ${amount:.2f}</b>", styles["Heading2"]))
    story.append(Spacer(1, 0.2 * inch))
    story.append(Paragraph("Thank you for your purchase!", styles["Normal"]))

    doc.build(story)
    return buf.getvalue()


def generate_invoice(index: int) -> tuple[bytes, dict[str, object]]:
    """Return (pdf_bytes, metadata)."""
    vendor = _VENDORS[index % len(_VENDORS)]
    inv_num = f"INV-2025-{1000 + index:04d}"
    year = 2025
    month = 1 + (index % 10)
    day = 1 + (index % 28)
    date_str = f"{year}-{month:02d}-{day:02d}"
    due_str = f"{year}-{min(month + 1, 12):02d}-{day:02d}"

    lines = []
    total = Decimal("0.00")
    for j in range(_RNG.randint(1, 4)):
        qty = _RNG.randint(1, 10)
        unit = Decimal(str(_RNG.randint(50, 500)))
        amt = Decimal(str(qty)) * unit
        total += amt
        lines.append(
            {
                "description": f"Consulting Service Line {j + 1}",
                "quantity": qty,
                "unit_price": unit,
                "amount": amt,
            }
        )
    tax = (total * Decimal("0.08")).quantize(Decimal("0.01"))
    total_with_tax = total + tax

    pdf = _fake_invoice(vendor, inv_num, date_str, due_str, lines, total_with_tax)
    return pdf, {
        "vendor_name": vendor,
        "invoice_number": inv_num,
        "invoice_date": date_str,
        "due_date": due_str,
        "subtotal": str(total),
        "tax_amount": str(tax),
        "total_amount": str(total_with_tax),
        "line_items": lines,
    }


def generate_contract(index: int) -> tuple[bytes, dict[str, object]]:
    parties = [
        ("Nexus Consulting LLC", "BrightPath Technologies"),
        ("Summit Advisory Group", "ClearView Analytics"),
        ("Meridian Partners", "DataFlow Systems"),
    ]
    pa, pb = parties[index % len(parties)]
    year = 2025
    month = 1 + (index % 12)
    date_str = f"{year}-{month:02d}-01"
    end_str = f"{year + 1}-{month:02d}-01"
    value = Decimal(str(_RNG.randint(50000, 500000)))

    pdf = _fake_contract(pa, pb, date_str, end_str, value)
    return pdf, {
        "service_provider": pa,
        "client": pb,
        "effective_date": date_str,
        "end_date": end_str,
        "contract_value": str(value),
    }


def generate_receipt(index: int) -> tuple[bytes, dict[str, object]]:
    vendor = _RNG.choice(["Staples", "Delta Airlines", "AWS", "Uber", "Hilton Hotels"])
    category = _CATEGORIES[index % len(_CATEGORIES)]
    amount = Decimal(str(round(_RNG.uniform(15, 800), 2)))
    year = 2025
    month = 1 + (index % 12)
    day = 1 + (index % 28)
    date_str = f"{year}-{month:02d}-{day:02d}"

    pdf = _fake_receipt(vendor, amount, category, date_str)
    return pdf, {
        "vendor": vendor,
        "amount": str(amount),
        "category": category,
        "date": date_str,
    }
