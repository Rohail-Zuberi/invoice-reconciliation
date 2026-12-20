# Invoice Lens

**Two invoices have the same €3,425.00 net total. Only one matches the order.**
The other bills two extra keyboards (+€40) and reduces the price of 20 docking stations
(−€40). Invoice Lens finds both changes and links each one to the printed value.

This local Streamlit app compares English and German digital invoices with purchase orders.
It returns `match` or `review` with reasons. It has no payment, email or accounting integration.

## Try the demo

1. Open **INV-2601** to see a verified match.
2. Select **RE-2602**. The invoice lists products in a different order. Click each
   finding to highlight **88,00** and **52** in the PDF.
3. Open **Line items** for the order and invoice values side by side. Select any
   invoice quantity or unit price to see its source. **Source text** searches the page.
4. Switch to **INV-2603** to see a price increase. **RE-2604** shows the current
   limit of the workflow. Its single image needs OCR, so the app requests review.

## Windows setup

Use PowerShell in the project root and Python 3.12. Initial setup downloads packages.
If the environment is already installed, go directly to the run command.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-win-py312.lock
.\.venv\Scripts\python.exe -m pip install -e ".[ui,dev]"
.\.venv\Scripts\python.exe -m pip check
```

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
| RE-2604 | Review | Unknown | Pending OCR |

**3 of 4 complete, zero false matches.** All 12 line items in the three digital cases
matched the extraction references. The scanned case remains unsolved because the
system cannot yet read its quantity. A review decision alone earns no credit for it.

### Separate real-page check

The supplied downloader verified seven public source files and extracted 12 pages.
The native-text baseline inspected and rendered each upright page at 300 dpi.
None of these pages has an independently verified order.

| Group | Rendered | No text | Garbled text | Substantial image content | Routed to OCR |
| --- | ---: | ---: | ---: | ---: | ---: |
| English | 6 | 6 | 0 | 0 | 6 |
| German | 6 | 3 | 1 | 2 | 6 |
| Total | 12 | 9 | 1 | 2 | 12 |

All 12 required review. This measures routing and rendering only. Extraction accuracy
on these four suppliers remains unmeasured. The first aggregate routing result is
preserved in the ignored `real_invoices/local_results/` directory.

## Reproduce the checks

On Windows with Python 3.12.6 the full suite passed 66 tests. Supply the demo
documents for integration tests and `evaluation/expected.json` for the synthetic evaluator.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check
.\.venv\Scripts\python.exe -m ruff format --check
.\.venv\Scripts\python.exe -m mypy src ui app.py benchmarks
.\.venv\Scripts\python.exe .\benchmarks\evaluate.py
```

The optional real-page check uses the supplied local `real_invoices/` starter.
Only the downloader needs network access. Keep the PDFs, extracted text and crops local.

```powershell
.\.venv\Scripts\python.exe .\real_invoices\fetch_invoices.py
.\.venv\Scripts\python.exe .\benchmarks\evaluate.py --real-pages
```

## How decisions work

- **Document inspection.** pdfplumber extracts words. PDFium renders the visible page.
  Evidence stores raw text, one-based page number and a box relative to the displayed
  page. In a rotation test, default text ordering turned **52** into **25**.
  Reading glyph direction from the text matrix fixed this and is regression-tested.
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
pixels per render. Correction history exists in the data model. Editing in the UI is pending.

Next, compare PP-OCRv6 Medium and Tesseract 5 on the same 12 rendered pages.
Measure amounts on the right rows, hidden-field handling, cold start, warm latency
and memory before choosing a default. No OCR engine is required for this milestone.
