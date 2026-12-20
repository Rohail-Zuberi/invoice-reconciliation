# Invoice Lens

Invoice Lens is a local English and German invoice review project. Its first milestone is
a document inspector. Select an amount to see exactly where it came from on the PDF, or
select a word in the preview to find it in the extracted text.

## Run on Windows

Open PowerShell in this project folder. If the project environment already exists,
skip to the run command. Initial setup requires package downloads.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-win-py312.lock
.\.venv\Scripts\python.exe -m pip install -e ".[ui,dev]"
.\.venv\Scripts\python.exe -m pip check
```

In VS Code, select `.venv\Scripts\python.exe` as the interpreter. Start the inspector with
the following command, then open [the local workspace](http://127.0.0.1:8501).

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py --server.port 8501
```

The app binds to loopback. It uses local assets and works without API keys or GPU drivers.
Press Ctrl+C in the terminal to stop it.

### Try the supplied samples

1. Select **RE-2602.pdf** and click **52** or **88,00**. Zoom in to check the source.
2. Search for **KB-100**. Choose **All text** to inspect the header or other words.
3. Switch to **RE-2604.pdf**. The inspector reports that the page needs OCR. No text
   from the previous invoice should remain.

Keep the four supplied synthetic PDFs in `data/invoices/` and the order CSV at
`data/purchase_orders.csv`. These local fixtures are required for the integration tests
and are excluded from Git. The inspector lists PDFs in that folder, so reserve it for
synthetic samples. Keep public records, reviewer data and exports in their separate
ignored locations. Neither evaluation folder is an application input.

## Verify the foundation

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check
.\.venv\Scripts\python.exe -m ruff format --check
.\.venv\Scripts\python.exe -m mypy src app.py
```

On Windows with Python 3.12.6, all 31 tests passed. The three digital samples yielded
99, 99 and 84 native words for INV-2601, INV-2603 and RE-2602 respectively. RE-2604
yielded zero. All four rendered at 2481 × 3508 pixels at 300 dpi. These are inspection
results only. The order importer read four lines with a net value of €3,425.00.

## Design and limits

- `src/invoice_lens/domain.py` defines immutable invoice, order, tax and evidence
  records. Decimal strings preserve precision. Original observations, calculated values,
  unavailable fields and correction history stay separate.
- `documents.py` inspects PDF bytes with pdfplumber. PDFium renders one displayed page
  at a time. Evidence uses one-based pages and fractional coordinates from the top left
  of the visible, rotated page. A regression test covers a failure where default text
  ordering on a rotated page read **52** as **25**.
- `layout.py` groups nearby words into visual rows for inspection. Separate columns
  at the same height can share a row. `orders.py` reads the CSV independently. The
  PDF inspector has no access to the order.
- `app.py` and `ui/` contain the Streamlit interface. A future API can import the
  Python package directly. The browser receives a rendered preview and plain text.

The page routing rules are conservative heuristics. Missing or garbled text, fewer
than eight words, no recognizable amount or images covering at least 10% of the page
trigger a full-page OCR request. Only one text source is used per page. Large logos may
trigger unnecessary OCR, and a plausible but incomplete text layer can still pass.
The current inspector limits PDFs to 16 MiB and 50 pages, with 24 million pixels per render.
Use it only with the supplied synthetic material.

The next milestone is structured line extraction and purchase order comparison for
the digital samples. OCR inference, reviewer editing, billing decisions and real-page
evaluation are pending. The [local evaluation guide](real_invoices/README.md) defines
the later Windows CPU comparison of PP-OCRv6 Medium and Tesseract 5. The foundation
dependency snapshot excludes both OCR engines.
