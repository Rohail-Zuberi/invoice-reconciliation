"""Offline milestone evaluation. Document processing never receives the reference data."""

import argparse
import json
import logging
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any

from invoice_lens.documents import DocumentError, inspect_pdf, render_page
from invoice_lens.domain import Review
from invoice_lens.engines import Engine
from invoice_lens.ocr import recognize_pages
from invoice_lens.orders import read_orders
from invoice_lens.reconciliation import review_document

ROOT = Path(__file__).resolve().parents[1]


def _exact(result: Review, case: dict[str, Any]) -> bool:
    invoice = result.invoice
    if invoice is None:
        return False
    reference = case["expected_extraction"]
    for key in (
        "invoice_number",
        "invoice_date",
        "po_number",
        "supplier_id",
        "currency",
        "net_total",
        "vat",
        "gross_total",
    ):
        if str(getattr(invoice, key).value) != reference[key]:
            return False
    actual_rows = Counter(
        (line.sku.value, line.quantity.value, line.unit_price_net.value, line.line_net.value)
        for line in invoice.lines
    )
    expected_rows = Counter(
        (
            line["sku"],
            Decimal(str(line["quantity"])),
            Decimal(line["unit_price_net"]),
            Decimal(line["line_net"]),
        )
        for line in reference["lines"]
    )
    decision = case["expected_result"]
    deltas = {pair.sku: pair.line_delta_net for pair in result.comparisons}
    actual_issues = Counter(
        (
            issue.sku,
            issue.code,
            str(issue.expected),
            str(issue.observed),
            deltas.get(issue.sku or ""),
        )
        for issue in result.findings
    )
    expected_issues = Counter(
        (
            issue["sku"],
            issue["reason"],
            str(issue["expected"]),
            str(issue["observed"]),
            Decimal(issue["line_delta_net"]),
        )
        for issue in decision["exceptions"]
    )
    return (
        actual_rows == expected_rows
        and actual_issues == expected_issues
        and result.status == decision["status"]
        and result.invoice_minus_po_net == Decimal(decision["invoice_minus_po_net"])
    )


def synthetic(engine: Engine = "paddleocr") -> bool:
    with (ROOT / "data/purchase_orders.csv").open(newline="", encoding="utf-8-sig") as file:
        orders = read_orders(file)
    predictions = {}
    for path in (ROOT / "data/invoices").glob("*.pdf"):
        data = path.read_bytes()
        pages = recognize_pages(data, inspect_pdf(data), engine=engine)
        if pages[0].ocr_error:
            print("OCR unavailable", pages[0].ocr_error)
        predictions[path.name] = review_document(pages, orders, required_rate=Decimal("19"))
    cases = json.loads((ROOT / "evaluation/expected.json").read_text(encoding="utf-8"))
    exact = false_matches = 0
    for case in cases:
        result = predictions.get(case["file"])
        if result is None:
            print(case["file"], "missing")
            continue
        if result.status == "match" and case["expected_result"]["status"] != "match":
            false_matches += 1
        if _exact(result, case):
            exact += 1
            print(case["file"], "exact", result.status, result.invoice_minus_po_net)
        else:
            print(case["file"], "failed", [f.code for f in result.findings])
    print(f"Synthetic complete cases {exact}/{len(cases)} | false matches {false_matches}")
    return exact == len(cases) == 4 and not false_matches


def real_pages() -> bool:
    """Measure routing and renderability only. Real records have no verified orders."""
    root = ROOT / "real_invoices"
    files = sorted((root / "local_pdfs").glob("*.pdf"))
    if len(files) != 12:
        raise SystemExit("Expected 12 local pages. Run the supplied downloader first.")
    counts: dict[str, Counter[str]] = {"EN": Counter(), "DE": Counter()}
    for path in files:
        # Language is a reporting group only. No path or label enters inference.
        stats = counts[path.stem.split("-")[0]]
        try:
            data = path.read_bytes()
            pages = inspect_pdf(data)
            if len(pages) != 1:
                stats["failed"] += 1
                continue
            result = review_document(pages, ())
            stats[result.status] += 1
            stats[pages[0].ocr_reason or "native"] += 1
            render_page(data, 1, dpi=300).close()
            stats["rendered"] += 1
        except (OSError, DocumentError):
            stats["failed"] += 1
    print("Real pages, native inspection and 300 dpi rendering only")
    print(json.dumps(counts, sort_keys=True))
    directory = root / "local_results"
    directory.mkdir(exist_ok=True)
    try:
        with (directory / "native-routing-first.json").open("x", encoding="utf-8") as file:
            json.dump(counts, file, indent=2, sort_keys=True)
    except FileExistsError:
        pass  # Preserve the first run for later comparisons.
    return all(c["rendered"] == c["review"] == 6 and not c["failed"] for c in counts.values())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=["paddleocr", "tesseract"], default="paddleocr")
    parser.add_argument("--real-pages", action="store_true", help="Run the real routing check only")
    args = parser.parse_args()
    logging.getLogger("pdfminer").setLevel(logging.CRITICAL)
    if args.real_pages:
        logging.disable(logging.CRITICAL)
    raise SystemExit(0 if (real_pages() if args.real_pages else synthetic(args.engine)) else 1)
