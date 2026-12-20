import json
from pathlib import Path

from streamlit.testing.v1 import AppTest

from invoice_lens.documents import inspect_pdf
from invoice_lens.layout import text_rows
from invoice_lens.ocr import recognize_pages

ROOT = Path(__file__).resolve().parents[1]


def test_group_by_position_even_when_tokens_arrive_reversed() -> None:
    (page,) = inspect_pdf((ROOT / "data/invoices/RE-2602.pdf").read_bytes())
    rows = text_rows(page.words[::-1])
    assert sum(map(len, rows)) == len(page.words)
    dock = next(row for row in rows if row[0].text == "DS-220")
    assert [w.text for w in dock] == ["DS-220", "Dockingstation", "20", "88,00", "1.760,00"]


def test_switching_invoices_replaces_preview_and_clears_previous_evidence(
    monkeypatch, tmp_path
) -> None:
    # Exercise a laptop without the optional model cache even on a full installation.
    monkeypatch.setattr(
        "invoice_lens.ocr.recognize_pages",
        lambda data, pages: recognize_pages(data, pages, models=tmp_path),
    )
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=15).run()
    assert not app.exception
    names = app.selectbox[0].options
    previous = None
    for name in ("RE-2602.pdf", "RE-2604.pdf", "INV-2603.pdf", "INV-2601.pdf"):
        app.selectbox[0].select_index(names.index(name)).run()
        assert not app.exception
        (component,) = app.get("bidi_component")
        payload = json.loads(component.proto.json)
        assert payload["image"] and payload["image"] != previous
        previous = payload["image"]
        report = payload["review"]
        if name == "RE-2604.pdf":
            assert payload["reason"] and payload["rows"] == []
            assert "setup_ocr.py" in payload["ocrError"]
            assert report == {"status": "review", "reason": "OCR could not read this page"}
        else:
            assert payload["reason"] is None
            assert Path(name).stem in {w["text"] for row in payload["rows"] for w in row}
            assert report["status"] == ("match" if name == "INV-2601.pdf" else "review")
            assert len(report["lines"]) == 4
        if name == "RE-2602.pdf":
            words = [w for row in payload["rows"] for w in row]
            assert report["difference"] == "€0.00"
            assert [
                (card["sku"], words[card["source"][0]]["text"], card["delta"])
                for card in report["findings"]
            ] == [("DS-220", "88,00", "−€40.00"), ("KB-100", "52", "+€40.00")]


def test_revisiting_a_scan_reuses_only_session_evidence(monkeypatch):
    calls = 0

    def recognize(data, pages):
        nonlocal calls
        calls += 1
        # A controlled reading for the browser state test. CPU inference is covered separately.
        (original,) = inspect_pdf((ROOT / "data/invoices/RE-2602.pdf").read_bytes())
        words = tuple(w.model_copy(update={"method": "paddleocr"}) for w in original.words)
        return (pages[0].model_copy(update={"words": words}),)

    monkeypatch.setattr("invoice_lens.ocr.recognize_pages", recognize)
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=15).run()
    options = app.selectbox[0].options
    for name in ("RE-2604.pdf", "INV-2601.pdf", "RE-2604.pdf"):
        app.selectbox[0].select_index(options.index(name)).run()
        assert not app.exception
        payload = json.loads(app.get("bidi_component")[0].proto.json)
        if name == "RE-2604.pdf":
            assert payload["rows"][0][0]["method"] == "paddleocr"
            assert isinstance(app.session_state["last_scan"][1], str)
        else:
            assert payload["review"]["status"] == "match"
    assert calls == 1
