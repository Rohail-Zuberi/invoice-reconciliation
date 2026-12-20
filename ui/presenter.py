"""Format exact results for the browser. No business rules or arithmetic in JavaScript."""

from decimal import Decimal
from typing import Any

from pydantic import ValidationError

from invoice_lens.domain import Evidence, Review
from invoice_lens.report import ReviewReport
from invoice_lens.reviewer import EditRequest, ReviewSession, fields


def editor_data(
    state: ReviewSession | None,
    initial: Review,
    report: ReviewReport,
    rows: list[list[Evidence]],
    error: str | None,
    draft: object = None,
) -> dict[str, Any] | None:
    if not state:
        return None
    words = [word for row in rows for word in row]
    indices = {word: i for i, word in enumerate(words)}
    options = []
    for field in fields(state.invoice):
        if not field.editable:
            continue
        record = report.fields[field.path]
        source = [indices[w] for w in record.evidence if w in indices]
        if not source:
            continue
        options.append(
            {
                "path": field.path,
                "label": field.label,
                "kind": field.kind,
                "source": source,
                "value": record.value,
                "original": record.original,
                "changed": field.reading.original != field.reading.value,
            }
        )
    submitted = None
    if draft is not None:
        try:
            request = EditRequest.model_validate(draft)
            if request.revision == state.revision:
                submitted = request.model_dump(include={"field", "value", "reason"})
        except ValidationError:
            pass
    return {
        "draft": submitted,
        "revision": state.revision,
        "options": options,
        "error": error,
        "initialFindings": present(initial, rows).get("findings", []) if report.changes else [],
    }


def present(review: Review, rows: list[list[Evidence]]) -> dict[str, Any]:
    words = [word for row in rows for word in row]
    indices = {word: i for i, word in enumerate(words)}

    def source(evidence: tuple[Evidence, ...]) -> list[int]:
        return [indices[w] for w in evidence if w in indices]

    invoice = review.invoice
    result: dict[str, Any] = {
        "status": review.status,
        "reason": review.findings[0].message if review.findings else None,
    }
    if invoice is None:
        return result
    currency = invoice.currency.value
    symbol = {"EUR": "€", "GBP": "£"}.get(currency or "", f"{currency} " if currency else "")

    def money(value: Decimal | None, *, signed: bool = False) -> str:
        if value is None:
            return "—"
        sign = "−" if value < 0 else "+" if signed and value > 0 else ""
        places = max(2, -int(value.as_tuple().exponent))
        return f"{sign}{symbol}{abs(value):,.{places}f}"

    def display(value: str | Decimal | None, code: str) -> str | None:
        if isinstance(value, Decimal):
            if code == "quantity_mismatch":
                return str(value)
            if code == "vat_rate":
                return f"{value}%"
            return money(value)
        return value

    paired = {c.sku: c for c in review.comparisons}
    lines = []
    for line in invoice.lines:
        pair = paired.get(line.sku.value or "")
        ordered = pair.ordered if pair else None
        lines.append(
            {
                "sku": line.sku.value or "Unknown",
                "description": ordered.description_en if ordered else "",
                "ordered": f"{ordered.quantity} × {money(ordered.unit_price_net)}"
                if ordered
                else "—",
                "quantity": str(line.quantity.value) if line.quantity.value is not None else "—",
                "price": money(line.unit_price_net.value),
                "delta": money(pair.line_delta_net, signed=True) if pair else "—",
                "qtySource": source(line.quantity.evidence),
                "priceSource": source(line.unit_price_net.evidence),
                "skuSource": source(line.sku.evidence),
            }
        )

    findings = []
    shown_deltas = set()
    for finding in review.findings:
        pair = paired.get(finding.sku or "")
        delta = None
        if (
            pair
            and finding.code in {"quantity_mismatch", "unit_price_mismatch"}
            and pair.sku not in shown_deltas
            and pair.line_delta_net is not None
        ):
            delta = money(pair.line_delta_net, signed=True)
            shown_deltas.add(pair.sku)
        findings.append(
            {
                "title": finding.message,
                "code": finding.code,
                "kind": finding.kind,
                "sku": finding.sku,
                "expected": display(finding.expected, finding.code),
                "observed": display(finding.observed, finding.code),
                "source": source(finding.evidence),
                "delta": delta,
            }
        )

    result.update(
        invoiceNet=money(invoice.net_total.value),
        orderNet=money(review.order_net),
        difference=money(review.invoice_minus_po_net, signed=True),
        invoiceSource=source(invoice.net_total.evidence),
        fields=[
            {"label": label, "value": value, "source": source(field.evidence)}
            for label, value, field in (
                ("Purchase order", invoice.po_number.value, invoice.po_number),
                ("Supplier", invoice.supplier_id.value, invoice.supplier_id),
                ("Currency", currency, invoice.currency),
                (
                    "Invoice date",
                    str(invoice.invoice_date.value) if invoice.invoice_date.value else None,
                    invoice.invoice_date,
                ),
                ("VAT", money(invoice.vat.value), invoice.vat),
                ("Gross", money(invoice.gross_total.value), invoice.gross_total),
            )
        ],
        findings=findings,
        lines=lines,
    )
    return result
