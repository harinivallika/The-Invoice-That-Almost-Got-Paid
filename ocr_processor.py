"""OCR processing module using Tesseract OCR (pytesseract) with image preprocessing.

If Tesseract is not installed or unavailable on the host system, this module
degrades gracefully by returning structured metadata with ``ocr_available=False``
so the application never crashes and routes the document for human review.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

try:
    import pytesseract
except ImportError:  # pragma: no cover - optional runtime guard
    pytesseract = None

try:
    import cv2
    import numpy as np
except ImportError:  # pragma: no cover - optional preprocessing guard
    cv2 = None
    np = None


def locate_tesseract(configured_cmd: str = "") -> str | None:
    """Locate the Tesseract executable from config, PATH, or common OS paths."""
    candidates: list[str] = []
    if configured_cmd:
        candidates.append(configured_cmd)

    env_cmd = os.environ.get("TESSERACT_CMD")
    if env_cmd:
        candidates.append(env_cmd)

    on_path = shutil.which("tesseract")
    if on_path:
        candidates.append(on_path)

    # Common Windows install paths
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    candidates.extend(
        [
            r"C:\Program Files\Tesseract-OCR\tesseract.exe",
            r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
            str(Path(local_app_data) / "Programs" / "Tesseract-OCR" / "tesseract.exe")
            if local_app_data
            else "",
            "/usr/bin/tesseract",
            "/usr/local/bin/tesseract",
            "/opt/homebrew/bin/tesseract",
        ]
    )

    for path in candidates:
        if path and Path(path).is_file():
            return path
    return None


def is_ocr_available(configured_cmd: str = "") -> tuple[bool, str | None]:
    """Check whether both pytesseract and the Tesseract binary are available."""
    if pytesseract is None:
        return False, None
    exe = locate_tesseract(configured_cmd)
    if not exe:
        return False, None
    pytesseract.pytesseract.tesseract_cmd = exe
    return True, exe


def _preprocess_image(pil_image: Image.Image) -> Image.Image:
    """Apply lightweight preprocessing to improve OCR accuracy on scans/photos."""
    # Respect EXIF orientation from phone cameras / scanners
    img = ImageOps.exif_transpose(pil_image)

    # Upscale very small images so Tesseract gets clear glyphs
    min_width = 1400
    if img.width < min_width:
        scale = min(3.0, min_width / max(img.width, 1))
        new_size = (int(img.width * scale), int(img.height * scale))
        img = img.resize(new_size, Image.Resampling.LANCZOS)

    if cv2 is not None and np is not None:
        rgb = np.array(img.convert("RGB"))
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        # Gentle denoise preserves thin punctuation like decimals and dashes
        denoised = cv2.fastNlMeansDenoising(gray, h=8)
        # Mild adaptive thresholding works better than hard threshold on shadows
        thresh = cv2.adaptiveThreshold(
            denoised,
            255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY,
            31,
            11,
        )
        return Image.fromarray(thresh)

    # Pillow-only fallback
    gray = ImageOps.grayscale(img)
    return ImageOps.autocontrast(gray)


def _extract_with_confidence(image: Image.Image) -> tuple[str, float, list[dict[str, Any]]]:
    """Run pytesseract and reconstruct text lines while computing word confidence."""
    config = "--oem 3 --psm 6"
    data = pytesseract.image_to_data(
        image, output_type=pytesseract.Output.DICT, config=config
    )

    lines: dict[tuple[int, int, int], list[tuple[int, str]]] = {}
    confidences: list[float] = []
    low_conf_words: list[dict[str, Any]] = []

    count = len(data.get("text", []))
    for i in range(count):
        word = (data["text"][i] or "").strip()
        if not word:
            continue
        try:
            conf = float(data["conf"][i])
        except (ValueError, TypeError):
            conf = -1.0

        if conf >= 0:
            confidences.append(conf)
            if conf < 60:
                low_conf_words.append({"word": word, "confidence": round(conf, 1)})

        key = (
            int(data.get("block_num", [0] * count)[i]),
            int(data.get("par_num", [0] * count)[i]),
            int(data.get("line_num", [0] * count)[i]),
        )
        left = int(data.get("left", [0] * count)[i])
        lines.setdefault(key, []).append((left, word))

    ordered_lines: list[str] = []
    for key in sorted(lines.keys()):
        words = sorted(lines[key], key=lambda item: item[0])
        ordered_lines.append(" ".join(w for _, w in words))

    text = "\n".join(ordered_lines).strip()
    mean_conf = round(sum(confidences) / len(confidences), 1) if confidences else 0.0
    return text, mean_conf, low_conf_words[:25]


def run_ocr_on_image(
    image_or_path: str | Path | Image.Image,
    configured_cmd: str = "",
    low_conf_threshold: float = 70.0,
) -> dict[str, Any]:
    """Perform OCR on an image file path or PIL Image instance.

    Returns a dictionary containing:
        text, confidence, low_confidence_words, ocr_available, warnings, error
    """
    available, exe = is_ocr_available(configured_cmd)
    if not available:
        return {
            "text": "",
            "confidence": None,
            "low_confidence_words": [],
            "ocr_available": False,
            "warnings": [
                "Tesseract OCR is not installed on this server. "
                "Automatic text extraction from scanned PDFs and images is unavailable; "
                "please install Tesseract OCR or enter the invoice details manually below."
            ],
            "error": "Tesseract OCR executable not found.",
        }

    warnings: list[str] = []
    try:
        if isinstance(image_or_path, (str, Path)):
            with Image.open(image_or_path) as raw_img:
                processed = _preprocess_image(raw_img)
        else:
            processed = _preprocess_image(image_or_path)

        # Try preprocessed image first; if confidence is very weak, also check raw grayscale
        text, confidence, low_words = _extract_with_confidence(processed)

        if isinstance(image_or_path, (str, Path)):
            with Image.open(image_or_path) as raw_img:
                raw_gray = ImageOps.grayscale(ImageOps.exif_transpose(raw_img))
                alt_text, alt_conf, alt_low = _extract_with_confidence(raw_gray)
        else:
            raw_gray = ImageOps.grayscale(ImageOps.exif_transpose(image_or_path))
            alt_text, alt_conf, alt_low = _extract_with_confidence(raw_gray)

        # Pick whichever pass produced richer, more confident OCR output
        if (alt_conf > confidence and len(alt_text) >= len(text) * 0.8) or (
            len(text) < 20 and len(alt_text) > len(text)
        ):
            text, confidence, low_words = alt_text, alt_conf, alt_low

        if not text:
            warnings.append(
                "OCR completed but detected no readable text. Please check image quality "
                "or enter the fields manually."
            )
        elif confidence < low_conf_threshold:
            warnings.append(
                f"Low OCR confidence ({confidence:.1f}% < {low_conf_threshold:.0f}%). "
                "Please carefully verify all extracted numbers, dates, and vendor details."
            )

        return {
            "text": text,
            "confidence": confidence,
            "low_confidence_words": low_words,
            "ocr_available": True,
            "tesseract_path": exe,
            "warnings": warnings,
            "error": None,
        }
    except Exception as exc:
        return {
            "text": "",
            "confidence": None,
            "low_confidence_words": [],
            "ocr_available": True,
            "warnings": [f"OCR processing failed: {exc}"],
            "error": str(exc),
        }
