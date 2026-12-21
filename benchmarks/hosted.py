"""Evaluate the hosted language packs locally. Only aggregate counts leave memory."""

import json
import logging

from invoice_lens.documents import inspect_pdf
from invoice_lens.reconciliation import review_document
from ui.hosted import recognize_scan

from .compare_ocr import ROOT
from .score_ocr import Predictions, score_predictions


def main() -> None:
    logging.disable(logging.CRITICAL)
    files = sorted((ROOT / "local_pdfs").glob("*.pdf"))
    if len(files) != 12:
        raise SystemExit("Expected the 12 local evaluation pages.")
    predictions: Predictions = {"tesseract_debian": {}}
    failures = 0
    for path in files:
        data = path.read_bytes()
        pages = inspect_pdf(data)
        if len(pages) != 1:
            raise SystemExit("Expected single-page documents.")
        (page,) = recognize_scan(data, pages) if pages[0].ocr_reason else pages
        if page.ocr_error:
            failures += 1
        review = review_document((page,), ())
        predictions["tesseract_debian"][path.name] = (review, page.words)

    print(json.dumps(score_predictions(predictions), indent=2))
    if failures:
        raise SystemExit(f"OCR failed on {failures} pages. Check the Debian model installation.")


if __name__ == "__main__":
    main()
