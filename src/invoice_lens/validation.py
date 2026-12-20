"""Invoice arithmetic is independent of whether a purchase order exists."""

from collections.abc import Iterator
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from .domain import Finding, Invoice, Reading

ZERO = Decimal("0.00")


def cents(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _require(label: str, reading: Reading[Any], sku: str | None = None) -> Iterator[Finding]:
    if reading.value is None or not reading.evidence:
        yield Finding(
            kind="evidence",
            code="unverified_field",
            sku=sku,
            message=f"{label} is {reading.unknown_reason or 'unverified'}",
            evidence=reading.evidence,
        )


def _check(
    code: str,
    message: str,
    expected: Decimal,
    reading: Reading[Decimal],
    sku: str | None = None,
) -> Iterator[Finding]:
    if reading.value is not None and reading.value != expected:
        yield Finding(
            kind="arithmetic",
            code=code,
            message=message,
            expected=expected,
            observed=reading.value,
            evidence=reading.evidence,
            sku=sku,
        )


def _tax_checks(invoice: Invoice, required_rate: Decimal | None) -> Iterator[Finding]:
    taxes = invoice.vat_breakdown
    if not taxes:
        yield Finding(kind="evidence", code="missing_tax", message="VAT breakdown unavailable")
        return
    bases, amounts = [], []
    seen = set()
    for tax in taxes:
        yield from _require("VAT rate", tax.rate_percent)
        yield from _require("VAT amount", tax.vat)
        rate = tax.rate_percent.value
        base = tax.base_net.value
        if len(taxes) == 1 and tax.base_net.unknown_reason == "missing" and base is None:
            base = invoice.net_total.value
        else:
            yield from _require("VAT base", tax.base_net)
        if base is not None:
            bases.append(base)
        if tax.vat.value is not None:
            amounts.append(tax.vat.value)
        if rate is None:
            continue
        if rate in seen or not ZERO <= rate <= 100:
            yield Finding(
                kind="unsupported",
                code="invalid_tax_rate",
                message="Repeated or unsupported VAT rate",
                evidence=tax.rate_percent.evidence,
            )
        seen.add(rate)
        if required_rate is not None and rate != required_rate:
            yield Finding(
                kind="discrepancy",
                code="vat_rate",
                message="VAT rate differs",
                expected=required_rate,
                observed=rate,
                evidence=tax.rate_percent.evidence,
            )
        if base is not None:
            yield from _check(
                "tax_amount", "VAT calculation differs", cents(base * rate / 100), tax.vat
            )
    if len(bases) == len(taxes):
        yield from _check(
            "tax_base", "VAT bases do not add up to net", sum(bases, ZERO), invoice.net_total
        )
    if len(amounts) == len(taxes):
        yield from _check("vat_total", "VAT amounts do not add up", sum(amounts, ZERO), invoice.vat)


def validate(invoice: Invoice, *, required_rate: Decimal | None = None) -> Iterator[Finding]:
    for label, field in (
        ("Invoice number", invoice.invoice_number),
        ("Invoice date", invoice.invoice_date),
        ("PO number", invoice.po_number),
        ("Supplier ID", invoice.supplier_id),
        ("Currency", invoice.currency),
        ("Net amount", invoice.net_total),
        ("Gross amount", invoice.gross_total),
    ):
        yield from _require(label, field)
    if not invoice.vat.derived_from:
        yield from _require("Total VAT", invoice.vat)
    if invoice.unparsed:
        yield Finding(
            kind="unsupported",
            code="unparsed",
            message="Unresolved amounts or labels",
            evidence=invoice.unparsed,
        )
    if not invoice.lines:
        yield Finding(kind="evidence", code="empty_table", message="No billed rows identified")
    amounts = []
    for line in invoice.lines:
        sku = line.sku.value
        yield from _require("Product code", line.sku)
        yield from _require("Quantity", line.quantity, sku)
        yield from _require("Unit price", line.unit_price_net, sku)
        yield from _require("Line amount", line.line_net, sku)
        quantity, price = line.quantity.value, line.unit_price_net.value
        if quantity is not None and price is not None:
            if quantity < 0 or price < 0:
                yield Finding(
                    kind="unsupported",
                    code="credit",
                    message="Credit line requires review",
                    sku=sku,
                    evidence=line.line_net.evidence,
                )
            yield from _check(
                "line_net", "Line calculation differs", cents(quantity * price), line.line_net, sku
            )
        if line.line_net.value is not None:
            amounts.append(line.line_net.value)

    freight = invoice.carriage_net
    if freight.unknown_reason != "missing" or freight.value is not None:
        yield from _require("Carriage", freight)
    if invoice.subtotal_net is not None:
        yield from _require("Subtotal", invoice.subtotal_net)
    if amounts and len(amounts) == len(invoice.lines):
        subtotal = sum(amounts, ZERO)
        if invoice.subtotal_net is not None:
            yield from _check("subtotal", "Item subtotal differs", subtotal, invoice.subtotal_net)
        # A visible but illegible charge prevents verification of the net amount.
        if freight.value is not None or freight.unknown_reason == "missing":
            net = subtotal + (freight.value if freight.value is not None else ZERO)
            yield from _check("net_total", "Net amount differs", cents(net), invoice.net_total)

    yield from _tax_checks(invoice, required_rate)
    if invoice.net_total.value is not None and invoice.vat.value is not None:
        gross = cents(invoice.net_total.value + invoice.vat.value)
        yield from _check("gross_total", "Gross amount differs", gross, invoice.gross_total)
