from decimal import Decimal
from pathlib import Path

import pytest

from invoice_lens.documents import inspect_pdf
from invoice_lens.domain import Invoice, Number, PurchaseOrder, Reading
from invoice_lens.extraction import extract_invoice
from invoice_lens.layout import text_rows
from invoice_lens.orders import read_orders
from invoice_lens.reconciliation import reconcile, review_document
from invoice_lens.validation import validate
from ui.presenter import present

DATA = Path(__file__).resolve().parents[1] / "data"


@pytest.fixture(scope="module")
def order() -> PurchaseOrder:
    with (DATA / "purchase_orders.csv").open(newline="", encoding="utf-8-sig") as file:
        (po,) = read_orders(file)
    return po


@pytest.fixture(scope="module")
def invoice() -> Invoice:
    (page,) = inspect_pdf((DATA / "invoices/INV-2601.pdf").read_bytes())
    return extract_invoice(page.words)


@pytest.mark.parametrize(
    ("name", "status", "delta", "exceptions"),
    [
        ("INV-2601.pdf", "match", "0.00", set()),
        (
            "RE-2602.pdf",
            "review",
            "0.00",
            {
                ("DS-220", "unit_price_mismatch", "88,00", "-40.00"),
                ("KB-100", "quantity_mismatch", "52", "40.00"),
            },
        ),
        (
            "INV-2603.pdf",
            "review",
            "13.50",
            {
                ("MS-410", "unit_price_mismatch", "12.95", "13.50"),
            },
        ),
    ],
)
def test_digital_end_to_end(tmp_path, order, name, status, delta, exceptions):
    renamed = tmp_path / "unrelated.pdf"
    renamed.write_bytes((DATA / "invoices" / name).read_bytes())
    pages = inspect_pdf(renamed.read_bytes())
    result = review_document(pages, [order], required_rate=Decimal("19"))
    assert result.status == status
    assert result.invoice_minus_po_net == Decimal(delta)
    assert len(result.comparisons) == 4
    by_sku = {line.sku: line.line_delta_net for line in result.comparisons}
    assert {
        (f.sku, f.code, f.evidence[0].text, str(by_sku[f.sku])) for f in result.findings
    } == exceptions
    assert all(f.kind == "discrepancy" for f in result.findings)
    assert sum(by_sku.values()) == Decimal(delta)


def test_scan_and_partial_documents_never_clear(order):
    scan = inspect_pdf((DATA / "invoices/RE-2604.pdf").read_bytes())
    digital = inspect_pdf((DATA / "invoices/INV-2601.pdf").read_bytes())
    for pages, reason in [(scan, "ocr_required"), (digital + scan, "page_count")]:
        result = review_document(pages, [order])
        assert result.status == "review" and result.invoice is None
        assert result.findings[0].code == reason
        assert result.invoice_minus_po_net is None


def test_reordered_rows_and_changed_order_do_not_change_invoice(order, invoice):
    flipped = order.model_copy(update={"lines": tuple(reversed(order.lines))})
    assert reconcile(invoice, [flipped]).status == "match"
    first, *rest = order.lines
    # Both fields differ. One line has a single signed net difference.
    changed = first.model_copy(update={"quantity": Decimal("51"), "unit_price_net": Decimal("19")})
    revised = order.model_copy(update={"lines": (changed, *rest)})
    result = reconcile(invoice, [revised])
    assert result.invoice == invoice
    assert [f.code for f in result.findings] == ["quantity_mismatch", "unit_price_mismatch"]
    assert result.invoice_minus_po_net == Decimal("31.00")
    assert sum(c.line_delta_net for c in result.comparisons) == Decimal("31.00")
    cards = present(result, [])["findings"]
    assert [card["delta"] for card in cards] == ["+€31.00", None]


def test_missing_quantity_cannot_be_filled_from_order(order):
    (page,) = inspect_pdf((DATA / "invoices/INV-2601.pdf").read_bytes())
    words = [w for w in page.words if w.text != "50"]
    invoice = extract_invoice(words)
    line = invoice.lines[0]
    assert line.quantity.value is None and line.unit_price_net.value == Decimal("20.00")
    review = reconcile(invoice, [order])
    assert review.status == "review"
    assert review.findings[0].kind == "evidence"
    assert review.comparisons[0].line_delta_net is None


@pytest.mark.parametrize(
    "field,value",
    [("currency", "GBP"), ("supplier_id", "SUP-OTHER"), ("po_number", "PO-UNRELATED")],
)
def test_identity_mismatch_blocks_comparison(invoice, order, field, value):
    other = order.model_copy(update={field: value})
    result = reconcile(invoice, [other])
    assert result.status == "review"
    assert not result.comparisons and result.invoice_minus_po_net is None
    code = "order_unavailable" if field == "po_number" else field
    assert [f.code for f in result.findings] == [code]


def test_missing_or_ambiguous_orders_are_not_discrepancies(invoice, order):
    for orders in ([], [order, order]):
        result = reconcile(invoice, orders)
        assert result.order is None and result.status == "review"
        assert [f.kind for f in result.findings] == ["order"]


def test_missing_unexpected_and_duplicate_rows(invoice, order):
    first, second, *rest = invoice.lines
    changed = first.model_copy(update={"sku": first.sku.correct("NEW", "SKU verified")})
    other = invoice.model_copy(update={"lines": (changed, second, *rest)})
    result = reconcile(other, [order])
    assert result.invoice_minus_po_net == 0 and result.status == "review"
    assert {f.code for f in result.findings} == {"missing_sku", "unexpected_sku"}
    for side in ("invoice", "order"):
        doc, po = invoice, order
        if side == "invoice":
            doc = invoice.model_copy(update={"lines": (first, first, *rest)})
        else:
            po = order.model_copy(update={"lines": (*order.lines, order.lines[0])})
        result = reconcile(doc, [po])
        assert result.status == "review"
        assert any("duplicate" in f.code for f in result.findings)
        assert first.sku.value not in {c.sku for c in result.comparisons}


def test_bad_total_even_when_order_matches(invoice, order):
    bad = invoice.gross_total.correct(Decimal("4000.00"), "Test incorrect print")
    review = reconcile(invoice.model_copy(update={"gross_total": bad}), [order])
    assert review.status == "review"
    assert [f.code for f in review.findings] == ["gross_total"]
    assert review.findings[0].expected == Decimal("4075.75")


def test_correcting_an_ocr_error_preserves_real_discrepancies(order):
    (page,) = inspect_pdf((DATA / "invoices/RE-2602.pdf").read_bytes())
    words = [
        w.model_copy(update={"text": "S2", "method": "paddleocr", "confidence": 0.99})
        if w.text == "52"
        else w
        for w in page.words
    ]
    invoice = extract_invoice(words)
    broken = next(line for line in invoice.lines if line.quantity.value is None)
    assert any(f.kind == "evidence" for f in reconcile(invoice, [order]).findings)
    fixed = broken.model_copy(
        update={"quantity": broken.quantity.correct(Decimal("52"), "Checked PDF")}
    )
    corrected = invoice.model_copy(
        update={"lines": tuple(fixed if line == broken else line for line in invoice.lines)}
    )
    result = reconcile(corrected, [order])
    assert result.status == "review"
    assert {f.code for f in result.findings} == {"unit_price_mismatch", "quantity_mismatch"}
    assert fixed.quantity.evidence[0].text == "S2"
    assert fixed.quantity.original is None and fixed.quantity.value == 52
    assert not list(validate(corrected))
    assert present(result, text_rows(words))["difference"] == "€0.00"


def test_derived_price_cannot_verify_a_match(invoice, order):
    first, *rest = invoice.lines
    derived = Reading[Number](original=Decimal("20.00"), derived_from=("line_net", "quantity"))
    line = first.model_copy(update={"unit_price_net": derived})
    review = reconcile(invoice.model_copy(update={"lines": (line, *rest)}), [order])
    assert review.status == "review" and review.findings[0].kind == "evidence"


def test_missing_table_is_not_a_confirmed_billing_discrepancy(invoice, order):
    incomplete = invoice.model_copy(update={"lines": ()})
    result = reconcile(incomplete, [order])
    assert [issue.code for issue in result.findings] == ["empty_table"]
    assert result.status == "review"


def test_conflicting_currency_on_a_line_stops_a_false_match(order):
    (page,) = inspect_pdf((DATA / "invoices/INV-2601.pdf").read_bytes())
    words = [
        w.model_copy(update={"text": "£20.00"}) if w.text == "20.00" else w for w in page.words
    ]
    doc = extract_invoice(words)
    review = reconcile(doc, [order])
    assert review.status == "review"
    assert review.findings[0].kind == "unsupported"
    assert review.findings[0].evidence[0].text == "£20.00"


def test_orderless_scan_reports_both_blockers():
    pages = inspect_pdf((DATA / "invoices/RE-2604.pdf").read_bytes())
    result = review_document(pages, [])
    assert result.status == "review"
    assert {f.code for f in result.findings} == {"ocr_required", "order_unavailable"}
