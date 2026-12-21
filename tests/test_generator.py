"""Exercise the PDF boundary with an independent, in-memory synthetic order."""

from datetime import date
from decimal import Decimal
from io import BytesIO, StringIO

import pytest
from pypdf import PdfReader

from invoice_lens.documents import inspect_pdf
from invoice_lens.generator import LineEdit, create_draft
from invoice_lens.invoice_pdf import invoice_pdf
from invoice_lens.orders import order_total, read_orders
from invoice_lens.reconciliation import review_document

SOURCE = """po_number,supplier_id,currency,sku,description_en,description_de,quantity,unit_price_net
AB-741,F-42,EUR,HT-730,Headset,Kopfhörer,3,14.50
AB-741,F-42,EUR,USB-56,Adapter,Adapter,2,520.00
"""
(ORDER,) = read_orders(StringIO(SOURCE))
ORIGINAL = [LineEdit("3", "14.50"), LineEdit("2", "520.00")]
ISSUED = date(2026, 3, 5)


def render(draft, *, scan=False):
    return invoice_pdf(draft, number="DEMO-142836", issued=ISSUED, scan=scan)


def review(draft):
    return review_document(inspect_pdf(render(draft)), (ORDER,), required_rate=Decimal("19"))


@pytest.mark.parametrize(
    ("language", "description", "net"),
    [("en", "Headset", "1,083.50"), ("de", "Kopfhörer", "1.083,50")],
)
def test_independent_pdf_round_trip(language, description, net):
    draft = create_draft(ORDER, ORIGINAL, language=language)
    (page,) = inspect_pdf(render(draft))
    assert page.ocr_reason is None
    assert {description, net} <= {w.text for w in page.words}
    result = review_document((page,), (ORDER,), required_rate=Decimal("19"))
    assert result.status == "match"
    assert result.invoice.invoice_date.value == ISSUED
    assert result.invoice.invoice_number.value == "DEMO-142836"
    assert result.invoice.vat.value == Decimal("205.87")  # 205.865 rounded half up
    assert result.invoice.gross_total.value == Decimal("1289.37")
    assert result.order_net == order_total(ORDER) == Decimal("1083.50")
    assert all(w.method == "pdf" for w in result.invoice.net_total.evidence)


@pytest.mark.parametrize("language", ["en", "de"])
def test_scans_require_ocr_and_never_clear_on_the_order_alone(language):
    data = render(create_draft(ORDER, ORIGINAL, language=language), scan=True)
    (sheet,) = PdfReader(BytesIO(data)).pages
    assert not sheet.extract_text()
    assert len(sheet.images) == 1
    (page,) = inspect_pdf(data)
    assert page.ocr_reason == "no_text" and not page.words
    result = review_document((page,), (ORDER,))
    assert result.status == "review"
    assert result.invoice is None


def test_changed_quantity_and_price_use_only_the_printed_values():
    draft = create_draft(ORDER, [LineEdit("4", "14,75"), ORIGINAL[1]], language="de")
    result = review(draft)
    assert result.status == "review"
    assert [(f.code, f.sku, f.observed) for f in result.findings] == [
        ("quantity_mismatch", "HT-730", Decimal("4")),
        ("unit_price_mismatch", "HT-730", Decimal("14.75")),
    ]
    assert [w.text for w in result.findings[1].evidence] == ["14,75"]
    assert result.invoice_minus_po_net == Decimal("15.50")
    assert ORDER.lines[0].unit_price_net == Decimal("14.50")
    assert ORDER.lines[0].quantity == 3


def test_zero_is_printed_and_an_omitted_row_is_absent():
    edits = [LineEdit("0", "0", "Duplicate"), LineEdit("", "", "Omit")]
    result = review(create_draft(ORDER, edits, language="en"))
    assert [(f.code, f.sku) for f in result.findings] == [
        ("missing_sku", "USB-56"),
        ("duplicate_sku", "HT-730"),
    ]
    assert len(result.invoice.lines) == 2
    assert all(
        line.quantity.value == line.unit_price_net.value == 0 for line in result.invoice.lines
    )
    assert result.invoice.gross_total.value == 0


@pytest.mark.parametrize(
    ("vat", "gross", "codes"),
    [
        (True, False, ["tax_amount"]),
        (False, True, ["gross_total"]),
        (True, True, ["tax_amount", "gross_total"]),
    ],
)
def test_deliberate_mistakes_are_independently_detected(vat, gross, codes):
    draft = create_draft(ORDER, ORIGINAL, language="de", incorrect_vat=vat, incorrect_gross=gross)
    result = review(draft)
    assert result.invoice_minus_po_net == 0
    assert result.status == "review"
    assert [finding.code for finding in result.findings] == codes
    assert result.invoice.vat.value == Decimal("205.87") + int(vat)
    assert result.invoice.gross_total.value == Decimal("1289.37") + int(vat) + int(gross)


@pytest.mark.parametrize("price", ["1.000,25", "1,000.25", "1000.25", "1000,25"])
def test_explicit_decimals_are_independent_of_print_language(price):
    result = review(create_draft(ORDER, [LineEdit("3", price), ORIGINAL[1]], language="de"))
    assert result.invoice.lines[0].unit_price_net.value == Decimal("1000.25")


@pytest.mark.parametrize(
    ("quantity", "price"),
    [
        ("", "2"),
        ("-1", "1"),
        ("4.25", "1"),
        ("10000", "1"),
        ("1", ""),
        ("1", "-0.01"),
        ("1", "2,500"),
        ("1", "2.0000"),
        ("1", "10000"),
        ("1", "1e2"),
        ("1", "NaN"),
        ("1", "€6.00"),
    ],
)
def test_invalid_or_ambiguous_values_block_generation(quantity, price):
    with pytest.raises(ValueError, match="HT-730"):
        create_draft(ORDER, [LineEdit(quantity, price), ORIGINAL[1]], language="en")


def test_no_silent_drops_or_truncation_on_one_page():
    with pytest.raises(ValueError, match="printed rows"):
        create_draft(ORDER, [LineEdit("", "", "Omit")] * 2, language="de")
    large = ORDER.model_copy(update={"lines": ORDER.lines * 3})
    with pytest.raises(ValueError, match="printed rows"):
        create_draft(large, [LineEdit("1", "1", "Duplicate")] * 6, language="en")
    with pytest.raises(ValueError):
        create_draft(ORDER, ORIGINAL[:1], language="en")
    long = ORDER.model_copy(update={"supplier_id": "W" * 100})
    with pytest.raises(ValueError, match="does not fit"):
        render(create_draft(long, ORIGINAL, language="en"))


def test_maximum_eight_rows_fit_without_losing_amounts():
    order = ORDER.model_copy(update={"lines": ORDER.lines * 2})
    draft = create_draft(order, [LineEdit("9999", "9999.99", "Duplicate")] * 4, language="en")
    result = review(draft)
    assert len(result.invoice.lines) == 8
    assert result.invoice.gross_total.value == Decimal("951903848.10")
    assert all(line.line_net.value == Decimal("99989900.01") for line in result.invoice.lines)
