"""CPU OCR backends. Only the isolated worker imports the native libraries."""

import os
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Literal

from PIL import Image

from .domain import Box, Evidence

type Engine = Literal["paddleocr", "tesseract"]
type Recognize = Callable[[Image.Image, int], tuple[Evidence, ...]]
DETECTOR = "PP-OCRv6_medium_det"
RECOGNIZER = "PP-OCRv6_medium_rec"
THREADS = 4
DPI = 300


def _word(
    engine: Engine,
    page: int,
    size: tuple[int, int],
    raw: str,
    bounds: Sequence[float],
    confidence: float,
) -> Evidence | None:
    width, height = size
    x0, y0, x1, y1 = map(float, bounds)
    left, top = max(x0, 0) / width, max(y0, 0) / height
    right, bottom = min(x1, width) / width, min(y1, height) / height
    if not raw.strip() or right <= left or bottom <= top:
        return None
    return Evidence(
        page=page,
        text=raw,
        method=engine,
        box=Box(left=left, top=top, right=right, bottom=bottom),
        confidence=min(confidence, 1.0) if confidence >= 0 else None,
    )


def _tesseract(models: Path) -> Recognize:
    import tesserocr as tess

    api = tess.PyTessBaseAPI(
        path=str(models / "tessdata"), lang="eng+deu", oem=tess.OEM.LSTM_ONLY, psm=tess.PSM.AUTO
    )
    if not {"eng", "deu"} <= set(api.GetLoadedLanguages()):
        raise RuntimeError("Both LSTM language models must load")
    level = tess.RIL.WORD

    def recognize(image: Image.Image, page: int) -> tuple[Evidence, ...]:
        words = []
        try:
            api.SetImage(image)
            api.SetSourceResolution(DPI)
            if not api.Recognize():
                return ()
            iterator = api.GetIterator()
            if iterator is None:
                return ()
            for item in tess.iterate_level(iterator, level):
                bounds = item.BoundingBox(level)
                if bounds is None:
                    continue
                word = _word(
                    "tesseract",
                    page,
                    image.size,
                    item.GetUTF8Text(level) or "",
                    bounds,
                    item.Confidence(level) / 100,
                )
                if word:
                    words.append(word)
        finally:
            api.Clear()
            api.ClearAdaptiveClassifier()
        return tuple(words)

    return recognize


def _spans(
    raw: str, tokens: Sequence[str], boxes: Sequence[Sequence[float]], bounds: Sequence[float]
) -> list[tuple[str, Sequence[float]]]:
    # Paddle splits accents and punctuation, including decimal points, into
    # pieces. Merge their measured boxes only across non-whitespace pieces.
    if "".join(tokens) != raw or len(tokens) != len(boxes) or len(raw.split()) <= 1:
        return [(raw, bounds)]
    spans: list[tuple[str, Sequence[float]]] = []
    current = ""
    for token, box in zip(tokens, boxes, strict=True):
        if token.isspace():
            current = ""
            continue
        if current:
            _, (left, top, right, bottom) = spans.pop()
            box = (min(left, box[0]), min(top, box[1]), max(right, box[2]), max(bottom, box[3]))
        current += token
        spans.append((current, box))
    return spans if [word for word, _ in spans] == raw.split() else [(raw, bounds)]


def _paddle(models: Path) -> Recognize:
    import numpy as np
    from paddleocr import PaddleOCR

    pipeline = PaddleOCR(
        device="cpu",
        cpu_threads=THREADS,
        enable_mkldnn=True,
        text_detection_model_name=DETECTOR,
        text_detection_model_dir=str(models / DETECTOR),
        text_recognition_model_name=RECOGNIZER,
        text_recognition_model_dir=str(models / RECOGNIZER),
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
        text_det_limit_side_len=1920,
        text_det_limit_type="max",
        return_word_box=True,
    )

    def recognize(image: Image.Image, page: int) -> tuple[Evidence, ...]:
        # Paddle takes BGR pixels. Its boxes refer to the original input raster.
        array = np.ascontiguousarray(np.asarray(image)[:, :, ::-1])
        (result,) = pipeline.predict(array)
        words = []
        for i, raw in enumerate(result["rec_texts"]):
            score = float(result["rec_scores"][i])
            tokens, boxes = result["text_word"][i], result["text_word_boxes"][i]
            for token, bounds in _spans(raw, tokens, boxes, result["rec_boxes"][i]):
                word = _word("paddleocr", page, image.size, token, bounds, score)
                if word:
                    words.append(word)
        return tuple(words)

    return recognize


def load_engine(engine: Engine, models: Path, *, threads: int = THREADS) -> Recognize:
    """Run inside a fresh child process so environment changes stay local."""
    os.environ["OMP_THREAD_LIMIT"] = str(threads)
    if engine == "tesseract":
        return _tesseract(models)
    cache = models.parent / ".ocr_cache"
    cache.mkdir(exist_ok=True)
    os.environ.update(
        USERPROFILE=str(cache),
        HOME=str(cache),
        PADDLE_PDX_CACHE_HOME=str(cache / "pdx"),
        PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK="True",
        HF_HUB_OFFLINE="1",
        HF_HUB_DISABLE_TELEMETRY="1",
    )
    if engine == "paddleocr":
        return _paddle(models)
    raise ValueError("Unknown OCR engine")
