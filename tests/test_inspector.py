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
        lambda data, pages, **kwargs: recognize_pages(data, pages, models=tmp_path, **kwargs),
    )
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=15).run()
    assert not app.exception
    names = app.selectbox[0].options
    previous = None
    for name in ("RE-2602.pdf", "RE-2604.pdf", "INV-2603.pdf", "INV-2601.pdf"):
        app.selectbox(key="sample").select_index(names.index(name)).run()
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

    def recognize(data, pages, **kwargs):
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
        app.selectbox(key="sample").select_index(options.index(name)).run()
        assert not app.exception
        payload = json.loads(app.get("bidi_component")[0].proto.json)
        if name == "RE-2604.pdf":
            assert payload["rows"][0][0]["method"] == "paddleocr"
            assert isinstance(app.session_state["last_scan_paddleocr"][1], str)
        else:
            assert payload["review"]["status"] == "match"
    assert calls == 1


def test_review_changes_are_scoped_and_exported_from_the_active_session():
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=20).run()

    def payload():
        assert not app.exception
        return json.loads(app.get("bidi_component")[0].proto.json)

    def select(filename):
        picker = app.selectbox(key="sample")
        picker.select_index(picker.options.index(filename)).run()

    select("INV-2601.pdf")
    original = payload()
    request = dict(
        revision=original["editor"]["revision"],
        field="lines.0.quantity",
        action="correct",
        value="49",
        reason="Synthetic test",
    )
    app.session_state["pending_edit"] = request
    app.run()
    edited = payload()
    assert edited["review"]["status"] == "review"
    assert edited["review"]["lines"][0]["quantity"] == "49"
    report = json.loads(edited["report"])
    assert report["initial"]["status"] == "match"
    assert report["current"]["status"] == "review"
    assert report["fields"]["lines.0.quantity"]["original"] == "50"
    assert report["fields"]["lines.0.quantity"]["value"] == "49"
    assert len(report["changes"]) == 1

    app.session_state["pending_edit"] = request
    select("INV-2603.pdf")
    other = payload()
    assert other["editor"]["error"] and other["editor"]["draft"] is None
    assert not json.loads(other["report"])["changes"]
    assert other["review"]["difference"] == "+€13.50"
    select("INV-2601.pdf")
    assert payload()["review"]["lines"][0]["quantity"] == "49"
    assert not payload()["editor"]["error"]
    app.session_state["pending_edit"] = {
        "revision": edited["editor"]["revision"],
        "field": "lines.0.quantity",
        "action": "restore",
    }
    app.run()
    result = json.loads(payload()["report"])
    assert result["current"]["status"] == "match"
    assert [change["action"] for change in result["changes"]] == ["correct", "restore"]
