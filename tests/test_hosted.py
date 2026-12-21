"""Exercise the Community Cloud entrypoint without the local data or model folders."""

import json
from datetime import date
from decimal import Decimal
from io import StringIO
from pathlib import Path
from unittest.mock import Mock

import pytest
from streamlit.testing.v1 import AppTest

import app
from invoice_lens import ocr
from invoice_lens.documents import inspect_pdf
from invoice_lens.generator import DEMO_RATE, LineEdit, create_draft
from invoice_lens.invoice_pdf import invoice_pdf
from invoice_lens.models import FAST_TESSDATA, HOSTED_MODELS
from invoice_lens.orders import read_orders
from invoice_lens.reconciliation import review_document
from invoice_lens.report import ReviewReport
from ui import hosted

ENTRY = Path(__file__).resolve().parents[1] / "streamlit_app.py"


def start():
    return AppTest.from_file(str(ENTRY), default_timeout=45).run()


def payload(workspace):
    assert not workspace.exception
    (component,) = workspace.get("bidi_component")
    return json.loads(component.proto.json)


def choose_scan(workspace):
    workspace.selectbox(key="sample").select_index(list(hosted.EXAMPLES).index("DE-4104.pdf")).run()


@pytest.mark.parametrize(
    ("name", "status", "delta", "findings"),
    [
        ("DE-4102.pdf", "review", "0.00", ["unit_price_mismatch", "quantity_mismatch"]),
        ("EN-4101.pdf", "match", "0.00", []),
        ("EN-4103.pdf", "review", "18.00", ["unit_price_mismatch"]),
    ],
)
def test_public_pdfs_are_reconciled_against_the_downloaded_order(name, status, delta, findings):
    orders = read_orders(StringIO(hosted.order_csv().decode("utf-8")))
    document = hosted.sample_pdf(name, orders[0])
    pages = inspect_pdf(document)
    assert len(pages) == 1 and not pages[0].ocr_reason
    result = review_document(pages, orders, required_rate=DEMO_RATE)
    assert result.status == status
    assert result.order_net == Decimal("3425.00")
    assert result.invoice_minus_po_net == Decimal(delta)
    assert [f.code for f in result.findings] == findings
    assert result.invoice.invoice_number.value == Path(name).stem
    assert all(f.evidence for f in result.findings)


def test_public_views_do_not_discover_local_files_or_offer_uploads(monkeypatch):
    # Fail even on an attempted read or directory listing, regardless of what exists on disk.
    monkeypatch.setattr(app, "ORDER_FILE", object())
    monkeypatch.setattr(app, "INVOICES", object())
    workspace = start()
    assert payload(workspace)["review"]["difference"] == "€0.00"
    picker = workspace.selectbox(key="sample")
    assert picker.options == [hosted.sample_label(name) for name in hosted.EXAMPLES]
    assert workspace.download_button[0].label == "Download PDF"
    assert not workspace.file_uploader
    for view in ("Purchase order", "About & benchmarks", "Create invoice"):
        workspace.segmented_control(key="view").set_value(view).run()
        assert not workspace.exception and not workspace.file_uploader
        if view == "Purchase order":
            assert workspace.download_button[0].label == "Download CSV"
            assert any("BE-2026-345" in element.value for element in workspace.html)
    workspace.segmented_control(key="format").set_value("Image-only scan").run()
    assert all(widget.key != "engine" for widget in workspace.selectbox)
    assert any("Tesseract 5" in element.value for element in workspace.html)


def test_visitors_do_not_share_edits_scans_or_reports():
    first = start()
    first.segmented_control(key="view").set_value("Create invoice").run()
    first.text_input(key="price_2").set_value("15,45").run()
    first.button(key="generate").click().run()
    generated = payload(first)
    assert generated["review"]["difference"] == "+€18.00"
    first.session_state["pending_edit"] = {
        "revision": generated["editor"]["revision"],
        "action": "correct",
        "field": "lines.0.quantity",
        "value": "31",
        "reason": "Fictional note in session one",
    }
    first.run()
    assert len(ReviewReport.model_validate_json(payload(first)["report"]).changes) == 1

    second = start()
    assert "generated" not in second.session_state
    assert len(second.selectbox(key="sample").options) == 4
    assert "Fictional note" not in payload(second)["report"]
    second.segmented_control(key="view").set_value("Create invoice").run()
    assert second.text_input(key="price_2").value == "15.00"


def test_public_missing_or_damaged_packs_never_use_local_models(monkeypatch, tmp_path):
    monkeypatch.setattr(ocr, "HOSTED_MODELS", tmp_path)
    workspace = start()
    choose_scan(workspace)
    failed = payload(workspace)
    assert failed["rows"] == [] and failed["review"]["status"] == "review"
    assert "Tesseract" in failed["ocrError"] and "setup_ocr" not in failed["ocrError"]
    assert workspace.download_button[0].label == "Download PDF"
    assert any(b.label == "Retry scan" for b in workspace.button)
    asset = tmp_path / next(iter(FAST_TESSDATA))
    asset.parent.mkdir()
    asset.write_bytes(b"partial")
    with (
        pytest.raises(ocr.OcrError, match="model_invalid"),
        ocr.OcrWorker("tesseract", hosted=True),
    ):
        pytest.fail("A damaged model must not be loaded")
    with pytest.raises(ValueError):
        ocr.OcrWorker("paddleocr", hosted=True)


def test_busy_scan_stays_unverified_and_retry_releases_the_worker_slot(monkeypatch):
    slot = Mock()
    slot.acquire.side_effect = [False, True]
    monkeypatch.setattr(hosted, "_SCAN_SLOT", slot)
    engine = Mock(side_effect=RuntimeError("test failure"))
    monkeypatch.setattr(hosted, "recognize_pages", engine)
    (order,) = read_orders(StringIO(hosted.order_csv().decode()))
    data = hosted.sample_pdf("DE-4104.pdf", order)
    pages = inspect_pdf(data)
    assert not pages[0].words and pages[0].ocr_reason == "no_text"
    blocked = hosted.recognize_scan(data, pages)
    assert blocked[0].ocr_error == "busy"
    assert review_document(blocked, (order,)).status == "review"
    engine.assert_not_called()
    slot.release.assert_not_called()
    with pytest.raises(RuntimeError, match="test failure"):
        hosted.recognize_scan(data, pages)
    engine.assert_called_once_with(data, pages, engine="tesseract", hosted=True)
    slot.release.assert_called_once()


requires_hosted_ocr = pytest.mark.skipif(
    not (HOSTED_MODELS / "tessdata").is_dir(),
    reason="Install packages.txt on Debian or run scripts/setup_ocr.py --hosted on Windows",
)


@requires_hosted_ocr
def test_german_scan_preserves_supplier_and_currency_with_a_longer_invoice_number():
    # Reproduce a live demo where Tesseract skipped the last two header values on Linux.
    (order,) = read_orders(StringIO(hosted.order_csv().decode()))
    edits = [
        LineEdit(str(item.quantity), "15,45" if item.sku == "MS-720" else str(item.unit_price_net))
        for item in order.lines
    ]
    data = invoice_pdf(
        create_draft(order, edits, language="de"),
        number="DEMO-647097",
        issued=date(2026, 12, 21),
        scan=True,
    )
    pages = hosted.recognize_scan(data, inspect_pdf(data))
    result = review_document(pages, (order,), required_rate=DEMO_RATE)
    assert result.invoice is not None
    for field, expected in (
        (result.invoice.supplier_id, order.supplier_id),
        (result.invoice.currency, order.currency),
    ):
        assert field.original == expected
        assert field.evidence and all(word.method == "tesseract" for word in field.evidence)
    assert [finding.code for finding in result.findings] == ["unit_price_mismatch"]
    assert result.invoice_minus_po_net == Decimal("18.00")


@requires_hosted_ocr
def test_live_hosted_ocr_reads_both_languages_without_paddle():
    workspace = start()
    choose_scan(workspace)
    page = payload(workspace)
    assert page["ocrError"] is None
    assert page["review"]["difference"] == "+€50.00"
    assert {w["method"] for row in page["rows"] for w in row} == {"tesseract"}
    assert page["review"]["findings"][0]["sku"] == "ST-240"
    workspace.segmented_control(key="view").set_value("Create invoice").run()
    workspace.segmented_control(key="format").set_value("Image-only scan").run()
    workspace.text_input(key="price_2").set_value("15,45").run()
    workspace.button(key="generate").click().run()
    result = payload(workspace)
    assert result["ocrError"] is None
    assert result["review"]["difference"] == "+€18.00"
    assert result["review"]["findings"][0]["sku"] == "MS-720"
    assert result["reason"] and all(w["method"] == "tesseract" for r in result["rows"] for w in r)
