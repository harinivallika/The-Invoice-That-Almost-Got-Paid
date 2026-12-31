"""Invoice information parser using transparent regular expressions and heuristics.

Extracts all 14 required invoice fields without calling external APIs and without
fabricating missing values. Missing fields remain ``None`` (or empty lists) and
uncertain values are explicitly documented in ``extraction_notes`` and
``field_confidence``.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

# Common currency tokens mapped to ISO 4217 codes
CURRENCY_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bGBP\b|£", re.IGNORECASE), "GBP"),
    (re.compile(r"\bEUR\b|€", re.IGNORECASE), "EUR"),
    (re.compile(r"\bINR\b|₹|\bRs\.?\s*(?=\d)", re.IGNORECASE), "INR"),
    (re.compile(r"\bAUD\b|A\$", re.IGNORECASE), "AUD"),
    (re.compile(r"\bCAD\b|C\$", re.IGNORECASE), "CAD"),
    (re.compile(r"\bNZD\b|NZ\$", re.IGNORECASE), "NZD"),
    (re.compile(r"\bUSD\b|\$", re.IGNORECASE), "USD"),
]

# Known buyer/label keywords that should NOT be mistaken for vendor names
NON_VENDOR_PREFIXES = (
    "invoice",
    "tax invoice",
    "bill to",
    "billed to",
    "invoice to",
    "ship to",
    "deliver to",
    "remit to",
    "payable to",
    "city council",
    "borough council",
    "county council",
    "accounts payable",
    "purchase order",
    "po number",
    "date",
    "due date",
    "subtotal",
    "sub total",
    "total",
    "vat",
    "tax",
    "page ",
    "description",
    "item",
    "qty",
    "quantity",
    "unit price",
    "amount",
    "statement",
    "receipt",
)

MONTH_MAP = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}


def parse_money(raw: str | None) -> float | None:
    """Safely parse a monetary string (e.g. '£1,250.50', '1.250,50', '-45.00')."""
    if raw is None:
        return None
    cleaned = str(raw).strip()
    if not cleaned:
        return None

    negative = False
    if cleaned.startswith("(") and cleaned.endswith(")"):
        negative = True
        cleaned = cleaned[1:-1]
    elif cleaned.startswith("-"):
        negative = True
        cleaned = cleaned[1:]

    # Remove currency symbols and codes and spaces
    cleaned = re.sub(r"(?i)\b(GBP|USD|EUR|INR|AUD|CAD|NZD|RS\.?)\b", "", cleaned)
    cleaned = re.sub(r"[£$€₹\s]", "", cleaned)

    if not cleaned or not re.search(r"\d", cleaned):
        return None

    # Handle European decimal format like "1.250,50" or "250,50"
    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        parts = cleaned.split(",")
        if len(parts) == 2 and len(parts[1]) == 2:
            cleaned = cleaned.replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")

    try:
        val = float(cleaned)
    except ValueError:
        return None

    return round(-val if negative else val, 2)


def parse_date_string(raw: str | None) -> tuple[str | None, bool, str | None]:
    """Parse a date string into ISO ``YYYY-MM-DD``.

    Returns:
        (iso_date_or_none, is_ambiguous, note_or_none)
    """
    if not raw:
        return None, False, None
    s = str(raw).strip()
    # Remove ordinal suffixes like 12th, 1st, 2nd, 3rd
    s = re.sub(r"(\d{1,2})(st|nd|rd|th)\b", r"\1", s, flags=re.IGNORECASE)
    s = re.sub(r"[,;]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()

    # 1. ISO YYYY-MM-DD or YYYY/MM/DD or YYYY.MM.DD
    m = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            return datetime(y, mo, d).strftime("%Y-%m-%d"), False, None
        except ValueError:
            return None, False, f"Invalid calendar date '{raw}'."

    # 2. DD Month YYYY or D Mon YYYY
    m = re.fullmatch(r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})", s)
    if m and m.group(2).lower() in MONTH_MAP:
        d, mo, y = int(m.group(1)), MONTH_MAP[m.group(2).lower()], int(m.group(3))
        try:
            return datetime(y, mo, d).strftime("%Y-%m-%d"), False, None
        except ValueError:
            return None, False, f"Invalid calendar date '{raw}'."

    # 3. Month DD YYYY
    m = re.fullmatch(r"([A-Za-z]+)\s+(\d{1,2})\s+(\d{4})", s)
    if m and m.group(1).lower() in MONTH_MAP:
        mo, d, y = MONTH_MAP[m.group(1).lower()], int(m.group(2)), int(m.group(3))
        try:
            return datetime(y, mo, d).strftime("%Y-%m-%d"), False, None
        except ValueError:
            return None, False, f"Invalid calendar date '{raw}'."

    # 4. DD-Mon-YYYY
    m = re.fullmatch(r"(\d{1,2})[-/]([A-Za-z]+)[-/](\d{2,4})", s)
    if m and m.group(2).lower() in MONTH_MAP:
        d = int(m.group(1))
        mo = MONTH_MAP[m.group(2).lower()]
        y = int(m.group(3))
        if y < 100:
            y += 2000
        try:
            return datetime(y, mo, d).strftime("%Y-%m-%d"), False, None
        except ValueError:
            return None, False, f"Invalid calendar date '{raw}'."

    # 5. Numeric DD/MM/YYYY or MM/DD/YYYY
    m = re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})", s)
    if m:
        p1, p2, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if y < 100:
            y += 2000
        if p1 > 12 and p2 <= 12:
            # Unambiguously DD/MM/YYYY
            try:
                return datetime(y, p2, p1).strftime("%Y-%m-%d"), False, None
            except ValueError:
                return None, False, f"Invalid calendar date '{raw}'."
        if p2 > 12 and p1 <= 12:
            # Unambiguously MM/DD/YYYY
            try:
                return datetime(y, p1, p2).strftime("%Y-%m-%d"), False, None
            except ValueError:
                return None, False, f"Invalid calendar date '{raw}'."
        if p1 <= 12 and p2 <= 12:
            # Default to UK/council DD/MM/YYYY but flag ambiguity transparently!
            try:
                iso = datetime(y, p2, p1).strftime("%Y-%m-%d")
                note = (
                    f"Date '{raw}' is ambiguous (could be DD/MM/YYYY or MM/DD/YYYY). "
                    f"Interpreted as DD/MM/YYYY ({iso}); please verify."
                )
                return iso, True, note
            except ValueError:
                return None, False, f"Invalid calendar date '{raw}'."
        return None, False, f"Invalid calendar date '{raw}'."

    return None, False, f"Unrecognized date format '{raw}'."


def _detect_currency(text: str) -> tuple[str | None, str]:
    """Detect currency code from invoice text without guessing if absent."""
    counts: dict[str, int] = {}
    for pattern, code in CURRENCY_PATTERNS:
        matches = pattern.findall(text)
        if matches:
            counts[code] = counts.get(code, 0) + len(matches)
    if not counts:
        return None, "missing"
    # Choose the most frequently appearing currency token
    best = max(counts.items(), key=lambda item: item[1])[0]
    confidence = "high" if len(counts) == 1 else "medium"
    return best, confidence


def _clean_lines(raw_text: str) -> list[str]:
    """Normalize whitespace in each line while keeping line boundaries."""
    cleaned: list[str] = []
    for line in raw_text.splitlines():
        norm = re.sub(r"[ \t]+", " ", line).strip()
        if norm:
            cleaned.append(norm)
    return cleaned


def _extract_labeled_value(lines: list[str], patterns: list[re.Pattern[str]]) -> tuple[str | None, int | None]:
    """Find the first matching regex capture across lines."""
    for idx, line in enumerate(lines):
        for pat in patterns:
            m = pat.search(line)
            if m:
                val = m.group(1).strip(" :#-–—|\t")
                if val:
                    return val, idx
    return None, None


def _extract_invoice_number(lines: list[str]) -> tuple[str | None, str]:
    patterns = [
        re.compile(
            r"(?i)\b(?:tax\s+)?(?:inv(?:oice)?|lnv(?:oice)?)\s*(?:no\.?|number|num|#|:|ref(?:erence)?)\s*[:#\-]?\s*([A-Z0-9][A-Z0-9\-/_]{1,35})\b"
        ),
        re.compile(
            r"(?i)\b(?:inv|bill)\s*#\s*([A-Z0-9][A-Z0-9\-/_]{1,35})\b"
        ),
        re.compile(
            r"(?i)\bref(?:erence)?\s*(?:no\.?|#)?\s*[:#\-]\s*(INV[A-Z0-9\-/_]{1,30})\b"
        ),
    ]
    bad_tokens = {
        "DATE", "DUE", "TO", "FROM", "NO", "NUMBER", "TOTAL", "AMOUNT",
        "DETAILS", "SUMMARY", "PAGE", "PAYMENT", "PAYABLE", "VAT", "TAX",
    }
    for line in lines:
        for pat in patterns:
            m = pat.search(line)
            if m:
                candidate = m.group(1).strip(".,;: ")
                if candidate.upper() in bad_tokens:
                    continue
                if len(candidate) >= 2:
                    conf = "high" if re.search(r"\d", candidate) else "low"
                    return candidate, conf

    # Secondary check for standalone invoice label on one line, value on next
    for idx, line in enumerate(lines[:-1]):
        if re.fullmatch(r"(?i)(?:invoice|inv)\s*(?:no\.?|number|#)\s*:?", line):
            nxt = lines[idx + 1].strip()
            m = re.match(r"^([A-Z0-9][A-Z0-9\-/_]{1,35})\b", nxt)
            if m and m.group(1).upper() not in bad_tokens:
                return m.group(1), "medium"

    return None, "missing"


def _extract_po_number(lines: list[str]) -> tuple[str | None, str]:
    patterns = [
        re.compile(
            r"(?i)\b(?:purchase\s+order|p\.?\s*o\.?)\s*(?:no\.?|number|num|#|ref(?:erence)?)?\s*[:#\-]\s*([A-Z0-9][A-Z0-9\-/_]{1,35})\b"
        ),
        re.compile(
            r"(?i)\border\s*(?:no\.?|number|#)\s*[:#\-]\s*([A-Z0-9][A-Z0-9\-/_]{1,35})\b"
        ),
    ]
    bad_tokens = {"DATE", "TO", "NONE", "N/A", "NA", "DETAILS", "REQUIRED", "OPTIONAL"}
    for line in lines:
        for pat in patterns:
            m = pat.search(line)
            if m:
                val = m.group(1).strip(".,;: ")
                if val.upper() not in bad_tokens and len(val) >= 2:
                    return val, "high" if re.search(r"\d", val) else "medium"
    return None, "missing"


_DATE_VALUE_REGEX = (
    r"("
    r"\d{4}[-/.]\d{1,2}[-/.]\d{1,2}"
    r"|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}"
    r"|\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]{3,9},?\s+\d{4}"
    r"|[A-Za-z]{3,9}\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}"
    r"|\d{1,2}[-/][A-Za-z]{3,9}[-/]\d{2,4}"
    r")"
)


def _extract_dates(lines: list[str]) -> tuple[str | None, str | None, str, str, list[str], dict[str, str]]:
    """Extract invoice_date and due_date along with confidence and notes."""
    notes: list[str] = []
    raw_dates: dict[str, str] = {}

    inv_date_patterns = [
        re.compile(rf"(?i)\b(?:invoice|inv|bill|issue|issued|tax\s+point)\s*date\s*[:#\-]?\s*{_DATE_VALUE_REGEX}"),
        re.compile(rf"(?i)\bdated?\s*[:#\-]\s*{_DATE_VALUE_REGEX}"),
    ]
    due_date_patterns = [
        re.compile(rf"(?i)\b(?:due\s*date|payment\s*due|pay\s*by|payable\s*by|date\s*due|due)\s*[:#\-]?\s*{_DATE_VALUE_REGEX}"),
    ]

    invoice_date: str | None = None
    due_date: str | None = None
    inv_conf = "missing"
    due_conf = "missing"

    # Extract due date first so "Payment Due Date" doesn't collide with generic "Date:"
    for line in lines:
        if not due_date:
            for pat in due_date_patterns:
                m = pat.search(line)
                if m:
                    raw_val = m.group(1).strip()
                    raw_dates["due_date"] = raw_val
                    iso, ambig, note = parse_date_string(raw_val)
                    due_date = iso
                    due_conf = "medium" if ambig else ("high" if iso else "low")
                    if note:
                        notes.append(f"Due date: {note}")
                    break

    for line in lines:
        if re.search(r"(?i)\b(?:due\s*date|payment\s*due|pay\s*by|date\s*due)\b", line):
            # Only look for invoice date on a "due date" line if it explicitly says "invoice date"
            if not re.search(r"(?i)\b(?:invoice|inv|issue)\s*date\b", line):
                continue
        if not invoice_date:
            for pat in inv_date_patterns:
                m = pat.search(line)
                if m:
                    raw_val = m.group(1).strip()
                    raw_dates["invoice_date"] = raw_val
                    iso, ambig, note = parse_date_string(raw_val)
                    invoice_date = iso
                    inv_conf = "medium" if ambig else ("high" if iso else "low")
                    if note:
                        notes.append(f"Invoice date: {note}")
                    break

    # Fallback: check for a raw unlabeled "Invoice Date: <bad string>" so we don't hide invalid formats
    if not invoice_date and "invoice_date" not in raw_dates:
        for line in lines:
            m = re.search(r"(?i)\b(?:invoice|inv)\s*date\s*[:\-]\s*([^\s|]+(?:\s+[^\s|]+){0,2})", line)
            if m:
                bad_raw = m.group(1).strip()
                raw_dates["invoice_date"] = bad_raw
                iso, ambig, note = parse_date_string(bad_raw)
                if iso:
                    invoice_date = iso
                    inv_conf = "medium" if ambig else "high"
                else:
                    inv_conf = "low"
                if note:
                    notes.append(f"Invoice date: {note}")
                break

    if not due_date and "due_date" not in raw_dates:
        for line in lines:
            m = re.search(r"(?i)\b(?:due\s*date|payment\s*due)\s*[:\-]\s*([^\s|]+(?:\s+[^\s|]+){0,2})", line)
            if m:
                bad_raw = m.group(1).strip()
                raw_dates["due_date"] = bad_raw
                iso, ambig, note = parse_date_string(bad_raw)
                if iso:
                    due_date = iso
                    due_conf = "medium" if ambig else "high"
                else:
                    due_conf = "low"
                if note:
                    notes.append(f"Due date: {note}")
                break

    return invoice_date, due_date, inv_conf, due_conf, notes, raw_dates


def _extract_vendor_and_address(lines: list[str]) -> tuple[str | None, str | None, str, str]:
    """Extract vendor name and optional vendor address from header lines."""
    vendor_name: str | None = None
    vendor_address: str | None = None
    vendor_conf = "missing"
    addr_conf = "missing"

    # 1. Explicit label ("Vendor:", "Supplier:", "From:", "Bill From:")
    label_patterns = [
        re.compile(r"(?i)^(?:vendor|supplier|seller|billed\s*from|bill\s*from|from)\s*[:\-]\s*(.+)$"),
    ]
    label_idx: int | None = None
    for idx, line in enumerate(lines[:20]):
        for pat in label_patterns:
            m = pat.match(line)
            if m:
                candidate = m.group(1).strip()
                if len(candidate) >= 2 and not candidate.lower().startswith(("http", "www")):
                    vendor_name = candidate
                    vendor_conf = "high"
                    label_idx = idx
                    break
        if vendor_name:
            break

    # 2. Heuristic: top header line of the invoice (skip "INVOICE" banners, dates, emails)
    if not vendor_name:
        for idx, line in enumerate(lines[:10]):
            # Clean decorative wrappers and trailing right-column document titles
            cleaned_line = re.sub(
                r"(?i)\s+(?:tax\s+invoice|invoice|duplicate\s+copy|original\s+copy|customer\s+copy|copy|credit\s+note|receipt)\s*$",
                "",
                line,
            ).strip()
            cleaned_line = cleaned_line.strip("*=#~| ")
            cleaned_line = re.sub(r"\s+", " ", cleaned_line).strip()
            low_clean = cleaned_line.lower()
            if not cleaned_line or len(cleaned_line) < 3:
                continue
            if any(low_clean.startswith(prefix) for prefix in NON_VENDOR_PREFIXES):
                continue
            if re.search(r"(?i)^(tel|phone|fax|email|web|www|vat\s*(?:no|reg)|reg\s*no|abn|ein|gstin)\b", cleaned_line):
                continue
            if "@" in cleaned_line and len(cleaned_line.split()) <= 2:
                continue
            # Avoid picking pure numbers or invoice numbers as vendor name
            if re.fullmatch(r"[\d\s\-/:#.,£$€]+", cleaned_line):
                continue
            # Avoid picking lines that look like street addresses first if next line is better
            if re.match(r"^\d+\s+\w+", cleaned_line) and not re.search(
                r"(?i)\b(ltd|limited|inc|llc|plc|corp|group|services|solutions|engineering|construction|supplies|council|tech|digital|consulting)\b",
                cleaned_line,
            ):
                continue
            vendor_name = cleaned_line
            # Higher confidence if it carries a company legal indicator
            if re.search(
                r"(?i)\b(ltd|limited|inc\.?|llc|plc|corp\.?|corporation|co\.?|llp|group|services|solutions|supplies|engineering|construction|consulting|technologies|systems)\b",
                vendor_name,
            ):
                vendor_conf = "high"
            else:
                vendor_conf = "medium"
            label_idx = idx
            break

    # Extract vendor address from the 1–4 lines immediately following the vendor name
    if vendor_name and label_idx is not None:
        addr_lines: list[str] = []
        stop_start_pattern = re.compile(
            r"(?i)^(?:bill\s*to|billed\s*to|invoice\s*to|ship\s*to|deliver\s*to|"
            r"invoice\s*(?:no|number|#|date)|inv\s*(?:no|#)|issue\s*date|due\s*date|pay\s*by|"
            r"purchase\s*order|p\.?o\.?\s*(?:no|#|:)|description|subtotal|qty|quantity|item|"
            r"items\s+done|tax\s*invoice|accounts\s*payable|hey\s|hi\s|dear\s|hello\s)\b"
        )
        right_col_split = re.compile(
            r"(?i)\s+(?:invoice\s*(?:no\.?|number|#|date)|inv\s*(?:no\.?|#|date)|issue\s*date|due\s*date|pay\s*by|po\s*(?:no\.?|number|#)|purchase\s*order)\b"
        )
        contact_pattern = re.compile(
            r"(?i)^(?:tel|phone|fax|email|e-mail|web|website|www\.|vat\s*(?:no|reg|id)|"
            r"company\s*reg|reg\s*no|ein|abn|tax\s*id|accounts\s+receivable)\b"
        )
        for nxt in lines[label_idx + 1 : label_idx + 6]:
            # First strip right-column invoice metadata merged on same horizontal baseline
            trimmed = right_col_split.split(nxt)[0].strip(" |,")
            if not trimmed or stop_start_pattern.search(trimmed):
                break
            if contact_pattern.search(trimmed):
                continue
            if "@" in trimmed and " " not in trimmed:
                continue
            if len(trimmed) >= 3:
                addr_lines.append(trimmed)
            if len(addr_lines) >= 3:
                break

        if addr_lines:
            joined = ", ".join(addr_lines)
            if re.search(
                r"\d|[A-Z]{1,2}\d{1,2}\s*\d[A-Z]{2}|\b(road|rd|street|st|avenue|ave|lane|drive|dr|park|court|way|house|floor|suite|london|manchester|birmingham|leeds|bristol|city|industrial|estate|kingdom)\b",
                joined,
                re.IGNORECASE,
            ):
                vendor_address = joined
                addr_conf = "high" if re.search(r"\d", joined) else "medium"

    return vendor_name, vendor_address, vendor_conf, addr_conf


_MONEY_TOKEN = r"[-+]?(?:£|\$|€|₹|\bGBP\b|\bUSD\b|\bEUR\b|\bINR\b|\bAUD\b|\bCAD\b)?\s*\d{1,3}(?:[.,]\d{3})*(?:[.,]\d{2})|[-+]?(?:£|\$|€|₹|\bGBP\b|\bUSD\b|\bEUR\b|\bINR\b|\bAUD\b|\bCAD\b)?\s*\d+(?:[.,]\d{2})"


def _extract_totals(lines: list[str]) -> dict[str, Any]:
    """Extract subtotal, tax amount, tax rate, and grand total from summary lines."""
    subtotal: float | None = None
    tax: float | None = None
    tax_rate: float | None = None
    total: float | None = None

    subtotal_conf = "missing"
    tax_conf = "missing"
    total_conf = "missing"

    money_at_end = re.compile(rf"({_MONEY_TOKEN})\s*$", re.IGNORECASE)

    # Scan bottom-up because invoice totals live at the bottom (avoids matching header prose)
    for line in reversed(lines):
        low = line.lower()

        # Skip pure bank account / sort code / phone lines
        if re.search(r"(?i)\b(sort\s*code|account\s*(?:no|number)|iban|swift|bic|routing|phone|tel)\b", line):
            continue

        # Grand total (explicitly exclude "subtotal" / "sub-total" / "sub total")
        if total is None and re.search(
            r"(?i)\b(?:grand\s*total|total\s*(?:due|payable|amount|inc\.?\s*(?:vat|tax)|including\s*(?:vat|tax))|amount\s*due|balance\s*due|total\s*to\s*pay|invoice\s*total)\b",
            line,
        ):
            m = money_at_end.search(line)
            if m:
                val = parse_money(m.group(1))
                if val is not None:
                    total = val
                    total_conf = "high"
                    continue

        # Generic "TOTAL:" (not subtotal / net total / tax total)
        if total is None and re.search(r"(?i)(?<!sub[- ])(?<!sub)(?<!net\s)(?<!vat\s)(?<!tax\s)\b(?:total|t0tal)\s*[:\-]?\s*", line):
            if not re.search(r"(?i)\b(?:sub[- ]?total|net\s+total|vat\s+total|tax\s+total|total\s+(?:vat|tax|items|qty|hours|discount|before|excl))\b", line):
                m = money_at_end.search(line)
                if m:
                    val = parse_money(m.group(1))
                    if val is not None:
                        total = val
                        total_conf = "high" if re.search(r"(?i)\btotal\b", line) else "medium"
                        continue

        # Subtotal / Net Total
        if subtotal is None and re.search(
            r"(?i)\b(?:sub[- ]?total|net\s*(?:total|amount)?|total\s*excl\.?\s*(?:vat|tax)|before\s*tax|amount\s*before\s*(?:vat|tax))\b",
            line,
        ):
            m = money_at_end.search(line)
            if m:
                val = parse_money(m.group(1))
                if val is not None:
                    subtotal = val
                    subtotal_conf = "high"
                    continue

        # Tax / VAT / GST
        if tax is None and re.search(r"(?i)\b(?:vat|sales\s*tax|gst|tax\s*(?:amount|total)?)\b", line):
            # Avoid matching header lines like "VAT Reg No: GB123456789" or "Tax Invoice"
            if re.search(r"(?i)\b(?:vat\s*(?:reg|no|number|id)|tax\s*(?:invoice|id|number|no|point|exempt))\b", line):
                continue
            rate_match = re.search(r"(\d{1,2}(?:\.\d{1,2})?)\s*%", line)
            m = money_at_end.search(line)
            if m:
                val = parse_money(m.group(1))
                if val is not None:
                    tax = val
                    tax_conf = "high"
                    if rate_match:
                        try:
                            tax_rate = float(rate_match.group(1))
                        except ValueError:
                            tax_rate = None
                    continue

    # Secondary check: "Total" line where amount sits immediately after the label (not necessarily at EOL)
    if total is None:
        for line in reversed(lines):
            if re.search(r"(?i)\b(?:sub[- ]?total|net\s+total|vat|tax)\b", line):
                continue
            m = re.search(rf"(?i)\b(?:grand\s*total|amount\s*due|balance\s*due|total\s*due|total)\s*[:\-]?\s*({_MONEY_TOKEN})", line)
            if m:
                val = parse_money(m.group(1))
                if val is not None:
                    total = val
                    total_conf = "medium"
                    break

    return {
        "subtotal": subtotal,
        "tax": tax,
        "tax_rate": tax_rate,
        "total": total,
        "subtotal_confidence": subtotal_conf,
        "tax_confidence": tax_conf,
        "total_confidence": total_conf,
    }


def _extract_line_items(lines: list[str]) -> list[dict[str, Any]]:
    """Extract structured line items from invoice table rows.

    Supports common formats such as:
      - Description  Qty  UnitPrice  Amount
      - Description  Qty x UnitPrice  Amount
      - Description  Amount (when qty/unit price are omitted)
    """
    items: list[dict[str, Any]] = []

    header_re = re.compile(
        r"(?i)\b(?:description|item|service|particulars)\b.*\b(?:qty|quantity|hrs|hours|unit|rate|price|amount|total|cost)\b"
    )
    stop_re = re.compile(
        r"(?i)^\s*(?:sub[- ]?total|net\s*(?:total|amount)|total\s*(?:due|payable|inc|excl|before|amount)?|"
        r"grand\s*total|amount\s*due|balance\s*due|vat\b|sales\s*tax|gst\b|tax\b|discount\b|"
        r"bank\s*details|payment\s*(?:details|terms|method|instructions)|remittance|notes?:|terms\s*(?:and|&)|thank\s*you)\b"
    )

    in_table = False
    header_found = False

    # Pattern A: "<description> <qty> <unit_price> <amount>"
    pat_full = re.compile(
        r"^(?P<desc>.+?)\s+"
        r"(?P<qty>\d+(?:\.\d{1,3})?)\s*(?:x|X|×|hrs?|units?|days?|ea\.?)?\s+"
        r"(?:[£$€₹]|GBP|USD|EUR|INR|AUD|CAD)?\s*(?P<price>\d{1,3}(?:[.,]\d{3})*(?:[.,]\d{2})|\d+(?:\.\d{1,4})?)\s+"
        r"(?:[£$€₹]|GBP|USD|EUR|INR|AUD|CAD)?\s*(?P<amt>-?\d{1,3}(?:[.,]\d{3})*(?:[.,]\d{2})|-?\d+(?:\.\d{2})?)\s*$"
    )
    # Pattern B: "<description> <amount>" (currency symbol or decimal .XX required)
    pat_simple = re.compile(
        r"^(?P<desc>[A-Za-z][A-Za-z0-9\s\-/,()&.'#+]{2,90}?)\s+"
        r"(?:[£$€₹]|GBP|USD|EUR|INR|AUD|CAD)\s*(?P<amt>-?\d{1,3}(?:[.,]\d{3})*(?:[.,]\d{2})|-?\d+(?:\.\d{2})?)\s*$"
    )
    pat_simple_dec = re.compile(
        r"^(?P<desc>[A-Za-z][A-Za-z0-9\s\-/,()&.'#+]{2,90}?)\s+"
        r"(?P<amt>-?\d{1,3}(?:,\d{3})*\.\d{2})\s*$"
    )
    # Pattern C: "<qty> x <description> @ <price> = <amount>" (messy text format)
    pat_messy = re.compile(
        r"^(?P<qty>\d+(?:\.\d{1,3})?)\s*[xX×]\s*(?P<desc>.+?)\s*[@=]\s*"
        r"(?:[£$€₹]|GBP|USD|EUR|INR|AUD|CAD)?\s*(?P<price>\d+(?:[.,]\d{1,2})?)\s*(?:=|->|total|:)?\s*"
        r"(?:[£$€₹]|GBP|USD|EUR|INR|AUD|CAD)?\s*(?P<amt>\d+(?:[.,]\d{2})?)\s*$"
    )

    skip_metadata_re = re.compile(
        r"(?i)\b(?:invoice\s*(?:no|#|date)|inv\s*(?:no|#)|due\s*date|p\.?o\.?\s*(?:no|#|:)|"
        r"purchase\s*order|sort\s*code|account\s*(?:no|number)|iban|swift|vat\s*(?:reg|no)|"
        r"tel:|phone:|fax:|email:|www\.|page\s+\d)\b"
    )

    for line in lines:
        if header_re.search(line):
            in_table = True
            header_found = True
            continue

        if in_table and stop_re.search(line):
            break

        if skip_metadata_re.search(line):
            continue

        # Even if no clean header row was found (messy invoice), look for obvious line-item patterns
        if not in_table and stop_re.search(line):
            continue

        m = pat_messy.match(line)
        if m:
            desc = m.group("desc").strip(" -:")
            qty = _safe_float(m.group("qty"))
            price = parse_money(m.group("price"))
            amt = parse_money(m.group("amt"))
            if desc and amt is not None:
                items.append(
                    {
                        "description": desc,
                        "quantity": qty,
                        "unit_price": price,
                        "amount": amt,
                        "raw_line": line,
                    }
                )
            continue

        m = pat_full.match(line)
        if m:
            desc = m.group("desc").strip(" -|:")
            # Filter out lines that are just dates/addresses matching numbers
            if desc and re.search(r"[A-Za-z]", desc) and not re.search(r"(?i)^(sub[- ]?total|total|vat|tax|due|invoice)\b", desc):
                qty = _safe_float(m.group("qty"))
                price = parse_money(m.group("price"))
                amt = parse_money(m.group("amt"))
                if amt is not None and (header_found or ("." in m.group("price") or "," in m.group("price") or any(s in line for s in ("£", "$", "€", "₹")))):
                    items.append(
                        {
                            "description": desc,
                            "quantity": qty,
                            "unit_price": price,
                            "amount": amt,
                            "raw_line": line,
                        }
                    )
                    continue

        if in_table:
            m = pat_simple.match(line) or pat_simple_dec.match(line)
            if m:
                desc = m.group("desc").strip(" -|:")
                amt = parse_money(m.group("amt"))
                if desc and amt is not None and not stop_re.search(desc):
                    items.append(
                        {
                            "description": desc,
                            "quantity": 1.0,
                            "unit_price": None,
                            "amount": amt,
                            "raw_line": line,
                        }
                    )

    return items


def _safe_float(val: str | None) -> float | None:
    if val is None:
        return None
    try:
        return round(float(str(val).replace(",", "").strip()), 4)
    except ValueError:
        return None


def parse_invoice_text(
    raw_text: str,
    extraction_method: str = "pdf_text",
    ocr_confidence: float | None = None,
    low_conf_threshold: float = 70.0,
) -> dict[str, Any]:
    """Parse raw extracted invoice text into structured fields + metadata.

    Never fabricates missing values; marks missing or uncertain fields clearly.
    """
    notes: list[str] = []
    if not raw_text or not raw_text.strip():
        return {
            "vendor_name": None,
            "vendor_address": None,
            "invoice_number": None,
            "invoice_date": None,
            "due_date": None,
            "po_number": None,
            "currency": None,
            "line_items": [],
            "subtotal": None,
            "tax": None,
            "tax_rate": None,
            "total": None,
            "raw_dates": {},
            "field_confidence": {
                "vendor_name": "missing",
                "vendor_address": "missing",
                "invoice_number": "missing",
                "invoice_date": "missing",
                "due_date": "missing",
                "po_number": "missing",
                "currency": "missing",
                "line_items": "missing",
                "subtotal": "missing",
                "tax": "missing",
                "total": "missing",
            },
            "extraction_notes": [
                "No readable text could be extracted from this document. "
                "Please enter the invoice fields manually and click Revalidate."
            ],
        }

    lines = _clean_lines(raw_text)

    currency, currency_conf = _detect_currency(raw_text)
    vendor_name, vendor_address, vendor_conf, addr_conf = _extract_vendor_and_address(lines)
    invoice_number, inv_num_conf = _extract_invoice_number(lines)
    po_number, po_conf = _extract_po_number(lines)
    invoice_date, due_date, inv_date_conf, due_date_conf, date_notes, raw_dates = _extract_dates(lines)
    totals = _extract_totals(lines)
    line_items = _extract_line_items(lines)

    notes.extend(date_notes)

    if not vendor_name:
        notes.append("Vendor name could not be reliably identified.")
    if not invoice_number:
        notes.append("Invoice number was not found in the document text.")
    if not invoice_date and "invoice_date" not in raw_dates:
        notes.append("Invoice date was not found in the document text.")
    if not due_date and "due_date" not in raw_dates:
        notes.append("Due date was not found on the invoice.")
    if not currency:
        notes.append("Currency symbol/code was not detected; verify the currency manually.")
    if totals["total"] is None:
        notes.append("Grand total could not be extracted.")
    if not line_items:
        notes.append("Individual line items could not be parsed automatically.")

    line_conf = "high" if line_items and all(
        i.get("quantity") is not None and i.get("unit_price") is not None and i.get("amount") is not None
        for i in line_items
    ) else ("medium" if line_items else "missing")

    field_confidence = {
        "vendor_name": vendor_conf,
        "vendor_address": addr_conf,
        "invoice_number": inv_num_conf,
        "invoice_date": inv_date_conf,
        "due_date": due_date_conf,
        "po_number": po_conf,
        "currency": currency_conf,
        "line_items": line_conf,
        "subtotal": totals["subtotal_confidence"],
        "tax": totals["tax_confidence"],
        "total": totals["total_confidence"],
    }

    # Downgrade confidence labels when OCR quality is low
    if extraction_method.startswith("ocr") and ocr_confidence is not None and ocr_confidence < low_conf_threshold:
        for k, v in list(field_confidence.items()):
            if v == "high":
                field_confidence[k] = "medium"
        notes.append(
            f"Extraction used OCR with low average confidence ({ocr_confidence:.1f}%); "
            "all extracted fields have been downgraded for human verification."
        )

    return {
        "vendor_name": vendor_name,
        "vendor_address": vendor_address,
        "invoice_number": invoice_number,
        "invoice_date": invoice_date,
        "due_date": due_date,
        "po_number": po_number,
        "currency": currency,
        "line_items": line_items,
        "subtotal": totals["subtotal"],
        "tax": totals["tax"],
        "tax_rate": totals["tax_rate"],
        "total": totals["total"],
        "raw_dates": raw_dates,
        "field_confidence": field_confidence,
        "extraction_notes": notes,
    }
