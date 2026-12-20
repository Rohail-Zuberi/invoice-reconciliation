"""Immutable records shared by extraction, validation and review."""

from datetime import UTC, date, datetime
from decimal import Decimal
from math import ceil, floor
from typing import Annotated, Literal, Self

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator


class Record(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


Fraction = Annotated[float, Field(ge=0, le=1)]


class Box(Record):
    """Fractions of the visible, rotated page, relative to its top-left corner."""

    left: Fraction
    top: Fraction
    right: Fraction
    bottom: Fraction

    @model_validator(mode="after")
    def positive_area(self) -> Self:
        if self.left >= self.right or self.top >= self.bottom:
            raise ValueError("A box must have positive width and height")
        return self

    def pixels(self, width: int, height: int) -> tuple[int, int, int, int]:
        """Pillow crop coordinates with exclusive right and bottom edges."""
        return (
            floor(self.left * width),
            floor(self.top * height),
            ceil(self.right * width),
            ceil(self.bottom * height),
        )


class Evidence(Record):
    page: int = Field(ge=1)
    text: str = Field(min_length=1)
    box: Box
    method: Literal["pdf", "paddleocr", "tesseract"]
    confidence: Fraction | None = None

    @model_validator(mode="after")
    def native_has_no_ocr_score(self) -> Self:
        if self.method == "pdf" and self.confidence is not None:
            raise ValueError("Native text has no OCR confidence")
        return self


class Correction[T](Record):
    action: Literal["correct", "restore"] = "correct"
    value: T | None
    reason: str = Field(min_length=1, max_length=240, pattern=r"\S")
    at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class Reading[T](Record):
    """Keep the original reading even when a reviewer fixes a transcription."""

    original: T | None
    evidence: tuple[Evidence, ...] = ()
    derived_from: tuple[str, ...] = ()
    unknown_reason: Literal["missing", "ambiguous", "unreadable", "redacted"] | None = None
    corrections: tuple[Correction[T], ...] = ()

    @model_validator(mode="after")
    def traceable(self) -> Self:
        if (self.original is None) != (self.unknown_reason is not None):
            raise ValueError("An unknown reading needs a reason")
        if self.derived_from and (self.evidence or self.original is None):
            raise ValueError("Keep calculations separate from observed or unknown values")
        if self.original is not None and not (self.evidence or self.derived_from):
            raise ValueError("A known value requires evidence or calculation inputs")
        if self.corrections and (
            not self.evidence or self.unknown_reason in {"redacted", "missing"}
        ):
            raise ValueError("Correct only visible source fields")
        for change in self.corrections:
            if change.action == "restore" and change.value != self.original:
                raise ValueError("Restoration must return to the original reading")
            if change.action == "correct" and change.value is None:
                raise ValueError("A correction needs a value")
        return self

    @property
    def value(self) -> T | None:
        return self.corrections[-1].value if self.corrections else self.original

    def correct(self, value: T, reason: str) -> Self:
        fields = self.model_dump()
        fields["corrections"] += ({"value": value, "reason": reason},)
        return type(self).model_validate(fields)

    def restore(self) -> Self:
        fields = self.model_dump()
        fields["corrections"] += (
            {"action": "restore", "value": self.original, "reason": "Restored original reading"},
        )
        return type(self).model_validate(fields)


def _exact(value: object) -> Decimal:
    if isinstance(value, Decimal):
        return value
    if not isinstance(value, str):
        raise ValueError("Use a decimal string for amounts and quantities")
    try:
        return Decimal(value)
    except ArithmeticError as exc:
        raise ValueError("Invalid decimal") from exc


Number = Annotated[Decimal, BeforeValidator(_exact)]
Identifier = Annotated[str, Field(min_length=1, pattern=r"\S")]
Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]


class InvoiceLine(Record):
    sku: Reading[Identifier]
    quantity: Reading[Number]
    unit_price_net: Reading[Number]
    line_net: Reading[Number]


class TaxLine(Record):
    rate_percent: Reading[Number]
    base_net: Reading[Number]
    vat: Reading[Number]


class Invoice(Record):
    invoice_number: Reading[Identifier]
    invoice_date: Reading[date]
    po_number: Reading[Identifier]
    supplier_id: Reading[Identifier]
    currency: Reading[Currency]
    lines: tuple[InvoiceLine, ...]
    subtotal_net: Reading[Number] | None = None
    carriage_net: Reading[Number]
    net_total: Reading[Number]
    vat_breakdown: tuple[TaxLine, ...]
    vat: Reading[Number]
    gross_total: Reading[Number]
    unparsed: tuple[Evidence, ...] = ()


class OrderLine(Record):
    sku: Identifier
    description_en: str
    description_de: str
    quantity: Number
    unit_price_net: Number


class PurchaseOrder(Record):
    po_number: Identifier
    supplier_id: Identifier
    currency: Currency
    lines: tuple[OrderLine, ...] = Field(min_length=1)


class Finding(Record):
    kind: Literal["evidence", "order", "discrepancy", "arithmetic", "unsupported"]
    code: str
    message: str
    sku: str | None = None
    expected: Decimal | str | None = None
    observed: Decimal | str | None = None
    evidence: tuple[Evidence, ...] = ()


class Comparison(Record):
    """One signed difference per unambiguous product, regardless of finding count."""

    sku: str
    ordered: OrderLine
    invoiced: InvoiceLine
    line_delta_net: Number | None


class Review(Record):
    invoice: Invoice | None = None
    order: PurchaseOrder | None = None
    comparisons: tuple[Comparison, ...] = ()
    findings: tuple[Finding, ...]
    order_net: Number | None = None
    invoice_minus_po_net: Number | None = None

    @property
    def status(self) -> Literal["match", "review"]:
        if self.findings or not self.comparisons or self.invoice_minus_po_net != 0:
            return "review"
        return "match"
