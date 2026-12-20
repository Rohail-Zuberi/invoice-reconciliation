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
    "sku": (
        "sku",
        "artnr",
        "artikelnummer",
        "artikelnr",
        "product code",
        "item code",
        "code",
        "product",
    ),
    "description": (
        "description",
        "bezeichnung",
        "beschreibung",
        "artikel",
        "details",
        "posbeschreibung",
    ),
    "quantity": ("qty", "quantity", "menge", "anzahl", "mengeme"),
    "price": ("unit price", "unitprice", "unit cost", "einzelpreis", "stückpreis"),
    "amount": (
        "amount",
        "line total",
        "total",
        "gesamt",
        "gesamtpreis",
        "betrag",
        "net amount",
        "net",
        "wert",
        "gesamtin",
    ),
    "position": ("pos", "line", "position"),
    "pack": ("pack",),
    "tax": ("vat",),
}
_TOTALS: Labels = {
    "subtotal": ("subtotal", "sub total", "zwischensumme"),
    "net": (
        "net total",
        "net amount",
        "nettobetrag",
        "nettosumme",
        "summe netto",
        "total net amount",
    ),
    "carriage": ("carriage", "carriage net", "freight", "shipping", "versandkosten", "fracht"),
    "tax": ("vat", "mwst", "ust", "mehrwertsteuer", "umsatzsteuer"),
    "vat_total": ("total vat", "vat total", "mwst gesamt", "total vat amount"),
    "gross": (
        "total",
        "grand total",
        "gross total",
        "brutto",
        "bruttobetrag",
        "rechnungsbetrag",
        "rechnungssumme",
        "invoice total",
    ),
    "unsupported": ("surcharge", "discount", "rabatt", "zuschlag", "handling fee"),
}


def _key(word: Evidence) -> str:
    text = re.sub(r"\s*\((?:eur|gbp)\)$", "", word.text.casefold())
    # One OCR box may cover the whole tax heading, including the rate.
    if heading := re.fullmatch(
        r"(?:zzgl\.?\s*)?(umsatzsteuer|mwst|vat)\.?\s*\d+(?:[.,]\d+)?\s*%", text
    ):
        return heading[1]
    return re.sub(r"[\W_]+", "", text)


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
    german = keys & {
        "einzelpreis",
        "rechnungsdatum",
        "währung",
        "mwst",
        "nettobetrag",
        "rechnung",
        "umsatzsteuer",
    }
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
    date_lines: list[Row] = []
    for index, row in enumerate(rows):
        labels = list(_labels(row, _HEADER))
        # A horizontal header band can put several values on the next baseline.
        if (
            [name for name, _, _ in labels] == ["number", "date"]
            and labels[0][2] == labels[1][1]
            and index + 1 < len(rows)
        ):
            following = rows[index + 1]
            for name, start, end in labels:
                left, right = row[start].box.left, row[end - 1].box.right
                hits = [w for w in following if left <= (w.box.left + w.box.right) / 2 <= right]
                candidates[name].append(hits)
            continue
        if not labels and len(row) == 2 and _key(row[0]) in {"invoice", "rechnung"}:
            if any(c.isdigit() for c in row[1].text):
                candidates["number"].append(row[1:])
                if index + 1 < len(rows):
                    # A numeric date directly under the invoice identifier.
                    date_lines.extend(
                        [w]
                        for w in rows[index + 1]
                        if re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", w.text)
                        and row[1].box.left <= (w.box.left + w.box.right) / 2 <= row[1].box.right
                    )
        if re.fullmatch(r"[^\d,]+,\s*\d{1,2}\.\s+[A-Za-zäÄ]+\s+\d{4}", _text(row)):
            date_lines.append(row)
        for i, (name, start, end) in enumerate(labels):
            stop = labels[i + 1][1] if i + 1 < len(labels) else len(row)
            values = [w for w in row[end:stop] if w.text != ":"]
            if name == "date" and not values:
                # An unrelated address at the left margin may pull the value
                # into an adjacent row. Require overlap with the actual label.
                label = row[start].box
                nearby = [
                    w
                    for other in rows[max(0, index - 1) : index + 2]
                    if other is not row
                    for w in other
                    if w.box.left > row[end - 1].box.right
                    and min(label.bottom, w.box.bottom) - max(label.top, w.box.top)
                    >= 0.5 * min(label.bottom - label.top, w.box.bottom - w.box.top)
                    and re.fullmatch(r"\d{1,2}[./-]\d{1,2}[./-]\d{4}", w.text)
                ]
                if len(nearby) == 1:
                    values = nearby
            if (
                name == "date"
                and len(values) > 1
                and parse_date(values[0].text, "de")
                and not any(re.search(r"\d", w.text) for w in values[1:])
            ):
                values = values[:1]
            candidates[name].append(values)
    if not candidates["date"] and len(date_lines) == 1:
        candidates["date"] = date_lines
    # Conflicting candidates cannot be resolved by taking the last one.
    return {name: [w for group in groups for w in group] for name, groups in candidates.items()}


def _columns(row: Row) -> dict[str, float] | None:
    columns = {}
    for name, start, end in _labels(row, _COLUMNS):
        if name == "tax" and name in columns:
            name = "tax_amount"
        if name in columns:
            return None
        columns[name] = (row[start].box.left + row[end - 1].box.right) / 2
    if "amount" in columns and (
        len(columns) >= 3 or any(_key(w) == "posbeschreibung" for w in row)
    ):
        return columns
    return None


def _line(row: Row, columns: dict[str, float], locale: Locale | None) -> InvoiceLine:
    # Blank cells stay blank. A missing quantity must not shift a price into its place.
    cells: dict[str, Row] = defaultdict(list)
    for word in row:
        middle = (word.box.left + word.box.right) / 2
        target = min((abs(anchor - middle), key) for key, anchor in columns.items())[1]
        cells[target].append(word)

    def numeric_cell(key: str) -> Reading[Number]:
        cell = cells[key]
        # Descriptions and printed units can spill into a numeric column.
        # Leave multiple numbers, prices with damaged digits and signs unresolved.
        if len(cell) > 1:
            numbers = [w for w in cell if not w.text.isalpha()]
            if len(numbers) == 1:
                cell = numbers
        return _number(cell, locale)

    return InvoiceLine(
        sku=_identifier(cells["sku"]),
        quantity=numeric_cell("quantity"),
        unit_price_net=numeric_cell("price"),
        line_net=numeric_cell("amount"),
    )


def _billed(line: InvoiceLine, columns: dict[str, float]) -> bool:
    if "price" not in columns and "quantity" not in columns:
        return line.line_net.value is not None
    # Zero-quantity notes with no price or product code are not billable rows.
    # Preserve them as unresolved evidence. A priced or coded zero stays a line.
    if line.sku.value is None and line.unit_price_net.value is None:
        return line.quantity.value not in (None, 0) and line.line_net.value is not None
    return line.line_net.value is not None or line.quantity.value is not None


def _tax(words: Row, locale: Locale | None) -> TaxLine:
    percent = next((i for i, w in enumerate(words) if "%" in w.text), None)
    rate = _number([], locale)
    if percent is not None:
        start = percent - 1 if words[percent].text == "%" else percent
        if start >= 0:
            span = words[start : percent + 1]
            match = re.fullmatch(
                r"(?:(?:zzgl\.?\s*)?(?:umsatzsteuer|mwst|vat)\.?\s*)?"
                r"(\d+(?:[.,]\d+)?)\s*%(?:\s*(?:von|of|auf)\s*(?:eur|gbp|€|£)?)?",
                _text(span),
                re.IGNORECASE,
            )
            value = parse_number(match[1], locale) if match else None
            if value is not None:
                rate = Reading[Number](original=value, evidence=tuple(span))
        # A printed tax base can appear before or after the percentage.
        words = [
            w
            for w in words[: max(0, start)] + words[percent + 1 :]
            if _key(w) not in {"von", "of", "auf"}
        ]
    return TaxLine(
        rate_percent=rate,
        base_net=_number(words[:-1], locale),
        vat=_number(words[-1:], locale),
    )


def _tax_summary(heading: Row, following: Row, locale: Locale | None) -> TaxLine | None:
    """Read rate, taxable base and tax below a horizontal summary heading."""
    keys = " ".join(_key(w) for w in heading)
    if "total net total tax" not in keys and "rate goods value vat value" not in keys:
        return None
    percent = next((i for i, w in enumerate(following) if w.text.endswith("%")), None)
    if percent is None or len(following) < percent + 3:
        return None
    start = percent - 1 if following[percent].text == "%" else percent
    if start < 0:
        return None
    return _tax(following[start : percent + 3], locale)


def _under(column: Evidence, row: Row) -> Row:
    return [w for w in row if column.box.left <= (w.box.left + w.box.right) / 2 <= column.box.right]


def _charge_band(row: Row, following: Row) -> dict[str, Row] | None:
    """Freight may be below its heading while the net is printed to the right."""
    keys = [_key(w) for w in row]
    start = next(
        (i for i in range(len(keys)) if keys[i : i + 3] == ["net", "sales", "total"]), None
    )
    if "carriage" not in keys or start is None:
        return None
    return {"carriage": _under(row[keys.index("carriage")], following), "net": row[start + 3 :]}


def vat_from_breakdown(taxes: Sequence[TaxLine]) -> Reading[Number]:
    """Without a separate printed total, require every tax amount before adding."""
    if len(taxes) == 1:
        return taxes[0].vat
    amounts = [t.vat.value for t in taxes if t.vat.value is not None]
    if not amounts or len(amounts) != len(taxes):
        return Reading[Number](original=None, unknown_reason="missing")
    return Reading[Number](
        original=sum(amounts, Decimal("0")),
        derived_from=tuple(f"vat_breakdown.{i}.vat" for i in range(len(taxes))),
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
    date_text = _text(date_words)
    if locale == "de" and re.match(r"^[^\d,]+,\s*\d", date_text):
        date_text = date_text.split(",", 1)[1].strip()
    day = parse_date(date_text, locale)
    currency_words = header.get("currency", [])
    code = _text(currency_words).upper()
    currency = code if re.fullmatch("[A-Z]{3}", code) else None
    lines: list[InvoiceLine] = []
    totals: dict[str, Row] = {}
    taxes: list[TaxLine] = []
    unparsed: Row = []
    # A currency symbol on a line can contradict the header. Check before
    # normalization strips any symbols from the amount.
    markers: dict[str, Row] = defaultdict(list)
    for word in words:
        for marker in re.findall(r"€|£|\bEUR\b|\bGBP\b", word.text):
            unit = {"€": "EUR", "£": "GBP"}.get(marker, marker)
            markers[unit].append(word)
            if currency and unit != currency:
                unparsed.append(word)
    if not currency_words and len(markers) == 1:
        currency, evidence = next(iter(markers.items()))
        currency_words = evidence[:1]
    in_table = bool(columns)
    for index, row in enumerate(body):
        following = body[index + 1] if index + 1 < len(body) else []
        if tax := _tax_summary(row, following, locale):
            in_table = False
            taxes.append(tax)
            continue
        if band := _charge_band(row, following):
            in_table = False
            if totals.keys() & band.keys():
                unparsed.extend(row)
            else:
                totals.update(band)
            # Other charge columns are outside the supported freight policy.
            unparsed.extend(following)
            continue
        labels = list(_labels(row, _TOTALS))
        if not labels:
            if in_table and columns:
                line = _line(row, columns, locale)
                if _billed(line, columns):
                    lines.append(line)
                else:
                    unparsed.extend(row)
            elif any(re.search(r"\d[.,]\d{2}$", w.text) for w in row):
                unparsed.extend(row)
            continue
        in_table = False
        if len(labels) != 1:
            unparsed.extend(row)
            continue
        name, _, end = labels[0]
        if name == "tax" and end < len(row) and _key(row[end]) in {"number", "no", "id", "code"}:
            continue
        tail = []
        for word in row[end:]:
            if word.text.strip("()") not in {"EUR", "GBP", "€", "£", ":"}:
                tail.append(word)
        if not tail:
            unparsed.extend(row)
        if name == "tax":
            if "%" in row[end - 1].text:
                tail.insert(0, row[end - 1])
            taxes.append(_tax(tail, locale))
        elif name == "unsupported" or name in totals:
            unparsed.extend(row)
        else:
            totals[name] = tail

    def amount(name: str) -> Reading[Number]:
        if name == "carriage" and _text(totals.get(name, [])).casefold() in {"none", "free", "nil"}:
            return Reading[Number](original=Decimal("0"), evidence=tuple(totals[name]))
        return _number(totals.get(name, []), locale)

    vat = amount("vat_total") if "vat_total" in totals else vat_from_breakdown(taxes)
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
