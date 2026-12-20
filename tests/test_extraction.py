from datetime import date
from decimal import Decimal
from io import StringIO

import pytest

from invoice_lens.domain import Box, Evidence
from invoice_lens.extraction import extract_invoice
from invoice_lens.normalization import parse_date, parse_number
from invoice_lens.orders import read_orders
from invoice_lens.reconciliation import reconcile
from invoice_lens.validation import validate


@pytest.mark.parametrize(
    "raw,locale,expected",
    [
        ("1,000.00", "en", "1000.00"),
        ("1.000,00", "de", "1000.00"),
        ("£49.95", None, "49.95"),
        ("0,00", "de", "0.00"),
        ("−20,50", "de", "-20.50"),
        ("1.000", None, None),
        ("1,000", None, None),
        ("1,000", "en", "1000"),
        ("1.000", "de", "1000"),
        ("1,20.00", "en", None),
        ("1.250,00", "en", None),
        ("2O.00", "en", None),
    ],
)
def test_number_formats(raw, locale, expected):
    value = parse_number(raw, locale)
    assert value == (Decimal(expected) if expected is not None else None)


def test_dates_require_consistent_context():
    assert parse_date("11.12.2026", "de") == date(2026, 12, 11)
    assert parse_date("11 Dec 2026", "en") == date(2026, 12, 11)
    assert parse_date("2026-12-11") == date(2026, 12, 11)
    assert parse_date("11/12/2026", "en") is None
    assert parse_date("29.02.2025", "de") is None


def _grid(rows: list[str], shift: float = 0.0) -> list[Evidence]:
    """Make synthetic tokens with independent positions, shuffled into reverse order."""
    words = []
    for y, row in enumerate(rows):
        for column, cell in enumerate(row.split("|")):
            x = 0.02 + column * 0.18 + shift
            for token in cell.split():
                end = x + len(token) * 0.007
                words.append(
                    Evidence(
                        page=1,
                        text=token,
                        method="pdf",
                        box=Box(left=x, top=y * 0.055, right=end, bottom=y * 0.055 + 0.02),
                    )
                )
                x = end + 0.005
    return words[::-1]


def test_offsetting_differences_without_local_files():
    orders = read_orders(
        StringIO(
            "po_number,supplier_id,currency,sku,description_en,description_de,quantity,unit_price_net\n"
            "ABC9,S7,EUR,P1,Pens,Stifte,5,2.00\n"
            "ABC9,S7,EUR,P2,Paper,Papier,2,7.00\n"
        )
    )
    doc = extract_invoice(
        _grid(
            [
                "Rechnungsnummer R7",
                "Bestellnummer ABC9",
                "Rechnungsdatum 14.11.2025",
                "Währung EUR",
                "Lieferantennummer S7",
                "Art.-Nr.|Bezeichnung|Menge|Einzelpreis|Gesamt",
                "P2|Papier|2|6,00|12,00",
                "P1|Stifte|6|2,00|12,00",
                "Nettobetrag 24,00",
                "MwSt. 19 % 4,56",
                "Brutto 28,56",
            ]
        )
    )
    result = reconcile(doc, orders)
    assert result.status == "review" and result.invoice_minus_po_net == 0
    assert [(f.sku, f.code) for f in result.findings] == [
        ("P2", "unit_price_mismatch"),
        ("P1", "quantity_mismatch"),
    ]
    assert [pair.line_delta_net for pair in result.comparisons] == [-2, 2]


@pytest.mark.parametrize("shift", [0.0, 0.11])
def test_freight_with_other_column_order_and_no_known_po(shift):
    words = _grid(
        [
            "Invoice no. W42",
            "Invoice date 20 Dec 2026",
            "Currency GBP",
            "Supplier ID ACME",
            "Purchase order no. ORDER7",
            "Description|Product code|Unit price|Quantity|Amount",
            "Paper|PX|12.01|1|12.01",
            "Ink|IX|3.00|3|9.00",
            "Subtotal 21.01",
            "Carriage 3.90",
            "Net total 24.91",
            "VAT 20% 4.98",
            "Total £ 29.89",
        ],
        shift,
    )
    doc = extract_invoice(words)
    assert [line.sku.value for line in doc.lines] == ["PX", "IX"]
    assert doc.subtotal_net.value == Decimal("21.01")
    assert doc.carriage_net.value == Decimal("3.90")
    assert doc.net_total.value == Decimal("24.91")
    assert doc.vat_breakdown[0].rate_percent.value == Decimal("20")
    assert list(validate(doc)) == []
    assert [f.code for f in reconcile(doc, []).findings] == ["order_unavailable"]
    assert [f.code for f in validate(doc, required_rate=Decimal("19"))] == ["vat_rate"]


def test_multiple_vat_rates_and_hidden_ids():
    words = _grid(
        [
            "Rechnungsnummer XXXX",
            "Bestellnummer",
            "Rechnungsdatum 28.09.2025",
            "Währung EUR",
            "Lieferantennummer AB",
            "Art.-Nr.|Bezeichnung|Menge|Einzelpreis|Gesamt",
            "A2|Gerät|1|100,00|100,00",
            "B4|Versorgung|2|25,00|50,00",
            "Nettobetrag 150,00",
            "MwSt. 16 % 100,00 16,00",
            "MwSt. 19 % 50,00 9,50",
            "Brutto 175,50",
        ]
    )
    doc = extract_invoice(words)
    assert doc.invoice_number.value is None and doc.po_number.value is None
    assert doc.invoice_number.unknown_reason == "redacted"
    assert doc.vat.value == Decimal("25.50")
    assert len(doc.vat.derived_from) == 2 and not doc.vat.evidence
    assert [f.kind for f in validate(doc)] == ["evidence", "evidence"]
    altered = [w.model_copy(update={"text": "10,00"}) if w.text == "9,50" else w for w in words]
    codes = {f.code for f in validate(extract_invoice(altered))}
    assert {"tax_amount", "gross_total"} <= codes


def test_incomplete_and_bad_charge_rows_block_arithmetic():
    rows = [
        "Invoice no. ABC",
        "Invoice date 20 Dec 2026",
        "Currency GBP",
        "Supplier ID XYZ",
        "Purchase order P9",
        "SKU|Description|Qty|Unit price|Amount",
        "AB|Product|3|2.00|5.00",
        "Subtotal 4.00",
        "Carriage ?",
        "Net total 5.00",
        "VAT 20% 1.00",
        "Total 6.00",
    ]
    doc = extract_invoice(_grid(rows))
    assert doc.carriage_net.value is None
    assert {f.code for f in validate(doc)} == {"line_net", "subtotal", "unverified_field"}


def test_horizontal_headings_wrapped_description_and_freight():
    doc = extract_invoice(
        _grid(
            [
                "Invoice No.|Invoice date|Payment due date",
                "X7|27/03/2026|28/04/2026",
                "Product|Description|Qty|Unit Price|Total",
                "ZX|Paper|3|£5.00|£15.00",
                "|Recycled",
                "Carriage|Insurance|Net Sales Total|£17.50",
                "£2.50|None",
                "VAT Total £3.50",
                "Rate|Goods Value|VAT Value",
                "20%|£17.50|£3.50|Total £21.00",
            ]
        )
    )
    assert doc.invoice_number.value == "X7"
    assert doc.invoice_date.value == date(2026, 3, 27)
    assert doc.currency.value == "GBP"
    (line,) = doc.lines
    assert (line.sku.value, line.line_net.value) == ("ZX", 15)
    assert doc.carriage_net.value == Decimal("2.50")
    assert doc.net_total.value == Decimal("17.50")
    assert doc.vat_breakdown[0].rate_percent.value == 20
    assert doc.gross_total.value == 21


def test_service_invoice_with_merged_ocr_labels_and_named_month():
    words = _grid(
        [
            "Rechnung A-42",
            "Köln, 7. März 2026",
            "Position|Beschreibung|Gesamt",
            "1|Beratung|100,00",
            "Summe netto 100,00",
            "TAX|19,00",
            "GROSS|119,00",
        ]
    )
    labels = {"TAX": "zzgl. Umsatzsteuer 19 %", "GROSS": "Brutto (EUR)"}
    scan = [
        w.model_copy(update={"text": labels.get(w.text, w.text), "method": "paddleocr"})
        for w in words
    ]
    doc = extract_invoice(scan)
    assert doc.invoice_date.value == date(2026, 3, 7)
    assert doc.currency.value == "EUR"
    assert len(doc.lines) == 1 and doc.lines[0].line_net.value == 100
    assert doc.vat_breakdown[0].rate_percent.evidence[0].text == labels["TAX"]
    assert doc.vat.value == 19 and doc.gross_total.value == 119


def test_zero_note_without_price_does_not_hide_a_priced_zero():
    doc = extract_invoice(
        _grid(
            [
                "Quantity|Details|Unit price|Net",
                "1|Sample|£.00|£.00",
                "0|Collection||£.00",
                "Total Net Amount £.00",
            ]
        )
    )
    assert len(doc.lines) == 1 and doc.lines[0].line_net.value == 0
    assert any(w.text == "Collection" for w in doc.unparsed)
    assert doc.net_total.value == 0
    assert parse_number(".00") is None


def test_bad_rate_and_conflicting_currency_are_not_repaired():
    doc = extract_invoice(
        _grid(["Invoice no. T7", "Net total £10.00", "VAT 1O9% €1.90", "Total £11.90"])
    )
    assert doc.vat_breakdown[0].rate_percent.value is None
    assert doc.currency.value is None


def test_overlapping_date_value_can_escape_an_unrelated_address_row():
    def word(text, x, y):
        return Evidence(
            page=1,
            text=text,
            method="tesseract",
            box=Box(left=x, right=x + 0.12, top=y, bottom=y + 0.02),
        )

    address = word("Address", 0.05, 0.10)
    date_value = word("14.10.2026", 0.80, 0.109)
    label = word("Rechnungsdatum", 0.56, 0.112)
    assert extract_invoice([address, date_value, label]).invoice_date.value == date(2026, 10, 14)
    assert (
        extract_invoice([address, word("14.10.2026", 0.8, 0.07), label]).invoice_date.value is None
    )
