"""Diagnostic runner over all sample invoices in test_data/."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from modules.pdf_extractor import extract_document_text
from modules.invoice_parser import parse_invoice_text
from modules.duplicate_detector import detect_duplicates
from modules.validator import validate_invoice
from modules.risk_assessment import assess_risk

seen = []
for idx, p in enumerate(sorted(Path("test_data").iterdir()), 1):
    if p.suffix.lower() not in {".pdf", ".png", ".jpg", ".jpeg"}:
        continue
    ext = p.suffix.lstrip(".").lower()
    ex = extract_document_text(p, ext)
    pa = parse_invoice_text(ex["text"], ex["method"], ex["ocr_confidence"])
    payload = dict(pa, extraction_method=ex["method"], ocr_confidence=ex["ocr_confidence"], file_hash=f"h{idx}")
    dups = detect_duplicates(payload, seen)
    val = validate_invoice(payload, dups)
    risk = assess_risk(val)
    print("=" * 72)
    print(f"{p.name} --> {risk['status']} ({risk['label']}, score={risk['risk_score']})")
    print("  method:", ex["method"], "| ocr_conf:", ex["ocr_confidence"])
    print("  vendor:", repr(pa["vendor_name"]), "| addr:", repr(pa["vendor_address"]))
    print("  inv#:", repr(pa["invoice_number"]), "| inv_date:", repr(pa["invoice_date"]), "| due:", repr(pa["due_date"]), "| po:", repr(pa["po_number"]))
    print("  currency:", repr(pa["currency"]), "| sub:", pa["subtotal"], "| tax:", pa["tax"], "| rate:", pa["tax_rate"], "| total:", pa["total"])
    print("  items:", len(pa["line_items"]))
    for it in pa["line_items"]:
        print("    -", it)
    print("  dups:", [(d["match_type"], d["invoice_number"], d["match_score"]) for d in dups])
    print("  non-pass checks:", [(c["code"], c["severity"]) for c in val["checks"] if c["severity"] != "pass"])
    if not pa["vendor_name"] or not pa["invoice_number"]:
        print("  RAW TEXT PREVIEW:", repr(ex["text"][:300]))
    payload["id"] = idx
    seen.append(payload)
