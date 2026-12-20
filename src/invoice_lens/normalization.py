"""Strict, locale-aware parsing. Never repair digits or consult an order."""

import re
from datetime import date
from decimal import Decimal
from typing import Literal

Locale = Literal["en", "de"]
_MONTHS = (
    "january february march april may june july august september october november december"
).split()
_GERMAN_MONTHS = (
    "januar februar märz april mai juni juli august september oktober november dezember"
).split()


def parse_number(raw: str, locale: Locale | None = None) -> Decimal | None:
    """Read an integer or decimal with up to four fractional digits.

    Validate grouping before removing separators. A single three-digit tail
    such as 1,000 needs independent locale evidence.
    """
    text = raw.strip().replace("−", "-")
    # Sterling amounts below £1 may be printed without a leading zero.
    if re.fullmatch(r"£\s*\.\d\d", text) and locale != "de":
        return Decimal(text[1:].strip())
    text = re.sub(r"^(?:EUR|GBP|€|£)\s*|\s*(?:EUR|GBP|€|£)$", "", text)
    if not re.fullmatch(r"[+-]?[0-9][0-9.,]{0,20}", text):
        return None
    results = set()
    for language, group, point in (("en", ",", "."), ("de", ".", ",")):
        if locale and language != locale:
            continue
        whole = rf"(?:[0-9]+|[0-9]{{1,3}}(?:{re.escape(group)}[0-9]{{3}})+)"
        if re.fullmatch(rf"[+-]?{whole}(?:{re.escape(point)}[0-9]{{1,4}})?", text):
            number = Decimal(text.replace(group, "").replace(point, "."))
            if abs(number) < Decimal("1e12"):
                results.add(number)
    return results.pop() if len(results) == 1 else None


def parse_date(raw: str, locale: Locale | None = None) -> date | None:
    """Accept ISO, explicit day/month names and unambiguous European dates."""
    text = raw.strip().casefold()
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            return date.fromisoformat(text)
        if locale == "de" and (match := re.fullmatch(r"(\d{1,2})\.\s+([a-zä]+)\s+(\d{4})", text)):
            return date(int(match[3]), _GERMAN_MONTHS.index(match[2]) + 1, int(match[1]))
        if match := re.fullmatch(r"(\d{1,2})\s+([a-z]+)\.?\s+(\d{4})", text):
            name = match[2]
            month = next((i for i, m in enumerate(_MONTHS, 1) if name in (m, m[:3])), 0)
            return date(int(match[3]), month, int(match[1]))
        if match := re.fullmatch(r"(\d{1,2})([./-])(\d{1,2})\2(\d{4})", text):
            day, month, year = int(match[1]), int(match[3]), int(match[4])
            if locale == "de" or day > 12 or day == month:
                return date(year, month, day)
    except ValueError:
        return None
    return None
