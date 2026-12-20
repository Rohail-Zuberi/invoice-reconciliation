# Invoice Lens

**Two invoices have the same €3,425.00 net total. Only one matches the order.**
The other bills two extra keyboards (+€40) and reduces the price of 20 docking stations
(−€40). Invoice Lens finds both changes and links each one to the printed value.

This local Streamlit app compares English and German PDFs and scans with purchase orders.
It returns `match` or `review` with reasons. It has no payment, email or accounting integration.

## Try the demo

1. Open **INV-2601** to see a verified match.
2. Select **RE-2602**. The invoice lists products in a different order. Click each
   finding to highlight **88,00** and **52** in the PDF.
3. Open **Line items** for the order and invoice values side by side. Select any
   invoice quantity or unit price to see its source. **Source text** searches the page.
4. Switch to **INV-2603** to see a price increase. For the image-only
   **RE-2604**, wait for local OCR. Select the keyboard finding to highlight the
   printed **52** and compare it with the order for **50**.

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

If you already installed the digital milestone, stop Streamlit and rerun the
two install commands, the dependency check and model setup. Setup verifies existing
files in `models/` and downloads only missing or damaged assets. For a smaller
demo installation use `pip install -e ".[ui,ocr]"` in a fresh environment and run
`scripts/setup_ocr.py` without `--both`. That path omits the benchmark dependencies.

**Without local documents**, run this self-contained test set. It includes a smaller
German invoice with two offsetting discrepancies, freight in GBP, mixed VAT, redacted
identifiers and changes to the column order.

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_extraction.py
```

**For the interactive demo**, place the supplied synthetic PDFs in `data/invoices/`
and the order file in `data/purchase_orders.csv`. These local files are excluded from Git.
Reserve that folder for synthetic material. Select `.venv\Scripts\python.exe` in VS Code.

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py --server.port 8501
```

Open [the local workspace](http://127.0.0.1:8501). The app binds to loopback and
runs offline after setup. Press Ctrl+C in the terminal to stop it.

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
files only.

## Reproduce the checks

On Windows with Python 3.12.6 the full suite passed 81 tests. Supply the demo
documents for integration tests and `evaluation/expected.json` for the synthetic evaluator.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check
.\.venv\Scripts\python.exe -m ruff format --check
.\.venv\Scripts\python.exe -m mypy src ui app.py benchmarks scripts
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
```

Use `--reparse` with the scorer to try parser changes without repeating OCR.
Run `benchmarks/evaluate.py --engine tesseract` for the alternative synthetic
check. It returns a nonzero exit code on the known scan error. Keep source records,
crops, model caches and the private `real_invoices/local_results/` files out of Git.

## How decisions work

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

## Limits and next step

The comparison currently supports single-page invoices with recognizable headings
and aligned rows. Wrapped lines, complex discounts and unfamiliar tax layouts can
require manual review. Text quality heuristics can reject pages with large logos
or miss incomplete text. PDF inspection limits are 16 MiB, 50 pages and 24 million
pixels per render. The app keeps the latest successful synthetic scan in server
memory for the current browser session. Reopening it repeats the comparison
against the current order file. A fresh session starts the CPU worker when needed.

Next, add reviewer corrections and structured report export. The data model
already separates original evidence from human corrections. The current UI is
read-only.
