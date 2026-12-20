"""Pinned, local CPU model assets. Inference has no downloader."""

from hashlib import file_digest
from pathlib import Path

from .engines import DETECTOR, RECOGNIZER, Engine

MODELS = Path(__file__).resolve().parents[2] / "models"

REVISIONS = {
    DETECTOR: "8e0f56fb2ef86b461d99cfc7ac5c137738985f61",
    RECOGNIZER: "e5a92bcbc5cc1b494628e458d267778f0704fd7c",
    "tessdata": "e12c65a915945e4c28e237a9b52bc4a8f39a0cec",
}
DIGESTS = {
    DETECTOR: {
        "inference.json": "0f1a7ec35da36173529c7a60238b7f7919e3831929c3f700ad90ad4896adecd5",
        "inference.pdiparams": "85218d2e3d98f5a21c58b4220627be923a97aee5db3cc71f39536ab31ac53960",
        "inference.yml": "7298d5ead546584af2504d03355f881ac7a7bc0eb1e282d3e159277c1d0af871",
    },
    RECOGNIZER: {
        "inference.json": "0b2e25e990bd072f1bf77d59d67d508bce6c4bd44af6624e0fb27d6da2cd00e8",
        "inference.pdiparams": "1b01c79a914587933f615569e75de54f2e638ebb5d3f3b3c1b38c24ede8c7319",
        "inference.yml": "991b700facf5b50a7de193468207d5f4255b538dde0d312ae3b7c7a9b6873129",
    },
    "tessdata": {
        "eng.traineddata": "8280aed0782fe27257a68ea10fe7ef324ca0f8d85bd2fd145d1c2b560bcb66ba",
        "deu.traineddata": "8407331d6aa0229dc927685c01a7938fc5a641d1a9524f74838cdac599f0d06e",
    },
}


def model_files(engine: Engine) -> dict[Path, str]:
    folders = ("tessdata",) if engine == "tesseract" else (DETECTOR, RECOGNIZER)
    return {
        Path(folder) / file: digest
        for folder in folders
        for file, digest in DIGESTS[folder].items()
    }


def verified(path: Path, digest: str) -> bool:
    try:
        with path.open("rb") as file:
            return file_digest(file, "sha256").hexdigest() == digest
    except OSError:
        return False
