"""Score frozen full-page predictions, optionally replaying only the shared parser."""

import argparse
import json
from collections import Counter
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any

from benchmarks.compare_ocr import ENGINES, ROOT, run_folder
from invoice_lens.documents import PageInspection
from invoice_lens.domain import Evidence, InvoiceLine, Review
from invoice_lens.extraction import extract_invoice
from invoice_lens.normalization import parse_number
from invoice_lens.reconciliation import reconcile

type Reference = dict[str, Any]
type Counts = dict[str, Counter[str]]
type Predictions = dict[str, dict[str, tuple[Review, tuple[Evidence, ...]]]]
FIELDS = ("invoice_date", "currency", "net_total", "vat", "gross_total")


def align(
    expected: list[Reference], lines: tuple[InvoiceLine, ...]
) -> tuple[list[InvoiceLine | None], int]:
    """Unique SKU first. For uncoded rows keep printed order and allow gaps.

    Only quantity and unit price break ties between possible gaps. Neither the
    target amount nor the diagnostics can choose a row for the scorer.
    """
    pairs: list[InvoiceLine | None] = [None] * len(expected)
    remaining = list(lines)
    uncoded = []
    for i, row in enumerate(expected):
        if row.get("sku") is None:
            uncoded.append(i)
            continue
        hits = [j for j, line in enumerate(remaining) if line.sku.value == str(row["sku"])]
        if len(hits) == 1:
            pairs[i] = remaining.pop(hits[0])
    if not uncoded:
        return pairs, len(remaining)

    @lru_cache(None)
    def cost(i: int, j: int) -> int:
        if i == len(uncoded) or j == len(remaining):
            return 3 * (len(uncoded) - i + len(remaining) - j)
        return min(penalty(i, j) + cost(i + 1, j + 1), 3 + cost(i + 1, j), 3 + cost(i, j + 1))

    def penalty(i: int, j: int) -> int:
        ref = expected[uncoded[i]]
        penalty = 0
        for key in ("quantity", "unit_price_net"):
            if ref.get(key) is not None:
                value = getattr(remaining[j], key).value
                penalty += 1 if value is None else 2 * (value != Decimal(str(ref[key])))
        return penalty

    i = j = used = 0
    while i < len(uncoded) and j < len(remaining):
        if cost(i, j) == penalty(i, j) + cost(i + 1, j + 1):
            pairs[uncoded[i]] = remaining[j]
            i += 1
            j += 1
            used += 1
        elif cost(i, j) == 3 + cost(i + 1, j):
            i += 1
        else:
            j += 1
    return pairs, len(remaining) - used


def outcome(value: object, target: object) -> str:
    if value is None:
        return "correct" if target is None else "unknown"
    if isinstance(value, Decimal):
        return "correct" if target is not None and value == Decimal(str(target)) else "wrong"
    return "correct" if str(value) == target else "wrong"


def region_text(words: tuple[Evidence, ...], bounds: list[int]) -> str:
    """Take the centers inside a marked region, never the closest matching text."""
    left, top, right, bottom = bounds
    hits = [
        w
        for w in words
        if left <= 500 * (w.box.left + w.box.right) <= right
        and top <= 500 * (w.box.top + w.box.bottom) <= bottom
    ]
    return " ".join(w.text for w in sorted(hits, key=lambda w: w.box.left))


def score_one(
    review: Review, words: tuple[Evidence, ...], expected: Reference, regions: list[Reference]
) -> Counts:
    counts: Counts = {}
    inv = review.invoice
    for key in (*FIELDS, "invoice_number"):
        name = "hidden_number" if key == "invoice_number" and expected[key] is None else key
        value = getattr(inv, key).value if inv else None
        counts[name] = Counter([outcome(value, expected[key]) if inv else "unknown"])
    pairs, extra = align(expected["lines"], inv.lines if inv else ())
    counts["line_net"] = Counter()
    counts["rows"] = Counter(extra=extra, missing=pairs.count(None))
    for ref, line in zip(expected["lines"], pairs, strict=True):
        counts["line_net"][outcome(line.line_net.value if line else None, ref["line_net"])] += 1
    counts["regions"] = Counter()
    for region in regions:
        text = region_text(words, region["box"])
        counts["regions"]["total"] += 1
        counts["regions"]["printed"] += text == region["printed"]
        counts["regions"]["normalized"] += parse_number(text) == Decimal(region["amount"])
    counts["pages"] = Counter([review.status])
    return counts


def predictions(folder: Path, rescore: bool) -> Predictions:
    predictions: Predictions = {}
    for engine in ENGINES:
        samples = json.loads((folder / f"{engine}.json").read_text(encoding="utf-8"))["pages"]
        predictions[engine] = {}
        for file, sample in samples.items():
            words = tuple(Evidence.model_validate(w) for w in sample["words"])
            review = Review.model_validate(sample["review"])
            if rescore and (sample["native"] or words):
                routed = (
                    PageInspection.model_validate(sample["native"]).words
                    if sample["native"]
                    else words
                )
                review = reconcile(extract_invoice(routed), ())
            predictions[engine][file] = (review, words)
    return predictions


def score(folder: Path, rescore: bool) -> dict[str, dict[str, Counts]]:
    return score_predictions(predictions(folder, rescore))


def score_predictions(results: Predictions) -> dict[str, dict[str, Counts]]:
    """Load references only after all documents have been processed."""
    refs = ROOT / "evaluation"
    cases = json.loads((refs / "expected.json").read_text(encoding="utf-8-sig"))
    diagnostics = json.loads((refs / "amount_regions.json").read_text(encoding="utf-8-sig"))
    regions = {item["file"]: item["regions"] for item in diagnostics["documents"]}
    report: dict[str, dict[str, Counts]] = {}
    for engine, samples in results.items():
        if set(samples) != set(regions) or set(samples) != {case["file"] for case in cases}:
            raise ValueError("The paired inputs and references do not agree")
        groups: dict[str, Counts] = {"all": {}, "en": {}, "de": {}}
        for case in cases:
            file = case["file"]
            counts = score_one(*samples[file], case["expected_extraction"], regions[file])
            for group in ("all", case["language"]):
                for key, counts_for_key in counts.items():
                    groups[group].setdefault(key, Counter()).update(counts_for_key)
        report[engine] = groups
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    parser.add_argument("--reparse", action="store_true", help="Apply current parser to saved OCR")
    args = parser.parse_args()
    folder = run_folder(args.run)
    report = score(folder, args.reparse)
    output = json.dumps(report, indent=2)
    if not args.reparse and not (folder / "scores.json").exists():
        with (folder / "scores.json").open("x", encoding="utf-8") as file:
            file.write(output)
    print(output)
