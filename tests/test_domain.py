from decimal import Decimal
from io import StringIO
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from invoice_lens.domain import Box, Evidence, Number, Reading
from invoice_lens.orders import read_orders

CSV = Path(__file__).resolve().parents[1] / "data" / "purchase_orders.csv"
BOX = Box(left=0.1, top=0.2, right=0.4, bottom=0.3)
OBSERVATION = Evidence(page=1, box=BOX, text="12,95", method="pdf")


def test_original_source_and_all_corrections_survive_export() -> None:
    source = Evidence(page=2, box=BOX, text="S2", method="paddleocr", confidence=0.72)
    original = Reading[Number](original=None, evidence=(source,), unknown_reason="unreadable")
    first = original.correct(Decimal("51"), "Transcription")
    revised = first.correct(Decimal("52"), "Checked the second digit")
    assert original.value is None and not original.corrections
    assert first.value == 51 and revised.value == 52
    restored = Reading[Number].model_validate_json(revised.model_dump_json())
    assert restored.evidence == (source,)
    assert restored.original is None
    assert [c.value for c in restored.corrections] == [51, 52]


def test_zero_is_distinct_from_unknown() -> None:
    zero = Evidence(page=1, box=BOX, text="0,00", method="pdf")
    assert Reading[Number](original="0.00", evidence=(zero,)).value == 0
    assert Reading[Number](original=None, unknown_reason="missing").value is None


def test_refuse_untraceable_or_hidden_values() -> None:
    with pytest.raises(ValidationError):
        Reading[Number](original="10")
    with pytest.raises(ValidationError):
        Reading[str](original=None)
    hidden = Reading[str](original=None, unknown_reason="redacted")
    with pytest.raises(ValidationError):
        hidden.correct("guess", "Order")
    derived = Reading[Number](original="2.00", derived_from=("line.quantity", "line.price"))
    with pytest.raises(ValidationError):
        derived.correct(Decimal("3.00"), "Override")


@pytest.mark.parametrize("value", [12.95, True, "NaN", "Infinity", "", "12,95"])
def test_reject_inexact_or_unnormalized_numbers(value: object) -> None:
    with pytest.raises(ValidationError):
        Reading[Number](original=value, evidence=(OBSERVATION,))


@given(st.decimals(min_value=0, max_value=1_000_000, places=2))
def test_money_preserves_cents_in_json(value: Decimal) -> None:
    source = Evidence(page=1, box=BOX, text=str(value), method="pdf")
    item = Reading[Number](original=str(value), evidence=(source,))
    assert item.model_dump(mode="json")["original"] == str(value)
    assert Reading[Number].model_validate_json(item.model_dump_json()).value == value


def test_invalid_box_and_confidence() -> None:
    with pytest.raises(ValidationError):
        Box(left=0.2, top=0.25, right=0.1, bottom=0.9)
    with pytest.raises(ValidationError):
        Evidence(page=1, box=BOX, text="xyz", method="pdf", confidence=1)
    with pytest.raises(ValidationError):
        Evidence(page=1, box=BOX, text="xyz", method="tesseract", confidence=92)


def test_load_supplied_order() -> None:
    with CSV.open(encoding="utf-8-sig", newline="") as stream:
        (order,) = read_orders(stream)
    assert (order.po_number, order.supplier_id, order.currency) == ("PO-2026-041", "SUP-031", "EUR")
    assert len(order.lines) == 4
    net = sum(line.quantity * line.unit_price_net for line in order.lines)
    assert net == Decimal("3425.00")


def test_keep_duplicate_skus_and_refuse_conflicts() -> None:
    header, row, *_ = CSV.read_text(encoding="utf-8-sig").splitlines()
    (order,) = read_orders(StringIO("\n".join([header, row, row])))
    assert len(order.lines) == 2
    for bad in (row.replace("EUR", "GBP"), row.replace("SUP-031", "other"), row + ",extra"):
        with pytest.raises(ValueError):
            read_orders(StringIO("\n".join([header, row, bad])))
