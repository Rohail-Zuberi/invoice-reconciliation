"""Local synthetic invoice review workspace."""

from base64 import b64encode
from decimal import Decimal
from io import BytesIO
from pathlib import Path

import streamlit as st

from invoice_lens.documents import DocumentError, PageInspection, inspect_pdf, render_page
from invoice_lens.layout import text_rows
from invoice_lens.ocr import recognize_pages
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
OCR_FAILURES = {
    "models_missing": "Install the local models with scripts/setup_ocr.py.",
    "model_invalid": "A model failed verification. Run scripts/setup_ocr.py again.",
    "timeout": "The OCR time limit expired. Review the original PDF.",
    "dependency_missing": "Install the OCR dependencies from the setup guide.",
    "no_words": "OCR found no readable text. Review the original PDF.",
    "render_failed": "This page could not be rendered at the OCR resolution.",
}


def main() -> None:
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

    workspace = st.empty()
    try:
        data = selected.read_bytes()
        pages = inspect_pdf(data)
        number = 1
        if len(pages) > 1:
            number = st.selectbox("Page", range(1, len(pages) + 1), key=f"page-{selected.name}")
        preview = BytesIO()
        with render_page(data, number, dpi=144) as image:
            image.save(preview, format="PNG")
    except (OSError, DocumentError):
        st.error("Unable to open the selected PDF. Check its size, format and permissions.")
        st.stop()

    reason = pages[0].ocr_reason if len(pages) == 1 else None
    if reason:
        # Keep one successful scan in this browser session. Always re-read the PO
        # and recompute the review, even when revisiting an unchanged demo PDF.
        cached = st.session_state.get("last_scan")
        if cached and cached[0] == data:
            pages = (PageInspection.model_validate_json(cached[1]),)
        else:
            with workspace.container():
                scan, status = st.columns([1.25, 1])
                with scan.container(height=540):
                    st.image(preview.getvalue(), width="stretch")
                with status.container(border=True):
                    st.subheader("Reading the invoice")
                    st.write(REASONS[reason])
                    with st.spinner("Running PaddleOCR on this computer…", show_time=True):
                        pages = recognize_pages(data, pages)
            workspace.empty()
            if pages[0].words:
                st.session_state.last_scan = (data, pages[0].model_dump_json())

    page = pages[number - 1]
    try:
        with (ROOT / "data" / "purchase_orders.csv").open(
            encoding="utf-8-sig", newline=""
        ) as stream:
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
    with workspace.container():
        inspector(
            key=f"inspector-{selected.name}-{number}",
            data={
                "image": b64encode(preview.getvalue()).decode("ascii"),
                "page": number,
                "pages": len(pages),
                "rotation": page.rotation,
                "rows": [[word.model_dump() for word in row] for row in rows],
                "review": present(review, rows),
                "reason": REASONS[reason] if reason else None,
                "ocrError": OCR_FAILURES.get(
                    page.ocr_error, "Local OCR failed. Check the installation."
                )
                if page.ocr_error
                else None,
            },
        )


# A spawned Windows OCR process imports this module without running the UI.
if __name__ == "__main__":
    main()
