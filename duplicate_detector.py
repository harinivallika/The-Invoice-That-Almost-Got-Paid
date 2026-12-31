"""Duplicate and near-duplicate invoice detection module.

Compares an incoming invoice against historical invoice records stored in SQLite.
Never automatically rejects an invoice; returns detailed matching records so a
human accounts clerk can review and decide.
"""

from __future__ import annotations

import re
from datetime import datetime
from difflib import SequenceMatcher
from typing import Any

# Common company legal suffixes stripped when normalizing vendor names
LEGAL_SUFFIXES = {
    "ltd",
    "limited",
    "inc",
    "incorporated",
    "llc",
    "plc",
    "corp",
    "corporation",
    "co",
    "company",
    "llp",
    "lp",
    "group",
    "holdings",
    "the",
}


def normalize_vendor_name(name: str | None) -> str:
    """Normalize vendor name for resilient duplicate matching."""
    if not name:
        return ""
    text = str(name).lower()
    text = text.replace("&", " and ")
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    tokens = [tok for tok in text.split() if tok not in LEGAL_SUFFIXES]
    # If every token happened to be in LEGAL_SUFFIXES, keep original cleaned tokens
    if not tokens:
        tokens = text.split()
    return " ".join(tokens)


def normalize_invoice_number(inv_num: str | None) -> str:
    """Normalize invoice number by removing separators and casing differences."""
    if not inv_num:
        return ""
    text = str(inv_num).upper().strip()
    text = re.sub(r"^(?:INV|NO|#)[:\s\-]*", lambda m: "INV" if "INV" in m.group(0) else "", text)
    return re.sub(r"[^A-Z0-9]", "", text)


def _vendor_similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


def _invoice_num_similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    # Treat common OCR lookalikes (O vs 0, I/l vs 1) as similar when comparing
    def fold_ocr(s: str) -> str:
        return s.replace("O", "0").replace("I", "1").replace("L", "1")

    raw_ratio = SequenceMatcher(None, a, b).ratio()
    folded_ratio = SequenceMatcher(None, fold_ocr(a), fold_ocr(b)).ratio()
    return max(raw_ratio, folded_ratio)


def _days_between(date_a: str | None, date_b: str | None) -> int | None:
    if not date_a or not date_b:
        return None
    try:
        da = datetime.strptime(str(date_a)[:10], "%Y-%m-%d").date()
        db = datetime.strptime(str(date_b)[:10], "%Y-%m-%d").date()
        return abs((da - db).days)
    except ValueError:
        return None


def _amounts_match(amt_a: float | None, amt_b: float | None, tolerance: float = 0.02) -> bool:
    if amt_a is None or amt_b is None:
        return False
    return abs(float(amt_a) - float(amt_b)) <= tolerance


def detect_duplicates(
    invoice: dict[str, Any],
    existing_invoices: list[dict[str, Any]],
    math_tolerance: float = 0.02,
    similarity_threshold: float = 0.78,
    date_window_days: int = 7,
) -> list[dict[str, Any]]:
    """Find confirmed and possible duplicate invoices among historical records.

    Args:
        invoice: Dictionary with current invoice fields (plus optional ``id`` and ``file_hash``).
        existing_invoices: Historical rows fetched from SQLite.
        math_tolerance: Currency tolerance for matching invoice totals.
        similarity_threshold: Similarity ratio (0-1) for near-duplicate invoice numbers.
        date_window_days: Window in days for matching close invoice dates.

    Returns:
        List of match dicts sorted by severity (confirmed duplicates first).
    """
    current_id = invoice.get("id")
    cur_hash = invoice.get("file_hash") or ""
    cur_vendor_norm = normalize_vendor_name(invoice.get("vendor_name"))
    cur_inv_norm = normalize_invoice_number(invoice.get("invoice_number"))
    cur_date = invoice.get("invoice_date")
    cur_total = invoice.get("total")

    matches: list[dict[str, Any]] = []

    for row in existing_invoices:
        if current_id is not None and row.get("id") == current_id:
            continue

        row_hash = row.get("file_hash") or ""
        row_vendor_norm = normalize_vendor_name(row.get("vendor_name"))
        row_inv_norm = normalize_invoice_number(row.get("invoice_number"))
        row_date = row.get("invoice_date")
        row_total = row.get("total")

        vendor_sim = _vendor_similarity(cur_vendor_norm, row_vendor_norm)
        inv_sim = _invoice_num_similarity(cur_inv_norm, row_inv_norm)
        amount_same = _amounts_match(cur_total, row_total, tolerance=math_tolerance)
        day_diff = _days_between(cur_date, row_date)
        date_close = day_diff is not None and day_diff <= date_window_days
        same_file = bool(cur_hash and row_hash and cur_hash == row_hash)

        match_type: str | None = None
        severity: str = "info"
        score: float = 0.0
        reasons: list[str] = []

        # Tier 1: Exact duplicate (same normalized vendor + invoice number)
        if cur_vendor_norm and cur_inv_norm and vendor_sim >= 0.92 and inv_sim == 1.0:
            match_type = "exact_duplicate"
            severity = "critical"
            score = 1.0
            reasons.append("Exact match on normalized vendor name and invoice number.")
            if amount_same:
                reasons.append("Total amount also matches exactly.")
            if date_close:
                reasons.append(f"Invoice dates are {day_diff} day(s) apart.")
            if same_file:
                reasons.append("Uploaded file content (SHA-256 hash) is identical.")

        # Tier 1b: Identical file uploaded again even if text wasn't parsed (e.g., scanned)
        elif same_file:
            match_type = "identical_file"
            severity = "critical"
            score = 0.98
            reasons.append(
                "Uploaded file is byte-for-byte identical (matching SHA-256 hash) to a previously stored invoice."
            )

        # Tier 2: Near-duplicate invoice number with same/very similar vendor
        elif (
            cur_vendor_norm
            and cur_inv_norm
            and row_inv_norm
            and vendor_sim >= 0.85
            and inv_sim >= similarity_threshold
            and (amount_same or date_close or inv_sim >= 0.88)
        ):
            match_type = "near_duplicate"
            severity = "warning"
            score = round(0.5 * vendor_sim + 0.5 * inv_sim, 2)
            reasons.append(
                f"Same/similar vendor ({int(vendor_sim * 100)}%) and very similar invoice number "
                f"'{row.get('invoice_number')}' vs '{invoice.get('invoice_number')}' ({int(inv_sim * 100)}%)."
            )
            if amount_same:
                reasons.append("Total amount matches within rounding tolerance.")
            if date_close:
                reasons.append(f"Invoice dates are only {day_diff} day(s) apart.")

        # Tier 3: Different invoice number, but same vendor + same amount + close date
        elif (
            cur_vendor_norm
            and vendor_sim >= 0.85
            and amount_same
            and date_close
        ):
            match_type = "similar_details"
            severity = "warning"
            score = round(0.75 + (0.15 if day_diff == 0 else 0.05), 2)
            reasons.append(
                f"Same vendor ({int(vendor_sim * 100)}%), matching total amount, and invoice date "
                f"within {day_diff} day(s) despite a different invoice number."
            )

        # Tier 4: Same distinctive invoice number under a different vendor name
        elif (
            cur_inv_norm
            and row_inv_norm
            and len(cur_inv_norm) >= 5
            and inv_sim == 1.0
            and amount_same
        ):
            match_type = "same_number_diff_vendor"
            severity = "warning"
            score = 0.72
            reasons.append(
                "Identical invoice number and matching total amount found under a different vendor name. "
                "Verify whether this is an OCR vendor typo or a suspicious re-submission."
            )

        if match_type:
            matches.append(
                {
                    "id": row.get("id"),
                    "invoice_number": row.get("invoice_number") or "Unknown",
                    "vendor_name": row.get("vendor_name") or "Unknown",
                    "invoice_date": row.get("invoice_date") or "Unknown",
                    "total": row.get("total"),
                    "currency": row.get("currency") or "",
                    "risk_status": row.get("risk_status") or "",
                    "review_status": row.get("review_status") or "Pending Review",
                    "created_at": row.get("created_at") or "",
                    "match_type": match_type,
                    "severity": severity,
                    "match_score": score,
                    "reason": " ".join(reasons),
                }
            )

    severity_rank = {"critical": 0, "warning": 1, "info": 2}
    matches.sort(key=lambda m: (severity_rank.get(m["severity"], 3), -m["match_score"]))
    return matches
