"""Browser state and isolation checks that need no local PDFs, order or OCR models."""

import json
from datetime import date
from io import StringIO

import pytest
from streamlit.testing.v1 import AppTest

import app
from invoice_lens.documents import inspect_pdf
from invoice_lens.generator import LineEdit, create_draft
from invoice_lens.invoice_pdf import invoice_pdf
from invoice_lens.ocr import recognize_pages
from invoice_lens.orders import read_orders

CSV = """po_number,supplier_id,currency,sku,description_en,description_de,quantity,unit_price_net
AB-975,S-8,EUR,L-8,USB lamp,USB-Lampe,7,12.40
AB-975,S-8,EUR,D-9,Screen,Monitor,3,200.00
"""


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    file = tmp_path / "purchase_orders.csv"
    file.write_text(CSV, encoding="utf-8-sig")
    monkeypatch.setattr(app, "ORDER_FILE", file)
    monkeypatch.setattr(app, "INVOICES", tmp_path / "empty")
    return AppTest.from_string("from app import main\nmain()", default_timeout=15).run()


def visit(workspace, view):
    workspace.segmented_control(key="view").set_value(view).run()
    assert not workspace.exception


def payload(workspace):
    assert not workspace.exception
    (component,) = workspace.get("bidi_component")
    return json.loads(component.proto.json)


def test_order_editor_and_pdf_review_share_one_reference(workspace):
    original = app.ORDER_FILE.read_bytes()
    visit(workspace, "Purchase order")
    html = "".join(element.value for element in workspace.html)
    assert all(
        value in html
        for value in (
            "AB-975",
            "S-8",
            "EUR",
            "L-8",
            "USB lamp",
            "USB-Lampe",
            "€12.40",
            "€86.80",
            "€686.80",
        )
    )
    assert workspace.download_button[0].label == "Download CSV"
    assert not workspace.text_input
    workspace.button[0].click().run()
    assert workspace.text_input(key="price_0").value == "12.40"
    workspace.segmented_control(key="language").set_value("German")
    workspace.text_input(key="price_0").set_value("12,95").run()
    workspace.button(key="generate").click().run()
    generated = payload(workspace)
    assert generated["review"]["difference"] == "+€3.85"
    assert generated["review"]["findings"][0]["sku"] == "L-8"
    name, data = workspace.session_state["generated"]
    assert workspace.selectbox(key="sample").value == name
    assert workspace.download_button[0].label == "Download PDF"
    assert "12,95" in [w.text for w in inspect_pdf(data)[0].words]
    assert app.ORDER_FILE.read_bytes() == original

    visit(workspace, "Purchase order")
    visit(workspace, "Create invoice")
    assert workspace.text_input(key="price_0").value == "12,95"
    workspace.button(key="reset").click().run()
    assert workspace.text_input(key="price_0").value == "12.40"
    visit(workspace, "Invoice review")
    assert payload(workspace)["review"]["difference"] == "+€3.85"


def test_replacing_generated_bill_discards_old_corrections(workspace):
    visit(workspace, "Create invoice")
    workspace.button(key="generate").click().run()
    initial = payload(workspace)
    assert initial["review"]["status"] == "match"
    workspace.session_state["pending_edit"] = {
        "revision": initial["editor"]["revision"],
        "action": "correct",
        "field": "lines.0.quantity",
        "value": "4",
        "reason": "Synthetic correction",
    }
    workspace.run()
    assert len(json.loads(payload(workspace)["report"])["changes"]) == 1
    visit(workspace, "Create invoice")
    workspace.checkbox(key="wrong_total").check().run()
    workspace.button(key="generate").click().run()
    updated = json.loads(payload(workspace)["report"])
    assert updated["changes"] == []
    assert [f["code"] for f in updated["current"]["findings"]] == ["gross_total"]
    assert len(workspace.selectbox(key="sample").options) == 1


def test_generated_review_observes_pdf_bytes_even_when_editor_disagrees(workspace, monkeypatch):
    # Replace the renderer's output with a different bill. No edited values should
    # flow into extraction, evidence, reconciliation or export outside the PDF.
    (order,) = read_orders(StringIO(CSV))
    other = create_draft(order, [LineEdit("9", "12.40"), LineEdit("3", "200")], language="en")
    document = invoice_pdf(other, number="BILL-697", issued=date(2026, 3, 11))
    monkeypatch.setattr("ui.creator.invoice_pdf", lambda *args, **kwargs: document)
    visit(workspace, "Create invoice")
    workspace.text_input(key="quantity_0").set_value("1").run()
    workspace.button(key="generate").click().run()
    result = payload(workspace)
    assert result["review"]["difference"] == "+€24.80"
    assert result["review"]["lines"][0]["quantity"] == "9"
    assert json.loads(result["report"])["fields"]["invoice_number"]["original"] == "BILL-697"


def test_generated_scan_without_models_stays_unverified(workspace, monkeypatch, tmp_path):
    called = []

    def no_models(data, pages, *, engine):
        assert not pages[0].words
        called.append(engine)
        return recognize_pages(data, pages, engine=engine, models=tmp_path)

    monkeypatch.setattr(app, "recognize_pages", no_models)
    visit(workspace, "Create invoice")
    workspace.segmented_control(key="format").set_value("Image-only scan").run()
    workspace.selectbox(key="engine").select("Tesseract").run()
    workspace.button(key="generate").click().run()
    result = payload(workspace)
    assert called == ["tesseract"]
    assert result["review"]["status"] == "review"
    assert result["ocrError"] and not result["rows"]
    assert workspace.download_button[0].label == "Download PDF"


def test_empty_draft_and_invalid_amount_are_recoverable(workspace):
    visit(workspace, "Create invoice")
    workspace.selectbox(key="action_0").select("Omit")
    workspace.selectbox(key="action_1").select("Omit").run()
    assert workspace.error and all(b.key != "generate" for b in workspace.button)
    workspace.selectbox(key="action_0").select("Duplicate").run()
    workspace.text_input(key="price_0").set_value("1,000").run()
    assert "L-8" in workspace.error[0].value
    workspace.button(key="reset").click().run()
    assert not workspace.error
    assert all(w.value == "Include" for w in workspace.selectbox)


def test_order_changes_reset_draft_and_missing_order_blocks_generation(workspace):
    visit(workspace, "Create invoice")
    workspace.text_input(key="price_0").set_value("30").run()
    app.ORDER_FILE.write_text(CSV.replace("12.40", "23.15"), encoding="utf-8")
    workspace.run()
    assert workspace.text_input(key="price_0").value == "23.15"
    app.ORDER_FILE.write_text("invalid", encoding="utf-8")
    for section in ("Create invoice", "Purchase order"):
        visit(workspace, section)
        assert workspace.warning
        assert not workspace.download_button and not workspace.text_input
    visit(workspace, "About & benchmarks")
    assert any("21 / 21" in element.value for element in workspace.html)
