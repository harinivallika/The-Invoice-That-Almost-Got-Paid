"""Smart Invoice Validator – Flask Web Application.

City Council Accounts Payable verification assistant that extracts invoice data
from digital PDFs, scanned PDFs, and images; validates totals, dates, and duplicates;
explains every detected issue; and keeps final approval strictly with a human clerk.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import shutil
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from flask import (
    Flask,
    Response,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)
from werkzeug.utils import secure_filename

from config import Config
from database.db_manager import DatabaseManager
from modules.duplicate_detector import detect_duplicates
from modules.invoice_parser import parse_invoice_text, parse_money
from modules.ocr_processor import is_ocr_available
from modules.pdf_extractor import extract_document_text
from modules.risk_assessment import assess_risk
from modules.validator import validate_invoice

ALLOWED_REVIEW_STATUSES = {"Pending Review", "Reviewed", "Approved", "Rejected", "On Hold"}

# File signature magic bytes to guard against spoofed extensions
FILE_SIGNATURES: dict[str, tuple[bytes, ...]] = {
    "pdf": (b"%PDF-",),
    "png": (b"\x89PNG\r\n\x1a\n",),
    "jpg": (b"\xff\xd8\xff",),
    "jpeg": (b"\xff\xd8\xff",),
}


def _allowed_file(filename: str, allowed_exts: set[str]) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in allowed_exts


def _valid_magic_bytes(file_path: Path, ext: str) -> bool:
    """Confirm the uploaded file header matches its declared extension."""
    sigs = FILE_SIGNATURES.get(ext.lower())
    if not sigs:
        return False
    try:
        with file_path.open("rb") as fh:
            head = fh.read(16)
        return any(head.startswith(sig) for sig in sigs)
    except OSError:
        return False


def _sha256_file(file_path: Path) -> str:
    h = hashlib.sha256()
    with file_path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _csv_safe(value: Any) -> str:
    """Neutralize spreadsheet formula injection characters in CSV exports."""
    if value is None:
        return ""
    text = str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def _parse_optional_float(val: str | None) -> float | None:
    if val is None or str(val).strip() == "":
        return None
    parsed = parse_money(val)
    if parsed is not None:
        return parsed
    try:
        return round(float(str(val).strip()), 4)
    except ValueError:
        return None


def _build_field_diffs(old: dict[str, Any], new: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Compute a clean before/after diff map for the audit trail."""
    tracked_keys = [
        "vendor_name",
        "vendor_address",
        "invoice_number",
        "invoice_date",
        "due_date",
        "po_number",
        "currency",
        "subtotal",
        "tax",
        "tax_rate",
        "total",
        "line_items",
    ]
    changes: dict[str, dict[str, Any]] = {}
    for key in tracked_keys:
        ov = old.get(key)
        nv = new.get(key)
        if key == "line_items":
            if json.dumps(ov or [], sort_keys=True) != json.dumps(nv or [], sort_keys=True):
                changes[key] = {"before": f"{len(ov or [])} item(s)", "after": f"{len(nv or [])} item(s)"}
        else:
            o_norm = "" if ov is None else str(ov).strip()
            n_norm = "" if nv is None else str(nv).strip()
            if o_norm != n_norm:
                changes[key] = {"before": ov, "after": nv}
    return changes


def _list_sample_invoices(test_data_folder: Path) -> list[dict[str, Any]]:
    """Return metadata for demo sample invoices stored in test_data/."""
    descriptions = {
        "01_normal_valid_invoice.pdf": (
            "Normal Valid Invoice",
            "Clean digital PDF with complete metadata, valid PO, accurate line-item math, 20% VAT, and grand total. Expected: GREEN.",
            "GREEN",
        ),
        "02_missing_information_invoice.pdf": (
            "Missing Information Invoice",
            "Digital invoice omitting PO number, due date, vendor address, and currency symbol. Expected: YELLOW.",
            "YELLOW",
        ),
        "03_duplicate_of_normal_invoice.pdf": (
            "Duplicate Invoice",
            "Re-submission matching Invoice #01 vendor & invoice number (slightly altered layout). Upload #01 first. Expected: RED.",
            "RED",
        ),
        "04_incorrect_totals_invoice.pdf": (
            "Incorrect Totals Invoice",
            "Contains a line-item multiplication error, wrong subtotal, wrong tax, and mismatched grand total. Expected: RED.",
            "RED",
        ),
        "05_messy_formatted_invoice.pdf": (
            "Messy / Poorly Formatted Invoice",
            "Inconsistent labels, informal spacing, ambiguous DD/MM date, missing tax rate, and unaligned text. Expected: YELLOW.",
            "YELLOW",
        ),
        "06_near_duplicate_invoice.pdf": (
            "Near-Duplicate Invoice",
            "Slightly altered invoice number (INV-2026-0142-A vs INV-2026-0142) with identical vendor & total. Expected: YELLOW.",
            "YELLOW",
        ),
        "07_scanned_image_invoice.png": (
            "Scanned Image Invoice (PNG)",
            "PNG invoice image processed via Tesseract OCR pipeline (falls back to manual entry if Tesseract absent). Expected: YELLOW / OCR.",
            "YELLOW",
        ),
        "08_suspicious_date_and_round_sum.pdf": (
            "Suspicious / Invalid Date & Round Sum",
            "Due date earlier than invoice date plus large round-sum charge with vague description. Expected: RED.",
            "RED",
        ),
    }
    samples: list[dict[str, Any]] = []
    if not test_data_folder.exists():
        return samples
    for file_path in sorted(test_data_folder.iterdir()):
        if not file_path.is_file():
            continue
        ext = file_path.suffix.lower().lstrip(".")
        if ext not in {"pdf", "png", "jpg", "jpeg"}:
            continue
        title, desc, expected = descriptions.get(
            file_path.name,
            (file_path.stem.replace("_", " ").title(), "Sample invoice file for testing.", "YELLOW"),
        )
        samples.append(
            {
                "filename": file_path.name,
                "title": title,
                "description": desc,
                "expected": expected,
                "size_kb": round(file_path.stat().st_size / 1024, 1),
                "ext": ext.upper(),
            }
        )
    return samples


def _process_invoice_file(
    app: Flask,
    db: DatabaseManager,
    saved_path: Path,
    original_filename: str,
    stored_filename: str,
    ext: str,
    actor: str = "Accounts Clerk",
) -> int:
    """Run the full extraction -> parsing -> duplicate -> validation -> risk pipeline."""
    file_size = saved_path.stat().st_size
    file_hash = _sha256_file(saved_path)

    extraction = extract_document_text(
        file_path=saved_path,
        file_ext=ext,
        min_text_length=app.config["MIN_TEXT_LENGTH_FOR_DIGITAL_PDF"],
        ocr_dpi=app.config["OCR_DPI"],
        tesseract_cmd=app.config["TESSERACT_CMD"],
        low_conf_threshold=app.config["OCR_LOW_CONFIDENCE_THRESHOLD"],
    )

    parsed = parse_invoice_text(
        raw_text=extraction["text"],
        extraction_method=extraction["method"],
        ocr_confidence=extraction["ocr_confidence"],
        low_conf_threshold=app.config["OCR_LOW_CONFIDENCE_THRESHOLD"],
    )

    # Merge extraction-stage warnings with parser notes (without duplicates)
    all_notes = list(extraction["warnings"])
    for n in parsed["extraction_notes"]:
        if n not in all_notes:
            all_notes.append(n)

    invoice_payload: dict[str, Any] = {
        "file_hash": file_hash,
        "extraction_method": extraction["method"],
        "ocr_confidence": extraction["ocr_confidence"],
        "vendor_name": parsed["vendor_name"],
        "vendor_address": parsed["vendor_address"],
        "invoice_number": parsed["invoice_number"],
        "invoice_date": parsed["invoice_date"],
        "due_date": parsed["due_date"],
        "po_number": parsed["po_number"],
        "currency": parsed["currency"],
        "subtotal": parsed["subtotal"],
        "tax": parsed["tax"],
        "tax_rate": parsed["tax_rate"],
        "total": parsed["total"],
        "line_items": parsed["line_items"],
        "raw_dates": parsed["raw_dates"],
        "extraction_notes": all_notes,
    }

    candidates = db.get_duplicate_candidates(exclude_id=None)
    duplicate_matches = detect_duplicates(
        invoice=invoice_payload,
        existing_invoices=candidates,
        math_tolerance=app.config["MATH_TOLERANCE"],
        similarity_threshold=app.config["DUPLICATE_SIMILARITY_THRESHOLD"],
        date_window_days=app.config["DUPLICATE_DATE_WINDOW_DAYS"],
    )

    validation_results = validate_invoice(
        invoice=invoice_payload,
        duplicate_matches=duplicate_matches,
        math_tolerance=app.config["MATH_TOLERANCE"],
        rounding_warning_tolerance=app.config["ROUNDING_WARNING_TOLERANCE"],
        high_value_threshold=app.config["HIGH_VALUE_THRESHOLD"],
        max_future_days=app.config["MAX_FUTURE_DAYS"],
        stale_invoice_days=app.config["STALE_INVOICE_DAYS"],
        max_reasonable_tax_rate=app.config["MAX_REASONABLE_TAX_RATE"],
        ocr_low_confidence_threshold=app.config["OCR_LOW_CONFIDENCE_THRESHOLD"],
    )

    risk = assess_risk(validation_results)

    record_id = db.insert_invoice(
        {
            "original_filename": original_filename,
            "stored_filename": stored_filename,
            "file_type": ext.lower(),
            "file_size": file_size,
            "file_hash": file_hash,
            "page_count": extraction["page_count"],
            "extraction_method": extraction["method"],
            "ocr_confidence": extraction["ocr_confidence"],
            "vendor_name": parsed["vendor_name"],
            "vendor_address": parsed["vendor_address"],
            "invoice_number": parsed["invoice_number"],
            "invoice_date": parsed["invoice_date"],
            "due_date": parsed["due_date"],
            "po_number": parsed["po_number"],
            "currency": parsed["currency"],
            "subtotal": parsed["subtotal"],
            "tax": parsed["tax"],
            "tax_rate": parsed["tax_rate"],
            "total": parsed["total"],
            "line_items": parsed["line_items"],
            "field_confidence": parsed["field_confidence"],
            "extraction_notes": all_notes,
            "raw_dates": parsed["raw_dates"],
            "raw_text": extraction["text"],
            "validation_results": validation_results,
            "duplicate_matches": duplicate_matches,
            "risk_status": risk["status"],
            "risk_label": risk["label"],
            "risk_score": risk["risk_score"],
            "risk_reasons": risk["reasons"],
            "risk_recommendation": risk["recommendation"],
            "actor": actor,
        }
    )
    return record_id


def create_app(config_class: type = Config) -> Flask:
    """Create and configure the Flask application instance."""
    app = Flask(__name__)
    app.config.from_object(config_class)

    upload_dir = Path(app.config["UPLOAD_FOLDER"])
    upload_dir.mkdir(parents=True, exist_ok=True)
    test_data_dir = Path(app.config["TEST_DATA_FOLDER"])
    test_data_dir.mkdir(parents=True, exist_ok=True)

    db = DatabaseManager(app.config["DATABASE_PATH"])
    app.extensions["db"] = db

    # Inject global template metadata (e.g., OCR availability badge, math tolerance)
    @app.context_processor
    def inject_globals() -> dict[str, Any]:
        ocr_ok, _ = is_ocr_available(app.config["TESSERACT_CMD"])
        return {
            "ocr_available": ocr_ok,
            "math_tolerance": app.config["MATH_TOLERANCE"],
            "fallback_currency": app.config["FALLBACK_DISPLAY_CURRENCY"],
            "current_year": datetime.now().year,
        }

    # Add baseline security headers to all responses
    @app.after_request
    def apply_security_headers(response: Response) -> Response:
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        return response

    # Template formatting helpers
    @app.template_filter("money")
    def format_money(val: Any, currency: str | None = None) -> str:
        if val is None or val == "":
            return "—"
        try:
            num = float(val)
        except (ValueError, TypeError):
            return str(val)
        symbols = {"GBP": "£", "USD": "$", "EUR": "€", "INR": "₹", "AUD": "A$", "CAD": "C$"}
        code = (currency or "").upper()
        sym = symbols.get(code, f"{code} " if code else "")
        return f"{sym}{num:,.2f}"

    @app.template_filter("filesize")
    def format_filesize(size_bytes: Any) -> str:
        try:
            b = float(size_bytes or 0)
        except (ValueError, TypeError):
            return "0 B"
        if b < 1024:
            return f"{int(b)} B"
        if b < 1024 * 1024:
            return f"{b / 1024:.1f} KB"
        return f"{b / (1024 * 1024):.2f} MB"

    @app.template_filter("method_label")
    def format_method(method: str | None) -> str:
        labels = {
            "pdf_text": "Digital PDF Text",
            "ocr_pdf": "Scanned PDF (OCR)",
            "ocr_image": "Image (OCR)",
            "error": "Extraction Error",
            "unsupported": "Unsupported",
        }
        return labels.get(method or "", method or "Unknown")

    # ------------------------------------------------------------------
    # Routes: Dashboard
    # ------------------------------------------------------------------
    @app.route("/")
    @app.route("/dashboard")
    def dashboard() -> str:
        stats = db.get_dashboard_stats()
        return render_template("dashboard.html", stats=stats, active_page="dashboard")

    @app.route("/index")
    def index() -> Response:
        return redirect(url_for("dashboard"))

    # ------------------------------------------------------------------
    # Routes: Upload & Processing
    # ------------------------------------------------------------------
    @app.route("/upload", methods=["GET", "POST"])
    def upload() -> Any:
        if request.method == "GET":
            samples = _list_sample_invoices(test_data_dir)
            max_mb = round(app.config["MAX_CONTENT_LENGTH"] / (1024 * 1024), 1)
            return render_template(
                "upload.html",
                active_page="upload",
                samples=samples,
                max_mb=max_mb,
            )

        wants_json = (
            request.headers.get("X-Requested-With") == "fetch"
            or "application/json" in request.headers.get("Accept", "")
        )

        def fail(msg: str, code: int = 400) -> Any:
            if wants_json:
                return jsonify({"ok": False, "error": msg}), code
            flash(msg, "danger")
            return redirect(url_for("upload"))

        if "invoice_file" not in request.files:
            return fail("No file was attached to the upload request.")

        file_obj = request.files["invoice_file"]
        if not file_obj or not file_obj.filename or not file_obj.filename.strip():
            return fail("Please select an invoice file before uploading.")

        raw_name = file_obj.filename.strip()
        if not _allowed_file(raw_name, app.config["ALLOWED_EXTENSIONS"]):
            return fail(
                "Invalid file type. Allowed formats are PDF, JPG, JPEG, and PNG."
            )

        safe_original = secure_filename(raw_name) or "invoice.pdf"
        ext = safe_original.rsplit(".", 1)[1].lower()
        stored_name = f"{uuid.uuid4().hex}.{ext}"
        saved_path = upload_dir / stored_name

        try:
            file_obj.save(str(saved_path))
        except OSError:
            return fail("Failed to save uploaded file on the server.", 500)

        # Confirm non-empty and valid magic-byte signature
        if not saved_path.exists() or saved_path.stat().st_size == 0:
            saved_path.unlink(missing_ok=True)
            return fail("The uploaded file appears to be empty.")

        if not _valid_magic_bytes(saved_path, ext):
            saved_path.unlink(missing_ok=True)
            return fail(
                f"File contents do not match a valid .{ext.upper()} document. "
                "Please upload an authentic PDF, PNG, or JPG invoice."
            )

        try:
            invoice_id = _process_invoice_file(
                app=app,
                db=db,
                saved_path=saved_path,
                original_filename=safe_original,
                stored_filename=stored_name,
                ext=ext,
            )
        except Exception:
            saved_path.unlink(missing_ok=True)
            app.logger.exception("Unexpected error processing uploaded invoice")
            return fail(
                "An unexpected error occurred while processing this invoice. Please try again.",
                500,
            )

        target_url = url_for("invoice_details", invoice_id=invoice_id)
        if wants_json:
            return jsonify({"ok": True, "invoice_id": invoice_id, "redirect_url": target_url})

        flash("Invoice uploaded, extracted, and validated. Please review the findings below.", "success")
        return redirect(target_url)

    @app.route("/upload-sample/<path:filename>", methods=["POST"])
    def upload_sample(filename: str) -> Response:
        """Copy a demo invoice from test_data/ and run the real extraction/validation pipeline."""
        clean_name = secure_filename(filename)
        if not clean_name or clean_name != filename:
            abort(400)
        source_path = (test_data_dir / clean_name).resolve()
        if not source_path.is_file() or test_data_dir.resolve() not in source_path.parents:
            flash("Sample invoice file not found.", "danger")
            return redirect(url_for("upload"))

        if not _allowed_file(clean_name, app.config["ALLOWED_EXTENSIONS"]):
            flash("Sample file type is not supported.", "danger")
            return redirect(url_for("upload"))

        ext = clean_name.rsplit(".", 1)[1].lower()
        stored_name = f"{uuid.uuid4().hex}.{ext}"
        dest_path = upload_dir / stored_name
        shutil.copy2(source_path, dest_path)

        invoice_id = _process_invoice_file(
            app=app,
            db=db,
            saved_path=dest_path,
            original_filename=clean_name,
            stored_filename=stored_name,
            ext=ext,
            actor="Demo Sample Upload",
        )
        flash(f"Processed sample invoice '{clean_name}' through the live validation pipeline.", "success")
        return redirect(url_for("invoice_details", invoice_id=invoice_id))

    @app.route("/uploads/<path:filename>")
    def serve_upload(filename: str) -> Response:
        """Safely serve stored invoice files for preview inside the review screen."""
        safe = secure_filename(filename)
        if not safe or safe != filename:
            abort(404)
        full_path = (upload_dir / safe).resolve()
        if upload_dir.resolve() not in full_path.parents or not full_path.is_file():
            abort(404)
        return send_from_directory(str(upload_dir), safe, as_attachment=False)

    # ------------------------------------------------------------------
    # Routes: Invoice Review, Edit, Revalidate & Human Decision
    # ------------------------------------------------------------------
    @app.route("/invoices/<int:invoice_id>")
    def invoice_details(invoice_id: int) -> str:
        invoice = db.get_invoice(invoice_id)
        if not invoice:
            abort(404)
        audit_entries = db.get_audit_log(invoice_id)
        return render_template(
            "invoice_details.html",
            invoice=invoice,
            audit_entries=audit_entries,
            active_page="history",
        )

    @app.route("/invoices/<int:invoice_id>/revalidate", methods=["POST"])
    def revalidate_invoice(invoice_id: int) -> Response:
        existing = db.get_invoice(invoice_id)
        if not existing:
            abort(404)

        def clean_text(field: str) -> str | None:
            val = (request.form.get(field) or "").strip()
            return val or None

        # Collect dynamically submitted line items
        descriptions = request.form.getlist("item_description[]")
        quantities = request.form.getlist("item_quantity[]")
        unit_prices = request.form.getlist("item_unit_price[]")
        amounts = request.form.getlist("item_amount[]")

        line_items: list[dict[str, Any]] = []
        row_count = max(len(descriptions), len(quantities), len(unit_prices), len(amounts), 0)
        for i in range(row_count):
            desc = (descriptions[i] if i < len(descriptions) else "").strip()
            qty = _parse_optional_float(quantities[i] if i < len(quantities) else None)
            price = _parse_optional_float(unit_prices[i] if i < len(unit_prices) else None)
            amt = _parse_optional_float(amounts[i] if i < len(amounts) else None)
            if not desc and qty is None and price is None and amt is None:
                continue
            line_items.append(
                {
                    "description": desc,
                    "quantity": qty,
                    "unit_price": price,
                    "amount": amt,
                }
            )

        updated_fields: dict[str, Any] = {
            "vendor_name": clean_text("vendor_name"),
            "vendor_address": clean_text("vendor_address"),
            "invoice_number": clean_text("invoice_number"),
            "invoice_date": clean_text("invoice_date"),
            "due_date": clean_text("due_date"),
            "po_number": clean_text("po_number"),
            "currency": (clean_text("currency") or "").upper() or None,
            "subtotal": _parse_optional_float(request.form.get("subtotal")),
            "tax": _parse_optional_float(request.form.get("tax")),
            "tax_rate": _parse_optional_float(request.form.get("tax_rate")),
            "total": _parse_optional_float(request.form.get("total")),
            "line_items": line_items,
        }

        actor = (request.form.get("actor_name") or "Accounts Clerk").strip()[:80] or "Accounts Clerk"
        changes = _build_field_diffs(existing, updated_fields)

        # Preserve extraction notes that are not obsolete "ambiguous" warnings if date changed
        extraction_notes = list(existing.get("extraction_notes") or [])
        if "invoice_date" in changes or "due_date" in changes:
            extraction_notes = [n for n in extraction_notes if "ambiguous" not in n.lower()]

        candidate_payload = dict(updated_fields)
        candidate_payload.update(
            {
                "id": invoice_id,
                "file_hash": existing.get("file_hash"),
                "extraction_method": existing.get("extraction_method"),
                "ocr_confidence": existing.get("ocr_confidence"),
                "extraction_notes": extraction_notes,
                "raw_dates": {},
            }
        )

        candidates = db.get_duplicate_candidates(exclude_id=invoice_id)
        duplicate_matches = detect_duplicates(
            invoice=candidate_payload,
            existing_invoices=candidates,
            math_tolerance=app.config["MATH_TOLERANCE"],
            similarity_threshold=app.config["DUPLICATE_SIMILARITY_THRESHOLD"],
            date_window_days=app.config["DUPLICATE_DATE_WINDOW_DAYS"],
        )
        validation_results = validate_invoice(
            invoice=candidate_payload,
            duplicate_matches=duplicate_matches,
            math_tolerance=app.config["MATH_TOLERANCE"],
            rounding_warning_tolerance=app.config["ROUNDING_WARNING_TOLERANCE"],
            high_value_threshold=app.config["HIGH_VALUE_THRESHOLD"],
            max_future_days=app.config["MAX_FUTURE_DAYS"],
            stale_invoice_days=app.config["STALE_INVOICE_DAYS"],
            max_reasonable_tax_rate=app.config["MAX_REASONABLE_TAX_RATE"],
            ocr_low_confidence_threshold=app.config["OCR_LOW_CONFIDENCE_THRESHOLD"],
        )
        risk = assess_risk(validation_results)

        db.update_invoice_and_revalidate(
            invoice_id=invoice_id,
            fields=updated_fields,
            validation_results=validation_results,
            duplicate_matches=duplicate_matches,
            risk=risk,
            changes=changes,
            actor=actor,
        )

        flash(
            f"Invoice updated and revalidated. Current status: {risk['status']} – {risk['label']}.",
            "success" if risk["status"] == "GREEN" else ("warning" if risk["status"] == "YELLOW" else "danger"),
        )
        return redirect(url_for("invoice_details", invoice_id=invoice_id))

    @app.route("/invoices/<int:invoice_id>/review", methods=["POST"])
    def review_invoice(invoice_id: int) -> Response:
        existing = db.get_invoice(invoice_id)
        if not existing:
            abort(404)

        decision = (request.form.get("review_status") or "").strip()
        if decision not in ALLOWED_REVIEW_STATUSES:
            flash("Invalid review decision selected.", "danger")
            return redirect(url_for("invoice_details", invoice_id=invoice_id))

        reviewer_name = (request.form.get("reviewer_name") or "").strip()[:80]
        if not reviewer_name:
            reviewer_name = "Accounts Clerk"
        reviewer_notes = (request.form.get("reviewer_notes") or "").strip()[:1000]

        # Enforce justification when overriding a RED (Potentially Unsafe) invoice
        if decision == "Approved" and existing.get("risk_status") == "RED" and not reviewer_notes:
            flash(
                "A written justification note is required before approving a RED (Potentially Unsafe) invoice.",
                "warning",
            )
            return redirect(url_for("invoice_details", invoice_id=invoice_id))

        db.record_review_decision(
            invoice_id=invoice_id,
            review_status=decision,
            reviewer_name=reviewer_name,
            reviewer_notes=reviewer_notes,
        )
        flash(f"Human decision recorded: {decision} by {reviewer_name}.", "success")
        return redirect(url_for("invoice_details", invoice_id=invoice_id))

    @app.route("/invoices/<int:invoice_id>/delete", methods=["POST"])
    def delete_invoice(invoice_id: int) -> Response:
        stored_filename = db.delete_invoice(invoice_id)
        if not stored_filename:
            flash("Invoice record not found.", "danger")
            return redirect(url_for("history"))

        file_path = (upload_dir / stored_filename).resolve()
        if upload_dir.resolve() in file_path.parents and file_path.is_file():
            try:
                file_path.unlink()
            except OSError:
                pass

        flash(f"Invoice #{invoice_id} was deleted from the database.", "info")
        return redirect(url_for("history"))

    # ------------------------------------------------------------------
    # Routes: History & Reports
    # ------------------------------------------------------------------
    @app.route("/history")
    def history() -> str:
        search = request.args.get("search", "").strip()
        risk_status = request.args.get("status", "").strip().upper()
        review_status = request.args.get("review_status", "").strip()
        flag_filter = request.args.get("flag", "").strip().lower()
        sort_by = request.args.get("sort", "newest").strip()

        invoices = db.get_all_invoices(
            search=search,
            risk_status=risk_status,
            review_status=review_status,
            flag_filter=flag_filter,
            sort_by=sort_by,
        )
        return render_template(
            "history.html",
            invoices=invoices,
            filters={
                "search": search,
                "status": risk_status,
                "review_status": review_status,
                "flag": flag_filter,
                "sort": sort_by,
            },
            active_page="history",
        )

    @app.route("/reports")
    def reports() -> str:
        stats = db.get_dashboard_stats()
        duplicates = db.get_all_invoices(flag_filter="duplicate", sort_by="newest")
        mismatches = db.get_all_invoices(flag_filter="mismatch", sort_by="newest")
        missing = db.get_all_invoices(flag_filter="missing", sort_by="newest")
        return render_template(
            "reports.html",
            stats=stats,
            duplicates=duplicates,
            mismatches=mismatches,
            missing=missing,
            active_page="reports",
        )

    @app.route("/reports/export/csv")
    def export_csv() -> Response:
        risk_status = request.args.get("status", "").strip().upper()
        flag_filter = request.args.get("flag", "").strip().lower()
        search = request.args.get("search", "").strip()

        invoices = db.get_all_invoices(
            search=search,
            risk_status=risk_status,
            flag_filter=flag_filter,
            sort_by="newest",
        )

        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            [
                "ID",
                "Filename",
                "Vendor Name",
                "Vendor Address",
                "Invoice Number",
                "Invoice Date",
                "Due Date",
                "PO Number",
                "Currency",
                "Subtotal",
                "Tax",
                "Tax Rate (%)",
                "Grand Total",
                "Extraction Method",
                "OCR Confidence (%)",
                "Risk Status",
                "Risk Label",
                "Risk Score",
                "Duplicate Detected",
                "Financial Mismatch",
                "Missing Info",
                "Suspicious Flag",
                "Review Status",
                "Reviewer",
                "Reviewer Notes",
                "Processed At (UTC)",
                "Risk Reasons",
            ]
        )

        for inv in invoices:
            writer.writerow(
                [
                    inv["id"],
                    _csv_safe(inv["original_filename"]),
                    _csv_safe(inv["vendor_name"]),
                    _csv_safe(inv["vendor_address"]),
                    _csv_safe(inv["invoice_number"]),
                    _csv_safe(inv["invoice_date"]),
                    _csv_safe(inv["due_date"]),
                    _csv_safe(inv["po_number"]),
                    _csv_safe(inv["currency"]),
                    inv["subtotal"] if inv["subtotal"] is not None else "",
                    inv["tax"] if inv["tax"] is not None else "",
                    inv["tax_rate"] if inv["tax_rate"] is not None else "",
                    inv["total"] if inv["total"] is not None else "",
                    _csv_safe(inv["extraction_method"]),
                    inv["ocr_confidence"] if inv["ocr_confidence"] is not None else "",
                    _csv_safe(inv["risk_status"]),
                    _csv_safe(inv["risk_label"]),
                    inv["risk_score"],
                    "Yes" if (inv["has_duplicate"] or inv["has_near_duplicate"]) else "No",
                    "Yes" if inv["has_financial_mismatch"] else "No",
                    "Yes" if inv["has_missing_info"] else "No",
                    "Yes" if inv["is_suspicious"] else "No",
                    _csv_safe(inv["review_status"]),
                    _csv_safe(inv["reviewer_name"]),
                    _csv_safe(inv["reviewer_notes"]),
                    _csv_safe(inv["created_at"]),
                    _csv_safe(" | ".join(inv.get("risk_reasons") or [])),
                ]
            )

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"smart_invoice_report_{timestamp}.csv"
        return Response(
            output.getvalue(),
            mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    # ------------------------------------------------------------------
    # JSON API Endpoints
    # ------------------------------------------------------------------
    @app.route("/api/stats")
    def api_stats() -> Response:
        return jsonify(db.get_dashboard_stats())

    @app.route("/api/invoices/<int:invoice_id>")
    def api_invoice_detail(invoice_id: int) -> Any:
        invoice = db.get_invoice(invoice_id)
        if not invoice:
            return jsonify({"error": "Invoice not found"}), 404
        return jsonify(invoice)

    # ------------------------------------------------------------------
    # Error Handlers
    # ------------------------------------------------------------------
    @app.errorhandler(404)
    def handle_404(_err: Any) -> tuple[str, int]:
        return render_template("error.html", code=404, title="Page Not Found", message="The requested invoice or page could not be found."), 404

    @app.errorhandler(413)
    def handle_413(_err: Any) -> tuple[Any, int]:
        max_mb = round(app.config["MAX_CONTENT_LENGTH"] / (1024 * 1024), 1)
        msg = f"Uploaded file is too large. Maximum allowed size is {max_mb} MB."
        if request.headers.get("X-Requested-With") == "fetch":
            return jsonify({"ok": False, "error": msg}), 413
        flash(msg, "danger")
        return redirect(url_for("upload")), 302

    @app.errorhandler(500)
    def handle_500(_err: Any) -> tuple[str, int]:
        return render_template("error.html", code=500, title="Internal Server Error", message="Something went wrong while handling your request. Please try again."), 500

    return app


# WSGI entry point for gunicorn / deployment platforms
app = create_app()


if __name__ == "__main__":
    import os

    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=debug_mode)
