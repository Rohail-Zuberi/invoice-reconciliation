"""Local synthetic invoice review workspace."""

from base64 import b64encode
from decimal import Decimal
from io import BytesIO
from pathlib import Path

import streamlit as st

from invoice_lens.documents import DocumentError, inspect_pdf, render_page
from invoice_lens.layout import text_rows
from invoice_lens.orders import read_orders
from invoice_lens.reconciliation import review_document
from ui.presenter import present

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "ui"
INVOICES = ROOT / "data" / "invoices"
REASONS = {
    "no_text": "The page has no embedded words.",
    "sparse": "The text layer may be incomplete.",
    "garbled": "Some characters could not be decoded reliably.",
    "image_content": "Images cover a significant part of the page.",
    "invalid_text": "The text layer could not be read.",
}

st.set_page_config(page_title="Invoice Lens · Invoice review", layout="wide")
st.html(ASSETS / "shell.css")
title, picker = st.columns([3, 1], vertical_alignment="center")
with title:
    st.html(ASSETS / "brand.html")

samples = sorted(path for path in INVOICES.glob("*.pdf") if not path.is_symlink())
if not samples:
    st.info("Add the supplied synthetic PDFs to data/invoices to open the inspector.")
    st.stop()
with picker:
    selected = st.selectbox("Synthetic invoice", samples, format_func=lambda path: path.name)

try:
    data = selected.read_bytes()
    pages = inspect_pdf(data)
    number = 1
    if len(pages) > 1:
        number = st.selectbox("Page", range(1, len(pages) + 1), key=f"page-{selected.name}")
    page = pages[number - 1]
    preview = BytesIO()
    render_page(data, number, dpi=144).save(preview, format="PNG")
except (OSError, DocumentError):
    st.error("Unable to open the selected PDF. Check its size, format and permissions.")
    st.stop()

try:
    with (ROOT / "data" / "purchase_orders.csv").open(encoding="utf-8-sig", newline="") as stream:
        orders = read_orders(stream)
except (OSError, ValueError):
    orders = ()
    st.warning("The order file is unavailable or invalid. No invoice can be matched.")

review = review_document(pages, orders, required_rate=Decimal("19"))
rows = text_rows(page.words)

# Component sources are fixed local assets. Document text is passed as data only.
inspector = st.components.v2.component(
    "source_inspector",
    html=(ASSETS / "inspector.html").read_text(encoding="utf-8"),
    css=(ASSETS / "inspector.css").read_text(encoding="utf-8"),
    js=(ASSETS / "inspector.js").read_text(encoding="utf-8"),
)
inspector(
    key=f"inspector-{selected.name}-{number}",
    data={
        "image": b64encode(preview.getvalue()).decode("ascii"),
        "page": number,
        "pages": len(pages),
        "rotation": page.rotation,
        "rows": [[word.model_dump() for word in row] for row in rows],
        "review": present(review, rows),
        "reason": REASONS[page.ocr_reason] if page.ocr_reason else None,
    },
)
