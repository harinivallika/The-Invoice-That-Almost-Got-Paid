"""Configuration settings for Smart Invoice Validator.

All sensitive or environment-specific values can be overridden via environment
variables. No API keys, passwords, or external service credentials are used.
"""

import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _load_or_create_secret_key() -> str:
    """Return SECRET_KEY from environment or a persisted local random key."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key

    key_dir = BASE_DIR / "database"
    key_dir.mkdir(parents=True, exist_ok=True)
    key_file = key_dir / ".secret_key"
    if key_file.exists():
        stored = key_file.read_text(encoding="utf-8").strip()
        if len(stored) >= 32:
            return stored

    generated = secrets.token_hex(32)
    try:
        key_file.write_text(generated, encoding="utf-8")
    except OSError:
        # Read-only filesystem fallback: ephemeral per-process key
        pass
    return generated


class Config:
    """Base application configuration."""

    SECRET_KEY = _load_or_create_secret_key()

    # Storage paths
    DATABASE_PATH = Path(
        os.environ.get("DATABASE_PATH", str(BASE_DIR / "database" / "invoices.db"))
    )
    UPLOAD_FOLDER = Path(os.environ.get("UPLOAD_FOLDER", str(BASE_DIR / "uploads")))
    TEST_DATA_FOLDER = Path(
        os.environ.get("TEST_DATA_FOLDER", str(BASE_DIR / "test_data"))
    )

    # Upload restrictions
    ALLOWED_EXTENSIONS = {"pdf", "png", "jpg", "jpeg"}
    MAX_CONTENT_LENGTH = int(os.environ.get("MAX_UPLOAD_BYTES", 16 * 1024 * 1024))  # 16 MB

    # Extraction & OCR settings
    MIN_TEXT_LENGTH_FOR_DIGITAL_PDF = int(
        os.environ.get("MIN_TEXT_LENGTH_FOR_DIGITAL_PDF", "40")
    )
    OCR_DPI = int(os.environ.get("OCR_DPI", "250"))
    OCR_LOW_CONFIDENCE_THRESHOLD = float(
        os.environ.get("OCR_LOW_CONFIDENCE_THRESHOLD", "70.0")
    )
    TESSERACT_CMD = os.environ.get("TESSERACT_CMD", "")

    # Validation & risk settings
    MATH_TOLERANCE = float(os.environ.get("MATH_TOLERANCE", "0.02"))
    ROUNDING_WARNING_TOLERANCE = float(
        os.environ.get("ROUNDING_WARNING_TOLERANCE", "0.10")
    )
    DUPLICATE_SIMILARITY_THRESHOLD = float(
        os.environ.get("DUPLICATE_SIMILARITY_THRESHOLD", "0.78")
    )
    DUPLICATE_DATE_WINDOW_DAYS = int(
        os.environ.get("DUPLICATE_DATE_WINDOW_DAYS", "7")
    )
    HIGH_VALUE_THRESHOLD = float(os.environ.get("HIGH_VALUE_THRESHOLD", "25000.0"))
    MAX_FUTURE_DAYS = int(os.environ.get("MAX_FUTURE_DAYS", "7"))
    STALE_INVOICE_DAYS = int(os.environ.get("STALE_INVOICE_DAYS", "365"))
    MAX_REASONABLE_TAX_RATE = float(os.environ.get("MAX_REASONABLE_TAX_RATE", "35.0"))

    # Currency display fallback (used only when formatting totals without explicit currency)
    FALLBACK_DISPLAY_CURRENCY = os.environ.get("FALLBACK_DISPLAY_CURRENCY", "GBP")

    # Pagination
    HISTORY_PER_PAGE = int(os.environ.get("HISTORY_PER_PAGE", "25"))


class TestConfig(Config):
    """Configuration overrides used during automated testing."""

    TESTING = True
    WTF_CSRF_ENABLED = False
