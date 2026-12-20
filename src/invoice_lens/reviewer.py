"""Evidence-bound human corrections. This module has no purchase order input."""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Literal
from uuid import uuid4

from pydantic import Field, ValidationError

from .domain import Invoice, Reading, Record
from .extraction import vat_from_breakdown
from .normalization import parse_date, parse_number

type Kind = Literal["identifier", "currency", "date", "amount", "quantity", "price", "rate"]


@dataclass(frozen=True)
class InvoiceField:
    path: str
    label: str
    kind: Kind
    reading: Reading[Any]
    alias: str | None = None

    @property
    def editable(self) -> bool:
        return (
            bool(self.reading.evidence)
            and not self.alias
            and self.reading.unknown_reason not in {"missing", "redacted"}
        )


def _single_vat(invoice: Invoice) -> bool:
    # A single printed tax can also serve as the invoice total. Equal amounts
    # in two different places are independent evidence and must stay separate.
    return (
        len(invoice.vat_breakdown) == 1
        and bool(invoice.vat.evidence)
        and invoice.vat.evidence == invoice.vat_breakdown[0].vat.evidence
    )


def fields(invoice: Invoice) -> Iterator[InvoiceField]:
    """The same allowlist drives the form, validation and structured export."""
    yield InvoiceField("invoice_number", "Invoice number", "identifier", invoice.invoice_number)
    yield InvoiceField("invoice_date", "Invoice date", "date", invoice.invoice_date)
    yield InvoiceField("po_number", "Purchase order", "identifier", invoice.po_number)
    yield InvoiceField("supplier_id", "Supplier ID", "identifier", invoice.supplier_id)
    yield InvoiceField("currency", "Currency", "currency", invoice.currency)
    for i, line in enumerate(invoice.lines):
        path = f"lines.{i}."
        label = f"Line {i + 1} · "
        yield InvoiceField(path + "sku", label + "SKU", "identifier", line.sku)
        yield InvoiceField(path + "quantity", label + "Quantity", "quantity", line.quantity)
        yield InvoiceField(
            path + "unit_price_net", label + "Unit price", "price", line.unit_price_net
        )
        yield InvoiceField(path + "line_net", label + "Line net", "amount", line.line_net)
    if invoice.subtotal_net is not None:
        yield InvoiceField("subtotal_net", "Subtotal", "amount", invoice.subtotal_net)
    yield InvoiceField("carriage_net", "Carriage", "amount", invoice.carriage_net)
    yield InvoiceField("net_total", "Net total", "amount", invoice.net_total)
    for i, tax in enumerate(invoice.vat_breakdown):
        path = f"vat_breakdown.{i}."
        label = f"VAT {i + 1} · " if len(invoice.vat_breakdown) > 1 else "VAT · "
        yield InvoiceField(path + "rate_percent", label + "Rate (%)", "rate", tax.rate_percent)
        yield InvoiceField(path + "base_net", label + "Taxable base", "amount", tax.base_net)
        yield InvoiceField(path + "vat", label + "Amount", "amount", tax.vat)
    alias = "vat_breakdown.0.vat" if _single_vat(invoice) else None
    yield InvoiceField("vat", "Total VAT", "amount", invoice.vat, alias)
    yield InvoiceField("gross_total", "Gross total", "amount", invoice.gross_total)


class EditError(ValueError):
    """Safe explanation for a rejected submission. Never echo user or PDF content."""


class EditRequest(Record):
    revision: str = Field(max_length=64)
    field: str = Field(min_length=1, max_length=80)
    action: Literal["correct", "restore"]
    value: str = Field(default="", max_length=100)
    reason: str = Field(default="", max_length=240)


def _parse(kind: Kind, raw: str) -> str | date | Decimal:
    text = raw.strip()
    if kind == "identifier":
        if not re.fullmatch(r"[\w][\w./-]*", text) or re.fullmatch(
            r"[x_]{2,}|redacted|geschwärzt", text.casefold()
        ):
            raise EditError("Enter the visible identifier, including any hyphens.")
        return text
    if kind == "currency":
        if not re.fullmatch("[A-Za-z]{3}", text):
            raise EditError("Enter a three-letter currency code.")
        return text.upper()
    if kind == "date":
        day = parse_date(text) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text) else None
        if not day:
            raise EditError("Enter a valid date in YYYY-MM-DD format.")
        return day
    if kind == "rate":
        text = text.removesuffix("%").strip()
    number = parse_number(text) if re.fullmatch(r"[+\-−]?[0-9.,]+", text) else None
    if number is None:
        raise EditError("Enter an unambiguous number without a currency symbol or grouping.")
    if kind == "rate" and not 0 <= number <= 100:
        raise EditError("Enter a VAT rate between 0 and 100.")
    if kind == "amount" and number != number.quantize(Decimal("0.01")):
        raise EditError("Enter an amount precise to cents.")
    return number


def _replace(invoice: Invoice, field: InvoiceField, reading: Reading[Any]) -> Invoice:
    # Only paths generated by fields() reach this function. Bind to the printed
    # row index so changing a SKU cannot redirect edits or merge duplicates.
    values = invoice.model_dump()
    path = field.path.split(".")
    if len(path) == 1:
        values[field.path] = reading.model_dump()
    else:
        section, index, name = path
        values[section][int(index)][name] = reading.model_dump()
    updated = Invoice.model_validate(values)
    if (
        _single_vat(invoice)
        or invoice.vat.derived_from
        or (
            len(invoice.vat_breakdown) > 1
            and not invoice.vat.evidence
            and invoice.vat.unknown_reason == "missing"
        )
    ):
        vat = vat_from_breakdown(updated.vat_breakdown)
        updated = updated.model_copy(update={"vat": vat})
    return updated


class ReviewSession(Record):
    """Keep immutable source readings and reject edits from older rendered views."""

    revision: str = Field(default_factory=lambda: uuid4().hex)
    invoice: Invoice

    def apply(self, payload: object) -> "ReviewSession":
        try:
            request = EditRequest.model_validate(payload)
        except ValidationError:
            raise EditError("Invalid submission. Check the field, value and reason.") from None
        if request.revision != self.revision:
            raise EditError("The invoice view changed. Check the current reading and try again.")
        field = next((f for f in fields(self.invoice) if f.path == request.field), None)
        if field is None or not field.editable:
            raise EditError("Only visible invoice readings can be corrected.")
        original = field.reading
        if request.action == "restore":
            if original.value == original.original:
                raise EditError("This field already shows the original reading.")
            changed = original.restore()
        else:
            reason = request.reason.strip()
            if not reason or not reason.isprintable():
                raise EditError("Give a short reason for the correction.")
            value = _parse(field.kind, request.value)
            if value == original.value:
                raise EditError("The value is unchanged.")
            changed = original.correct(value, reason)
        return ReviewSession(invoice=_replace(self.invoice, field, changed))
