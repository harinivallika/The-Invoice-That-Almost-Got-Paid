# Smart Invoice Validator – The Invoice That Almost Got Paid

**Developed by:** Harini Vallika  
**Challenge:** SmartDocs – Associate Developer Take-Home Challenge  
**Technology:** Python, Flask, HTML, CSS, JavaScript, SQLite

---

## 1. The problem, in my words

A city council's accounts department receives hundreds of supplier invoices every week. Employees manually enter invoice details into their payment systems, which can lead to mistakes such as duplicate payments, incorrect totals, missing information and inaccurate invoice details.

The main problem is not just reading an invoice. It is making sure that the extracted information is correct before an invoice moves towards payment.

To address this problem, I developed a Smart Invoice Validator that automates invoice information extraction and checks the extracted data for possible errors.

The application helps accounts staff identify which invoices appear safe to approve and which ones require additional human verification.

## 2. Questions I asked (and the answers), and questions I'd still ask

While understanding the challenge, I identified several questions that would help clarify the real requirements.

**Questions I would ask the city council:**

1. What invoice formats do suppliers normally submit?
2. Are invoices received as digitally generated PDFs, scanned documents or images?
3. What information is mandatory before an invoice can be approved?
4. Should duplicate detection consider only invoice numbers or also vendor names, dates and amounts?
5. What rounding tolerance is acceptable when checking invoice totals?
6. Are there existing approval rules that the application should follow?
7. Does the application need to integrate with an existing payment management system?

**Questions still requiring clarification:**

The exact invoice formats, council-specific approval policies, accounting rules and payment-system integration requirements would need confirmation from the council.

## 3. Assumptions I made

Since the challenge did not provide actual council invoice samples or detailed business rules, I made the following assumptions:

- Suppliers may submit invoices in different PDF and image formats.
- Vendor name, invoice number, invoice date and total amount are important identification fields.
- Matching vendor names and invoice numbers are strong indicators of duplicate invoices.
- Invoice calculations should be checked using line items, subtotal, tax and grand total.
- Missing or uncertain information should be sent for human review instead of being automatically filled.
- A small rounding tolerance is acceptable for financial calculations.
- Final payment approval must always remain under human control.
- Invoice records should be stored locally for duplicate detection and historical verification.

These assumptions helped me build a practical solution while keeping the application flexible for future improvements.

## 4. What I built and how to run it

I developed a web-based Smart Invoice Validator using Python and Flask.

### Main Features

**1. Invoice Upload**

Users can upload supplier invoices through the application. The system supports the configured PDF and image processing workflows.

**2. Automatic Data Extraction**

The application extracts important invoice information, including:

- Vendor name
- Invoice number
- Invoice date
- Due date
- Purchase order number, when available
- Line-item descriptions
- Quantity and unit price
- Subtotal
- Tax
- Grand total

**3. Invoice Validation**

The validation engine checks:

- Missing invoice information
- Incorrect or inconsistent dates
- Line-item calculation errors
- Subtotal and grand-total mismatches
- Missing mandatory fields
- Potentially suspicious information

**4. Duplicate Detection**

The system compares uploaded invoices against previously stored invoice records to identify possible duplicate submissions.

**5. Risk Assessment**

Invoices are categorized into three statuses:

- GREEN – Safe to Approve
- YELLOW – Needs Human Review
- RED – Potentially Unsafe

Each status is based on the validation results and detected issues.

**6. Invoice History**

Users can view previously processed invoices and their validation statuses.

**7. Reports and Export**

The dashboard provides invoice summaries, validation statistics, duplicate information and financial mismatch reports. CSV export is available for reporting.

### Technologies Used

| Technology | Purpose |
|---|---|
| Python | Backend development |
| Flask | Web framework |
| HTML | Application structure |
| CSS | User interface styling |
| JavaScript | Frontend interactions |
| SQLite | Invoice record storage |
| PyMuPDF / pdfplumber | PDF processing, as configured |
| Tesseract OCR | Scanned document processing, where available |

### How to Run the Project Locally

**Step 1: Clone the repository**

```bash
git clone https://github.com/YOUR_USERNAME/smart-invoice-validator.git
```

**Step 2: Open the project**

```bash
cd smart-invoice-validator
```

**Step 3: Create a virtual environment**

```bash
python -m venv venv
```

**Step 4: Activate the environment**

Windows:

```bash
venv\Scripts\activate
```

**Step 5: Install dependencies**

```bash
pip install -r requirements.txt
```

**Step 6: Run the application**

```bash
python app.py
```

**Step 7: Open the application**

```text
http://127.0.0.1:5000
```

The application should now be accessible through your browser.

## 5. How I checked it works

I prepared multiple fictional test invoices to verify the application's extraction and validation functionality.

The test scenarios include:

| Test case | Expected behaviour |
|---|---|
| Normal invoice | Correct information and GREEN status |
| Missing information | Missing fields identified and YELLOW status |
| Duplicate invoice | Duplicate warning detected |
| Incorrect totals | Financial mismatch identified |
| Messy invoice | Extraction and validation tested with irregular formatting |

### Verification approach

For each test invoice, I checked:

- Whether the correct information was extracted.
- Whether missing information was identified.
- Whether financial calculations were verified.
- Whether duplicate invoices were detected.
- Whether the correct review status was displayed.

I also compared the extracted information with the original invoice to identify extraction errors.

Detailed test results, including actual outcomes and identified limitations, are maintained in the `verification_log.md` file.

## 6. How I used AI tools

I used AI development tools, including ChatGPT and Anti Gravity, during the development process.

AI tools helped me with:

- Understanding the problem statement.
- Planning the application architecture.
- Developing and organizing code modules.
- Improving invoice extraction and validation logic.
- Identifying potential edge cases.
- Debugging implementation issues.
- Preparing documentation and test scenarios.

However, I reviewed the generated code, made implementation decisions and tested the application using sample invoices.

I treated AI as a development assistant rather than relying on generated outputs without verification.

## 7. What I'd do next with more time

There are several improvements I would consider for a more complete production-ready solution:

1. Improve OCR accuracy for low-quality scanned invoices.
2. Support more complex invoice layouts and international formats.
3. Improve near-duplicate detection using similarity matching.
4. Integrate more advanced AI-based invoice information extraction.
5. Add user authentication and role-based access control.
6. Introduce audit trails for invoice edits and approval decisions.
7. Integrate with existing accounting and payment systems.
8. Improve automated testing using a larger and more diverse invoice dataset.
9. Add stronger security and document-retention policies.

My priority would be improving extraction reliability and ensuring that financial information is validated accurately before human approval.

## 8. Demo

**Project demonstration:** https://drive.google.com/file/d/1zJxPv1NxQ6DQ3zEur1Yo4D3c1j4hGw5p/view?usp=drivesdk

## Conclusion

The Smart Invoice Validator demonstrates how automation can reduce manual invoice-processing effort and help identify potential payment errors.

The main objective was to build a practical solution that does more than extract invoice information. It also validates that information, identifies possible risks and supports human decision-making.

The application keeps final approval under human control, making the process more transparent and reliable.
