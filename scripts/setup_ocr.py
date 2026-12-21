"""Populate the offline model directory from pinned upstream revisions."""

import argparse
import ssl
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

import certifi

from invoice_lens.engines import Engine
from invoice_lens.models import (
    FAST_TESSDATA,
    HOSTED_CACHE,
    MODELS,
    REVISIONS,
    model_files,
    verified,
)


def install(path: Path, digest: str, *, hosted: bool = False) -> None:
    target = (HOSTED_CACHE if hosted else MODELS) / path
    if verified(target, digest):
        print(f"Verified {path}")
        return
    folder = path.parent.name
    rev = REVISIONS["tessdata_fast" if hosted else folder]
    if folder == "tessdata":
        pack = "tessdata_fast" if hosted else "tessdata_best"
        url = f"https://raw.githubusercontent.com/tesseract-ocr/{pack}/{rev}/{path.name}"
    else:
        repo = f"https://huggingface.co/PaddlePaddle/{folder}"
        url = f"{repo}/resolve/{rev}/{path.name}?download=true"
    target.parent.mkdir(parents=True, exist_ok=True)
    context = ssl.create_default_context(cafile=certifi.where())
    with NamedTemporaryFile(dir=target.parent, delete=False) as file:
        temporary = Path(file.name)
    try:
        with urlopen(url, timeout=90, context=context) as response, temporary.open("wb") as out:
            while chunk := response.read(1024 * 1024):
                if out.tell() + len(chunk) > 100_000_000:
                    raise ValueError(f"Unexpected size for {path}")
                out.write(chunk)
        if not verified(temporary, digest):
            raise ValueError(f"SHA-256 mismatch for {path}. Run setup again.")
        temporary.replace(target)
        print(f"Installed {path}")
    finally:
        temporary.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--both", action="store_true", help="Include Tesseract for benchmarking")
    group.add_argument("--hosted", action="store_true", help="Only the public demo language packs")
    args = parser.parse_args()
    if args.hosted:
        for path, digest in FAST_TESSDATA.items():
            install(path, digest, hosted=True)
        return
    engines: list[Engine] = ["paddleocr"]
    if args.both:
        engines.append("tesseract")
    for engine in engines:
        for path, digest in model_files(engine).items():
            install(path, digest)


if __name__ == "__main__":
    main()
