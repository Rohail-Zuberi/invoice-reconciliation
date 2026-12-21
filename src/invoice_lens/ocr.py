"""Bounded offline inference in a reusable process, isolated from the UI and orders."""

import logging
import multiprocessing as mp
import os
import sys
from pathlib import Path
from time import perf_counter
from types import TracebackType
from typing import Self

from PIL import Image

from .documents import DocumentError, PageInspection, render_page
from .domain import Evidence
from .engines import DPI, THREADS, Engine, load_engine
from .models import FAST_TESSDATA, HOSTED_MODELS, MODELS, model_files, verified

if sys.platform == "win32":
    from multiprocessing.connection import PipeConnection as Connection
else:
    from multiprocessing.connection import Connection


class OcrError(RuntimeError):
    """Only non-sensitive failure categories can cross the worker boundary."""


def _worker(conn: Connection, engine: Engine, models: Path, threads: int) -> None:
    # Native libraries can print diagnostic text, including recognized content.
    with open(os.devnull, "w") as sink:
        for fd in (1, 2):
            os.dup2(sink.fileno(), fd)
    logging.disable(logging.CRITICAL)
    try:
        recognize = load_engine(engine, models, threads=threads)
    except ImportError:
        conn.send("dependency_missing")
        return
    except Exception:
        conn.send("initialization_failed")
        return
    conn.send("ready")
    while True:
        try:
            request = conn.recv()
        except EOFError:
            return
        if request is None:
            return
        number, image = request
        try:
            with image:
                words = recognize(image, number)
            conn.send(words if words else "no_words")
        except Exception:
            conn.send("inference_failed")


class OcrWorker:
    """One engine per process, one raster at a time. Never reuse after a timeout."""

    def __init__(
        self, engine: Engine, models: Path = MODELS, timeout: float = 90, *, hosted: bool = False
    ) -> None:
        if hosted and engine != "tesseract":
            raise ValueError("The hosted profile supports only Tesseract.")
        self.engine = engine
        self.timeout = timeout
        self.models = (HOSTED_MODELS if hosted else models).resolve()
        self._files = FAST_TESSDATA if hosted else model_files(engine)
        self._threads = 1 if hosted else THREADS
        self.load_seconds = 0.0
        self.peak_mib: float | None = None
        self._process: mp.process.BaseProcess | None = None
        self._conn: Connection | None = None

    def _receive(self) -> str | tuple[Evidence, ...]:
        if self._conn is None:
            raise OcrError("worker_closed")
        try:
            if not self._conn.poll(self.timeout):
                raise OcrError("timeout")
            result: str | tuple[Evidence, ...] = self._conn.recv()
        except (OSError, EOFError):
            raise OcrError("worker_exited") from None
        if self._process and self._process.pid:
            try:
                import psutil
            except ImportError:
                return result
            try:
                info = psutil.Process(self._process.pid).memory_info()
                peak = getattr(info, "peak_wset", info.rss) / (1024 * 1024)
                self.peak_mib = max(self.peak_mib or 0, peak)
            except psutil.Error:
                pass
        return result

    def __enter__(self) -> Self:
        start = perf_counter()
        for path, digest in self._files.items():
            if not (self.models / path).is_file():
                raise OcrError("models_missing")
            if not verified(self.models / path, digest):
                raise OcrError("model_invalid")
        ctx = mp.get_context("spawn")
        self._conn, child = ctx.Pipe()
        self._process = ctx.Process(
            target=_worker, args=(child, self.engine, self.models, self._threads), daemon=True
        )
        self._process.start()
        child.close()
        try:
            status = self._receive()
            if status != "ready":
                raise OcrError(status)
        except Exception:
            self.close()
            raise
        self.load_seconds = perf_counter() - start
        return self

    def recognize(self, image: Image.Image, number: int) -> tuple[Evidence, ...]:
        if self._conn is None:
            raise OcrError("worker_closed")
        try:
            self._conn.send((number, image))
            result = self._receive()
        except OcrError:
            self.close()
            raise
        except (OSError, EOFError):
            self.close()
            raise OcrError("worker_exited") from None
        if isinstance(result, str):
            raise OcrError(result)
        return result

    def close(self) -> None:
        if self._conn:
            self._conn.close()
            self._conn = None
        if self._process:
            self._process.join(1)
            if self._process.is_alive():
                self._process.terminate()
                self._process.join()
            self._process.close()
            self._process = None

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()


def recognize_pages(
    data: bytes,
    pages: tuple[PageInspection, ...],
    *,
    engine: Engine = "paddleocr",
    models: Path = MODELS,
    hosted: bool = False,
) -> tuple[PageInspection, ...]:
    """Replace only rejected layers. Never merge duplicates or infer missing fields."""
    if not any(page.ocr_reason and not page.words for page in pages):
        return pages
    result: list[PageInspection] = []
    try:
        with OcrWorker(engine, models, timeout=30 if hosted else 90, hosted=hosted) as worker:
            for page in pages:
                if page.ocr_reason and not page.words:
                    try:
                        with render_page(data, page.number, dpi=DPI) as image:
                            words = worker.recognize(image, page.number)
                        page = page.model_copy(update={"words": words, "ocr_error": None})
                    except DocumentError:
                        page = page.model_copy(update={"ocr_error": "render_failed"})
                    except OcrError as exc:
                        page = page.model_copy(update={"ocr_error": str(exc)})
                result.append(page)
    except (OcrError, OSError) as exc:
        failure = str(exc) if isinstance(exc, OcrError) else "worker_exited"
        return tuple(
            p.model_copy(update={"ocr_error": failure}) if p.ocr_reason and not p.words else p
            for p in pages
        )
    return tuple(result)
