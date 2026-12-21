# Invoice Lens

[![Open Invoice Lens on Streamlit](https://img.shields.io/badge/Live_demo-Streamlit-00695C?logo=streamlit&logoColor=white)](https://invoice-lens.streamlit.app/)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![English and German OCR](https://img.shields.io/badge/OCR-English_%2B_German-344F68)](benchmarks/RESULTS.md)

Invoice Lens checks English and German invoices against purchase orders. It reads
PDFs and scans, matches products by SKU and shows the printed evidence behind each
discrepancy. A reviewer can correct a reading, rerun the checks and export the history.

**Would you approve an invoice if the total matched the order?** In the
[live demo](https://invoice-lens.streamlit.app/), both documents show **€3,425.00 net**.
Open **DE-4102** and select the two findings to see how they cancel out.

| Product | Ordered | Invoiced | Net difference |
| --- | ---: | ---: | ---: |
| Monitor stands | 30 × €25 | 32 × €25 | +€50 |
| Webcams | 25 × €70 | 25 × €68 | −€50 |
| **Decision · Review required** | | | **€0.00** |

## Try it in the browser

1. Open **Purchase order** to check the original quantities and prices or download the CSV.
2. In **Invoice review**, compare **DE-4102** with **EN-4101**, a genuine match.
   **EN-4103** shows a €0.45 increase across 40 mice, or €18 in total.
3. Choose **DE-4104** for a German scan. Tesseract reads the image on CPU.
   Select the quantity finding to locate the printed **32** against **30** ordered.
4. Choose **Create invoice**. Omit a product, duplicate a row or change the VAT.
   Generate a PDF, review it and download the PDF and JSON report.

All public examples are fictional. Use synthetic values and notes only. The demo
accepts no document uploads and has no payment, email or accounting integration.
Save your downloads before replacing a generated document or leaving the session.

## How it works

```mermaid
flowchart LR
    PDF[Invoice PDF] --> Q{Usable text?}
    Q -->|Yes| T[Positioned words]
    Q -->|No| OCR[CPU OCR]
    OCR --> T
    T --> I[Typed invoice]
    I --> R[Arithmetic and SKU checks]
    PO[Order CSV] --> R
    R --> V[Review with PDF evidence]
    V -->|Correct a reading| R
    V --> J[JSON report]
```

The [extractor](src/invoice_lens/extraction.py) uses word positions and bilingual
headings to reconstruct the invoice without seeing the order. The
[comparison](src/invoice_lens/reconciliation.py) checks the order number, supplier
and currency before matching rows. Decimal arithmetic checks prices, quantities,
taxes and totals. Missing evidence keeps the bill in review.

| Environment | Entry point | Scan engine | Documents |
| --- | --- | --- | --- |
| [Streamlit Community Cloud](https://invoice-lens.streamlit.app/) | [streamlit_app.py](streamlit_app.py) | Tesseract 5 · fast | Four built-in examples and a synthetic generator |
| Full local app | [app.py](app.py) | PaddleOCR PP-OCRv6 Medium or Tesseract 5 · best | Local synthetic PDFs and order CSV, plus the generator |

The public profile limits OCR to one worker per server process. The local profile
supports a direct comparison between engines. Both use the same parser, decision
rules, evidence viewer and correction history.

## Measured results

### Real invoice extraction

**Reading a number and assigning it to the correct product are separate problems.**
In the first run, PaddleOCR read all 33 marked amount strings correctly, yet the
parser placed **0 of 21** billed amounts on the right row. Improving the parser’s
handling of headings, columns and wrapped descriptions brought that to **21 of 21**
on the same development pages.

| OCR configuration | Correct line amounts on the right row | Correct gross totals | Warm median per page | Peak worker memory |
| --- | ---: | ---: | ---: | ---: |
| PaddleOCR PP-OCRv6 Medium | 21/21 | 12/12 | 10.90 s | 2,543 MiB |
| Tesseract 5 · best | 20/21 | 10/12 | 3.95 s | 249 MiB |
| Tesseract 5 · fast, used in the public demo | 20/21 | 11/12 | Unmeasured | Unmeasured |

These are Windows CPU results on **12 development pages** from four suppliers,
six English and six German. Times cover 11 warm pages and exclude PDF rendering
and field parsing. The fast language packs were checked separately. No cloud
latency or accuracy on unseen suppliers is claimed.

The real pages had no verified purchase orders, so all 12 required review.
[Benchmark protocol, field scores and failure analysis](benchmarks/RESULTS.md)

### Synthetic reconciliation

The four supplied local cases have known orders and expected decisions. The
evaluator compares extracted headers, rows, amounts, differences and reasons.
It loads labels only after processing all documents.

| Synthetic case | Decision | Invoice minus order, net | Result |
| --- | --- | ---: | --- |
| INV-2601 | Match | €0.00 | Exact |
| RE-2602 | Review | €0.00 | Both offsetting discrepancies found |
| INV-2603 | Review | +€13.50 | Mouse unit price €12.95 vs €12.50 |
| RE-2604 | Review | +€40.00 | Scanned keyboard quantity 52 vs 50 |

**4 of 4 complete, zero false matches.** All 16 line items matched the extraction
references. A review decision alone earns no credit for a missed field or discrepancy.

## Try the public demo locally

The [public entrypoint](streamlit_app.py) builds four examples and a downloadable
order from a fictional catalog in memory. It needs no local invoices, evaluation
data, API keys or GPU. On Windows, run these commands from a fresh checkout.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe .\scripts\setup_ocr.py --hosted
.\.venv\Scripts\python.exe -m streamlit run streamlit_app.py --server.address 127.0.0.1 --server.port 8502
```

Open [the local preview](http://127.0.0.1:8502). After setup, the workflow runs offline.
See the [Community Cloud deployment guide](DEPLOYMENT.md) for the hosted setup.

## Windows setup

For the full local app, use PowerShell in the project root and Python 3.12. Initial setup downloads
packages and model assets. The commands below include both CPU engines for the
comparison. There is no API key or CUDA requirement.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-win-py312.lock
.\.venv\Scripts\python.exe -m pip install -e ".[ui,dev,ocr,benchmark]"
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe .\scripts\setup_ocr.py --both
```

Setup verifies existing assets and downloads only missing or damaged files. The
`--hosted` command below installs the fast language packs in a separate folder.
Run it before the full suite to include the live public OCR regression tests.

**Without local documents**, run these self-contained tests. They cover PDF
generation, scan routing, session isolation, invoice arithmetic, freight in GBP,
mixed VAT, redacted identifiers and changes to the column order.

```powershell
.\.venv\Scripts\python.exe .\scripts\setup_ocr.py --hosted
.\.venv\Scripts\python.exe -m pytest -q tests/test_extraction.py tests/test_generator.py tests/test_demo.py tests/test_hosted.py
```

**For the interactive demo**, place the supplied order file in `data/purchase_orders.csv`.
The generator works with this file alone. Add the supplied synthetic PDFs to
`data/invoices/` for the four walkthrough cases. These local files are excluded from Git.
Reserve that folder for synthetic material. Select `.venv\Scripts\python.exe` in VS Code.

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1 --server.port 8501
```

Open [the local workspace](http://127.0.0.1:8501). The address flag limits access
to this computer. Press Ctrl+C in the terminal to stop the server.

## Try the supplied local cases

The [full Windows setup](#windows-setup) uses the original synthetic order and
PDFs. This separate example set supports both PaddleOCR and Tesseract.

1. Open **INV-2601** to see a verified match.
2. Select **RE-2602**. The invoice lists products in a different order. Click each
   finding to highlight **88,00** and **52** in the PDF.
3. Open **Line items** for the order and invoice values side by side. Select any
   invoice quantity or unit price to see its source. **Source text** searches the page.
4. Switch to **INV-2603** to see a price increase. For the image-only
   **RE-2604**, wait for local OCR. Select the keyboard finding to highlight the
   printed **52** and compare it with the order for **50**.

### Create your own invoice

1. Open **Purchase order**. The app displays both product descriptions, the SKU,
   quantity and net unit price from `purchase_orders.csv`. The line and order totals
   are calculated. **Download CSV** returns the complete original file.
2. Select **Create invoice**. For a quick example, change the wireless mouse price
   from **12.50** to **12,95** and choose **German** and **Digital PDF**.
3. Choose **Generate & reconcile**. Review should show **+€13.50** because the order
   lists 30 units and the difference is €0.45 each. Select the finding to inspect
   the price. **Download PDF** saves the document that the parser actually read.
4. Return to the editor and try **Image-only scan** with either local OCR engine.
   The scan contains one grayscale image. Recognition errors remain visible for
   correction. **Reset to order** restores the quantities, prices and row choices
   and clears both optional errors.

Try omitting or duplicating a product, or raise VAT or the printed total by €1.
Raising VAT also increases the printed total, so a VAT error can be tested independently
of an addition error. These two options leave the net difference unchanged.

The editor uses whole quantities from 0 to 9999, prices from 0 to 9999.99 with
up to two decimal places, and one to eight printed rows. Zero is a billed value.
Omitted rows are absent from the PDF. Generation replaces the previous custom PDF
and its corrections in that session. Save any PDF and JSON you want to keep first.
The supplied samples and reference CSV remain unchanged.

### Correct an OCR error

On the supplied **RE-2604** scan, switch **Scan engine** to **Tesseract**. On the tested Windows
setup, the engine reads the letter O in the order number as a zero. The order
lookup fails. This reading comes from live inference and can vary by installation.

1. Select the finding and compare the highlighted identifier with the PDF. If
   the error is present, choose **Correct** and enter the printed `PO-2026-041`.
2. Give the reason and choose **Apply and recheck**. The order lookup succeeds.
   The extra two keyboards still require review, with a net difference of **+€40.00**.
3. Select the rechecked field or open **Corrections**. **View history** shows the
   old and new values, reason, time and original findings. **Restore original**
   reverses a field and adds a history entry.
4. Choose **Export JSON** to download the current review before leaving the session.

Corrections are scoped to a document and extraction method in the current Streamlit
session. Switching OCR engines keeps their reviews separate. A new session or
changed source starts a fresh review. The inspector accepts visible invoice fields
only. Hidden fields, missing evidence, derived totals and purchase order data cannot
be edited. Use YYYY-MM-DD for dates and enter prices without currency symbols.
Both comma and point decimals are supported. Ambiguous values such as `1,000`
require explicit entry as `1000` or `1.00`, depending on the printed amount.

### Export format

The [versioned report](src/invoice_lens/report.py) contains field readings and
source boxes, the matched order when available, the chronological corrections,
and decisions before and after review. Monetary values are decimal strings.
Unknown values are JSON null. Field paths such as `lines.0.quantity` follow the
printed row order, so a SKU correction cannot move edits to another line.
The report excludes the PDF and full transcript. It still includes selected
source text, order data and review notes. Keep downloads private.

Validate a downloaded report with the package from PowerShell. Substitute your
download path for the example below.

```powershell
.\.venv\Scripts\python.exe -c "from pathlib import Path; from invoice_lens.report import ReviewReport; r = ReviewReport.model_validate_json(Path('reports/review.json').read_bytes()); print(r.current.status, len(r.changes))"
```

## Reproduce the checks

On Windows with Python 3.12.6 the full suite passed 162 tests. Run both model setup
commands. Supply the original documents for integration tests and
`evaluation/expected.json` for the synthetic evaluator.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check
.\.venv\Scripts\python.exe -m ruff format --check
.\.venv\Scripts\python.exe -m mypy src ui app.py streamlit_app.py benchmarks scripts
.\.venv\Scripts\python.exe .\benchmarks\evaluate.py
```

The optional comparison requires the supplied local `real_invoices/` supplement
and its reference files. Only the downloader needs network access after setup.
Use a new run name each time. The collector saves full-page readings locally before
the scorer opens any labels.

```powershell
.\.venv\Scripts\python.exe .\real_invoices\fetch_invoices.py
.\.venv\Scripts\python.exe .\benchmarks\evaluate.py --real-pages
.\.venv\Scripts\python.exe -m benchmarks.compare_ocr --run experiment1
.\.venv\Scripts\python.exe -m benchmarks.score_ocr --run experiment1
.\.venv\Scripts\python.exe -m benchmarks.hosted
```

The last command checks the public demo's language packs locally after
`scripts/setup_ocr.py --hosted`. It prints aggregates without saving transcripts.
Use `--reparse` with the scorer to try parser changes without repeating OCR.
Run `benchmarks/evaluate.py --engine tesseract` for the alternative synthetic
check. It returns a nonzero exit code on the known scan error. Keep source records,
crops, model caches and the private `real_invoices/local_results/` files out of Git.

## Engineering notes

- **PDF evidence** — pdfplumber extracts words and PDFium renders upright pages.
  A rotation bug once reversed **52** into **25**. Reading glyph direction from the
  text matrix fixed the problem. The [document tests](tests/test_documents.py)
  cover rotation and coordinate mapping.
- **OCR routing** — Missing, sparse, damaged or image-heavy text layers trigger an
  isolated CPU worker. It replaces that layer to avoid counting the same word twice.
  Each observed field keeps the original text, page, bounding box, extraction
  method and available confidence. A confidence score cannot verify an agreed price.
- **Synthetic documents** — [ReportLab](src/invoice_lens/invoice_pdf.py) writes
  an A4 PDF in memory. Image-only mode embeds a 240 dpi grayscale render in a fresh
  PDF. The reader receives only the resulting bytes. The [demo tests](tests/test_demo.py)
  check that a replacement PDF takes precedence over the editor's values.
- **Decisions** — A unique SKU can match anywhere in the table. Missing, unexpected
  and duplicate products require review. When quantity and price both change,
  the two findings share one signed line difference. Half-up rounding applies
  to cents. The synthetic cases require 19% VAT. The general validator reads
  document-specific tax rates and freight.
- **Corrections** — Each edit is bound to the displayed reading and revision.
  Stale edits are rejected. The original observation, reason and updated result
  stay available for inspection. The application never reads evaluation labels.

## Limits

The comparison currently supports single-page invoices with recognizable headings
and aligned rows. Wrapped lines, complex discounts and unfamiliar tax layouts can
require manual review. Text quality heuristics can reject pages with large logos
or miss incomplete text. PDF inspection limits are 16 MiB, 50 pages and 24 million
pixels per render. The app keeps the latest scan per engine in session memory
and repeats comparison against the active order. A human must verify any
correction against the document. The demo has no persistent reviewer database,
user authentication or approval workflow.
