from io import BytesIO
from pathlib import Path

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject

from invoice_lens.documents import DocumentError, inspect_pdf, render_page

INVOICES = Path(__file__).resolve().parents[1] / "data" / "invoices"


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("INV-2601.pdf", {"1,000.00", "3,425.00", "4,075.75"}),
        ("RE-2602.pdf", {"Währung", "52", "88,00", "3.425,00"}),
        ("INV-2603.pdf", {"12.95", "388.50", "653.32"}),
    ],
)
def test_native_words_are_located_and_traceable(name: str, expected: set[str]) -> None:
    data = (INVOICES / name).read_bytes()
    (page,) = inspect_pdf(data)
    assert page.ocr_reason is None
    assert expected <= {w.text for w in page.words}
    assert all(w.method == "pdf" and w.page == 1 and w.confidence is None for w in page.words)
    image = render_page(data, 1, dpi=120).convert("L")
    for word in page.words:
        if word.text in expected:
            low, high = image.crop(word.box.pixels(*image.size)).getextrema()
            assert high - low > 100


def test_routes_pages_individually_even_when_renamed(tmp_path: Path) -> None:
    output = tmp_path / "unrelated.pdf"
    writer = PdfWriter()
    for name in ("RE-2604.pdf", "INV-2601.pdf"):
        writer.add_page(PdfReader(INVOICES / name).pages[0])
    writer.write(output)
    data = output.read_bytes()
    scan, digital = inspect_pdf(data)
    assert scan.ocr_reason == "no_text" and not scan.words
    assert render_page(data, 1).size == (2481, 3508)
    assert digital.ocr_reason is None and digital.words
    assert all(word.page == 2 for word in digital.words)


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_visible_coordinates_follow_crop_and_rotation(rotation: int) -> None:
    original = PdfReader(INVOICES / "RE-2602.pdf").pages[0]
    original.cropbox.lower_left = (100, 145)
    original.cropbox.upper_right = (570, 695)
    writer = PdfWriter()
    writer.add_page(original.rotate(rotation))
    out = BytesIO()
    writer.write(out)
    data = out.getvalue()
    (page,) = inspect_pdf(data)
    assert page.rotation == rotation
    assert page.ocr_reason is None
    image = render_page(data, 1, dpi=144).convert("L")
    assert image.size == (2 * page.width, 2 * page.height)
    assert "Nordbogen" not in {word.text for word in page.words}
    for text in ("52", "88,00"):
        (box,) = [word.box for word in page.words if word.text == text]
        low, high = image.crop(box.pixels(*image.size)).getextrema()
        assert high - low > 120


def test_mixed_image_and_text_requests_one_ocr_pass() -> None:
    writer = PdfWriter()
    page = writer.add_page(PdfReader(INVOICES / "RE-2604.pdf").pages[0])
    page.merge_page(PdfReader(INVOICES / "INV-2601.pdf").pages[0])
    out = BytesIO()
    writer.write(out)
    (result,) = inspect_pdf(out.getvalue())
    assert result.ocr_reason == "image_content"
    assert not result.words


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        (b"invoice 1.00", "sparse"),
        (rb"invoice \(cid:987\) other words quantity unit price total 1.00", "garbled"),
    ],
)
def test_unreliable_text_is_excluded_from_evidence(text: bytes, reason: str) -> None:
    writer = PdfWriter()
    page = writer.add_page(PdfReader(INVOICES / "INV-2601.pdf").pages[0])
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 30 500 Td (" + text + b") Tj ET")
    page.replace_contents(stream)
    out = BytesIO()
    writer.write(out)
    (result,) = inspect_pdf(out.getvalue())
    assert result.ocr_reason == reason
    assert not result.words


def test_overlaid_text_is_counted_once() -> None:
    source = PdfReader(INVOICES / "RE-2602.pdf").pages[0]
    writer = PdfWriter()
    page = writer.add_page(source)
    page.merge_page(source)
    out = BytesIO()
    writer.write(out)
    (result,) = inspect_pdf(out.getvalue())
    assert sum(word.text == "88,00" for word in result.words) == 1


@pytest.mark.parametrize("data", [b"", b"invalid", b"%PDF-1.6\ninvalid"])
def test_rejects_bad_input_without_echoing_content(data: bytes) -> None:
    with pytest.raises(DocumentError) as error:
        inspect_pdf(data)
    assert "invalid" not in str(error.value)


def test_guards_page_and_raster_size() -> None:
    data = (INVOICES / "INV-2601.pdf").read_bytes()
    with pytest.raises(DocumentError):
        render_page(data, 0)
    with pytest.raises(DocumentError):
        render_page(data, 1, dpi=600)
