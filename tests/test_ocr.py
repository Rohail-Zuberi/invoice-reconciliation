from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock

import pytest
from PIL import Image

from invoice_lens.documents import inspect_pdf
from invoice_lens.engines import _spans, _word
from invoice_lens.layout import text_rows
from invoice_lens.models import MODELS, model_files
from invoice_lens.ocr import OcrError, OcrWorker, recognize_pages
from invoice_lens.orders import read_orders
from invoice_lens.reconciliation import review_document
from ui.presenter import present

DATA = Path(__file__).resolve().parents[1] / "data"


def test_display_coordinates_and_word_scores():
    word = _word("tesseract", 3, (900, 600), "4,20", (-1, 60, 450, 650), 0.83)
    assert word.page == 3 and word.confidence == 0.83
    assert word.box.pixels(450, 300) == (0, 30, 225, 300)
    assert _word("paddleocr", 1, (900, 600), "5", (1000, 600, 1100, 650), 0.9) is None


def test_paddle_does_not_split_amount_punctuation_or_guess_subboxes():
    raw = "Total 2,35"
    pieces = ["Total", " ", "2", ",", "35"]
    boxes = [(i * 20, 0, i * 20 + 20, 10) for i in range(len(pieces))]
    bounds = (0, 0, 100, 10)
    assert _spans(raw, pieces, boxes, bounds) == [("Total", boxes[0]), ("2,35", (40, 0, 100, 10))]
    assert _spans(raw, pieces[:-1], boxes, bounds) == [(raw, bounds)]


def test_native_documents_skip_ocr_and_its_dependencies(tmp_path):
    data = (DATA / "invoices/INV-2601.pdf").read_bytes()
    pages = inspect_pdf(data)
    assert recognize_pages(data, pages, models=tmp_path) is pages


@pytest.mark.parametrize("error", ["models_missing", "model_invalid"])
def test_missing_or_damaged_models_fail_closed(tmp_path, error):
    if error == "model_invalid":
        asset = tmp_path / next(iter(model_files("paddleocr")))
        asset.parent.mkdir()
        asset.write_bytes(b"partial download")
    data = (DATA / "invoices/RE-2604.pdf").read_bytes()
    pages = recognize_pages(data, inspect_pdf(data), models=tmp_path)
    assert not pages[0].words and pages[0].ocr_error == error
    result = review_document(pages, ())
    assert result.status == "review"
    assert [f.code for f in result.findings] == ["ocr_failed", "order_unavailable"]


def test_worker_discards_timed_out_channel():
    worker = OcrWorker("tesseract", timeout=0.01)
    conn = Mock()
    conn.poll.return_value = False
    worker._conn = conn
    with Image.new("RGB", (2, 2)) as image:
        with pytest.raises(OcrError, match="timeout"):
            worker.recognize(image, 1)
        with pytest.raises(OcrError, match="worker_closed"):
            worker.recognize(image, 2)
    conn.close.assert_called_once()
    conn.recv.assert_not_called()


@pytest.mark.skipif(
    not all((MODELS / f).is_file() for f in model_files("paddleocr")),
    reason="Run scripts/setup_ocr.py to enable CPU inference",
)
def test_live_scan_is_independent_of_filename_and_links_the_reading(tmp_path):
    renamed = tmp_path / "renamed.pdf"
    renamed.write_bytes((DATA / "invoices/RE-2604.pdf").read_bytes())
    data = renamed.read_bytes()
    pages = recognize_pages(data, inspect_pdf(data))
    (page,) = pages
    assert page.ocr_error is None and page.ocr_reason == "no_text"
    assert page.words and all(
        w.method == "paddleocr" and w.confidence is not None for w in page.words
    )
    with (DATA / "purchase_orders.csv").open(newline="", encoding="utf-8-sig") as file:
        orders = read_orders(file)
    review = review_document(pages, orders, required_rate=Decimal("19"))
    assert review.status == "review"
    assert review.invoice_minus_po_net == Decimal("40.00")
    assert len(review.comparisons) == 4
    (issue,) = review.findings
    assert (issue.code, issue.sku, issue.expected, issue.observed) == (
        "quantity_mismatch",
        "KB-100",
        50,
        52,
    )
    rows = text_rows(page.words)
    words = [w for row in rows for w in row]
    (finding,) = present(review, rows)["findings"]
    (source,) = finding["source"]
    assert words[source].text == "52" and words[source] in issue.evidence
