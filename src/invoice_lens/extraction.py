"""Reconstruct a single invoice from positioned words, without any order input."""

import re
from collections import defaultdict
from collections.abc import Iterator, Sequence
from datetime import date
from decimal import Decimal

from .domain import Currency, Evidence, Identifier, Invoice, InvoiceLine, Number, Reading, TaxLine
from .layout import text_rows
from .normalization import Locale, parse_date, parse_number

type Row = list[Evidence]
type Labels = dict[str, tuple[str, ...]]

_HEADER: Labels = {
    "number": ("invoice number", "invoice no", "rechnungsnummer", "rechnungsnr", "rechnung nr"),
    "date": ("invoice date", "rechnungsdatum", "datum"),
    "order": (
        "purchase order",
        "purchase order no",
        "po number",
        "po no",
        "bestellnummer",
        "bestellnr",
        "bestell nr",
    ),
    "supplier": ("supplier id", "vendor id", "lieferantennummer", "lieferantennr"),
    "currency": ("currency", "währung"),
}
_COLUMNS: Labels = {
    "sku": ("sku", "artnr", "artikelnummer", "artikelnr", "product code", "item code", "code"),
    "description": ("description", "bezeichnung", "beschreibung", "artikel"),
    "quantity": ("qty", "quantity", "menge", "anzahl"),
    "price": ("unit price", "unit cost", "einzelpreis", "stückpreis"),
    "amount": ("amount", "line total", "total", "gesamt", "gesamtpreis", "betrag", "net amount"),
}
_TOTALS: Labels = {
    "subtotal": ("subtotal", "sub total", "zwischensumme"),
    "net": ("net total", "net amount", "nettobetrag", "nettosumme", "summe netto"),
    "carriage": ("carriage", "freight", "shipping", "versandkosten", "fracht"),
    "tax": ("vat", "mwst", "ust", "mehrwertsteuer", "umsatzsteuer"),
    "vat_total": ("total vat", "vat total", "mwst gesamt"),
    "gross": ("total", "grand total", "gross total", "brutto", "bruttobetrag", "rechnungsbetrag"),
    "unsupported": ("surcharge", "discount", "rabatt", "zuschlag", "handling fee"),
}


def _key(word: Evidence) -> str:
    return re.sub(r"[\W_]+", "", word.text.casefold())


def _labels(row: Row, labels: Labels) -> Iterator[tuple[str, int, int]]:
    """Prefer the longest heading, including labels split across multiple words."""
    keys = [_key(word) for word in row]
    i = 0
    while i < len(row):
        for stop in range(min(i + 3, len(row)), i, -1):
            term = " ".join(keys[i:stop])
            field = next((name for name, names in labels.items() if term in names), None)
            if field:
                yield field, i, stop
                i = stop
                break
        else:
            i += 1


def _locale(rows: list[Row]) -> Locale | None:
    keys = {_key(w) for row in rows for w in row}
    german = keys & {"einzelpreis", "rechnungsdatum", "währung", "mwst", "nettobetrag"}
    english = keys & {"qty", "currency", "subtotal", "vat", "invoice"}
    if bool(english) == bool(german):
        return None
    return "de" if german else "en"


def _text(words: Row) -> str:
    return " ".join(w.text for w in words).strip()


def _number(words: Row, locale: Locale | None) -> Reading[Number]:
    value = parse_number(_text(words), locale)
    if value is None:
        return Reading[Number](
            original=None, evidence=tuple(words), unknown_reason="ambiguous" if words else "missing"
        )
    return Reading[Number](original=value, evidence=tuple(words))


def _identifier(words: Row) -> Reading[Identifier]:
    raw = _text(words)
    if re.fullmatch(r"[x_█*]{2,}|redacted|geschwärzt", raw.strip("[]()").casefold()):
        return Reading[Identifier](original=None, evidence=tuple(words), unknown_reason="redacted")
    if len(words) == 1 and re.fullmatch(r"[\w][\w./-]*", raw):
        return Reading[Identifier](original=raw, evidence=tuple(words))
    return Reading[Identifier](
        original=None, evidence=tuple(words), unknown_reason="unreadable" if words else "missing"
    )


def _headers(rows: list[Row]) -> dict[str, Row]:
    candidates: dict[str, list[Row]] = defaultdict(list)
    for row in rows:
        labels = list(_labels(row, _HEADER))
        if not labels and len(row) == 2 and _key(row[0]) in {"invoice", "rechnung"}:
            if _key(row[1]) != "an":
                candidates["number"].append(row[1:])
        for i, (name, _, end) in enumerate(labels):
            stop = labels[i + 1][1] if i + 1 < len(labels) else len(row)
            candidates[name].append([w for w in row[end:stop] if w.text != ":"])
    # Conflicting candidates cannot be resolved by taking the last one.
    return {name: [w for group in groups for w in group] for name, groups in candidates.items()}


def _columns(row: Row) -> dict[str, float] | None:
    columns = {}
    for name, start, end in _labels(row, _COLUMNS):
        if name in columns:
            return None
        columns[name] = (row[start].box.left + row[end - 1].box.right) / 2
    if "amount" in columns and len(columns) >= 3:
        return columns
    return None


def _line(row: Row, columns: dict[str, float], locale: Locale | None) -> InvoiceLine:
    # Blank cells stay blank. A missing quantity must not shift a price into its place.
    cells: dict[str, Row] = defaultdict(list)
    for word in row:
        middle = (word.box.left + word.box.right) / 2
        target = min((abs(anchor - middle), key) for key, anchor in columns.items())[1]
        cells[target].append(word)
    return InvoiceLine(
        sku=_identifier(cells["sku"]),
        quantity=_number(cells["quantity"], locale),
        unit_price_net=_number(cells["price"], locale),
        line_net=_number(cells["amount"], locale),
    )


def _tax(words: Row, locale: Locale | None) -> TaxLine:
    percent = next((i for i, w in enumerate(words) if w.text.endswith("%")), None)
    rate = _number([], locale)
    if percent is not None:
        start = percent - 1 if words[percent].text == "%" else percent
        if start >= 0:
            span = words[start : percent + 1]
            value = parse_number(_text(span).removesuffix("%").strip(), locale)
            if value is not None:
                rate = Reading[Number](original=value, evidence=tuple(span))
        # A printed tax base can appear before or after the percentage.
        words = words[: max(0, start)] + words[percent + 1 :]
    return TaxLine(
        rate_percent=rate,
        base_net=_number(words[:-1], locale),
        vat=_number(words[-1:], locale),
    )


def extract_invoice(words: Sequence[Evidence]) -> Invoice:
    """Parse one page. The caller handles unreadable pages and document boundaries."""
    if len({word.page for word in words}) > 1:
        raise ValueError("Expected one page of evidence")
    rows = text_rows(words)
    locale = _locale(rows)
    columns = None
    head, body = rows, rows
    for i, row in enumerate(rows):
        if columns := _columns(row):
            head, body = rows[:i], rows[i + 1 :]
            break
    header = _headers(head)
    date_words = header.get("date", [])
    day = parse_date(_text(date_words), locale)
    currency_words = header.get("currency", [])
    code = _text(currency_words).upper()
    currency = code if re.fullmatch("[A-Z]{3}", code) else None
    lines: list[InvoiceLine] = []
    totals: dict[str, Row] = {}
    taxes: list[TaxLine] = []
    unparsed: Row = []
    # A currency symbol on a line can contradict the header. Check before
    # normalization strips any symbols from the amount.
    for word in words:
        for marker in re.findall(r"€|£|\bEUR\b|\bGBP\b", word.text):
            unit = {"€": "EUR", "£": "GBP"}.get(marker, marker)
            if currency and unit != currency:
                unparsed.append(word)
    in_table = bool(columns)
    for row in body:
        labels = list(_labels(row, _TOTALS))
        if not labels:
            if in_table and columns:
                lines.append(_line(row, columns, locale))
            elif any(re.search(r"\d[.,]\d{2}$", w.text) for w in row):
                unparsed.extend(row)
            continue
        in_table = False
        if len(labels) != 1:
            unparsed.extend(row)
            continue
        name, _, end = labels[0]
        tail = []
        for word in row[end:]:
            if word.text.strip("()") not in {"EUR", "GBP", "€", "£", ":"}:
                tail.append(word)
        if not tail:
            unparsed.extend(row)
        if name == "tax":
            taxes.append(_tax(tail, locale))
        elif name == "unsupported" or name in totals:
            unparsed.extend(row)
        else:
            totals[name] = tail

    def amount(name: str) -> Reading[Number]:
        return _number(totals.get(name, []), locale)

    vat = amount("vat_total")
    if "vat_total" not in totals:
        amounts = [t.vat.value for t in taxes if t.vat.value is not None]
        if len(taxes) == 1:
            vat = taxes[0].vat
        elif amounts and len(amounts) == len(taxes):
            vat = Reading[Number](
                original=sum(amounts, Decimal("0")),
                derived_from=tuple(f"vat_breakdown.{i}.vat" for i in range(len(taxes))),
            )
    separate_subtotal = "subtotal" in totals and ("net" in totals or "carriage" in totals)
    return Invoice(
        invoice_number=_identifier(header.get("number", [])),
        invoice_date=Reading[date](
            original=day,
            evidence=tuple(date_words),
            unknown_reason=None if day else "ambiguous" if date_words else "missing",
        ),
        po_number=_identifier(header.get("order", [])),
        supplier_id=_identifier(header.get("supplier", [])),
        currency=Reading[Currency](
            original=currency,
            evidence=tuple(currency_words),
            unknown_reason=None if currency else "ambiguous" if currency_words else "missing",
        ),
        lines=tuple(lines),
        subtotal_net=amount("subtotal") if separate_subtotal else None,
        carriage_net=amount("carriage"),
        net_total=amount("net") if separate_subtotal or "net" in totals else amount("subtotal"),
        vat_breakdown=tuple(taxes),
        vat=vat,
        gross_total=amount("gross"),
        unparsed=tuple(unparsed),
    )
