"""Inspect PDF bytes without consulting filenames, purchase orders or labels."""

import re
from collections import defaultdict
from io import BytesIO
from math import ceil, isfinite
from threading import Lock
from typing import Literal

import pdfplumber
import pypdfium2 as pdfium
from pdfplumber._typing import T_obj, T_obj_list
from pdfplumber.page import Page
from pdfplumber.utils.text import extract_words
from PIL import Image

from .domain import Box, Evidence, Record

_PDFIUM = Lock()  # PDFium calls must be serialized across Streamlit sessions.
_MAX_BYTES = 16 * 1024 * 1024
_MAX_PAGES = 50
_MAX_PIXELS = 24_000_000
_GARBLED = re.compile(r"\(cid:\d+\)|[\ufffd\ue000-\uf8ff\x00-\x08\x0b-\x1f]")
_AMOUNT = re.compile(r"\d[.,]\d{2}\b")
OcrReason = Literal["no_text", "garbled", "sparse", "image_content", "invalid_text"]


class DocumentError(ValueError):
    """Public error messages must never include raw document content."""


class PageInspection(Record):
    number: int
    rotation: int
    width: float
    height: float
    words: tuple[Evidence, ...]
    ocr_reason: OcrReason | None
    ocr_error: str | None = None


def _check_input(data: bytes) -> None:
    if len(data) > _MAX_BYTES or not data.startswith(b"%PDF-"):
        raise DocumentError("Expected a PDF of at most 16 MiB.")


def _viewport(page: Page) -> tuple[float, float, float, float]:
    """Translate the raw crop rectangle into pdfplumber's rotated media frame."""
    ml, mb, mr, mt = page.page_obj.mediabox
    cl, cb, cr, ct = page.page_obj.cropbox
    cl, cb, cr, ct = max(ml, cl), max(mb, cb), min(mr, cr), min(mt, ct)
    width, height = cr - cl, ct - cb
    if not all(isfinite(n) and n > 0 for n in (width, height)):
        raise DocumentError("Invalid visible page dimensions.")
    dx, dy = {
        0: (cl - ml, mt - ct),
        90: (cb - mb, cl - ml),
        180: (mr - cr, cb - mb),
        270: (mt - ct, mr - cr),
    }[page.rotation]
    if page.rotation in (90, 270):
        width, height = height, width
    return page.mediabox[0] + dx, page.mediabox[1] + dy, width, height


def _native_words(page: Page) -> T_obj_list:
    # Each text matrix already includes PDF rotation. Use glyph direction so a
    # 180-degree page cannot silently turn "52" into the equally plausible "25".
    groups: dict[tuple[bool, bool], T_obj_list] = defaultdict(list)
    for char in page.dedupe_chars().chars:
        a, b = char["matrix"][:2]
        groups[(a < 0, b > 0)].append(char)
    words = []
    for (reverse_x, reverse_y), chars in groups.items():
        words.extend(
            extract_words(
                chars,
                char_dir="rtl" if reverse_x else "ltr",
                char_dir_rotated="btt" if reverse_y else "ttb",
            )
        )
    return sorted(words, key=lambda w: (w["top"], w["x0"]))


def _inspect_page(page: Page) -> PageInspection:
    x, y, width, height = _viewport(page)

    def visible_box(obj: T_obj) -> Box | None:
        left, top = max(x, obj["x0"]), max(y, obj["top"])
        right, bottom = min(x + width, obj["x1"]), min(y + height, obj["bottom"])
        if right <= left or bottom <= top:
            return None
        return Box(
            left=(left - x) / width,
            top=(top - y) / height,
            right=min(1, (right - x) / width),
            bottom=min(1, (bottom - y) / height),
        )

    words: list[Evidence] = []
    reason: OcrReason | None = None
    try:
        for word in _native_words(page):
            box = visible_box(word)
            if box and word["text"].strip():
                words.append(
                    Evidence(page=page.page_number, text=word["text"], box=box, method="pdf")
                )
        images = [box for image in page.images if (box := visible_box(image))]
        image_area = sum((b.right - b.left) * (b.bottom - b.top) for b in images)
        if not words:
            reason = "no_text"
        elif any(_GARBLED.search(w.text) for w in words):
            reason = "garbled"
        elif image_area >= 0.1:
            reason = "image_content"
        elif len(words) < 8 or not any(_AMOUNT.search(w.text) for w in words):
            reason = "sparse"
    except Exception:
        # A broken font or content stream may still render correctly in PDFium.
        reason = "invalid_text"

    return PageInspection(
        number=page.page_number,
        rotation=page.rotation,
        width=width,
        height=height,
        words=tuple(words) if reason is None else (),  # Only one source per page.
        ocr_reason=reason,
    )


def inspect_pdf(data: bytes) -> tuple[PageInspection, ...]:
    _check_input(data)
    try:
        with _PDFIUM, pdfium.PdfDocument(data) as document:
            count = len(document)
            if not 1 <= count <= _MAX_PAGES:
                raise DocumentError("Expected between 1 and 50 pages.")
        with pdfplumber.open(BytesIO(data)) as pdf:
            if len(pdf.pages) != count:
                raise DocumentError("PDF readers disagree on the page count.")
            pages = []
            for page in pdf.pages:
                pages.append(_inspect_page(page))
                page.close()
            return tuple(pages)
    except DocumentError:
        raise
    except Exception:
        raise DocumentError("Cannot inspect this PDF. Check for damage or encryption.") from None


def render_page(data: bytes, number: int, *, dpi: int = 300) -> Image.Image:
    """Render the displayed page. PDFium already applies CropBox and Rotate."""
    _check_input(data)
    if not 36 <= dpi <= 600:
        raise DocumentError("Resolution must be between 36 and 600 dpi.")
    try:
        with _PDFIUM, pdfium.PdfDocument(data) as document:
            if not 1 <= number <= len(document) <= _MAX_PAGES:
                raise DocumentError("Invalid page number or page count.")
            page = document[number - 1]
            scale = dpi / 72
            width, height = (ceil(n * scale) for n in page.get_size())
            if min(width, height) <= 0 or width * height > _MAX_PIXELS:
                raise DocumentError("Page is too large or empty at this resolution.")
            bitmap = page.render(scale=scale, may_draw_forms=False)
            image: Image.Image = bitmap.to_pil().convert("RGB")
            return image
    except DocumentError:
        raise
    except Exception:
        raise DocumentError("Cannot render this PDF page.") from None
