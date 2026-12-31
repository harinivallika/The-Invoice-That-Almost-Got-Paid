"""Unified document text extraction for digital PDFs, scanned PDFs, and images.

Uses PyMuPDF (fitz) for fast, layout-aware native text extraction from digitally
generated PDFs. When a PDF contains little or no embedded text (i.e., scanned),
it renders each page to an image and routes it to ``ocr_processor``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image

from modules.ocr_processor import run_ocr_on_image

try:
    import pymupdf as fitz  # PyMuPDF
except ImportError:  # pragma: no cover - runtime guard
    try:
        import fitz  # type: ignore
    except ImportError:
        fitz = None


def _reconstruct_page_lines(page: Any, y_tolerance: float = 4.0) -> str:
    """Group PDF word spans by vertical baseline so table rows remain on one line."""
    words = page.get_text("words")  # (x0, y0, x1, y1, word, block, line, word_no)
    if not words:
        return (page.get_text("text") or "").strip()

    # Sort primarily by y0, then x0
    sorted_words = sorted(words, key=lambda w: (round(w[1], 1), w[0]))
    rows: list[list[tuple[float, float, str]]] = []

    for w in sorted_words:
        x0, y0, _x1, y1, text = w[0], w[1], w[2], w[3], str(w[4]).strip()
        if not text:
            continue
        y_mid = (y0 + y1) / 2.0
        if rows and abs(rows[-1][0][1] - y_mid) <= y_tolerance:
            rows[-1].append((x0, y_mid, text))
        else:
            rows.append([(x0, y_mid, text)])

    lines: list[str] = []
    for row in rows:
        row.sort(key=lambda item: item[0])
        # Insert extra spacing only for wide column gaps so parsers can spot columns
        parts: list[str] = []
        for idx, (_x0, _ym, word) in enumerate(row):
            parts.append(word)
        lines.append(" ".join(parts))

    return "\n".join(lines).strip()


def extract_document_text(
    file_path: str | Path,
    file_ext: str,
    min_text_length: int = 40,
    ocr_dpi: int = 250,
    tesseract_cmd: str = "",
    low_conf_threshold: float = 70.0,
) -> dict[str, Any]:
    """Extract text and metadata from a PDF, PNG, JPG, or JPEG invoice file.

    Returns a dictionary containing:
        text, method, page_count, ocr_confidence, low_confidence_words,
        ocr_available, warnings, error
    """
    path = Path(file_path)
    ext = file_ext.lower().lstrip(".")

    if not path.exists():
        return {
            "text": "",
            "method": "error",
            "page_count": 0,
            "ocr_confidence": None,
            "low_confidence_words": [],
            "ocr_available": None,
            "warnings": ["Uploaded file could not be located on disk."],
            "error": "File not found.",
        }

    # Image uploads always go through OCR
    if ext in {"png", "jpg", "jpeg"}:
        ocr_res = run_ocr_on_image(
            path,
            configured_cmd=tesseract_cmd,
            low_conf_threshold=low_conf_threshold,
        )
        return {
            "text": ocr_res["text"],
            "method": "ocr_image",
            "page_count": 1,
            "ocr_confidence": ocr_res["confidence"],
            "low_confidence_words": ocr_res["low_confidence_words"],
            "ocr_available": ocr_res["ocr_available"],
            "warnings": ocr_res["warnings"],
            "error": ocr_res["error"],
        }

    if ext != "pdf":
        return {
            "text": "",
            "method": "unsupported",
            "page_count": 0,
            "ocr_confidence": None,
            "low_confidence_words": [],
            "ocr_available": None,
            "warnings": [f"Unsupported file type: .{ext}"],
            "error": "Unsupported file extension.",
        }

    if fitz is None:
        return {
            "text": "",
            "method": "error",
            "page_count": 0,
            "ocr_confidence": None,
            "low_confidence_words": [],
            "ocr_available": None,
            "warnings": [
                "PyMuPDF (fitz) is not installed. Please install requirements.txt."
            ],
            "error": "PyMuPDF missing.",
        }

    warnings: list[str] = []
    try:
        doc = fitz.open(str(path))
    except Exception as exc:
        return {
            "text": "",
            "method": "error",
            "page_count": 0,
            "ocr_confidence": None,
            "low_confidence_words": [],
            "ocr_available": None,
            "warnings": [f"Could not open PDF file (it may be corrupted): {exc}"],
            "error": str(exc),
        }

    try:
        if doc.is_encrypted:
            return {
                "text": "",
                "method": "error",
                "page_count": len(doc),
                "ocr_confidence": None,
                "low_confidence_words": [],
                "ocr_available": None,
                "warnings": [
                    "This PDF is password-protected and cannot be extracted automatically. "
                    "Please upload an unlocked copy or enter details manually."
                ],
                "error": "PDF is encrypted.",
            }

        page_count = len(doc)
        if page_count == 0:
            return {
                "text": "",
                "method": "error",
                "page_count": 0,
                "ocr_confidence": None,
                "low_confidence_words": [],
                "ocr_available": None,
                "warnings": ["This PDF contains no pages."],
                "error": "Empty PDF.",
            }

        # Step 1: Attempt native digital PDF extraction
        native_pages: list[str] = []
        for page in doc:
            page_text = _reconstruct_page_lines(page)
            if page_text:
                native_pages.append(page_text)

        combined_native = "\n\n".join(native_pages).strip()
        alnum_count = sum(1 for ch in combined_native if ch.isalnum())

        if alnum_count >= min_text_length:
            return {
                "text": combined_native,
                "method": "pdf_text",
                "page_count": page_count,
                "ocr_confidence": 100.0,
                "low_confidence_words": [],
                "ocr_available": None,
                "warnings": warnings,
                "error": None,
            }

        # Step 2: PDF appears scanned (little or no embedded text) -> OCR fallback
        warnings.append(
            "PDF contains little or no embedded text; treated as a scanned document "
            "and processed with OCR."
        )
        ocr_texts: list[str] = []
        conf_values: list[float] = []
        low_words: list[dict[str, Any]] = []
        ocr_available = True
        last_error: str | None = None

        max_pages_for_ocr = min(page_count, 5)
        if page_count > max_pages_for_ocr:
            warnings.append(
                f"Document has {page_count} pages; OCR ran on the first "
                f"{max_pages_for_ocr} pages."
            )

        scale = ocr_dpi / 72.0
        matrix = fitz.Matrix(scale, scale)

        for idx in range(max_pages_for_ocr):
            page = doc[idx]
            pix = page.get_pixmap(matrix=matrix, alpha=False)
            pil_img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            ocr_res = run_ocr_on_image(
                pil_img,
                configured_cmd=tesseract_cmd,
                low_conf_threshold=low_conf_threshold,
            )
            ocr_available = ocr_res["ocr_available"]
            if ocr_res["text"]:
                ocr_texts.append(ocr_res["text"])
            if ocr_res["confidence"] is not None:
                conf_values.append(ocr_res["confidence"])
            low_words.extend(ocr_res["low_confidence_words"])
            for w in ocr_res["warnings"]:
                if w not in warnings:
                    warnings.append(w)
            if ocr_res["error"]:
                last_error = ocr_res["error"]
            if not ocr_available:
                break

        mean_conf = (
            round(sum(conf_values) / len(conf_values), 1) if conf_values else None
        )
        final_text = "\n\n".join(ocr_texts).strip()
        if not final_text and combined_native:
            # Retain whatever minimal embedded text existed rather than discarding it
            final_text = combined_native

        return {
            "text": final_text,
            "method": "ocr_pdf",
            "page_count": page_count,
            "ocr_confidence": mean_conf,
            "low_confidence_words": low_words[:25],
            "ocr_available": ocr_available,
            "warnings": warnings,
            "error": last_error if not final_text else None,
        }
    finally:
        doc.close()
