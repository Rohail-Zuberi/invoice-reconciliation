# Deploy Invoice Lens on Streamlit Community Cloud

Use **streamlit_app.py** for the public site. It creates a fictional purchase order
and four sample PDFs in memory. It never searches for the local data directory.
The separate **app.py** entrypoint expects the supplied files and supports both OCR engines.

## Deployment settings

After the deployment commit is on GitHub, create an app in
[Streamlit Community Cloud](https://share.streamlit.io/). Select the repository,
branch and main file, then choose the Python version in advanced settings.
[Streamlit’s deployment instructions](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy)
describe these fields and the optional subdomain.

| Setting | Value |
| --- | --- |
| Repository | Rohail-Zuberi/invoice-reconciliation, or your fork |
| Branch | main |
| Main file | streamlit_app.py |
| Python | 3.12 |
| Secrets | None |

Before making the link public, check the selected branch for unintended documents,
reviewer files or credentials. Verify the app from a signed-out browser after deployment.

## How the build works

Community Cloud installs [Python and Debian dependencies](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/app-dependencies)
from [requirements.txt](requirements.txt) and [packages.txt](packages.txt). The
Python build installs the project from the repository root with its UI extra and
the Tesseract binding. PaddleOCR and the Windows benchmark environment stay out
of the deployment. The server address is left to the host. For a local preview,
use the [Windows commands](README.md#try-the-public-demo-locally) with the explicit
loopback address.

The Debian packages supply the [English](https://packages.debian.org/bookworm/all/tesseract-ocr-eng/filelist)
and [German](https://packages.debian.org/bookworm/all/tesseract-ocr-deu/filelist)
language files. The app verifies both against the pinned model digests before each
worker starts. It downloads no models at runtime. Windows preview setup installs
the same two files separately from the benchmark weights.

The server allows one live OCR worker per Python process with one OpenMP thread.
A waiting scan gets eight seconds to acquire the slot. Worker startup and inference
each have a 30-second response timeout. A busy or failed scan stays in review
and can be retried. Digital PDFs bypass OCR.

## Check a clean Linux build

Run from the repository root with Python 3.12 on Debian and the packages in
[packages.txt](packages.txt) installed. The last two Python packages are test tools.

~~~bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip check
.venv/bin/python -m pip install pytest pypdf
.venv/bin/python -m pytest -q tests/test_hosted.py tests/test_demo.py tests/test_generator.py tests/test_extraction.py
.venv/bin/python -m streamlit run streamlit_app.py --server.address 127.0.0.1 --server.port 8502
~~~

The live OCR test should run with no skips. For a non-system installation, set
INVOICE_LENS_HOSTED_MODELS to the parent directory of the extracted tessdata
folder before starting Python. Both digests are still required.

## Verify the published site

1. Open DE-4102. The header should show a zero net difference and two findings.
   Select each finding and verify the corresponding price or quantity is highlighted.
2. Switch to EN-4101 and confirm the match. Select DE-4104 and wait for live OCR.
   Check the reading against the image. A model or startup failure must leave
   the invoice in review.
3. Download the order CSV. Change a price in **Create invoice** and run the review.
   Download the generated PDF and export JSON. Check that the order stays unchanged.
4. Open an independent private session. Confirm only the four original examples
   appear and the other session's edits are absent.

This is a synthetic demonstration. Use fictional notes only. Visitors cannot upload
documents or select files on the server. Only the four built-in PDFs are cached
across visitors by the app. Each session keeps its latest generated document,
its own OCR readings and reviewer changes in memory. Save any wanted downloads
before closing the session or replacing a generated invoice.
