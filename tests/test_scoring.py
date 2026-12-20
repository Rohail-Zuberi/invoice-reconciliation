from decimal import Decimal

from benchmarks.score_ocr import align, outcome, region_text
from invoice_lens.domain import Box, Evidence, InvoiceLine, Reading


def line(sku: str, quantity: int, amount: str) -> InvoiceLine:
    evidence = (
        Evidence(
            page=1, text="sample", method="pdf", box=Box(left=0.1, top=0.2, right=0.2, bottom=0.3)
        ),
    )

    def reading(value):
        return Reading(original=value, evidence=evidence).model_dump()

    return InvoiceLine(
        sku=reading(sku),
        quantity=reading(str(quantity)),
        unit_price_net=reading("3"),
        line_net=reading(amount),
    )


def test_scorer_reorders_by_product_without_selecting_by_price():
    first, second, other = line("P", 1, "6"), line("Q", 2, "3"), line("R", 1, "3")
    pairs, extra = align(
        [{"sku": "P", "line_net": "3"}, {"sku": "Q", "line_net": "6"}], (second, first, other)
    )
    assert pairs == [first, second] and extra == 1
    assert outcome(first.line_net.value, "3") == "wrong"
    assert outcome(None, "0.00") == "unknown"
    assert outcome(Decimal("0"), "0.00") == "correct"
    assert align([{"sku": "P"}], (first, first)) == ([None], 2)


def test_uncoded_rows_have_ordered_gaps_with_no_amount_peeking():
    first, last = line("P", 1, "6"), line("Q", 3, "6")
    expected = [{"quantity": i, "line_net": str(3 * i)} for i in [1, 2, 3]]
    assert align(expected, (first, last)) == ([first, None, last], 0)


def test_diagnostics_use_display_coordinates_and_ignore_outside_values():
    word = line("P", 1, "6").sku.evidence[0]
    assert region_text((word,), [100, 200, 200, 300]) == "sample"
    assert region_text((word,), [200, 300, 400, 500]) == ""
