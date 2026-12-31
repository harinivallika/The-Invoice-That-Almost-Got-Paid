# Questions for the City Council & Working Assumptions

Because this assessment brief provides a realistic municipal accounts-payable problem without a live stakeholder discovery call, this document separates:

1. **Questions to ask the City Council** before deploying to production.
2. **Assumptions made in this build** so the application works reliably today.
3. **How the application handles missing, ambiguous, or uncertain information.**

---

## 1. Questions for the City Council

1. **What invoice formats do suppliers normally submit?**
   - What percentage are digitally generated PDFs vs. scanned PDFs, smartphone photos (JPG/PNG), or structured e-invoices (XML/UBL/CSV)?
   - Are invoices ever multi-page with sub-totals per page or attached timesheets/delivery notes?

2. **Are there standard invoice templates?**
   - Do major contracted suppliers use a consistent template, or does every small local contractor send a free-form layout?
   - Does the council issue vendor-specific portal guidelines (e.g., requiring specific placement of PO numbers and VAT breakdowns)?

3. **What rules should determine duplicate invoices?**
   - Should matching normalized vendor name + invoice number always block payment?
   - What date window and amount tolerance should trigger a *possible duplicate* warning (e.g., recurring monthly retainers that legitimately have the same vendor and amount)?
   - Are credit notes allowed to share the original invoice number (e.g., `INV-100` and `INV-100-CN`)?
   - How far back should duplicate history look (current financial year vs. all-time archive)?

4. **What is the acceptable rounding tolerance?**
   - Is `±0.02` (two pence/cents) acceptable for VAT/tax line-rounding differences, or does the finance team require exact `0.00` penny reconciliation?
   - Should slightly higher rounding discrepancies (e.g., `0.03–0.10`) be warnings (`YELLOW`) or critical failures (`RED`)?

5. **Are there specific approval policies?**
   - At what invoice value must a second approver or department head sign off (e.g., `£5,000`, `£10,000`, `£25,000`)?
   - Should clerks ever be permitted to override a `RED` flag with a written justification, or must a separate manager role unlock overrides?
   - What retention period is required for audit logs and original invoice PDFs?

6. **What information is mandatory for payment?**
   - Is a Purchase Order (`PO`) number legally mandatory for every invoice, or are utilities, emergency callouts, and small-value purchases exempt?
   - Is a vendor VAT/Tax ID, bank account verification, or supplier address mandatory before releasing funds?
   - What currency(ies) does the council pay in (GBP only, or multi-currency)?

7. **Should the application integrate with an existing payment system?**
   - Does the council use an ERP / finance system (e.g., SAP, Oracle, Agresso/Unit4, Sage, Xero) with an API or CSV/SFTP import?
   - Should approved invoices export directly into an ERP batch file, or remain a pre-screening gatekeeper that clerks consult manually?
   - Are user accounts / Single Sign-On (SSO / Azure AD) required for role-based access control and audit attribution?

---

## 2. Reasonable Assumptions Made

| Area | Assumption | Configurable In |
| --- | --- | --- |
| **Supported Formats** | Digital PDFs, scanned PDFs, JPG, JPEG, and PNG up to 16 MB | `config.py` (`ALLOWED_EXTENSIONS`, `MAX_CONTENT_LENGTH`) |
| **Mandatory vs. Recommended Fields** | **Required**: Vendor name, Invoice number, Invoice date, Grand total. **Recommended**: Due date, Currency, Line items. **Optional (info)**: PO number, Vendor address. | `modules/validator.py` |
| **Math Rounding Tolerance** | `±0.02` passes cleanly; `0.03–0.10` triggers a `YELLOW` rounding warning; `> 0.10` triggers a `RED` critical mismatch. | `config.py` (`MATH_TOLERANCE`, `ROUNDING_WARNING_TOLERANCE`) |
| **Duplicate Rules** | Exact duplicate = normalized vendor + normalized invoice number OR identical SHA-256 file hash (`RED`). Near-duplicate = similar invoice number (`>= 0.78` similarity) or same vendor + same amount within 7 days (`YELLOW`). | `config.py` (`DUPLICATE_SIMILARITY_THRESHOLD`, `DUPLICATE_DATE_WINDOW_DAYS`) |
| **Date Interpretation** | ISO `YYYY-MM-DD` and written dates (`10 Dec 2026`) are treated as unambiguous. Numeric dates where both parts are `<= 12` (e.g., `03/04/2026`) default to `DD/MM/YYYY` (UK municipal convention) **and are explicitly flagged as ambiguous** (`YELLOW`). | `modules/invoice_parser.py` |
| **High-Value Threshold** | Invoices `>= 25,000.00` (local currency units) trigger a secondary-review `YELLOW` warning. | `config.py` (`HIGH_VALUE_THRESHOLD`) |
| **Tax Rate Bounds** | When a tax rate percentage is explicitly written, tax is checked strictly against `subtotal × rate%`. When omitted, the implied rate is sanity-checked between `0%` and `35%`. | `config.py` (`MAX_REASONABLE_TAX_RATE`) |
| **OCR Engine** | Tesseract OCR (`pytesseract`) runs locally when installed. If the binary is absent, the app degrades gracefully without crashing or inventing text. | `modules/ocr_processor.py` |
| **Human Authority** | The system **never** auto-approves, auto-rejects, or sends payments. Overriding a `RED` invoice to `Approved` requires a written justification note stored in the audit log. | `app.py` (`review_invoice`) |
| **Data Privacy & Hosting** | All extraction, storage (SQLite), and validation happen **locally on the server**. No invoice text or files are transmitted to third-party AI/LLM APIs. | Architecture-wide |

---

## 3. How Missing or Uncertain Information Is Handled

- **No fabrication:** If a field cannot be found in the extracted text (e.g., missing PO number, currency symbol, due date, or vendor address), it is stored as `NULL` / empty and visibly highlighted in the editable review form with a `MISSING` badge.
- **Ambiguous dates:** Dates like `03/04/2026` trigger a `DATE_AMBIGUOUS` warning (`YELLOW`) explaining both possible interpretations so a clerk confirms the original document.
- **Low OCR confidence:** If average Tesseract word confidence falls below `70%`, every extracted field's confidence badge is downgraded and the invoice is routed to `YELLOW – NEEDS HUMAN REVIEW`.
- **Unavailable OCR binary:** When running on a machine without Tesseract installed (including the current Windows development environment), scanned PDFs and image invoices still upload, preview side-by-side, and log an explicit `OCR_UNAVAILABLE` warning (`YELLOW`) so a clerk can key in values manually and revalidate.
- **Duplicate uncertainty:** Near-duplicates and exact duplicates never auto-delete or auto-reject. Both records are displayed side-by-side with direct links and match scores so the clerk makes the final call.
- **Auditability of manual fixes:** Whenever a clerk corrects an extracted field and clicks **Save & Revalidate**, the exact `before → after` field changes and actor name are permanently appended to the `audit_log` SQLite table.
