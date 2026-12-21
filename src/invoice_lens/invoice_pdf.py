"""Render the synthetic draft as an A4 document in memory."""

from datetime import date
from decimal import Decimal
from io import BytesIO

from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from .documents import render_page
from .generator import DEMO_RATE, Draft

_INK = "#142D40"
_TEAL = "#00665B"
_MUTED = "#41576A"


def _page(buffer: BytesIO) -> Canvas:
    pdf = Canvas(buffer, pagesize=A4, pageCompression=1)
    pdf.setAuthor("Invoice Lens")
    pdf.setTitle("Synthetic document")
    return pdf


def invoice_pdf(draft: Draft, *, number: str, issued: date, scan: bool = False) -> bytes:
    """Scans contain only pixels. Discard the original PDF and its entire text layer."""
    german = draft.language == "de"
    output = BytesIO()
    pdf = _page(output)
    width, height = A4

    def money(value: Decimal) -> str:
        text = f"{value:,.2f}"
        return text.translate(str.maketrans(",.", ".,")) if german else text

    def write(
        x: float,
        top: float,
        text: str,
        *,
        size: float = 12,
        bold: bool = False,
        color: str = _INK,
        right: bool = False,
        limit: float | None = None,
    ) -> None:
        font = "Helvetica-Bold" if bold else "Helvetica"
        if limit is not None:
            # Never silently truncate a value or substitute a glyph on the bill.
            if not text.isprintable() or pdf.stringWidth(text, font, size) > limit:
                raise ValueError("An order field does not fit the one-page template.")
            try:
                text.encode("cp1252")
            except UnicodeEncodeError:
                raise ValueError("The PDF template supports Western European text only.") from None
        pdf.setFillColor(color)
        pdf.setFont(font, size)
        draw = pdf.drawRightString if right else pdf.drawString
        draw(x, height - top, text)

    def band(top: float, depth: float, color: str) -> None:
        pdf.setFillColor(color)
        pdf.rect(36, height - top - depth, width - 72, depth, fill=1, stroke=0)

    band(36, 4, _TEAL)
    write(46, 86, "Rechnung" if german else "Invoice", size=28, bold=True)
    write(549, 85, "Nordbogen", right=True, size=19, bold=True, color=_TEAL)
    details = (
        ("Rechnungsnummer" if german else "Invoice number", number),
        (
            "Rechnungsdatum" if german else "Invoice date",
            issued.strftime("%d.%m.%Y") if german else issued.isoformat(),
        ),
        ("Bestellnummer" if german else "Purchase order", draft.po_number),
        ("Lieferantennummer" if german else "Supplier ID", draft.supplier_id),
        ("Währung" if german else "Currency", draft.currency),
    )
    for index, (label, value) in enumerate(details):
        top = 132 + 24 * index
        write(46, top, label, color=_MUTED)
        # A wider gap can make OCR split off the supplier and currency as a separate block.
        write(176, top, value, bold=True, limit=340)

    headings = (
        ("Art.-Nr.", "Bezeichnung", "Menge", "Einzelpreis", "Betrag")
        if german
        else ("SKU", "Description", "Quantity", "Unit price", "Amount")
    )
    band(260, 34, "#E4F2EF")
    for pos, heading in zip((46, 138, 326, 431, 549), headings, strict=True):
        write(pos, 281, heading, bold=True, right=pos >= 326)

    top = 294
    for line in draft.lines:
        top += 36
        write(46, top - 13, line.sku, limit=82)
        write(138, top - 13, line.description, limit=120)
        write(326, top - 13, str(line.quantity), right=True)
        write(431, top - 13, money(line.unit_price), right=True)
        write(549, top - 13, money(line.net), right=True)
        band(top, 0.6, "#DCE4E8")

    write(304, top + 39, "Nettobetrag" if german else "Net total")
    write(549, top + 39, money(draft.net), right=True)
    write(304, top + 66, f"{'MwSt.' if german else 'VAT'} {DEMO_RATE} %")
    write(549, top + 66, money(draft.vat), right=True)
    band(top + 83, 40, "#E4F2EF")
    write(304, top + 108, "Bruttobetrag" if german else "Gross total", size=14, bold=True)
    write(549, top + 108, money(draft.gross), right=True, size=14, bold=True)
    band(758, 1, "#B7CDCB")
    note = (
        "Musterbeleg zur Demonstration. Bitte nicht bezahlen."
        if german
        else ("Synthetic document for demonstration only. No payment required.")
    )
    write(46, 784, note, color=_MUTED, size=10)
    pdf.save()
    if not scan:
        return output.getvalue()

    raster = BytesIO()
    scanned = _page(raster)
    with render_page(output.getvalue(), 1, dpi=240) as page, page.convert("L") as gray:
        scanned.drawImage(ImageReader(gray), 0, 0, width=width, height=height)
        scanned.save()
    return raster.getvalue()
