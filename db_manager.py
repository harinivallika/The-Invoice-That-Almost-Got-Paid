"""SQLite database manager with parameterized queries and audit logging.

Maintains two tables:
  - ``invoices``: Extracted fields, validation results, duplicate matches, risk status,
    and human review state.
  - ``audit_log``: Immutable event trail of uploads, edits (with before/after diffs),
    revalidations, and human approval/rejection decisions.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Generator


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _safe_json_loads(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return default


class DatabaseManager:
    """Thread-safe per-call SQLite manager for invoice records and audit logs."""

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_db()

    @contextmanager
    def _connect(self) -> Generator[sqlite3.Connection, None, None]:
        conn = sqlite3.connect(str(self.db_path), timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_db(self) -> None:
        """Create database tables and indexes if they do not exist."""
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS invoices (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    original_filename TEXT NOT NULL,
                    stored_filename TEXT NOT NULL,
                    file_type TEXT NOT NULL,
                    file_size INTEGER NOT NULL DEFAULT 0,
                    file_hash TEXT,
                    page_count INTEGER NOT NULL DEFAULT 1,
                    extraction_method TEXT NOT NULL,
                    ocr_confidence REAL,

                    vendor_name TEXT,
                    vendor_address TEXT,
                    invoice_number TEXT,
                    invoice_date TEXT,
                    due_date TEXT,
                    po_number TEXT,
                    currency TEXT,
                    subtotal REAL,
                    tax REAL,
                    tax_rate REAL,
                    total REAL,

                    line_items_json TEXT NOT NULL DEFAULT '[]',
                    field_confidence_json TEXT NOT NULL DEFAULT '{}',
                    extraction_notes_json TEXT NOT NULL DEFAULT '[]',
                    raw_dates_json TEXT NOT NULL DEFAULT '{}',
                    raw_text TEXT,

                    validation_results_json TEXT NOT NULL DEFAULT '{}',
                    duplicate_matches_json TEXT NOT NULL DEFAULT '[]',
                    risk_status TEXT NOT NULL DEFAULT 'YELLOW',
                    risk_label TEXT NOT NULL DEFAULT 'NEEDS HUMAN REVIEW',
                    risk_score INTEGER NOT NULL DEFAULT 0,
                    risk_reasons_json TEXT NOT NULL DEFAULT '[]',
                    risk_recommendation TEXT,

                    has_duplicate INTEGER NOT NULL DEFAULT 0,
                    has_near_duplicate INTEGER NOT NULL DEFAULT 0,
                    has_financial_mismatch INTEGER NOT NULL DEFAULT 0,
                    has_missing_info INTEGER NOT NULL DEFAULT 0,
                    is_suspicious INTEGER NOT NULL DEFAULT 0,

                    review_status TEXT NOT NULL DEFAULT 'Pending Review',
                    reviewer_name TEXT,
                    reviewer_notes TEXT,
                    reviewed_at TEXT,

                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    invoice_id INTEGER NOT NULL,
                    action TEXT NOT NULL,
                    actor TEXT NOT NULL DEFAULT 'System',
                    details TEXT,
                    changes_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (invoice_id) REFERENCES invoices(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_invoices_vendor ON invoices(vendor_name);
                CREATE INDEX IF NOT EXISTS idx_invoices_number ON invoices(invoice_number);
                CREATE INDEX IF NOT EXISTS idx_invoices_risk ON invoices(risk_status);
                CREATE INDEX IF NOT EXISTS idx_invoices_review ON invoices(review_status);
                CREATE INDEX IF NOT EXISTS idx_invoices_created ON invoices(created_at);
                CREATE INDEX IF NOT EXISTS idx_audit_invoice ON audit_log(invoice_id);
                """
            )

    @staticmethod
    def _deserialize_row(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        d = dict(row)
        d["line_items"] = _safe_json_loads(d.pop("line_items_json", "[]"), [])
        d["field_confidence"] = _safe_json_loads(d.pop("field_confidence_json", "{}"), {})
        d["extraction_notes"] = _safe_json_loads(d.pop("extraction_notes_json", "[]"), [])
        d["raw_dates"] = _safe_json_loads(d.pop("raw_dates_json", "{}"), {})
        d["validation_results"] = _safe_json_loads(d.pop("validation_results_json", "{}"), {})
        d["duplicate_matches"] = _safe_json_loads(d.pop("duplicate_matches_json", "[]"), [])
        d["risk_reasons"] = _safe_json_loads(d.pop("risk_reasons_json", "[]"), [])
        d["has_duplicate"] = bool(d.get("has_duplicate"))
        d["has_near_duplicate"] = bool(d.get("has_near_duplicate"))
        d["has_financial_mismatch"] = bool(d.get("has_financial_mismatch"))
        d["has_missing_info"] = bool(d.get("has_missing_info"))
        d["is_suspicious"] = bool(d.get("is_suspicious"))
        return d

    def insert_invoice(self, data: dict[str, Any]) -> int:
        """Insert a newly extracted and validated invoice record."""
        now = _utc_now()
        val_res = data.get("validation_results") or {}
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO invoices (
                    original_filename, stored_filename, file_type, file_size, file_hash,
                    page_count, extraction_method, ocr_confidence,
                    vendor_name, vendor_address, invoice_number, invoice_date, due_date,
                    po_number, currency, subtotal, tax, tax_rate, total,
                    line_items_json, field_confidence_json, extraction_notes_json,
                    raw_dates_json, raw_text,
                    validation_results_json, duplicate_matches_json,
                    risk_status, risk_label, risk_score, risk_reasons_json, risk_recommendation,
                    has_duplicate, has_near_duplicate, has_financial_mismatch,
                    has_missing_info, is_suspicious,
                    review_status, created_at, updated_at
                ) VALUES (
                    ?, ?, ?, ?, ?,
                    ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?, ?,
                    ?, ?, ?,
                    ?, ?,
                    ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?, ?,
                    ?, ?,
                    ?, ?, ?
                )
                """,
                (
                    data["original_filename"],
                    data["stored_filename"],
                    data["file_type"],
                    int(data.get("file_size", 0)),
                    data.get("file_hash"),
                    int(data.get("page_count", 1)),
                    data.get("extraction_method", "unknown"),
                    data.get("ocr_confidence"),
                    data.get("vendor_name"),
                    data.get("vendor_address"),
                    data.get("invoice_number"),
                    data.get("invoice_date"),
                    data.get("due_date"),
                    data.get("po_number"),
                    data.get("currency"),
                    data.get("subtotal"),
                    data.get("tax"),
                    data.get("tax_rate"),
                    data.get("total"),
                    json.dumps(data.get("line_items") or []),
                    json.dumps(data.get("field_confidence") or {}),
                    json.dumps(data.get("extraction_notes") or []),
                    json.dumps(data.get("raw_dates") or {}),
                    data.get("raw_text") or "",
                    json.dumps(val_res),
                    json.dumps(data.get("duplicate_matches") or []),
                    data.get("risk_status", "YELLOW"),
                    data.get("risk_label", "NEEDS HUMAN REVIEW"),
                    int(data.get("risk_score", 0)),
                    json.dumps(data.get("risk_reasons") or []),
                    data.get("risk_recommendation") or "",
                    1 if val_res.get("has_duplicate") else 0,
                    1 if val_res.get("has_near_duplicate") else 0,
                    1 if val_res.get("has_financial_mismatch") else 0,
                    1 if val_res.get("has_missing_info") else 0,
                    1 if val_res.get("is_suspicious") else 0,
                    "Pending Review",
                    now,
                    now,
                ),
            )
            invoice_id = int(cursor.lastrowid)
            conn.execute(
                """
                INSERT INTO audit_log (invoice_id, action, actor, details, changes_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    invoice_id,
                    "uploaded_and_validated",
                    data.get("actor", "Accounts Clerk"),
                    f"Uploaded '{data['original_filename']}' ({data.get('extraction_method', 'unknown')}). "
                    f"Assigned status: {data.get('risk_status', 'YELLOW')} – {data.get('risk_label', '')}.",
                    json.dumps({}),
                    now,
                ),
            )
            return invoice_id

    def get_invoice(self, invoice_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
            return self._deserialize_row(row)

    def get_duplicate_candidates(self, exclude_id: int | None = None) -> list[dict[str, Any]]:
        """Fetch lightweight invoice rows for duplicate comparison."""
        with self._connect() as conn:
            if exclude_id is not None:
                rows = conn.execute(
                    """
                    SELECT id, file_hash, vendor_name, invoice_number, invoice_date,
                           total, currency, risk_status, review_status, created_at
                    FROM invoices
                    WHERE id != ?
                    ORDER BY created_at DESC
                    """,
                    (exclude_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, file_hash, vendor_name, invoice_number, invoice_date,
                           total, currency, risk_status, review_status, created_at
                    FROM invoices
                    ORDER BY created_at DESC
                    """
                ).fetchall()
            return [dict(r) for r in rows]

    def update_invoice_and_revalidate(
        self,
        invoice_id: int,
        fields: dict[str, Any],
        validation_results: dict[str, Any],
        duplicate_matches: list[dict[str, Any]],
        risk: dict[str, Any],
        changes: dict[str, Any],
        actor: str = "Accounts Clerk",
    ) -> None:
        """Persist edited fields and refreshed validation/risk results with audit trail."""
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE invoices SET
                    vendor_name = ?,
                    vendor_address = ?,
                    invoice_number = ?,
                    invoice_date = ?,
                    due_date = ?,
                    po_number = ?,
                    currency = ?,
                    subtotal = ?,
                    tax = ?,
                    tax_rate = ?,
                    total = ?,
                    line_items_json = ?,
                    validation_results_json = ?,
                    duplicate_matches_json = ?,
                    risk_status = ?,
                    risk_label = ?,
                    risk_score = ?,
                    risk_reasons_json = ?,
                    risk_recommendation = ?,
                    has_duplicate = ?,
                    has_near_duplicate = ?,
                    has_financial_mismatch = ?,
                    has_missing_info = ?,
                    is_suspicious = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    fields.get("vendor_name"),
                    fields.get("vendor_address"),
                    fields.get("invoice_number"),
                    fields.get("invoice_date"),
                    fields.get("due_date"),
                    fields.get("po_number"),
                    fields.get("currency"),
                    fields.get("subtotal"),
                    fields.get("tax"),
                    fields.get("tax_rate"),
                    fields.get("total"),
                    json.dumps(fields.get("line_items") or []),
                    json.dumps(validation_results),
                    json.dumps(duplicate_matches),
                    risk["status"],
                    risk["label"],
                    int(risk["risk_score"]),
                    json.dumps(risk["reasons"]),
                    risk["recommendation"],
                    1 if validation_results.get("has_duplicate") else 0,
                    1 if validation_results.get("has_near_duplicate") else 0,
                    1 if validation_results.get("has_financial_mismatch") else 0,
                    1 if validation_results.get("has_missing_info") else 0,
                    1 if validation_results.get("is_suspicious") else 0,
                    now,
                    invoice_id,
                ),
            )
            detail = (
                f"Updated {len(changes)} field(s) and revalidated. "
                if changes
                else "Revalidated invoice against current rules and database. "
            )
            detail += f"New status: {risk['status']} – {risk['label']}."
            conn.execute(
                """
                INSERT INTO audit_log (invoice_id, action, actor, details, changes_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    invoice_id,
                    "edited_and_revalidated",
                    actor,
                    detail,
                    json.dumps(changes),
                    now,
                ),
            )

    def record_review_decision(
        self,
        invoice_id: int,
        review_status: str,
        reviewer_name: str,
        reviewer_notes: str,
    ) -> None:
        """Record a human clerk's review/approval/rejection decision."""
        now = _utc_now()
        with self._connect() as conn:
            prev = conn.execute(
                "SELECT review_status FROM invoices WHERE id = ?", (invoice_id,)
            ).fetchone()
            prev_status = prev["review_status"] if prev else "Pending Review"
            conn.execute(
                """
                UPDATE invoices SET
                    review_status = ?,
                    reviewer_name = ?,
                    reviewer_notes = ?,
                    reviewed_at = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (review_status, reviewer_name, reviewer_notes, now, now, invoice_id),
            )
            action_key = f"decision_{review_status.lower().replace(' ', '_')}"
            details = f"Status changed from '{prev_status}' to '{review_status}' by {reviewer_name}."
            if reviewer_notes:
                details += f" Notes: {reviewer_notes}"
            conn.execute(
                """
                INSERT INTO audit_log (invoice_id, action, actor, details, changes_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    invoice_id,
                    action_key,
                    reviewer_name,
                    details,
                    json.dumps({"review_status": {"before": prev_status, "after": review_status}}),
                    now,
                ),
            )

    def delete_invoice(self, invoice_id: int) -> str | None:
        """Delete an invoice record and return its stored_filename for cleanup."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT stored_filename FROM invoices WHERE id = ?", (invoice_id,)
            ).fetchone()
            if not row:
                return None
            stored_filename = row["stored_filename"]
            conn.execute("DELETE FROM invoices WHERE id = ?", (invoice_id,))
            return stored_filename

    def get_all_invoices(
        self,
        search: str = "",
        risk_status: str = "",
        review_status: str = "",
        flag_filter: str = "",
        sort_by: str = "newest",
    ) -> list[dict[str, Any]]:
        """Query invoice history with safe parameterized search and filters."""
        clauses: list[str] = []
        params: list[Any] = []

        if search and search.strip():
            like = f"%{search.strip()}%"
            clauses.append(
                "(COALESCE(vendor_name, '') LIKE ? OR COALESCE(invoice_number, '') LIKE ? "
                "OR COALESCE(po_number, '') LIKE ? OR original_filename LIKE ?)"
            )
            params.extend([like, like, like, like])

        if risk_status in {"GREEN", "YELLOW", "RED"}:
            clauses.append("risk_status = ?")
            params.append(risk_status)

        if review_status in {"Pending Review", "Reviewed", "Approved", "Rejected", "On Hold"}:
            clauses.append("review_status = ?")
            params.append(review_status)

        flag_map = {
            "duplicate": "(has_duplicate = 1 OR has_near_duplicate = 1)",
            "mismatch": "has_financial_mismatch = 1",
            "missing": "has_missing_info = 1",
            "suspicious": "is_suspicious = 1",
        }
        if flag_filter in flag_map:
            clauses.append(flag_map[flag_filter])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        order_map = {
            "newest": "created_at DESC, id DESC",
            "oldest": "created_at ASC, id ASC",
            "amount_desc": "COALESCE(total, -1) DESC",
            "amount_asc": "COALESCE(total, 999999999) ASC",
            "risk_desc": "risk_score DESC, created_at DESC",
            "vendor": "LOWER(COALESCE(vendor_name, 'zzz')) ASC",
            "date_desc": "COALESCE(invoice_date, '') DESC",
        }
        order_sql = order_map.get(sort_by, order_map["newest"])

        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM invoices {where_sql} ORDER BY {order_sql}", params
            ).fetchall()
            return [self._deserialize_row(r) for r in rows if r is not None]

    def get_audit_log(self, invoice_id: int) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM audit_log WHERE invoice_id = ? ORDER BY created_at DESC, id DESC",
                (invoice_id,),
            ).fetchall()
            result: list[dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                d["changes"] = _safe_json_loads(d.pop("changes_json", "{}"), {})
                result.append(d)
            return result

    def get_dashboard_stats(self) -> dict[str, Any]:
        """Compute live dashboard KPIs and chart data purely from SQLite records."""
        with self._connect() as conn:
            summary = conn.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    SUM(CASE WHEN risk_status = 'GREEN' THEN 1 ELSE 0 END) AS green_count,
                    SUM(CASE WHEN risk_status = 'YELLOW' THEN 1 ELSE 0 END) AS yellow_count,
                    SUM(CASE WHEN risk_status = 'RED' THEN 1 ELSE 0 END) AS red_count,
                    SUM(CASE WHEN has_duplicate = 1 OR has_near_duplicate = 1 THEN 1 ELSE 0 END) AS duplicate_count,
                    SUM(CASE WHEN has_duplicate = 1 THEN 1 ELSE 0 END) AS confirmed_duplicate_count,
                    SUM(CASE WHEN has_financial_mismatch = 1 THEN 1 ELSE 0 END) AS mismatch_count,
                    SUM(CASE WHEN has_missing_info = 1 THEN 1 ELSE 0 END) AS missing_count,
                    SUM(CASE WHEN is_suspicious = 1 THEN 1 ELSE 0 END) AS suspicious_count,
                    SUM(CASE WHEN review_status = 'Pending Review' THEN 1 ELSE 0 END) AS pending_review_count,
                    SUM(CASE WHEN review_status = 'Approved' THEN 1 ELSE 0 END) AS approved_count,
                    SUM(CASE WHEN review_status = 'Rejected' THEN 1 ELSE 0 END) AS rejected_count,
                    SUM(CASE WHEN review_status = 'Reviewed' THEN 1 ELSE 0 END) AS reviewed_count,
                    COALESCE(SUM(CASE WHEN total > 0 THEN total ELSE 0 END), 0) AS total_value
                FROM invoices
                """
            ).fetchone()

            recent_rows = conn.execute(
                """
                SELECT id, original_filename, vendor_name, invoice_number, invoice_date,
                       total, currency, risk_status, risk_label, risk_score, review_status,
                       has_duplicate, has_near_duplicate, has_financial_mismatch, has_missing_info,
                       created_at
                FROM invoices
                ORDER BY created_at DESC, id DESC
                LIMIT 8
                """
            ).fetchall()

            # Activity grouped by processing day (last 14 active days)
            daily_rows = conn.execute(
                """
                SELECT
                    substr(created_at, 1, 10) AS day,
                    COUNT(*) AS count,
                    SUM(CASE WHEN risk_status = 'GREEN' THEN 1 ELSE 0 END) AS green,
                    SUM(CASE WHEN risk_status = 'YELLOW' THEN 1 ELSE 0 END) AS yellow,
                    SUM(CASE WHEN risk_status = 'RED' THEN 1 ELSE 0 END) AS red
                FROM invoices
                GROUP BY day
                ORDER BY day ASC
                LIMIT 14
                """
            ).fetchall()

            # Top vendors by invoice count and flagged issues
            vendor_rows = conn.execute(
                """
                SELECT
                    COALESCE(NULLIF(TRIM(vendor_name), ''), 'Unknown Vendor') AS vendor,
                    COUNT(*) AS invoice_count,
                    COALESCE(SUM(CASE WHEN total > 0 THEN total ELSE 0 END), 0) AS total_spend,
                    SUM(CASE WHEN risk_status = 'RED' THEN 1 ELSE 0 END) AS red_count,
                    SUM(CASE WHEN risk_status = 'YELLOW' THEN 1 ELSE 0 END) AS yellow_count,
                    SUM(CASE WHEN has_duplicate = 1 OR has_near_duplicate = 1 THEN 1 ELSE 0 END) AS dup_count
                FROM invoices
                GROUP BY vendor
                ORDER BY invoice_count DESC, total_spend DESC
                LIMIT 10
                """
            ).fetchall()

            # Extraction method breakdown
            method_rows = conn.execute(
                """
                SELECT extraction_method, COUNT(*) AS cnt
                FROM invoices
                GROUP BY extraction_method
                """
            ).fetchall()

        return {
            "total": int(summary["total"] or 0),
            "safe": int(summary["green_count"] or 0),
            "needs_review": int(summary["yellow_count"] or 0),
            "unsafe": int(summary["red_count"] or 0),
            "duplicates": int(summary["duplicate_count"] or 0),
            "confirmed_duplicates": int(summary["confirmed_duplicate_count"] or 0),
            "mismatches": int(summary["mismatch_count"] or 0),
            "missing_info": int(summary["missing_count"] or 0),
            "suspicious": int(summary["suspicious_count"] or 0),
            "pending_review": int(summary["pending_review_count"] or 0),
            "approved": int(summary["approved_count"] or 0),
            "rejected": int(summary["rejected_count"] or 0),
            "reviewed": int(summary["reviewed_count"] or 0),
            "total_value": round(float(summary["total_value"] or 0.0), 2),
            "recent_invoices": [dict(r) for r in recent_rows],
            "daily_activity": [dict(r) for r in daily_rows],
            "top_vendors": [dict(r) for r in vendor_rows],
            "extraction_methods": [dict(r) for r in method_rows],
        }
