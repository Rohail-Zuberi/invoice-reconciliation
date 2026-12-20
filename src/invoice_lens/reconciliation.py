"""Compare an independently extracted invoice with exactly one identified order."""

from collections import Counter
from collections.abc import Sequence
from decimal import Decimal

from .documents import PageInspection
from .domain import Comparison, Finding, Invoice, PurchaseOrder, Review
from .extraction import extract_invoice
from .validation import ZERO, cents, validate


def _compare_rows(
    invoice: Invoice,
    order: PurchaseOrder,
) -> tuple[list[Comparison], list[Finding]]:
    findings: list[Finding] = []
    comparisons: list[Comparison] = []
    billed = Counter(line.sku.value for line in invoice.lines)
    ordered = Counter(item.sku for item in order.lines)
    unique = {item.sku: item for item in order.lines if ordered[item.sku] == 1}
    for ordered_sku, count in ordered.items():
        if count > 1:
            findings.append(
                Finding(
                    kind="order",
                    code="duplicate_order_sku",
                    sku=ordered_sku,
                    message="Duplicate order row",
                )
            )
        elif billed and ordered_sku not in billed and None not in billed and not invoice.unparsed:
            findings.append(
                Finding(
                    kind="discrepancy",
                    code="missing_sku",
                    sku=ordered_sku,
                    message="Ordered item missing from invoice",
                )
            )

    duplicates = set()
    for line in invoice.lines:
        sku = line.sku.value
        if sku is None:
            continue  # Validation already reports unreadable product codes.
        if billed[sku] > 1:
            if sku not in duplicates:
                findings.append(
                    Finding(
                        kind="discrepancy",
                        code="duplicate_sku",
                        sku=sku,
                        message="Duplicate invoice row",
                        evidence=line.sku.evidence,
                    )
                )
                duplicates.add(sku)
            continue
        if sku not in ordered:
            findings.append(
                Finding(
                    kind="discrepancy",
                    code="unexpected_sku",
                    sku=sku,
                    message="Item absent from order",
                    evidence=line.sku.evidence,
                )
            )
            continue
        if sku not in unique:
            continue
        item = unique[sku]
        for code, label, expected, reading in (
            ("quantity_mismatch", "Quantity", item.quantity, line.quantity),
            ("unit_price_mismatch", "Unit price", item.unit_price_net, line.unit_price_net),
        ):
            if reading.value is not None and reading.value != expected:
                direction = "above" if reading.value > expected else "below"
                findings.append(
                    Finding(
                        kind="discrepancy",
                        code=code,
                        sku=sku,
                        message=f"{label} {direction} order",
                        expected=expected,
                        observed=reading.value,
                        evidence=reading.evidence,
                    )
                )
        delta = None
        if line.quantity.value is not None and line.unit_price_net.value is not None:
            delta = cents(line.quantity.value * line.unit_price_net.value) - cents(
                item.quantity * item.unit_price_net
            )
        comparisons.append(Comparison(sku=sku, ordered=item, invoiced=line, line_delta_net=delta))
    return comparisons, findings


def reconcile(
    invoice: Invoice, orders: Sequence[PurchaseOrder], *, required_rate: Decimal | None = None
) -> Review:
    findings = list(validate(invoice, required_rate=required_rate))
    candidates = [order for order in orders if order.po_number == invoice.po_number.value]
    if len(candidates) != 1:
        findings.append(
            Finding(
                kind="order",
                code="order_unavailable" if not candidates else "ambiguous_order",
                message="No verified purchase order"
                if not candidates
                else "Multiple orders with this ID",
                evidence=invoice.po_number.evidence,
            )
        )
        return Review(invoice=invoice, findings=tuple(findings))

    order = candidates[0]
    identity_valid = True
    for code, label, expected, reading in (
        ("supplier_id", "Supplier ID", order.supplier_id, invoice.supplier_id),
        ("currency", "Currency", order.currency, invoice.currency),
    ):
        if reading.value != expected:
            identity_valid = False
            if reading.value is not None:
                findings.append(
                    Finding(
                        kind="discrepancy",
                        code=code,
                        message=f"{label} differs",
                        expected=expected,
                        observed=reading.value,
                        evidence=reading.evidence,
                    )
                )
    if not identity_valid:
        return Review(invoice=invoice, order=order, findings=tuple(findings))

    comparisons, row_findings = _compare_rows(invoice, order)
    findings.extend(row_findings)
    if invoice.carriage_net.value not in (None, ZERO):
        findings.append(
            Finding(
                kind="discrepancy",
                code="carriage",
                message="Carriage not ordered",
                observed=invoice.carriage_net.value,
                evidence=invoice.carriage_net.evidence,
            )
        )
    if any(f.code == "duplicate_order_sku" for f in row_findings):
        return Review(
            invoice=invoice, order=order, findings=tuple(findings), comparisons=tuple(comparisons)
        )
    order_net = sum((cents(item.quantity * item.unit_price_net) for item in order.lines), ZERO)
    # The printed net difference and row differences are independent checks. Never add them.
    difference = None
    if invoice.net_total.value is not None:
        difference = invoice.net_total.value - order_net
        if difference and not findings:
            findings.append(
                Finding(
                    kind="discrepancy",
                    code="net_difference",
                    message="Net totals differ",
                    expected=order_net,
                    observed=invoice.net_total.value,
                    evidence=invoice.net_total.evidence,
                )
            )
    return Review(
        invoice=invoice,
        order=order,
        findings=tuple(findings),
        comparisons=tuple(comparisons),
        order_net=order_net,
        invoice_minus_po_net=difference,
    )


def review_document(
    pages: Sequence[PageInspection],
    orders: Sequence[PurchaseOrder],
    *,
    required_rate: Decimal | None = None,
) -> Review:
    """Avoid clearing a document on the strength of only one readable page."""
    if len(pages) != 1:
        problem = Finding(
            kind="unsupported",
            code="page_count",
            message="Only single-page invoices can be compared",
        )
    elif pages[0].ocr_error:
        problem = Finding(
            kind="evidence", code="ocr_failed", message="OCR could not read this page"
        )
    elif pages[0].ocr_reason and not pages[0].words:
        problem = Finding(kind="evidence", code="ocr_required", message="OCR required")
    else:
        invoice = extract_invoice(pages[0].words)
        return reconcile(invoice, orders, required_rate=required_rate)
    if orders:
        return Review(findings=(problem,))
    unavailable = Finding(
        kind="order", code="order_unavailable", message="No verified purchase order"
    )
    return Review(findings=(problem, unavailable))
