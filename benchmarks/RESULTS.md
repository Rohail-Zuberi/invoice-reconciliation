# Windows CPU benchmark

**PaddleOCR PP-OCRv6 Medium is the default for scans.** It attached all 21 line
amounts to the correct rows and read all 12 gross totals on this development set.
Tesseract used about one tenth of the worker memory and took less time per page.
It missed one row and returned one wrong gross amount. Both left four hidden
identifiers unknown. Neither engine decides if the buyer should accept a bill.

## Protocol

The sample contains six English and six German pages from four suppliers. The
[public records](#sources) repeat layouts. These are development results after
parser changes. An estimate of performance for new suppliers requires an independent
set. The [four synthetic purchase order cases](../README.md#measured-results)
measure reconciliation separately. No verified purchase orders accompany the real
pages, so all 12 returned `review`.

1. Run PDF inspection and render each page once to upright 300 dpi RGB. PDFium
   applies PDF rotation, including the two 270° pages. Feed the same pixels to each
   engine in separate sequential CPU processes, with four threads configured.
   Paddle receives BGR, with an internal detector long-side limit of 1,920 pixels.
   Orientation classification, text-line rotation, unwarping and post-OCR correction
   are disabled. Tesseract uses automatic layout and English plus German LSTM.
2. Save full-page OCR words, timing, failures and the normal review result locally.
   Embedded text wins on usable pages. In this set nine pages lacked text, one had
   garbled characters and two contained substantial images. All 12 used OCR.
3. Only after both runs, load reference data in the scorer. Compare fields exactly,
   money to the cent, and align each billed row once. A product code must match
   uniquely. Uncoded rows follow printed order. When there are omissions, quantity
   and unit price help place gaps. The target amount never selects a pairing.
4. For the diagnostic, read the words whose centers fall inside each supplied
   rectangle, ordered by horizontal position. Compare the printed strings and
   normalized amounts independently. The 33 boxes were located with Tesseract's
   help and visually checked. This is a diagnostic of full-page output with known
   locations. The application never sees these boxes or labels.

## Runtime on Windows

Times are seconds. Load includes spawning the worker, checking model assets and
initializing the engine. First page and median of the next 11 include image transfer,
inference and returning evidence. Rendering and field parsing are outside this timing.
Peak memory is the Windows worker peak working set in MiB, excluding the parent
holding the shared rasters. The benchmark timeout was 120 seconds per response.

| Engine | Load | First page | Warm median | Peak MiB | Failed pages | Timeouts |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| PP-OCRv6 Medium | 6.06 | 10.46 | 10.90 | 2,543 | 0/12 | 0 |
| Tesseract 5 | 0.78 | 3.62 | 3.95 | 249 | 0/12 | 0 |

## Development results

Each triple means **correct / wrong / unknown**. A missing row contributes an unknown
line amount. A hidden number earns credit only when an invoice was extracted and
the number stayed unknown. The four hidden cases are all German.

| Field | Paddle all | EN | DE | Tesseract all | EN | DE |
| --- | --- | --- | --- | --- | --- | --- |
| Visible invoice number | 8/0/0 | 6/0/0 | 2/0/0 | 8/0/0 | 6/0/0 | 2/0/0 |
| Hidden invoice number | 4/0/0 | — | 4/0/0 | 4/0/0 | — | 4/0/0 |
| Invoice date | 11/0/1 | 5/0/1 | 6/0/0 | 9/0/3 | 5/0/1 | 4/0/2 |
| Currency | 12/0/0 | 6/0/0 | 6/0/0 | 11/0/1 | 6/0/0 | 5/0/1 |
| Net | 12/0/0 | 6/0/0 | 6/0/0 | 11/0/1 | 6/0/0 | 5/0/1 |
| VAT | 12/0/0 | 6/0/0 | 6/0/0 | 11/0/1 | 6/0/0 | 5/0/1 |
| Gross | 12/0/0 | 6/0/0 | 6/0/0 | 10/1/1 | 4/1/1 | 6/0/0 |
| Amount on correct row | 21/0/0 | 9/0/0 | 12/0/0 | 20/0/1 | 9/0/0 | 11/0/1 |

Paddle had zero missing or extra rows. Tesseract missed one German row and had no
extra rows. A numeric English date with two plausible interpretations stayed unknown.
The scores cover the fields listed here. A correct line amount does not establish
that every quantity, description, unit price or charge was read correctly.

| Diagnostic | Paddle all | EN | DE | Tesseract all | EN | DE |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Exact printed string | 33/33 | 15/15 | 18/18 | 32/33 | 14/15 | 18/18 |
| Normalized amount | 33/33 | 15/15 | 18/18 | 32/33 | 14/15 | 18/18 |

## Public demo language packs

The public profile runs one Tesseract worker with one OpenMP thread, using
[tessdata_fast 4.1.0](https://github.com/tesseract-ocr/tessdata_fast/tree/4.1.0).
The English and German packs matched the bytes installed by Debian's 4.1.0-2
language packages. The two-engine comparison above used `tessdata_best` for
Tesseract. These results come from a separate Windows CPU run on the same
12 development pages. Cloud latency and memory use remain unmeasured.

| Correct field | English | German | Combined |
| --- | ---: | ---: | ---: |
| Line amount on the correct row | 9/9 | 11/12 | 20/21 |
| Net total | 6/6 | 6/6 | 12/12 |
| VAT | 6/6 | 6/6 | 12/12 |
| Gross total | 5/6 | 6/6 | 11/12 |
| Date | 4/6 | 4/6 | 8/12 |
| Currency | 6/6 | 5/6 | 11/12 |

One German row was missing and one English gross amount remained unknown.
All eight visible invoice numbers were correct and four hidden numbers stayed
unknown. All 12 pages required review. The [local check](hosted.py) completes
inference before the scorer reads reference data and reports only aggregates.

## What changed after the first run

The first run was frozen before changing the parser. The diagnostic already found
33/33 printed amounts for Paddle and 32/33 for Tesseract. The parser recognized
the synthetic table headings but missed the real amount columns and treated
wrapped descriptions and footer text as billed rows.

| First run | Correct dates | Currency | Net | VAT | Gross | Correct line amounts | Missing / extra |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| PP-OCRv6 Medium | 3/12 | 0/12 | 6/12 | 7/12 | 10/12 | 0/21 | 21 / 71 |
| Tesseract 5 | 1/12 | 0/12 | 6/12 | 8/12 | 8/12 | 0/21 | 21 / 76 |

Both engines initially read 2/8 visible invoice numbers and left 4/4 hidden
numbers unknown. The revised shared parser handles horizontal label bands,
service tables, separate freight, printed currency markers and grouped tax
headings. A second full run from the PDFs produced the development results above.
A Tesseract gross reading also failed the independent net-plus-tax check. On the
synthetic scan it confused a letter in the purchase order number with a digit.
That stayed an unavailable order. The order file never supplies missing OCR text.

## Environment and setup notes

The run used Windows x64, Python 3.12.6, pypdfium2 5.15.2, Pillow 13.0.0, NumPy
2.3.5 and psutil 7.2.2. The [Windows lock file](../requirements-win-py312.lock)
records the full environment.

- PaddleOCR 3.8.0, PaddleX 3.8.0, PaddlePaddle CPU 3.2.2 with oneDNN.
  The explicit [detector](https://huggingface.co/PaddlePaddle/PP-OCRv6_medium_det/tree/8e0f56fb2ef86b461d99cfc7ac5c137738985f61)
  and [recognizer](https://huggingface.co/PaddlePaddle/PP-OCRv6_medium_rec/tree/e5a92bcbc5cc1b494628e458d267778f0704fd7c)
  use local weights. See the [OCR options](https://www.paddleocr.ai/latest/en/version3.x/pipeline_usage/OCR.html).
- tesserocr 2.13.0 with Tesseract 5.5.4 and Leptonica 1.87.0 from the
  [Windows wheel](https://pypi.org/project/tesserocr/). Both `eng` and `deu`
  come from [tessdata_best](https://github.com/tesseract-ocr/tessdata_best/tree/e12c65a915945e4c28e237a9b52bc4a8f39a0cec).
- PaddlePaddle 3.3.1 failed during detector execution on the Windows oneDNN path.
  Disabling oneDNN took about 48 seconds on the synthetic scan. Version 3.2.2
  completed that smoke test in 6.6 seconds with oneDNN. A truncated recognition
  archive also prompted a switch to individual files at pinned revisions.
  [Asset digests](../src/invoice_lens/models.py) are checked at setup and worker startup.

## Sources

The English pages come from [Faversham Town Council](https://favershamtowncouncil.gov.uk/wp-content/uploads/2021/03/December-2021-invoices-for-payment-30.11.21.pdf).
The German pages come from the [Hamburg](https://fragdenstaat.de/anfrage/beratereinsatz-september-2021/)
and [Aachen](https://fragdenstaat.de/anfrage/kommunikation-mit-der-rwe-power-ag-bzgl-klimaprotesten/)
disclosures. Keep all source documents and predictions local. The
[reproduction commands](../README.md#reproduce-the-checks) require the supplied
evaluation supplement.
