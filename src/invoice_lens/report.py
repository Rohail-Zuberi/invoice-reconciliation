"""Versioned JSON for the selected review, with field-level provenance only."""

from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from pydantic import Field

from .documents import PageInspection
from .domain import Evidence, Number, PurchaseOrder, Record, Review
from .reviewer import Kind, fields


class PageSource(Record):
    page: int
    rotation: int
    method: str | None
    ocr_reason: str | None
    ocr_error: str | None


class FieldRecord(Record):
    label: str
    kind: Kind
    original: str | None
    value: str | None
    original_unknown_reason: str | None
    evidence: tuple[Evidence, ...]
    derived_from: tuple[str, ...]
    alias: str | None


class Change(Record):
    field: str
    action: Literal["correct", "restore"]
    previous: str | None
    value: str | None
    reason: str
    at: datetime


class Issue(Record):
    kind: str
    code: str
    message: str
    sku: str | None
    expected: str | None
    observed: str | None
    fields: tuple[str, ...]


class Decision(Record):
    status: Literal["match", "review"]
    order_net: Number | None
    invoice_minus_po_net: Number | None
    line_deltas_net: dict[str, Number | None]
    findings: tuple[Issue, ...]


class ReviewReport(Record):
    schema_version: Literal["1.0"] = "1.0"
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    pages: tuple[PageSource, ...]
    required_vat_percent: Number | None
    order: PurchaseOrder | None
    fields: dict[str, FieldRecord]
    changes: tuple[Change, ...]
    initial: Decision
    current: Decision


def _text(value: object) -> str | None:
    return str(value) if value is not None else None


def _decision(review: Review, links: dict[Evidence, str]) -> Decision:
    issues = tuple(
        Issue(
            kind=f.kind,
            code=f.code,
            message=f.message,
            sku=f.sku,
            expected=_text(f.expected),
            observed=_text(f.observed),
            fields=tuple(dict.fromkeys(links[w] for w in f.evidence if w in links)),
        )
        for f in review.findings
    )
    return Decision(
        status=review.status,
        order_net=review.order_net,
        invoice_minus_po_net=review.invoice_minus_po_net,
        line_deltas_net={c.sku: c.line_delta_net for c in review.comparisons},
        findings=issues,
    )


def build_report(
    initial: Review,
    current: Review,
    pages: Sequence[PageInspection],
    *,
    required_rate: Decimal | None = None,
) -> ReviewReport:
    """Exclude the full transcript, PDF bytes, unrelated POs and local file paths."""
    records: dict[str, FieldRecord] = {}
    changes: list[Change] = []
    links: dict[Evidence, str] = {}
    if current.invoice and initial.invoice:
        originals = {f.path: f.reading for f in fields(initial.invoice)}
        for field in fields(current.invoice):
            reading = field.reading
            original = _text(originals[field.path].original)
            records[field.path] = FieldRecord(
                label=field.label,
                kind=field.kind,
                original=original,
                value=_text(reading.value),
                original_unknown_reason=originals[field.path].unknown_reason,
                evidence=reading.evidence,
                derived_from=reading.derived_from,
                alias=field.alias,
            )
            if field.alias:
                continue
            links.update((word, field.path) for word in reading.evidence)
            previous = original
            for event in reading.corrections:
                value = _text(event.value)
                changes.append(
                    Change(
                        field=field.path,
                        action=event.action,
                        previous=previous,
                        value=value,
                        reason=event.reason,
                        at=event.at,
                    )
                )
                previous = value
    sources = tuple(
        PageSource(
            page=p.number,
            rotation=p.rotation,
            method=p.words[0].method if p.words else None,
            ocr_reason=p.ocr_reason,
            ocr_error=p.ocr_error,
        )
        for p in pages
    )
    return ReviewReport(
        pages=sources,
        required_vat_percent=required_rate,
        order=current.order,
        fields=records,
        changes=tuple(sorted(changes, key=lambda c: c.at)),
        initial=_decision(initial, links),
        current=_decision(current, links),
    )
