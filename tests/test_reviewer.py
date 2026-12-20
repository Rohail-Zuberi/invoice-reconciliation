from decimal import Decimal
from pathlib import Path

import pytest

from invoice_lens.documents import inspect_pdf
from invoice_lens.domain import Box, Evidence, Number, Reading, TaxLine
from invoice_lens.extraction import extract_invoice
from invoice_lens.orders import read_orders
from invoice_lens.reconciliation import reconcile, review_document
from invoice_lens.report import ReviewReport, build_report
from invoice_lens.reviewer import EditError, ReviewSession, fields

DATA = Path(__file__).resolve().parents[1] / "data"
RATE = Decimal("19")


@pytest.fixture(scope="module")
def orders():
    with (DATA / "purchase_orders.csv").open(newline="", encoding="utf-8-sig") as file:
        return read_orders(file)


@pytest.fixture(scope="module")
def session():
    (page,) = inspect_pdf((DATA / "invoices/INV-2601.pdf").read_bytes())
    return ReviewSession(invoice=extract_invoice(page.words))


def correct(session, field, value):
    return session.apply(
        {
            "revision": session.revision,
            "action": "correct",
            "field": field,
            "value": value,
            "reason": "Checked the printed field",
        }
    )


def restore(session, field):
    return session.apply({"revision": session.revision, "action": "restore", "field": field})


def test_misread_order_id_reveals_real_discrepancies_and_exports_the_audit(orders):
    (page,) = inspect_pdf((DATA / "invoices/RE-2602.pdf").read_bytes())
    initial = extract_invoice(page.words)
    (po_word,) = initial.po_number.evidence
    bad = po_word.model_copy(
        update={"text": "P0-2026-041", "method": "tesseract", "confidence": 0.76}
    )
    scan = page.model_copy(update={"words": tuple(bad if w == po_word else w for w in page.words)})
    before = review_document((scan,), orders, required_rate=RATE)
    assert [issue.code for issue in before.findings] == ["order_unavailable"]
    session = ReviewSession(invoice=before.invoice)
    changed = correct(session, "po_number", "PO-2026-041")
    after = reconcile(changed.invoice, orders, required_rate=RATE)
    assert after.status == "review" and after.invoice_minus_po_net == 0
    assert {i.code for i in after.findings} == {"unit_price_mismatch", "quantity_mismatch"}
    assert session.invoice.po_number.value == "P0-2026-041"
    assert changed.invoice.po_number.evidence == (bad,)
    report = build_report(before, after, (scan,), required_rate=RATE)
    assert ReviewReport.model_validate_json(report.model_dump_json()) == report
    data = report.model_dump(mode="json")
    assert data["current"]["invoice_minus_po_net"] == "0.00"
    assert data["current"]["line_deltas_net"]["DS-220"] == "-40.00"
    assert data["current"]["line_deltas_net"]["KB-100"] == "40.00"
    assert data["initial"]["findings"][0]["fields"] == ["po_number"]
    assert data["fields"]["po_number"]["evidence"][0] == bad.model_dump(mode="json")
    (change,) = report.changes
    assert change.previous == "P0-2026-041" and change.value == "PO-2026-041"
    assert change.at.utcoffset().total_seconds() == 0
    assert change.reason == "Checked the printed field"


@pytest.mark.parametrize(
    "path,value",
    [
        ("invoice_date", "2026-12-21"),
        ("currency", "gbp"),
        ("supplier_id", "SUP-100"),
        ("invoice_number", "A/73"),
        ("net_total", "1.000,00"),
        ("gross_total", "1,000.00"),
        ("lines.1.sku", "X23"),
        ("lines.1.quantity", "21"),
        ("lines.1.unit_price_net", "0,1250"),
        ("lines.1.line_net", "0"),
        ("vat_breakdown.0.rate_percent", "7%"),
    ],
)
def test_visible_inputs_survive_session_roundtrip_and_restore(session, path, value):
    edited = correct(session, path, value)
    assert edited.revision != session.revision
    saved = ReviewSession.model_validate_json(edited.model_dump_json())
    assert edited == saved
    restored = restore(saved, path)
    original = next(f.reading for f in fields(session.invoice) if f.path == path)
    after = next(f.reading for f in fields(restored.invoice) if f.path == path)
    assert after.value == after.original == original.value
    assert after.evidence == original.evidence
    assert [x.action for x in after.corrections] == ["correct", "restore"]


@pytest.mark.parametrize(
    "path,value",
    [
        ("order.lines.0.quantity", "2"),
        ("lines.-1.quantity", "2"),
        ("lines.01.sku", "XX9"),
        ("currency", "EU"),
        ("po_number", "[redacted]"),
        ("supplier_id", "<img>"),
        ("gross_total", "1,000"),
        ("net_total", "100.0099"),
        ("invoice_date", "2026-02-31"),
        ("invoice_date", "06/07/2026"),
        ("lines.0.quantity", "1e4"),
        ("lines.1.quantity", "NaN"),
        ("lines.0.unit_price_net", "£2.45"),
        ("vat_breakdown.0.rate_percent", "101"),
        ("vat", "1.00"),
        ("carriage_net", "0"),
        ("lines.0.quantity", "50"),
    ],
)
def test_no_arbitrary_paths_guesses_ambiguous_values_or_noops(session, path, value):
    with pytest.raises(EditError):
        correct(session, path, value)


def test_invalid_or_stale_requests_are_atomic(session, orders):
    payload = dict(
        field="lines.0.quantity",
        action="correct",
        value="53",
        reason="Checked row",
        revision=session.revision,
    )
    for extra in (
        dict(value=12.95),
        dict(reason="  "),
        dict(reason="a" * 241),
        dict(revision="old"),
        dict(at="2001-01-01"),
        dict(action="clear"),
    ):
        with pytest.raises(EditError):
            session.apply(payload | extra)
    edited = session.apply(payload)
    with pytest.raises(EditError):
        edited.apply(payload)
    assert reconcile(session.invoice, orders).status == "match"
    assert {i.code for i in reconcile(edited.invoice, orders).findings} == {
        "line_net",
        "quantity_mismatch",
    }


def test_correction_of_unreadable_value_can_be_reversed(orders):
    (page,) = inspect_pdf((DATA / "invoices/INV-2601.pdf").read_bytes())
    words = [w.model_copy(update={"text": "5O"}) if w.text == "50" else w for w in page.words]
    session = ReviewSession(invoice=extract_invoice(words))
    assert session.invoice.lines[0].quantity.value is None
    changed = correct(session, "lines.0.quantity", "50")
    assert reconcile(changed.invoice, orders, required_rate=RATE).status == "match"
    undone = restore(changed, "lines.0.quantity")
    assert undone.invoice.lines[0].quantity.value is None
    assert reconcile(undone.invoice, orders).status == "review"


def test_duplicate_sku_does_not_redirect_a_subsequent_correction(session, orders):
    duplicate = correct(session, "lines.1.sku", session.invoice.lines[0].sku.value)
    changed = correct(duplicate, "lines.1.quantity", "31")
    assert changed.invoice.lines[0].quantity.value == 50
    assert changed.invoice.lines[1].quantity.value == 31
    assert "duplicate_sku" in {i.code for i in reconcile(changed.invoice, orders).findings}
    fixed = restore(changed, "lines.1.sku")
    assert fixed.invoice.lines[1].quantity.value == 31


def test_single_printed_vat_has_one_edit_and_gross_remains_observed(session, orders):
    changed = correct(session, "vat_breakdown.0.vat", "650,76")
    invoice = changed.invoice
    assert invoice.vat == invoice.vat_breakdown[0].vat
    assert invoice.gross_total == session.invoice.gross_total
    before, after = (reconcile(s.invoice, orders, required_rate=RATE) for s in (session, changed))
    assert {i.code for i in after.findings} == {"tax_amount", "gross_total"}
    report = build_report(before, after, ())
    assert len(report.changes) == 1
    assert report.fields["vat"].alias == "vat_breakdown.0.vat"


def test_mixed_tax_recalculates_derived_total_only(session):
    def observed(value):
        source = Evidence(
            page=1, box=Box(left=0, top=0, right=0.3, bottom=0.1), text=value, method="pdf"
        )
        return Reading[Number](original=Decimal(value), evidence=(source,))

    taxes = (
        TaxLine(rate_percent=observed("7"), base_net=observed("100.00"), vat=observed("7.00")),
        TaxLine(rate_percent=observed("19"), base_net=observed("50.00"), vat=observed("9.00")),
    )
    total = Reading[Number](
        original=Decimal("16"), derived_from=("vat_breakdown.0.vat", "vat_breakdown.1.vat")
    )
    initial = ReviewSession(
        invoice=session.invoice.model_copy(update={"vat_breakdown": taxes, "vat": total})
    )
    changed = correct(initial, "vat_breakdown.1.vat", "9.50")
    assert changed.invoice.vat.value == Decimal("16.50")
    assert changed.invoice.vat.derived_from == total.derived_from
    assert initial.invoice.vat.value == 16
    with pytest.raises(EditError):
        correct(changed, "vat", "19.00")
    hidden = Reading[str](original=None, unknown_reason="redacted", evidence=taxes[0].vat.evidence)
    redacted = ReviewSession(invoice=session.invoice.model_copy(update={"invoice_number": hidden}))
    with pytest.raises(EditError):
        correct(redacted, "invoice_number", "INV-999")


def test_report_for_unavailable_ocr_is_safe_to_download():
    (page,) = inspect_pdf((DATA / "invoices/RE-2604.pdf").read_bytes())
    failed = page.model_copy(update={"ocr_error": "models_missing"})
    review = review_document((failed,), ())
    report = build_report(review, review, (failed,))
    assert report.current.status == "review"
    assert not report.fields and not report.changes
    assert report.pages[0].ocr_error == "models_missing"
    assert report.order is None and report.current.invoice_minus_po_net is None


def test_unreadable_tax_never_produces_a_partial_total(session):
    tax = session.invoice.vat_breakdown[0]
    broken = Reading[Number](original=None, unknown_reason="unreadable", evidence=tax.vat.evidence)
    two = (tax, tax.model_copy(update={"vat": broken}))
    missing = Reading[Number](original=None, unknown_reason="missing")
    base = session.invoice.model_copy(update={"vat_breakdown": two, "vat": missing})
    current = correct(ReviewSession(invoice=base), "vat_breakdown.1.vat", "2,50")
    assert current.invoice.vat.value == tax.vat.value + Decimal("2.50")
    assert len(current.invoice.vat.derived_from) == 2
    assert restore(current, "vat_breakdown.1.vat").invoice.vat.value is None


def test_separately_printed_vat_total_is_never_overwritten(session, orders):
    separate = Reading[Number](
        original=session.invoice.vat.value,
        evidence=(
            Evidence(
                page=1,
                box=Box(left=0.4, top=0.4, right=0.6, bottom=0.5),
                text="650.75",
                method="pdf",
            ),
        ),
    )
    invoice = session.invoice.model_copy(update={"vat": separate})
    changed = correct(ReviewSession(invoice=invoice), "vat_breakdown.0.vat", "651")
    assert changed.invoice.vat == separate
    assert {issue.code for issue in reconcile(changed.invoice, orders).findings} == {
        "tax_amount",
        "vat_total",
    }
