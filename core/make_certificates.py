"""
Certificate generator v2 - The Literature Club, GGITS
Everything on the certificate comes from the Excel sheet.

SETUP (one time):   pip install pillow pandas openpyxl

FOLDER LAYOUT:
    make_certificates.py
    students.xlsx            <- columns: Name | Branch | Competition | Date
    logos/ggits.png, logos/ggct.png, logos/ggce.png
    signatures/              <- later: training_head.png, principal.png (transparent PNGs)

USAGE:
    python make_certificates.py                  # every row of students.xlsx
    python make_certificates.py --name "Riya Sharma" --branch "CSE" --competition "Ad Mad Show" --date "08 December 2026"
"""
import argparse
import math
import os
import re
import sys
from datetime import datetime

import pandas as pd
from PIL import Image, ImageDraw, ImageFont

BASE_DIR = os.path.dirname(os.path.abspath(__file__))   # folder where this script lives


def P(path):
    """Make a path relative to the script's folder (works from any terminal location)."""
    path = path.replace("/", os.sep)
    return path if os.path.isabs(path) else os.path.join(BASE_DIR, path)


# ======================= SETTINGS YOU CAN EDIT =======================
EXCEL_FILE   = "students.xlsx"
OUTPUT_DIR   = "certificates"

CLUB_LINE    = "THE LITERATURE CLUB"
COLLEGE_LINE = "GYAN GANGA INSTITUTE OF TECHNOLOGY AND SCIENCES"
SERIAL_PREFIX = "LC"                      # certificate numbers look like LC-001, LC-002 ...
ORGANISER = "The Literature Club, GGITS"  # used in "organised by ..."
INSTITUTE_SHORT = "GGITS"                 # printed under signer designations

# Used only when a cell is empty in Excel
DEFAULT_COMPETITION = "Ad Mad Show"
DEFAULT_EVENT_DATE  = "08 December 2026"
ISSUE_DATE = None                         # None = today's date. Or e.g. "10 December 2026"

LOGOS = ["logos/ggits.png", "logos/ggct.png", "logos/ggce.png"]    # left -> right, one row
WATERMARK_LOGO = "logos/gyanganga_watermark.png"   # faint logo behind the text ("" to disable)
WATERMARK_OPACITY = 0.07                  # 0 = invisible, 1 = full colour
WATERMARK_WIDTH = 1900                    # pixels on the 3508 px wide page

# Signature images (transparent PNG). Set to None to draw a demo scribble instead.
SIGN_TRAINING_HEAD = "signatures/training_head.png"
SIGN_PRINCIPAL     = "signatures/principal.png"
TRAINING_HEAD_NAME = "Mukta Dengra"      # printed under the signature ("" to hide)
HELD_LINE = "organised by {organiser}, held on {date}."   # line under the event name; {organiser} {date} {competition}
PRINCIPAL_NAME     = ""                  # e.g. "Dr. Name Surname" - add when you want it printed

# Colours
NAVY  = (20, 38, 88)
NAVY2 = (12, 24, 62)       # darker navy for ribbon tails
GOLD  = (184, 142, 50)
DARK  = (35, 35, 35)
GREY  = (105, 105, 105)
PAPER = (255, 255, 255)

W, H = 3508, 2480          # A4 landscape, 300 DPI
# =====================================================================


_BUILTIN_FONTS = {}


def _builtin_font(candidates, size):
    """Times / Helvetica look-alikes that ship with PyMuPDF - used where the system has no such fonts
    (for example on serverless hosts), so certificates look the same everywhere."""
    import io
    import pymupdf
    first = os.path.basename(candidates[0]).lower()
    sans = "arial" in first or "helvet" in first or "sans" in first
    bold = "bd" in first or "bold" in first or first.startswith("timesbi")
    ital = "italic" in first or first in ("timesi.ttf", "timesbi.ttf") or "chancery" in first
    code = ("hebo" if bold else "helv") if sans else {(0, 0): "tiro", (1, 0): "tibo", (0, 1): "tiit", (1, 1): "tibi"}[
        (int(bold), int(ital))]
    if code not in _BUILTIN_FONTS:
        _BUILTIN_FONTS[code] = pymupdf.Font(code).buffer
    return ImageFont.truetype(io.BytesIO(_BUILTIN_FONTS[code]), size)


def find_font(candidates, size):
    for path in candidates:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    try:
        return _builtin_font(candidates, size)
    except Exception:
        return ImageFont.load_default(size)


LIB = "/usr/share/fonts/truetype/liberation/LiberationSerif-"
REG  = ["times.ttf", "Times New Roman.ttf", "LiberationSerif-Regular.ttf", LIB + "Regular.ttf", "DejaVuSerif.ttf"]
BOLD = ["timesbd.ttf", "Times New Roman Bold.ttf", "LiberationSerif-Bold.ttf", LIB + "Bold.ttf", "DejaVuSerif-Bold.ttf"]
ITAL = ["timesi.ttf", "Times New Roman Italic.ttf", "LiberationSerif-Italic.ttf", LIB + "Italic.ttf", "DejaVuSerif-Italic.ttf"]
BOLDITAL = ["timesbi.ttf", "Times New Roman Bold Italic.ttf", "LiberationSerif-BoldItalic.ttf",
            LIB + "BoldItalic.ttf", "DejaVuSerif-BoldItalic.ttf"]


def tw(draw, text, font):
    return draw.textlength(text, font=font)


def centered(draw, text, y, font, fill, cx=W // 2, spacing=0):
    if spacing:
        total = sum(tw(draw, c, font) + spacing for c in text) - spacing
        x = cx - total / 2
        for c in text:
            draw.text((x, y), c, font=font, fill=fill)
            x += tw(draw, c, font) + spacing
    else:
        draw.text((cx - tw(draw, text, font) / 2, y), text, font=font, fill=fill)


class _Keep(dict):
    def __missing__(self, key):          # unknown {placeholder} stays as typed
        return "{" + key + "}"


def held_text(date, competition=""):
    """The 'organised by ..., held on ...' line, from the editable HELD_LINE wording."""
    return (HELD_LINE or "").format_map(_Keep(organiser=ORGANISER, date=date, competition=competition)).strip()


def fit_font(draw, text, candidates, start, max_w):
    size = start
    while size > 30:
        f = find_font(candidates, size)
        if tw(draw, text, f) <= max_w:
            return f
        size -= 4
    return find_font(candidates, size)


# ---------------------------- decoration ----------------------------
def draw_border(draw):
    draw.rectangle([55, 55, W - 55, H - 55], outline=NAVY, width=16)
    draw.rectangle([92, 92, W - 92, H - 92], outline=GOLD, width=6)
    draw.rectangle([115, 115, W - 115, H - 115], outline=NAVY, width=3)
    # concentric quarter-circle corner ornaments
    corners = [((115, 115), 0), ((W - 115, 115), 90), ((W - 115, H - 115), 180), ((115, H - 115), 270)]
    for (cx, cy), start in corners:
        for r, wd in [(95, 6), (130, 4), (165, 3)]:
            draw.arc([cx - r, cy - r, cx + r, cy + r], start, start + 90, fill=GOLD, width=wd)
        draw.ellipse([cx - 24, cy - 24, cx + 24, cy + 24], fill=GOLD, outline=NAVY, width=4)


def load_asset(path, mode="RGB"):
    """Find an image: 1) given folder  2) next to the script  3) copy built into this script."""
    import base64, io
    key = os.path.basename(path)
    if os.path.isabs(path):
        return Image.open(path).convert(mode) if os.path.exists(path) else None
    for cand in (P(path), os.path.join(BASE_DIR, key)):
        if os.path.exists(cand):
            return Image.open(cand).convert(mode)
    if key in EMBEDDED_LOGOS:
        return Image.open(io.BytesIO(base64.b64decode(EMBEDDED_LOGOS[key]))).convert(mode)
    return None


def load_logo(path):
    return load_asset(path, "RGB")


def draw_watermark(img):
    """Faint logo centred behind the body text. Transparent PNGs keep their shape (no box around them)."""
    lg = load_asset(WATERMARK_LOGO, "RGBA") if WATERMARK_LOGO else None
    if lg is None:
        return
    lg = lg.resize((WATERMARK_WIDTH, int(lg.height * WATERMARK_WIDTH / lg.width)), Image.LANCZOS)
    alpha = lg.getchannel("A").point(lambda v: int(v * WATERMARK_OPACITY))
    lg.putalpha(alpha)
    img.paste(lg, ((W - lg.width) // 2, 1310 - lg.height // 2), lg)


def paste_logos(img, y_top, height=320, gap=190):
    logos = []
    for p in LOGOS:
        lg = load_logo(p)
        if lg is None:
            continue
        logos.append(lg.resize((int(lg.width * height / lg.height), height), Image.LANCZOS))
    if not logos:
        return
    total = sum(l.width for l in logos) + gap * (len(logos) - 1)
    x = (W - total) // 2
    for lg in logos:
        img.paste(lg, (x, y_top))
        x += lg.width + gap


def draw_banner(draw, text, y0, y1, half=1120):
    x0, x1 = W // 2 - half, W // 2 + half
    mid = (y0 + y1) // 2 + 28
    # ribbon tails (behind)
    draw.polygon([(x0 - 140, y0 + 28), (x0 + 40, y0 + 28), (x0 + 40, y1 + 28), (x0 - 140, y1 + 28),
                  (x0 - 90, mid)], fill=NAVY2)
    draw.polygon([(x1 + 140, y0 + 28), (x1 - 40, y0 + 28), (x1 - 40, y1 + 28), (x1 + 140, y1 + 28),
                  (x1 + 90, mid)], fill=NAVY2)
    # main band
    draw.rectangle([x0, y0, x1, y1], fill=NAVY)
    draw.rectangle([x0 + 14, y0 + 14, x1 - 14, y1 - 14], outline=GOLD, width=4)
    f = find_font(BOLD, 92)
    centered(draw, text, y0 + (y1 - y0 - 92) // 2 - 12, f, (255, 255, 255), spacing=8)


def divider(draw, y, half=520):
    cx = W // 2
    draw.line([(cx - half, y), (cx - 40, y)], fill=GOLD, width=5)
    draw.line([(cx + 40, y), (cx + half, y)], fill=GOLD, width=5)
    d = 20
    draw.polygon([(cx, y - d), (cx + d, y), (cx, y + d), (cx - d, y)], fill=GOLD)


def demo_signature(draw, cx, base_y, width=520):
    pts = []
    for i in range(260):
        t = i / 259
        x = cx - width / 2 + t * width
        y = base_y - 20 - 70 * math.sin(t * 9) * math.exp(-1.2 * t) - 25 * math.sin(t * 22) * (1 - t)
        pts.append((x, y))
    draw.line(pts, fill=(20, 30, 110), width=6, joint="curve")
    draw.line([(cx - width / 2 + 60, base_y - 12), (cx + width / 2 - 40, base_y - 55)], fill=(20, 30, 110), width=5)


def signature(img, draw, path, cx, base_y, box_w=600, box_h=270):
    s = load_asset(path, "RGBA") if path else None
    if s is None:                    # no signature image: leave the line empty for signing by hand
        return
    scale = min(box_w / s.width, box_h / s.height)
    s = s.resize((int(s.width * scale), int(s.height * scale)), Image.LANCZOS)
    img.paste(s, (int(cx - s.width / 2), base_y - s.height - 4), s)


# ---------------------------- certificate ----------------------------
def safe_filename(s):
    return re.sub(r"[^A-Za-z0-9._ -]", "", s).strip().replace(" ", "_") or "certificate"


def make_certificate(name, branch="", competition="", date="", serial=None, out_dir=OUTPUT_DIR,
                     title="CERTIFICATE OF PARTICIPATION", intro="This is to certify that",
                     body_line=None, serial_tag=""):
    competition = competition or DEFAULT_COMPETITION
    date = date or DEFAULT_EVENT_DATE
    issue = ISSUE_DATE or datetime.today().strftime("%d %B %Y")

    img = Image.new("RGB", (W, H), PAPER)
    draw = ImageDraw.Draw(img)
    draw_border(draw)
    draw_watermark(img)
    draw = ImageDraw.Draw(img)

    # header
    centered(draw, CLUB_LINE, 175, find_font(BOLD, 120), NAVY, spacing=14)
    centered(draw, COLLEGE_LINE, 330, find_font(BOLD, 66), GOLD, spacing=6)
    paste_logos(img, 440)
    draw = ImageDraw.Draw(img)

    # title banner
    draw_banner(draw, title, 800, 960)

    # body
    centered(draw, intro, 1030, find_font(ITAL, 66), GREY)
    nf = fit_font(draw, name, BOLDITAL, 160, W - 800)
    centered(draw, name, 1110, nf, DARK)
    draw.line([(W // 2 - 950, 1330), (W // 2 + 950, 1330)], fill=NAVY, width=4)

    branch_txt = branch if branch else "______________"
    body = find_font(REG, 64)
    line = body_line or "has successfully participated in the competition"
    centered(draw, line, 1375, fit_font(draw, line, REG, 64, W - 600), DARK)

    cf = fit_font(draw, f"\u201c{competition}\u201d", BOLD, 105, W - 800)
    centered(draw, f"\u201c{competition}\u201d", 1475, cf, NAVY)
    divider(draw, 1650)
    held = held_text(date, competition)
    centered(draw, held, 1700, fit_font(draw, held, REG, 64, W - 600), DARK)

    # signatures
    base_y = 2050
    cols = [W // 2 - 950, W // 2, W // 2 + 950]
    signature(img, draw, SIGN_TRAINING_HEAD, cols[0], base_y)
    signature(img, draw, SIGN_PRINCIPAL, cols[1], base_y)
    draw = ImageDraw.Draw(img)
    centered(draw, issue, base_y - 75, find_font(BOLD, 64), DARK, cx=cols[2])
    for cx in cols:
        draw.line([(cx - 330, base_y), (cx + 330, base_y)], fill=DARK, width=4)
    lab, sub = find_font(BOLD, 56), find_font(REG, 48)

    def sign_label(cx, designation, person):
        if person:      # name in bold, designation below
            centered(draw, person, base_y + 25, lab, NAVY, cx=cx)
            centered(draw, f"{designation}, {INSTITUTE_SHORT}", base_y + 90, sub, GREY, cx=cx)
        else:
            centered(draw, designation, base_y + 25, lab, NAVY, cx=cx)
            centered(draw, INSTITUTE_SHORT, base_y + 90, sub, GREY, cx=cx)

    sign_label(cols[0], "Training Head", TRAINING_HEAD_NAME)
    sign_label(cols[1], "Principal", PRINCIPAL_NAME)
    centered(draw, "Date of Issue", base_y + 25, lab, NAVY, cx=cols[2])

    if serial:
        draw.text((340, H - 205), f"Certificate No: {SERIAL_PREFIX}-{serial_tag}{serial:03d}", font=find_font(REG, 44), fill=GREY)

    out_dir = P(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    fname = f"{serial:03d}_{safe_filename(name)}.pdf" if serial else f"{safe_filename(name)}.pdf"
    out = os.path.join(out_dir, fname)
    img.save(out, "PDF", resolution=300.0)
    return out


# ---------------------------- Excel handling ----------------------------
ALIASES = {
    "name": "name", "student name": "name", "participant": "name",
    "branch": "branch", "department": "branch",
    "competition": "competition", "competition name": "competition", "event": "competition",
    "date": "date", "event date": "date",
    "email": "email", "e-mail": "email", "email id": "email", "email address": "email", "mail": "email",
    "rank": "rank", "position": "rank",
}


def clean(v):
    return "" if pd.isna(v) else (v.strftime("%d %B %Y") if hasattr(v, "strftime") else str(v).strip())


MANIFEST_FIELDS = ["Type", "Name", "Email", "Competition", "Rank", "RankText", "Date", "File"]


def write_manifest(rows, out_dir):
    """manifest.csv tells send_certificates.py which PDF belongs to which email."""
    import csv
    path = os.path.join(P(out_dir), "manifest.csv")
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=MANIFEST_FIELDS)
        w.writeheader()
        w.writerows(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name")
    ap.add_argument("--branch", default="")
    ap.add_argument("--competition", default="")
    ap.add_argument("--date", default="")
    a = ap.parse_args()

    if a.name:
        print("Created:", make_certificate(a.name.strip(), a.branch, a.competition, a.date))
        return

    excel = P(EXCEL_FILE)
    if not os.path.exists(excel):
        found = [f for f in os.listdir(BASE_DIR) if f.lower().endswith((".xlsx", ".xls")) and not f.startswith("~$")]
        if len(found) == 1:                      # only one Excel file here -> use it
            excel = os.path.join(BASE_DIR, found[0])
        else:
            sys.exit(f"Excel file not found.\nLooking in: {BASE_DIR}\n"
                     f"Files found there: {os.listdir(BASE_DIR)}\n"
                     f"Put your sheet in that folder and name it '{EXCEL_FILE}'.")
    print(f"Reading: {excel}")
    df = pd.read_excel(excel)
    df.columns = [ALIASES.get(str(c).strip().lower(), str(c).strip().lower()) for c in df.columns]
    if "name" not in df.columns:
        sys.exit("Excel must have a 'Name' column.")

    n = 0
    manifest = []
    seen = set()
    for _, r in df.iterrows():
        name = clean(r["name"])
        if not name:
            continue
        get = lambda c: clean(r[c]) if c in df.columns else ""
        comp = get("competition") or DEFAULT_COMPETITION
        key = (name.lower(), comp.lower())
        if key in seen:                           # same student + same competition twice
            print(f"  [skipped duplicate row] {name} - {comp}")
            continue
        seen.add(key)
        n += 1
        out = make_certificate(name, get("branch"), comp, get("date"), serial=n)
        manifest.append({"Type": "participation", "Name": name, "Email": get("email"),
                         "Competition": comp, "Rank": "", "RankText": "",
                         "Date": get("date") or DEFAULT_EVENT_DATE, "File": os.path.basename(out)})
        print(f"[{n}] {name}")
    write_manifest(manifest, OUTPUT_DIR)
    print(f"\nDone! {n} certificates saved in: {P(OUTPUT_DIR)}")


# Images are read from logos/ and signatures/ next to this file.
EMBEDDED_LOGOS = {}


if __name__ == "__main__":
    main()
