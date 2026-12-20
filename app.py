"""Local synthetic invoice review workspace."""

from base64 import b64encode
from decimal import Decimal
from io import BytesIO
from pathlib import Path

import streamlit as st

from invoice_lens.documents import DocumentError, PageInspection, inspect_pdf, render_page
from invoice_lens.domain import Review
from invoice_lens.engines import Engine
from invoice_lens.layout import text_rows
from invoice_lens.ocr import recognize_pages
from invoice_lens.orders import read_orders
from invoice_lens.reconciliation import reconcile, review_document
from invoice_lens.report import build_report
from invoice_lens.reviewer import EditError, ReviewSession
from ui.presenter import editor_data, present

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "ui"
INVOICES = ROOT / "data" / "invoices"
RATE = Decimal("19")
REASONS = {
    "no_text": "The page has no embedded words.",
    "sparse": "The text layer may be incomplete.",
    "garbled": "Some characters could not be decoded reliably.",
    "image_content": "Images cover a significant part of the page.",
    "invalid_text": "The text layer could not be read.",
}
OCR_FAILURES = {
    "models_missing": "Install the local models with scripts/setup_ocr.py --both.",
    "model_invalid": "A model failed verification. Run scripts/setup_ocr.py --both again.",
    "timeout": "The OCR time limit expired. Review the original PDF.",
    "dependency_missing": "Install the OCR dependencies from the setup guide.",
    "no_words": "OCR found no readable text. Review the original PDF.",
    "render_failed": "This page could not be rendered at the OCR resolution.",
}


def _queue_edit(key: str) -> None:
    # Streamlit dispatches this before rerunning the script. Recheck the
    # selected PDF, extraction and revision before accepting the event.
    st.session_state.pending_edit = st.session_state[key].get("edit")


def _session(
    key: str, data: bytes, initial: Review
) -> tuple[ReviewSession | None, str | None, object]:
    request = st.session_state.pop("pending_edit", None)
    if not initial.invoice:
        return None, None, None
    original = initial.invoice.model_dump_json()
    cached = st.session_state.get(key)
    if cached and cached[:2] == (data, original):
        state = ReviewSession.model_validate_json(cached[2])
    else:
        state = ReviewSession(invoice=initial.invoice)
    error = None
    if request is not None:
        try:
            state = state.apply(request)
        except EditError as exc:
            error = str(exc)
    st.session_state[key] = (data, original, state.model_dump_json())
    return state, error, request if error else None


def main() -> None:
    st.set_page_config(page_title="Invoice Lens · Invoice review", layout="wide")
    st.html(ASSETS / "shell.css")
    title, engine_picker, picker = st.columns([2, 1, 1], vertical_alignment="center")
    with title:
        st.html(ASSETS / "brand.html")

    samples = sorted(path for path in INVOICES.glob("*.pdf") if not path.is_symlink())
    if not samples:
        st.info("Add the supplied synthetic PDFs to data/invoices to open the inspector.")
        st.stop()
    with picker:
        selected = st.selectbox(
            "Synthetic invoice", samples, format_func=lambda path: path.name, key="sample"
        )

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
    method = "pdf"
    if reason:
        with engine_picker:
            engine_name = st.selectbox("Scan engine", ["PaddleOCR", "Tesseract"])
        engine: Engine = "paddleocr" if engine_name == "PaddleOCR" else "tesseract"
        method = engine
        scan_key = f"last_scan_{engine}"
        cached = st.session_state.get(scan_key)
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
                    with st.spinner(f"Running {engine_name} on this computer…", show_time=True):
                        pages = recognize_pages(data, pages, engine=engine)
            workspace.empty()
            if pages[0].words:
                st.session_state[scan_key] = (data, pages[0].model_dump_json())

    page = pages[number - 1]
    try:
        with (ROOT / "data" / "purchase_orders.csv").open(
            encoding="utf-8-sig", newline=""
        ) as stream:
            orders = read_orders(stream)
    except (OSError, ValueError):
        orders = ()
        st.warning("The order file is unavailable or invalid. No invoice can be matched.")

    key = f"inspector-{selected.name}-{method}-{number}"
    initial = review_document(pages, orders, required_rate=RATE)
    state, error, draft = _session(f"review-{key}", data, initial)
    review = reconcile(state.invoice, orders, required_rate=RATE) if state else initial
    report = build_report(initial, review, pages, required_rate=RATE)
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
            key=key,
            on_edit_change=lambda: _queue_edit(key),
            data={
                "image": b64encode(preview.getvalue()).decode("ascii"),
                "page": number,
                "pages": len(pages),
                "rotation": page.rotation,
                "rows": [[word.model_dump() for word in row] for row in rows],
                "review": present(review, rows),
                "editor": editor_data(state, initial, report, rows, error, draft),
                "report": report.model_dump_json(indent=2),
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
