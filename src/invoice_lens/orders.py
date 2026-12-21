"""Import the supplied order format independently of invoice processing."""

import csv
import re
from decimal import Decimal
from typing import TextIO

from pydantic import ValidationError

from .domain import OrderLine, PurchaseOrder
from .validation import ZERO, cents


def order_total(order: PurchaseOrder) -> Decimal:
    return sum((cents(item.quantity * item.unit_price_net) for item in order.lines), ZERO)


def read_orders(source: TextIO) -> tuple[PurchaseOrder, ...]:
    reader = csv.DictReader(source, strict=True)
    header = ("po_number", "supplier_id", "currency")
    columns = {*header, *OrderLine.model_fields}
    if not reader.fieldnames or sorted(reader.fieldnames) != sorted(columns):
        raise ValueError("Unexpected purchase order columns")

    orders: dict[str, list[OrderLine]] = {}
    identities: dict[str, tuple[str, str]] = {}
    try:
        for row in reader:
            if None in row or None in row.values():
                raise ValueError("Invalid column count")
            po, supplier, currency = (row.pop(key).strip() for key in header)
            if identities.setdefault(po, (supplier, currency)) != (supplier, currency):
                raise ValueError("Inconsistent supplier or currency for order")
            for name in ("quantity", "unit_price_net"):
                if not re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,4})?", row[name]):
                    raise ValueError("Expected an unsigned decimal string")
            # Keep repeated SKUs visible so reconciliation can flag them later.
            orders.setdefault(po, []).append(OrderLine.model_validate(row))
        return tuple(
            PurchaseOrder(
                po_number=po,
                supplier_id=identities[po][0],
                currency=identities[po][1],
                lines=tuple(lines),
            )
            for po, lines in orders.items()
        )
    except (csv.Error, ValidationError, ValueError):
        raise ValueError(f"Invalid purchase order data near row {reader.line_num}") from None
