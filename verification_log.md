# Verification Log — Smart Invoice Validator

**Executed on:** `2026-12-31`  
**Environment:** Windows, Python `3.14.1`, Flask `3.1.3`, PyMuPDF `2.3`, Pillow `13.0.0`, OpenCV `4.13.0`, ReportLab `5.2.0`, pytest `9.1.1`  
**Tesseract OCR binary status on local host:** Not installed (`Test-Path` returned `False` for `Program Files` and `Program Files (x86)` and `where.exe tesseract` returned empty). Fallback path verified directly.  
**Automated Test Suite (`pytest -v`):** **23 passed, 0 failed** in `5.27s`.

---

## 1. Test Invoice Verification Matrix (`test_data/`)

All eight sample invoices were generated programmatically with `scripts/generate_test_invoices.py` and executed sequentially through the real extraction → parsing → duplicate detection → validation → risk assessment pipeline via `python scripts/dry_run_samples.py` and `pytest`.

| # | Test Invoice File | Expected Result | Actual Extracted Data | Actual Validation & Status | Errors / Warnings Identified | How Verified |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | `01_normal_valid_invoice.pdf` | **GREEN** (Safe to Approve), all 14 fields accurate, 0 issues | Vendor: `Oakridge Civil Engineering Ltd`; Address: `14 Station Road, Manchester M1 2WD, United Kingdom`; Inv #: `INV-2026-0142`; Date: `2026-12-10`; Due: `2027-01-09`; PO: `PO-CC-8841`; Currency: `GBP`; 3 line items; Subtotal: `3249.00`; Tax: `649.80` (20%); Total: `3898.80` | **GREEN – SAFE TO APPROVE** (Risk score `0`). Non-pass checks: `[]` | None | `dry_run_samples.py`, `test_extraction.py`, `test_validation.py`, `test_app_integration.py` |
| 2 | `02_missing_information_invoice.pdf` | **YELLOW** (Needs Human Review), missing fields left empty (not fabricated) | Vendor: `Greenfield Landscaping Services`; Address: `None`; Inv #: `GL-774`; Date: `2026-12-15`; Due: `None`; PO: `None`; Currency: `None`; 2 line items; Subtotal: `700.00`; Tax: `None`; Total: `700.00` | **YELLOW – NEEDS HUMAN REVIEW** (Risk score `12`) | `MISSING_RECOMMENDED_FIELD` (`warning`: missing Vendor address, Due date, PO number, Currency) | `dry_run_samples.py`, `test_extraction.py`, `test_validation.py`, `test_app_integration.py` (including edit → revalidate → `GREEN`) |
| 3 | `03_duplicate_of_normal_invoice.pdf` | **RED** (Potentially Unsafe), confirmed duplicate of Invoice #1 | Vendor: `OAKRIDGE CIVIL ENGINEERING LIMITED`; Address: `14 Station Road, Manchester M1 2WD`; Inv #: `INV-2026-0142`; Date: `2026-12-10`; Due: `2027-01-09`; PO: `PO-CC-8841`; Currency: `GBP`; Total: `3898.80` | **RED – POTENTIALLY UNSAFE** (Risk score `65`) | `DUPLICATE_CONFIRMED` (`critical`, `exact_duplicate`, score `1.0` matching `INV-2026-0142` across `Ltd` vs `LIMITED`) | `dry_run_samples.py`, `test_duplicates.py`, `test_app_integration.py` (also verified RED approval requires justification note) |
| 4 | `04_incorrect_totals_invoice.pdf` | **RED** (Potentially Unsafe), catches arithmetic mismatches | Vendor: `Beacon IT Supplies Inc`; Address: `204 Victoria Park, Bristol BS1 4TH, United Kingdom`; Inv #: `BIT-2026-908`; Date: `2026-12-18`; Due: `2027-01-17`; PO: `PO-IT-3320`; Currency: `GBP`; 3 line items (line 1: `4 × 250.00 = 1100.00` error); Subtotal: `1550.00`; Tax: `290.00` (20%); Total: `2050.00` | **RED – POTENTIALLY UNSAFE** (Risk score `100`) | `LINE_ITEM_MATH_MISMATCH` (`critical`), `SUBTOTAL_MISMATCH` (`critical`), `TAX_MISMATCH` (`critical`), `GRAND_TOTAL_MISMATCH` (`critical`) | `dry_run_samples.py`, `test_validation.py` |
| 5 | `05_messy_formatted_invoice.pdf` | **YELLOW** (Needs Human Review), extracts informal items & flags ambiguous dates | Vendor: `QUICK FIX PLUMBING & HEATING`; Address: `7 Mill Lane Leeds LS1 6AA`; Inv #: `QF/88/2026`; Date: `2026-04-03`; Due: `2026-05-03`; PO: `None`; Currency: `GBP`; 2 line items (`2 × 145 = 290`, `3 × 60 = 180`); Subtotal: `470.00`; Tax: `94.00`; Total: `564.00` | **YELLOW – NEEDS HUMAN REVIEW** (Risk score `24`) | `MISSING_OPTIONAL_FIELD` (`info`), `DATE_AMBIGUOUS` (`warning`, both issue & due date), `TAX_IMPLIED_OK` (`info`) | `dry_run_samples.py`, `test_extraction.py` |
| 6 | `06_near_duplicate_invoice.pdf` | **YELLOW** (Needs Human Review), catches near-duplicate invoice number | Vendor: `Oakridge Civil Engineering Ltd`; Address: `14 Station Road, Manchester M1 2WD`; Inv #: `INV-2026-0142-A`; Date: `2026-12-12`; Due: `2027-01-11`; PO: `PO-CC-8841`; Currency: `GBP`; Total: `3898.80` | **YELLOW – NEEDS HUMAN REVIEW** (Risk score `35`) | `DUPLICATE_POSSIBLE` (`warning`, `near_duplicate` vs `INV-2026-0142`, match score `0.98`) | `dry_run_samples.py`, `test_duplicates.py` |
| 7 | `07_scanned_image_invoice.png` | **YELLOW** (Needs Human Review), graceful OCR fallback when Tesseract absent | Method: `ocr_image`; `ocr_confidence: None`; All fields `None` / empty (no data fabricated) | **YELLOW – NEEDS HUMAN REVIEW** (Risk score `57`) | `MISSING_REQUIRED_FIELD` (`warning`), `MISSING_RECOMMENDED_FIELD` (`warning`), `OCR_UNAVAILABLE` (`warning`) | `dry_run_samples.py`, `test_extraction.py` |
| 8 | `08_suspicious_date_and_round_sum.pdf` | **RED** (Potentially Unsafe), catches invalid date order, placeholder invoice #, & vague round sum | Vendor: `Metro Advisory LLC`; Address: `PO Box 9912, London EC1A 1BB`; Inv #: `INV-000`; Date: `2026-12-22`; Due: `2026-12-01`; PO: `None`; Currency: `GBP`; 1 item (`Services`, `10000.00`); Total: `10000.00` | **RED – POTENTIALLY UNSAFE** (Risk score `100`) | `MISSING_OPTIONAL_FIELD` (`info`), `INV_NUM_PLACEHOLDER` (`critical`), `DUE_DATE_BEFORE_INVOICE` (`critical`), `ROUND_SUM_NO_DETAIL` (`warning`) | `dry_run_samples.py`, `test_validation.py` |

---

## 2. Bugs Found During Verification & Fixed

1. **Right-column banner merged into vendor name on duplicate copy (`03_duplicate_of_normal_invoice.pdf`):**
   - *Initial result:* Extracted vendor as `'OAKRIDGE CIVIL ENGINEERING LIMITED DUPLICATE COPY'`, which caused `duplicate_detector.py` to classify it as `same_number_diff_vendor` (`YELLOW`) instead of `exact_duplicate` (`RED`).
   - *Fix:* Updated `_extract_vendor_and_address()` in `modules/invoice_parser.py` to strip trailing right-column document titles (`TAX INVOICE`, `INVOICE`, `DUPLICATE COPY`, `ORIGINAL COPY`, `COPY`, etc.) and decorative asterisks/symbols (`*`, `=`, `#`).
   - *Re-verified result:* Clean vendor `'OAKRIDGE CIVIL ENGINEERING LIMITED'`, correctly matched as `exact_duplicate` (`1.0`, `RED`).

2. **Two-column header prevented vendor address extraction (`01`, `03`, `04`, `06`, `08`):**
   - *Initial result:* `vendor_address` returned `None` on standard invoices because right-column `Invoice No:` text sat on the same Y baseline as the first address line, causing the stop regex to break prematurely.
   - *Fix:* Updated `_extract_vendor_and_address()` to strip trailing right-column metadata *before* checking start-of-line stop conditions, and added informal salutations (`hey`, `hi`, `dear`) to stop conditions for messy invoices (`05`).
   - *Re-verified result:* Full street addresses extracted cleanly on `01`, `03`, `04`, `05`, `06`, and `08` (and correctly remained `None` on `02` where no address exists).

3. **PyMuPDF deprecation warning (`import fitz`):**
   - *Fix:* Updated `modules/pdf_extractor.py` to prefer `import pymupdf as fitz` with a fallback for older PyMuPDF releases.

---

## 3. Automated Test Results (`pytest -v`)

```text
tests/test_app_integration.py::test_dashboard_and_empty_pages_render PASSED
tests/test_app_integration.py::test_reject_invalid_extension_and_spoofed_pdf PASSED
tests/test_app_integration.py::test_full_upload_duplicate_edit_review_and_csv_workflow PASSED
tests/test_duplicates.py::test_normalization PASSED
tests/test_duplicates.py::test_exact_duplicate_detected_across_legal_suffixes PASSED
tests/test_duplicates.py::test_near_duplicate_invoice_number_detected PASSED
tests/test_duplicates.py::test_similar_details_different_invoice_number PASSED
tests/test_duplicates.py::test_identical_file_hash_detected PASSED
tests/test_duplicates.py::test_self_excluded_during_revalidation PASSED
tests/test_extraction.py::test_parse_money_formats PASSED
tests/test_extraction.py::test_parse_date_string_formats PASSED
tests/test_extraction.py::test_extract_normal_digital_pdf PASSED
tests/test_extraction.py::test_extract_missing_info_does_not_fabricate PASSED
tests/test_extraction.py::test_extract_messy_invoice PASSED
tests/test_extraction.py::test_scanned_image_graceful_handling PASSED
tests/test_extraction.py::test_empty_text_parser_returns_missing_fields PASSED
tests/test_validation.py::test_valid_invoice_is_green PASSED
tests/test_validation.py::test_missing_info_invoice_is_yellow PASSED
tests/test_validation.py::test_incorrect_totals_invoice_is_red PASSED
tests/test_validation.py::test_suspicious_date_and_placeholder_is_red PASSED
tests/test_validation.py::test_rounding_tolerance_passes_within_limit PASSED
tests/test_validation.py::test_low_ocr_confidence_triggers_yellow PASSED
tests/test_validation.py::test_duplicate_line_items_flagged PASSED

23 passed in 5.27s
```

---

## 4. Known Honest Limitation Not Tested Locally

- **Live Tesseract OCR glyph accuracy:** Because the Tesseract OCR executable is not installed in this Windows test environment, `07_scanned_image_invoice.png` verified the **graceful fallback** (`OCR_UNAVAILABLE` → `YELLOW`, no fabricated data), **not** live OCR character recognition accuracy. Running the provided `Dockerfile` (which installs `tesseract-ocr` and `tesseract-ocr-eng`) or installing Tesseract locally enables full OCR automatically with no code changes.
