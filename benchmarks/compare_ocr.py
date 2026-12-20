"""Collect paired full-page OCR predictions locally. This command never loads labels."""

import argparse
import json
import logging
import re
from contextlib import ExitStack
from importlib.metadata import version
from pathlib import Path
from statistics import median
from time import perf_counter

from PIL import Image

from invoice_lens.documents import PageInspection, inspect_pdf, render_page
from invoice_lens.domain import Evidence
from invoice_lens.engines import DPI, THREADS, Engine
from invoice_lens.models import REVISIONS
from invoice_lens.ocr import OcrError, OcrWorker
from invoice_lens.reconciliation import review_document

ROOT = Path(__file__).resolve().parents[1] / "real_invoices"
ENGINES: tuple[Engine, ...] = ("paddleocr", "tesseract")


def run_folder(name: str) -> Path:
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", name):
        raise ValueError("Use a simple run name")
    return ROOT / "local_results" / name


def collect(
    engine: Engine, images: list[Image.Image], pages: dict[str, PageInspection], output: Path
) -> None:
    samples: dict[str, dict[str, object]] = {}
    timings: list[float] = []
    worker = OcrWorker(engine, timeout=120)
    error = None
    with ExitStack() as stack:
        try:
            stack.enter_context(worker)
        except OcrError as exc:
            error = str(exc)
        for i, ((key, page), image) in enumerate(zip(pages.items(), images, strict=True)):
            words: tuple[Evidence, ...] = ()
            failure = error
            start = perf_counter()
            if not failure:
                try:
                    words = worker.recognize(image, page.number)
                except OcrError as exc:
                    failure = str(exc)
                    if failure in ("timeout", "worker_exited"):
                        error = "worker_unavailable"
            seconds = round(perf_counter() - start, 3)
            if not failure and i:
                timings.append(seconds)
            # Measure pure OCR even if the native layer is usable. The field
            # benchmark uses the normal route, with only one input per page.
            routed = page
            if page.ocr_reason:
                routed = page.model_copy(update={"words": words, "ocr_error": failure})
            samples[key] = {
                "seconds": seconds,
                "failure": failure,
                "words": [w.model_dump() for w in words],
                "native": None if page.ocr_reason else page.model_dump(),
                "reason": page.ocr_reason,
                "review": review_document((routed,), ()).model_dump(mode="json"),
            }
            print(f"{engine} {i + 1}/{len(images)} {failure or 'ok'} {seconds}s", flush=True)
    stats = {
        "dpi": DPI,
        "threads": THREADS,
        "load_s": round(worker.load_seconds, 3),
        "first_page_s": next(iter(samples.values()))["seconds"],
        "warm_median_s": median(timings) if timings else None,
        "peak_worker_mib": round(worker.peak_mib or 0, 1),
        "failed": sum(s["failure"] is not None for s in samples.values()),
        "timeouts": sum(s["failure"] == "timeout" for s in samples.values()),
        "timeout_s": worker.timeout,
    }
    print(json.dumps(stats), flush=True)
    with (output / f"{engine}.json").open("x", encoding="utf-8") as file:
        json.dump({"stats": stats, "pages": samples}, file)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True, help="New folder under local_results")
    output = run_folder(parser.parse_args().run)
    logging.disable(logging.CRITICAL)
    files = sorted((ROOT / "local_pdfs").glob("*.pdf"))
    if len(files) != 12:
        raise SystemExit("Run the supplied downloader first. Expected 12 pages.")
    packages = ("paddlepaddle", "paddleocr", "paddlex", "tesserocr", "pypdfium2", "pillow", "numpy")
    versions = {name: version(name) for name in packages}
    versions.update(REVISIONS)
    output.mkdir(parents=True, exist_ok=False)
    (output / "versions.json").write_text(json.dumps(versions, indent=2), encoding="utf-8")
    pages = {}
    images = []
    with ExitStack() as stack:
        for path in files:
            data = path.read_bytes()
            (page,) = inspect_pdf(data)
            pages[path.name] = page
            images.append(stack.enter_context(render_page(data, 1, dpi=DPI)))
        for engine in ENGINES:
            collect(engine, images, pages, output)


if __name__ == "__main__":
    main()
