"""Synthetic invoice review workspace for local and Community Cloud entrypoints."""

from base64 import b64encode
from io import BytesIO, StringIO
from pathlib import Path

import streamlit as st

from invoice_lens.documents import DocumentError, PageInspection, inspect_pdf, render_page
from invoice_lens.domain import PurchaseOrder, Review
from invoice_lens.engines import Engine
from invoice_lens.generator import DEMO_RATE
from invoice_lens.layout import text_rows
from invoice_lens.ocr import recognize_pages
from invoice_lens.orders import read_orders
from invoice_lens.reconciliation import reconcile, review_document
from invoice_lens.report import build_report
from invoice_lens.reviewer import EditError, ReviewSession
from ui import hosted
from ui.creator import create_invoice
from ui.demo import (
    ABOUT,
    ASSETS,
    CREATE,
    ORDER,
    REVIEW,
    heading,
    navigate,
    navigation,
    reference_order,
    scan_engine,
    show_order,
)
from ui.presenter import editor_data, present

ROOT = Path(__file__).resolve().parent
INVOICES = ROOT / "data" / "invoices"
ORDER_FILE = ROOT / "data" / "purchase_orders.csv"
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


def main(*, public: bool = False) -> None:
    st.set_page_config(page_title="Invoice Lens · Reconciliation", layout="wide")
    if st.session_state.pop("open_generated", False):
        navigate(REVIEW)
        st.session_state.sample = st.session_state.generated[0]
    view = navigation()
    if view == ABOUT:
        heading(ABOUT, "How Invoice Lens compares a bill with the buyer’s order.")
        if public:
            st.caption(
                "This demo runs Tesseract 5 with the fast English and German language packs. "
                "The local app also supports PaddleOCR and Tesseract’s best language packs."
            )
        st.html(ASSETS / "benchmarks.html")
        return

    try:
        csv = hosted.order_csv() if public else ORDER_FILE.read_bytes()
        orders = read_orders(StringIO(csv.decode("utf-8-sig"), newline=""))
    except (OSError, ValueError):
        orders = ()
    if not orders:
        st.warning("The order file is unavailable or invalid. No invoice can be matched.")
        if public:
            return
    if view == REVIEW:
        _review(orders, public=public)
    elif orders:
        order = reference_order(orders)
        if view == ORDER:
            show_order(order, csv)
        elif generated := create_invoice(order, public=public):
            _open_generated(generated)


def _open_generated(generated: tuple[str, bytes]) -> None:
    previous = st.session_state.get("generated")
    for key in list(st.session_state):
        if str(key).startswith("review-inspector-generated-") or (
            previous
            and str(key).startswith("last_scan_")
            and st.session_state[key][0] == previous[1]
        ):
            del st.session_state[key]
    st.session_state.generated = generated
    st.session_state.open_generated = True
    st.rerun()


def _review(orders: tuple[PurchaseOrder, ...], *, public: bool) -> None:
    samples = (
        {} if public else {p.name: p for p in sorted(INVOICES.glob("*.pdf")) if not p.is_symlink()}
    )
    generated = st.session_state.get("generated")
    choices = list(hosted.EXAMPLES) if public else list(samples)
    if generated:
        choices.append(generated[0])
    if not choices:
        st.info("Create your first synthetic invoice or add the supplied PDFs to data/invoices.")
        if orders:
            st.button(CREATE, on_click=navigate, args=(CREATE,), type="primary")
        return
    if st.session_state.get("sample") not in choices:
        st.session_state.sample = choices[0]
    custom = generated is not None and st.session_state.sample == generated[0]
    downloadable = public or custom
    title, engine_picker, picker, *download = st.columns(
        [2, 1, 1, 0.8] if downloadable else [2, 1, 1],
        vertical_alignment="bottom" if downloadable else "center",
    )
    with title:
        heading(REVIEW, "Select a finding or line item to locate its source in the PDF.")
    with picker:
        selected = st.selectbox(
            "Synthetic invoice",
            choices,
            key="sample",
            persist_state="session",
            format_func=hosted.sample_label if public else str,
        )

    workspace = st.empty()
    try:
        if generated and custom:
            data = generated[1]
        elif public:
            data = hosted.sample_pdf(selected, orders[0])
        else:
            data = samples[selected].read_bytes()
        if downloadable:
            download[0].download_button(
                "Download PDF",
                data,
                selected,
                "application/pdf",
                on_click="ignore",
                icon=":material/download:",
                width="stretch",
            )
        pages = inspect_pdf(data)
        number = 1
        if len(pages) > 1:
            number = st.selectbox("Page", range(1, len(pages) + 1), key=f"page-{selected}")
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
            engine_name = scan_engine(public=public)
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
                    with st.spinner(f"Running {engine_name} on CPU…", show_time=True):
                        pages = (
                            hosted.recognize_scan(data, pages)
                            if public
                            else recognize_pages(data, pages, engine=engine)
                        )
            workspace.empty()
            if pages[0].words:
                st.session_state[scan_key] = (data, pages[0].model_dump_json())

    page = pages[number - 1]
    error_message = None
    if page.ocr_error:
        if public:
            error_message = (
                "Another scan is running. Please retry in a moment."
                if page.ocr_error == "busy"
                else "Tesseract could not read this scan. Try again or choose a digital PDF."
            )
        else:
            error_message = OCR_FAILURES.get(
                page.ocr_error, "Local OCR failed. Check the installation."
            )
    origin = "generated" if custom else selected
    key = f"inspector-{origin}-{method}-{number}"
    initial = review_document(pages, orders, required_rate=DEMO_RATE)
    state, error, draft = _session(f"review-{key}", data, initial)
    review = reconcile(state.invoice, orders, required_rate=DEMO_RATE) if state else initial
    report = build_report(initial, review, pages, required_rate=DEMO_RATE)
    rows = text_rows(page.words)

    # Component sources are fixed local assets. Document text is passed as data only.
    inspector = st.components.v2.component(
        "source_inspector",
        html=(ASSETS / "inspector.html").read_text(encoding="utf-8"),
        css=(ASSETS / "inspector.css").read_text(encoding="utf-8"),
        js=(ASSETS / "inspector.js").read_text(encoding="utf-8"),
    )
    with workspace.container():
        if public and page.ocr_error:
            st.button("Retry scan")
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
                "ocrError": error_message,
            },
        )


# A spawned Windows OCR process imports this module without running the UI.
if __name__ == "__main__":
    main()
