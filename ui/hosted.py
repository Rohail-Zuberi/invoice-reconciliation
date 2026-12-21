"""Public demo inputs and the CPU limit shared by hosted Streamlit sessions."""

import csv
from dataclasses import dataclass, replace
from datetime import date
from functools import lru_cache
from io import StringIO
from threading import BoundedSemaphore

from invoice_lens.documents import PageInspection
from invoice_lens.domain import PurchaseOrder
from invoice_lens.generator import LineEdit, create_draft
from invoice_lens.invoice_pdf import invoice_pdf
from invoice_lens.normalization import Locale
from invoice_lens.ocr import recognize_pages

# Original fictional products for distribution. No local order or invoice file is read.
_PRODUCTS = (
    ("ST-240", "Monitor stand", "Monitorständer", "30", "25.00"),
    ("WC-620", "Webcam", "Webkamera", "25", "70.00"),
    ("MS-720", "Wired mouse", "Kabelmaus", "40", "15.00"),
    ("HD-850", "HDMI cable", "HDMI-Kabel", "50", "6.50"),
)


def order_csv() -> bytes:
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(
        (
            "po_number",
            "supplier_id",
            "currency",
            "sku",
            "description_en",
            "description_de",
            "quantity",
            "unit_price_net",
        )
    )
    for product in _PRODUCTS:
        writer.writerow(("BE-2026-345", "SUP-762", "EUR", *product))
    return stream.getvalue().encode("utf-8")


@dataclass(frozen=True)
class Example:
    language: Locale
    edits: tuple[tuple[str, LineEdit], ...] = ()
    reorder: bool = False
    scan: bool = False


# These describe what to print. The review pipeline receives only the resulting bytes.
EXAMPLES = {
    "DE-4102.pdf": Example(
        "de",
        (("ST-240", LineEdit("32", "25.00")), ("WC-620", LineEdit("25", "68.00"))),
        reorder=True,
    ),
    "EN-4101.pdf": Example("en"),
    "EN-4103.pdf": Example("en", (("MS-720", LineEdit("40", "15.45")),)),
    "DE-4104.pdf": Example("de", (("ST-240", LineEdit("32", "25.00")),), scan=True),
}


def sample_label(filename: str) -> str:
    sample = EXAMPLES.get(filename)
    if sample is None:
        return filename
    return f"{filename.removesuffix('.pdf')} · {'Scan' if sample.scan else 'Digital'}"


@lru_cache(maxsize=len(EXAMPLES))
def sample_pdf(filename: str, order: PurchaseOrder) -> bytes:
    """Cache only the four immutable public documents, never a visitor's work."""
    sample = EXAMPLES[filename]
    changes = dict(sample.edits)
    edits = [
        changes.get(item.sku, LineEdit(str(item.quantity), str(item.unit_price_net)))
        for item in order.lines
    ]
    draft = create_draft(order, edits, language=sample.language)
    if sample.reorder:
        first, second, *rest = draft.lines
        draft = replace(draft, lines=(second, first, *rest))
    return invoice_pdf(
        draft, number=filename.removesuffix(".pdf"), issued=date(2026, 4, 17), scan=sample.scan
    )


# A new, isolated worker per uncached scan. Never share words or reviewer state across users.
_SCAN_SLOT = BoundedSemaphore(1)


def recognize_scan(data: bytes, pages: tuple[PageInspection, ...]) -> tuple[PageInspection, ...]:
    if not _SCAN_SLOT.acquire(timeout=8):
        return tuple(page.model_copy(update={"ocr_error": "busy"}) for page in pages)
    try:
        return recognize_pages(data, pages, engine="tesseract", hosted=True)
    finally:
        _SCAN_SLOT.release()
