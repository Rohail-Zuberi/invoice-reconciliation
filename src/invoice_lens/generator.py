"""Build a one-page synthetic bill. Nothing here supplies readings to the extractor."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from .domain import PurchaseOrder
from .normalization import Locale, parse_number
from .validation import ZERO, cents

DEMO_RATE = Decimal("19")
MAX_ROWS = 8
type Action = Literal["Include", "Omit", "Duplicate"]


@dataclass(frozen=True)
class LineEdit:
    quantity: str
    price: str
    action: Action = "Include"


@dataclass(frozen=True)
class PrintedLine:
    sku: str
    description: str
    quantity: int
    unit_price: Decimal

    @property
    def net(self) -> Decimal:
        return cents(self.quantity * self.unit_price)


@dataclass(frozen=True)
class Draft:
    language: Locale
    po_number: str
    supplier_id: str
    currency: str
    lines: tuple[PrintedLine, ...]
    net: Decimal
    vat: Decimal
    gross: Decimal


def create_draft(
    order: PurchaseOrder,
    edits: Sequence[LineEdit],
    *,
    language: Locale,
    incorrect_vat: bool = False,
    incorrect_gross: bool = False,
) -> Draft:
    """Apply edits by row, preserving repeated SKUs. Never modify the order."""
    lines: list[PrintedLine] = []
    for item, edit in zip(order.lines, edits, strict=True):
        if edit.action == "Omit":
            continue
        if edit.action not in ("Include", "Duplicate"):
            raise ValueError("Choose Include, Duplicate or Omit for each product.")
        quantity = edit.quantity.strip()
        if not re.fullmatch(r"[0-9]{1,4}", quantity):
            raise ValueError(f"{item.sku} needs a whole quantity from 0 to 9999.")
        text = edit.price.strip()
        price = parse_number(text)
        if (
            not re.fullmatch(r"[0-9.,]+", text)
            or price is None
            or price > Decimal("9999.99")
            or re.search(r"[.,][0-9]{3,}$", text)
        ):
            raise ValueError(
                f"Enter a price from 0 to 9999.99 for {item.sku}, with at most two "
                "decimal places. Use a comma or a point and omit the currency."
            )
        line = PrintedLine(
            item.sku,
            item.description_de if language == "de" else item.description_en,
            int(quantity),
            price,
        )
        lines.append(line)
        if edit.action == "Duplicate":
            lines.append(line)
    if not 1 <= len(lines) <= MAX_ROWS:
        raise ValueError(f"Include between 1 and {MAX_ROWS} printed rows, counting duplicates.")

    net = sum((line.net for line in lines), ZERO)
    # A VAT error flows through to gross. The separate gross option breaks the addition.
    vat = cents(net * DEMO_RATE / 100) + int(incorrect_vat)
    gross = net + vat + int(incorrect_gross)
    return Draft(
        language, order.po_number, order.supplier_id, order.currency, tuple(lines), net, vat, gross
    )
