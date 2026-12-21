# Invoice Lens

**Two invoices have the same €3,425.00 net total. Only one matches the order.**
In the public demo, two extra monitor stands add €50 and a lower webcam price
subtracts €50. Invoice Lens finds both changes and links each to the printed value.

Invoice Lens compares English and German PDFs and scans with purchase orders.
Create a synthetic invoice, see where the numbers came from and trace each discrepancy
to the printed value. Reviewers can correct a transcription, rerun every check and
export a JSON record. There is no payment, email or accounting integration.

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

Open [the demo](http://127.0.0.1:8502). After setup, the workflow runs offline.
See the [Community Cloud deployment guide](DEPLOYMENT.md) for the hosted setup.

| Select | What to check |
| --- | --- |
| DE-4102 | Click each finding. Compare 32 stands against 30 ordered and €68 per webcam against €70. |
| EN-4101 | All four items match. The net total is the same as DE-4102. |
| EN-4103 | The wired mouse costs €15.45 instead of €15.00, a difference of €18 across 40 units. |
| DE-4104 | Tesseract reads the image-only page. Check the highlighted quantity against the printed 32. |

Open **Purchase order** to check the original quantities and prices. In **Create invoice**,
try adjusting a price, selecting **Image-only scan** and running **Generate & reconcile**.
Use fictional entries and notes only. Downloads and corrections belong to the current
session. Export the PDF and JSON before generating a replacement.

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

On the same scan, switch **Scan engine** to **Tesseract**. On the tested Windows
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

## Windows setup

Use PowerShell in the project root and Python 3.12. Initial setup downloads
packages and model assets. The commands below include both CPU engines for the
comparison. There is no API key or CUDA requirement.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-win-py312.lock
.\.venv\Scripts\python.exe -m pip install -e ".[ui,dev,ocr,benchmark]"
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe .\scripts\setup_ocr.py --both
```

If you already have an earlier version, stop Streamlit and rerun the
two install commands, the dependency check and model setup. Setup verifies existing
files in `models/` and downloads only missing or damaged assets. For a smaller
demo installation use `pip install -e ".[ui,ocr]"` in a fresh environment and run
`scripts/setup_ocr.py` without `--both`. The Tesseract walkthrough requires the
full setup above.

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

## Measured results

The synthetic PDFs are independent alternatives for the same purchase order.
The evaluator checks extracted headers, exact rows, amounts, decision, differences
and reasons. It loads labels only after processing all documents.

| Synthetic case | Decision | Invoice minus order, net | Result |
| --- | --- | ---: | --- |
| INV-2601 | Match | €0.00 | Exact |
| RE-2602 | Review | €0.00 | Both offsetting discrepancies found |
| INV-2603 | Review | +€13.50 | Mouse unit price €12.95 vs €12.50 |
| RE-2604 | Review | +€40.00 | Scanned keyboard quantity 52 vs 50 |

**4 of 4 complete, zero false matches.** All 16 line items matched the extraction
references. A review decision alone earns no credit for a missed field or discrepancy.

### Real invoice extraction

The [CPU benchmark](benchmarks/RESULTS.md) covers 12 public invoice pages from four
suppliers. The parser was improved using these layouts. The numbers below measure
development performance. New suppliers are needed to measure generalization.

| Metric | PP-OCRv6 Medium | Tesseract 5 |
| --- | ---: | ---: |
| Correct line amount on the right row | 21/21 | 20/21 |
| Correct net / VAT / gross totals | 12 / 12 / 12 | 11 / 11 / 10 |
| Visible invoice numbers | 8/8 | 8/8 |
| Hidden invoice numbers kept unknown | 4/4 | 4/4 |
| Warm median seconds per page | 10.90 | 3.95 |

**PaddleOCR is the default for scans.** Tesseract was faster and used less memory,
but read a wrong gross amount and confused a letter in the synthetic order number
with a digit. PaddleOCR left one ambiguous English date unknown. All 12 real pages
required review because they lacked verified orders. The public demo uses synthetic
files only. A separate [check of the public demo language packs](benchmarks/RESULTS.md#public-demo-language-packs)
found 20/21 line amounts and 11/12 gross totals on the same pages.

## Reproduce the checks

On Windows with Python 3.12.6 the full suite passed 161 tests. Supply the demo
documents for integration tests and `evaluation/expected.json` for the synthetic evaluator.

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

## How decisions work

- **Synthetic input.** The [editor](ui/creator.py) starts from a copy of the order
  values. [ReportLab](src/invoice_lens/invoice_pdf.py) writes the printed bill to
  memory. For a scan, PDFium renders the page at 240 dpi and a fresh PDF embeds
  the image alone. Review starts again from the PDF bytes. Editor values and
  selected errors never reach the extractor.
- **Document inspection.** pdfplumber extracts words. PDFium renders the visible page.
  Evidence stores raw text, one-based page number and a box relative to the displayed
  page. In a rotation test, default text ordering turned **52** into **25**.
  Reading glyph direction from the text matrix fixed this and is regression-tested.
- **OCR fallback.** A missing, sparse, damaged or image-heavy layer triggers an
  isolated local CPU worker. It replaces that layer with evidence from the upright
  page. Each word retains its displayed box and available recognition score.
  Paddle scores apply to the recognized span. A high score cannot verify a price.
  Missing assets, timeouts and unreadable scans keep the invoice in review.
- **Independent extraction.** The parser groups words by position and locates columns
  using bilingual headings. It has no order input. Dates and amounts need sufficient
  context. An unreadable quantity stays unknown even if the order contains a plausible value.
- **Validation.** Decimal arithmetic with half-up rounding checks lines, subtotal,
  freight, VAT by rate and gross amount. The demo requires 19% VAT. The general
  validator uses the printed rates. Derived values and corrections have separate provenance.
- **Comparison.** A unique order number, supplier ID and currency must agree.
  SKU matching tolerates reordered rows and reports missing, unexpected or duplicate
  products. A change to both quantity and price creates two findings with one signed
  line difference. Equal totals never clear an unresolved finding.
- **Presentation.** The Python package owns the decisions. Streamlit serves the
  preview and a local component links findings to evidence. Neither evaluation
  folder is an application input.
- **Review.** Each accepted change creates a new revision. The application rejects
  stale submissions and reruns the same validation, order lookup and comparison.
  Printed amounts remain independent of calculated values, including VAT totals.

## Limits

The comparison currently supports single-page invoices with recognizable headings
and aligned rows. Wrapped lines, complex discounts and unfamiliar tax layouts can
require manual review. Text quality heuristics can reject pages with large logos
or miss incomplete text. PDF inspection limits are 16 MiB, 50 pages and 24 million
pixels per render. The app keeps the latest scan per engine in session memory
and repeats comparison against the current order file. A human must verify any
correction against the document. The demo has no persistent reviewer database,
user authentication or approval workflow.
