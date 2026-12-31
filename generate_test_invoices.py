"""Generate realistic sample invoice files in test_data/ for testing and demos.

Produces 8 varied invoices:
  01_normal_valid_invoice.pdf           -> Clean digital PDF (Expected: GREEN)
  02_missing_information_invoice.pdf    -> Missing PO, address, due date, currency (Expected: YELLOW)
  03_duplicate_of_normal_invoice.pdf    -> Duplicate of #01 (same vendor & inv #) (Expected: RED)
  04_incorrect_totals_invoice.pdf       -> Line-item, subtotal, tax & total errors (Expected: RED)
  05_messy_formatted_invoice.pdf        -> Informal labels, messy spacing, ambiguous date (Expected: YELLOW)
  06_near_duplicate_invoice.pdf         -> Slightly altered inv # with same vendor/total (Expected: YELLOW)
  07_scanned_image_invoice.png          -> Rasterized PNG invoice for OCR pipeline (Expected: YELLOW w/o Tesseract)
  08_suspicious_date_and_round_sum.pdf  -> Due date < invoice date + vague £10k sum (Expected: RED)
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

OUT_DIR = Path(__file__).resolve().parent.parent / "test_data"


def _draw_standard_header(c: canvas.Canvas, vendor: str, address_lines: list[str], title: str = "TAX INVOICE") -> float:
    width, height = A4
    # Navy header strip
    c.setFillColor(colors.HexColor("#1E3A8A"))
    c.rect(0, height - 30 * mm, width, 30 * mm, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 17)
    c.drawString(20 * mm, height - 18 * mm, vendor)
    c.setFont("Helvetica-Bold", 13)
    c.drawRightString(width - 20 * mm, height - 18 * mm, title)

    y = height - 42 * mm
    c.setFillColor(colors.HexColor("#334155"))
    c.setFont("Helvetica", 9.5)
    for line in address_lines:
        c.drawString(20 * mm, y, line)
        y -= 4.8 * mm
    return y


def _draw_meta_block(c: canvas.Canvas, pairs: list[tuple[str, str]], start_y: float) -> float:
    width, _ = A4
    y = start_y
    for label, value in pairs:
        c.setFillColor(colors.HexColor("#64748B"))
        c.setFont("Helvetica-Bold", 9.5)
        c.drawString(118 * mm, y, label)
        c.setFillColor(colors.HexColor("#0F172A"))
        c.setFont("Helvetica", 9.5)
        c.drawString(153 * mm, y, value)
        y -= 5.2 * mm
    return y


def _draw_table(c: canvas.Canvas, rows: list[tuple[str, str, str, str]], start_y: float, currency_sym: str = "£") -> float:
    width, _ = A4
    y = start_y
    c.setFillColor(colors.HexColor("#F1F5F9"))
    c.rect(20 * mm, y - 2 * mm, width - 40 * mm, 8 * mm, fill=1, stroke=0)
    c.setFillColor(colors.HexColor("#0F172A"))
    c.setFont("Helvetica-Bold", 9.5)
    c.drawString(23 * mm, y, "Description")
    c.drawRightString(125 * mm, y, "Qty")
    c.drawRightString(155 * mm, y, "Unit Price")
    c.drawRightString(187 * mm, y, "Amount")
    y -= 9 * mm

    c.setFont("Helvetica", 9.5)
    for desc, qty, price, amt in rows:
        c.setFillColor(colors.HexColor("#1E293B"))
        c.drawString(23 * mm, y, desc)
        c.drawRightString(125 * mm, y, qty)
        c.drawRightString(155 * mm, y, f"{currency_sym}{price}" if currency_sym else price)
        c.drawRightString(187 * mm, y, f"{currency_sym}{amt}" if currency_sym else amt)
        c.setStrokeColor(colors.HexColor("#E2E8F0"))
        c.line(20 * mm, y - 3 * mm, width - 20 * mm, y - 3 * mm)
        y -= 8.5 * mm
    return y


def _draw_totals(c: canvas.Canvas, lines: list[tuple[str, str, bool]], start_y: float) -> float:
    y = start_y
    for label, val, bold in lines:
        c.setFont("Helvetica-Bold" if bold else "Helvetica", 10.5 if bold else 9.5)
        c.setFillColor(colors.HexColor("#1E3A8A") if bold else colors.HexColor("#334155"))
        c.drawRightString(155 * mm, y, label)
        c.setFillColor(colors.HexColor("#0F172A"))
        c.drawRightString(187 * mm, y, val)
        y -= 6.5 * mm
    return y


def make_01_normal() -> Path:
    path = OUT_DIR / "01_normal_valid_invoice.pdf"
    c = canvas.Canvas(str(path), pagesize=A4)
    _, h = A4
    y = _draw_standard_header(
        c,
        "Oakridge Civil Engineering Ltd",
        [
            "14 Station Road",
            "Manchester M1 2WD",
            "United Kingdom",
            "Email: accounts@oakridge-civil.example",
        ],
    )
    _draw_meta_block(
        c,
        [
            ("Invoice No:", "INV-2026-0142"),
            ("Invoice Date:", "2026-12-10"),
            ("Due Date:", "2027-01-09"),
            ("PO Number:", "PO-CC-8841"),
        ],
        h - 42 * mm,
    )
    c.setFillColor(colors.HexColor("#64748B"))
    c.setFont("Helvetica-Bold", 9)
    c.drawString(20 * mm, y - 6 * mm, "BILL TO:")
    c.setFillColor(colors.HexColor("#0F172A"))
    c.setFont("Helvetica", 9.5)
    c.drawString(20 * mm, y - 11 * mm, "City Council Accounts Payable")
    c.drawString(20 * mm, y - 15.8 * mm, "Civic Hall, High Street, Manchester M2 5DB")

    y = _draw_table(
        c,
        [
            ("Road surface patching - Zone B", "12", "180.00", "2,160.00"),
            ("Safety bollard installation", "8", "95.50", "764.00"),
            ("Traffic management barrier hire", "5", "65.00", "325.00"),
        ],
        y - 30 * mm,
        "£",
    )
    y = _draw_totals(
        c,
        [
            ("Subtotal:", "£3,249.00", False),
            ("VAT (20%):", "£649.80", False),
            ("Grand Total:", "£3,898.80", True),
        ],
        y - 8 * mm,
    )
    c.setFillColor(colors.HexColor("#64748B"))
    c.setFont("Helvetica", 8.5)
    c.drawString(20 * mm, 25 * mm, "Payment Terms: Net 30 days. Quote invoice number on remittance.")
    c.save()
    return path


def make_02_missing_info() -> Path:
    path = OUT_DIR / "02_missing_information_invoice.pdf"
    c = canvas.Canvas(str(path), pagesize=A4)
    _, h = A4
    y = _draw_standard_header(
        c,
        "Greenfield Landscaping Services",
        ["Email: billing@greenfield-land.example"],
        title="INVOICE",
    )
    # Intentionally omit Due Date, PO Number, Vendor Address, Currency Symbol
    _draw_meta_block(
        c,
        [
            ("Invoice No:", "GL-774"),
            ("Invoice Date:", "2026-12-15"),
        ],
        h - 42 * mm,
    )
    c.setFillColor(colors.HexColor("#0F172A"))
    c.setFont("Helvetica-Bold", 9)
    c.drawString(20 * mm, y - 8 * mm, "Bill To: City Council Parks Department")

    y = _draw_table(
        c,
        [
            ("Winter tree pruning - Memorial Park", "10", "55.00", "550.00"),
            ("Green waste removal", "1", "150.00", "150.00"),
        ],
        y - 24 * mm,
        currency_sym="",  # Currency intentionally omitted!
    )
    _draw_totals(
        c,
        [
            ("Subtotal:", "700.00", False),
            ("Total:", "700.00", True),
        ],
        y - 8 * mm,
    )
    c.save()
    return path


def make_03_duplicate() -> Path:
    path = OUT_DIR / "03_duplicate_of_normal_invoice.pdf"
    c = canvas.Canvas(str(path), pagesize=A4)
    _, h = A4
    # Slightly different wording/layout ("LIMITED" instead of "Ltd", re-upload)
    y = _draw_standard_header(
        c,
        "OAKRIDGE CIVIL ENGINEERING LIMITED",
        [
            "14 Station Road, Manchester M1 2WD",
            "Accounts Receivable Copy - Re-sent",
        ],
        title="DUPLICATE COPY",
    )
    _draw_meta_block(
        c,
        [
            ("Invoice Number:", "INV-2026-0142"),
            ("Invoice Date:", "2026-12-10"),
            ("Due Date:", "2027-01-09"),
            ("PO Number:", "PO-CC-8841"),
        ],
        h - 42 * mm,
    )
    y = _draw_table(
        c,
        [
            ("Road surface patching - Zone B", "12", "180.00", "2,160.00"),
            ("Safety bollard installation", "8", "95.50", "764.00"),
            ("Traffic management barrier hire", "5", "65.00", "325.00"),
        ],
        y - 26 * mm,
        "£",
    )
    _draw_totals(
        c,
        [
            ("Subtotal:", "£3,249.00", False),
            ("VAT (20%):", "£649.80", False),
            ("Total Due:", "£3,898.80", True),
        ],
        y - 8 * mm,
    )
    c.save()
    return path


def make_04_incorrect_totals() -> Path:
    path = OUT_DIR / "04_incorrect_totals_invoice.pdf"
    c = canvas.Canvas(str(path), pagesize=A4)
    _, h = A4
    y = _draw_standard_header(
        c,
        "Beacon IT Supplies Inc",
        [
            "204 Victoria Park",
            "Bristol BS1 4TH",
            "United Kingdom",
        ],
    )
    _draw_meta_block(
        c,
        [
            ("Invoice No:", "BIT-2026-908"),
            ("Invoice Date:", "2026-12-18"),
            ("Due Date:", "2027-01-17"),
            ("PO Number:", "PO-IT-3320"),
        ],
        h - 42 * mm,
    )
    # Deliberate math errors:
    # 4 * 250.00 = 1,000.00, NOT 1,100.00!
    # True line sum = 1,450.00, stated subtotal = 1,550.00
    # 20% of 1,550.00 = 310.00, stated VAT = 290.00
    # Stated grand total = 2,050.00 (even 1,550 + 290 = 1,840!)
    y = _draw_table(
        c,
        [
            ("Desktop monitors 27-inch", "4", "250.00", "1,100.00"),
            ("Ergonomic keyboards", "5", "45.00", "225.00"),
            ("On-site setup support", "1", "125.00", "125.00"),
        ],
        y - 26 * mm,
        "£",
    )
    _draw_totals(
        c,
        [
            ("Subtotal:", "£1,550.00", False),
            ("VAT (20%):", "£290.00", False),
            ("Grand Total:", "£2,050.00", True),
        ],
        y - 8 * mm,
    )
    c.save()
    return path


def make_05_messy() -> Path:
    path = OUT_DIR / "05_messy_formatted_invoice.pdf"
    c = canvas.Canvas(str(path), pagesize=A4)
    _, h = A4
    c.setFont("Courier", 10.5)
    messy_lines = [
        "***  QUICK FIX PLUMBING & HEATING  ***",
        "   7 Mill Lane   Leeds LS1 6AA",
        "",
        "hey accounts team - here is the bill for last week's callout",
        "   inv # QF/88/2026        Issue Date: 03/04/2026",
        "   pay by: 03/05/2026",
        "",
        "items done:",
        "2 x emergency valve replacement @ 145.00 = 290.00",
        "3 x callout labour hrs @ 60.00 = 180.00",
        "",
        "   net total     £470.00",
        "   tax           £94.00",
        "   amount due    £564.00",
        "",
        "cheers, Dave",
    ]
    y = h - 30 * mm
    for line in messy_lines:
        c.drawString(18 * mm, y, line)
        y -= 7 * mm
    c.save()
    return path


def make_06_near_duplicate() -> Path:
    path = OUT_DIR / "06_near_duplicate_invoice.pdf"
    c = canvas.Canvas(str(path), pagesize=A4)
    _, h = A4
    y = _draw_standard_header(
        c,
        "Oakridge Civil Engineering Ltd",
        ["14 Station Road", "Manchester M1 2WD"],
        title="TAX INVOICE",
    )
    # Slightly changed invoice number (INV-2026-0142-A vs INV-2026-0142)
    _draw_meta_block(
        c,
        [
            ("Invoice No:", "INV-2026-0142-A"),
            ("Invoice Date:", "2026-12-12"),
            ("Due Date:", "2027-01-11"),
            ("PO Number:", "PO-CC-8841"),
        ],
        h - 42 * mm,
    )
    y = _draw_table(
        c,
        [
            ("Road surface patching - Zone B", "12", "180.00", "2,160.00"),
            ("Safety bollard installation", "8", "95.50", "764.00"),
            ("Traffic management barrier hire", "5", "65.00", "325.00"),
        ],
        y - 26 * mm,
        "£",
    )
    _draw_totals(
        c,
        [
            ("Subtotal:", "£3,249.00", False),
            ("VAT (20%):", "£649.80", False),
            ("Grand Total:", "£3,898.80", True),
        ],
        y - 8 * mm,
    )
    c.save()
    return path


def make_07_scanned_png() -> Path:
    path = OUT_DIR / "07_scanned_image_invoice.png"
    img = Image.new("RGB", (1240, 1754), color=(248, 249, 250))
    draw = ImageDraw.Draw(img)
    try:
        font_lg = ImageFont.truetype("arial.ttf", 40)
        font_md = ImageFont.truetype("arial.ttf", 26)
        font_sm = ImageFont.truetype("arial.ttf", 22)
    except OSError:
        font_lg = ImageFont.load_default()
        font_md = ImageFont.load_default()
        font_sm = ImageFont.load_default()

    draw.rectangle([0, 0, 1240, 160], fill=(30, 58, 138))
    draw.text((60, 55), "NORTHGATE PRINT & SIGNAGE LTD", fill=(255, 255, 255), font=font_lg)
    draw.text((940, 62), "INVOICE", fill=(224, 231, 255), font=font_md)

    y = 210
    lines = [
        "Unit 9, Industrial Estate, Birmingham B12 0XY",
        "",
        "Invoice No: NG-2026-441",
        "Invoice Date: 2026-12-20",
        "Due Date: 2027-01-19",
        "PO Number: PO-COM-512",
        "",
        "Bill To: City Council Communications Team",
        "",
        "Description                              Qty    Unit Price     Amount",
        "---------------------------------------------------------------------",
        "Public notice vinyl banners              10      £45.00        £450.00",
        "Council newsletter printing (2000)        1     £620.00        £620.00",
        "",
        "Subtotal: £1,070.00",
        "VAT (20%): £214.00",
        "Grand Total: £1,284.00",
    ]
    for line in lines:
        draw.text((70, y), line, fill=(15, 23, 42), font=font_md if "Total" in line or "Invoice" in line else font_sm)
        y += 52

    img.save(path, format="PNG")
    return path


def make_08_suspicious() -> Path:
    path = OUT_DIR / "08_suspicious_date_and_round_sum.pdf"
    c = canvas.Canvas(str(path), pagesize=A4)
    _, h = A4
    y = _draw_standard_header(
        c,
        "Metro Advisory LLC",
        ["PO Box 9912", "London EC1A 1BB"],
        title="INVOICE",
    )
    # Due date is BEFORE invoice date + round $10,000 vague charge
    _draw_meta_block(
        c,
        [
            ("Invoice No:", "INV-000"),
            ("Invoice Date:", "2026-12-22"),
            ("Due Date:", "2026-12-01"),
        ],
        h - 42 * mm,
    )
    y = _draw_table(
        c,
        [
            ("Services", "1", "10,000.00", "10,000.00"),
        ],
        y - 26 * mm,
        "£",
    )
    _draw_totals(
        c,
        [
            ("Subtotal:", "£10,000.00", False),
            ("Grand Total:", "£10,000.00", True),
        ],
        y - 8 * mm,
    )
    c.save()
    return path


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    builders = [
        make_01_normal,
        make_02_missing_info,
        make_03_duplicate,
        make_04_incorrect_totals,
        make_05_messy,
        make_06_near_duplicate,
        make_07_scanned_png,
        make_08_suspicious,
    ]
    for fn in builders:
        out = fn()
        print(f"Generated: {out.name} ({out.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
