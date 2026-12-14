"""
ACHIEVERS CERTIFICATE - The Literature Club, GGITS
Makes rank certificates (1st / 2nd / 3rd ...) from an Excel sheet.

KEEP THIS FILE IN THE SAME FOLDER AS make_certificates.py
(it re-uses its logos, signatures, fonts and settings).

EXCEL (achievers.xlsx) columns:
    Name | Branch | Competition | Rank | Date | Email
    Rank can be:  1, 2, 3 ...   or  1st / First / Winner / Runner-up / Special Mention ...

USAGE:
    python achievers_certificate.py
    python achievers_certificate.py --name "Riya Sharma" --branch CSE --competition "Ad Mad Show" --rank 1
"""
import argparse
import csv
import os
import re
import sys

try:
    import make_certificates as mc
except ImportError:
    sys.exit("Please keep achievers_certificate.py in the SAME folder as make_certificates.py")

import pandas as pd
from PIL import Image, ImageDraw
import math

# ======================= SETTINGS YOU CAN EDIT =======================
EXCEL_FILE = "achievers.xlsx"
OUTPUT_DIR = "achievers_certificates"
# (club name, logos, signatures, signer names, dates etc. come from make_certificates.py)
# =====================================================================

W, H = mc.W, mc.H
NAVY, GOLD, DARK, GREY, PAPER = mc.NAVY, mc.GOLD, mc.DARK, mc.GREY, mc.PAPER

# medal colours: (light, base, dark)
MEDALS = {
    1: ((248, 226, 125), (214, 176, 56), (160, 120, 25)),     # gold
    2: ((244, 244, 247), (192, 195, 202), (130, 134, 144)),   # silver
    3: ((236, 178, 120), (205, 127, 50), (140, 80, 28)),      # bronze
}
OTHER = ((46, 70, 128), (20, 38, 88), (10, 20, 55))           # navy (other ranks / special mentions)

ORDINALS = {1: "First", 2: "Second", 3: "Third", 4: "Fourth", 5: "Fifth",
            6: "Sixth", 7: "Seventh", 8: "Eighth", 9: "Ninth", 10: "Tenth"}
WORD_RANKS = {"first": 1, "winner": 1, "champion": 1, "second": 2, "runner up": 2, "runner-up": 2,
              "runnerup": 2, "first runner up": 2, "third": 3, "second runner up": 3,
              "fourth": 4, "fifth": 5}


def parse_rank(value):
    """Returns (number or None, label shown on certificate)."""
    v = str(value).strip()
    if re.fullmatch(r"\d+(\.0+)?", v):
        n = int(float(v))
        return n, f"{ORDINALS.get(n, str(n) + 'th')} Position"
    m = re.fullmatch(r"(\d+)\s*(st|nd|rd|th)", v.lower())
    if m:
        n = int(m.group(1))
        return n, f"{ORDINALS.get(n, str(n) + 'th')} Position"
    if v.lower() in WORD_RANKS:
        n = WORD_RANKS[v.lower()]
        return n, f"{ORDINALS.get(n, str(n) + 'th')} Position"
    return None, v.title()          # custom label, e.g. "Special Mention"


# ---------------------------- drawing helpers ----------------------------
def draw_frame(draw):
    draw.rectangle([0, 0, W, H], fill=NAVY)
    draw.rectangle([60, 60, W - 60, H - 60], outline=GOLD, width=5)
    draw.rectangle([120, 120, W - 120, H - 120], fill=PAPER)
    draw.rectangle([150, 150, W - 150, H - 150], outline=GOLD, width=8)
    draw.rectangle([180, 180, W - 180, H - 180], outline=NAVY, width=3)
    for (x, y), start in [((180, 180), 0), ((W - 180, 180), 90), ((W - 180, H - 180), 180), ((180, H - 180), 270)]:
        for r, wd in [(90, 6), (125, 4), (160, 3)]:
            draw.arc([x - r, y - r, x + r, y + r], start, start + 90, fill=GOLD, width=wd)
    for x, y in [(150, 150), (W - 150, 150), (150, H - 150), (W - 150, H - 150)]:
        d = 46
        draw.polygon([(x, y - d), (x + d, y), (x, y + d), (x - d, y)], fill=GOLD, outline=NAVY)
        draw.ellipse([x - 12, y - 12, x + 12, y + 12], fill=NAVY)


def star(draw, cx, cy, r, fill):
    pts = []
    for i in range(10):
        ang = -math.pi / 2 + i * math.pi / 5
        rad = r if i % 2 == 0 else r * 0.45
        pts.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
    draw.polygon(pts, fill=fill)


def rank_badge(img, label, num, cy, h=135):
    """Shiny pill badge (gold / silver / bronze / navy) with stars and the rank text."""
    light, base, dark = MEDALS.get(num, OTHER)
    text_col = NAVY if num in MEDALS else (240, 205, 110)
    d = ImageDraw.Draw(img)
    font = mc.fit_font(d, label.upper(), mc.BOLD, 84, 1500)
    text_w = int(mc.tw(d, label.upper(), font)) + 11 * len(label)
    w = text_w + 2 * 210
    x0, y0 = (W - w) // 2, cy - h // 2

    grad = Image.new("RGB", (w, h))
    gd = ImageDraw.Draw(grad)
    for yy in range(h):
        t = yy / (h - 1)
        a, b, k = (light, base, 2 * t) if t < 0.5 else (base, dark, 2 * (t - 0.5))
        gd.line([(0, yy), (w, yy)], fill=tuple(int(a[i] + (b[i] - a[i]) * k) for i in range(3)))
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, w - 1, h - 1], radius=h // 2, fill=255)
    img.paste(grad, (x0, y0), mask)

    d = ImageDraw.Draw(img)
    d.rounded_rectangle([x0, y0, x0 + w, y0 + h], radius=h // 2, outline=dark, width=6)
    d.rounded_rectangle([x0 + 14, y0 + 14, x0 + w - 14, y0 + h - 14], radius=(h - 28) // 2,
                        outline=light, width=3)
    star_col = NAVY if num in MEDALS else (240, 205, 110)
    for sx in (x0 + 100, x0 + w - 100):
        star(d, sx, cy, 40, star_col)
    mc.centered(d, label.upper(), cy - 52, font, text_col, spacing=11)


# ---------------------------- certificate ----------------------------
def make_achiever_certificate(name, branch, competition, rank, date="", serial=None, out_dir=OUTPUT_DIR):
    num, label = parse_rank(rank)
    competition = competition or mc.DEFAULT_COMPETITION
    date = date or mc.DEFAULT_EVENT_DATE
    issue = mc.ISSUE_DATE or mc.datetime.today().strftime("%d %B %Y")

    img = Image.new("RGB", (W, H), PAPER)
    draw = ImageDraw.Draw(img)
    draw_frame(draw)
    mc.draw_watermark(img)
    draw = ImageDraw.Draw(img)

    # header
    mc.centered(draw, mc.CLUB_LINE, 205, mc.find_font(mc.BOLD, 105), NAVY, spacing=14)
    mc.centered(draw, mc.COLLEGE_LINE, 335, mc.find_font(mc.BOLD, 60), GOLD, spacing=6)
    mc.paste_logos(img, 430, height=255, gap=180)
    draw = ImageDraw.Draw(img)

    # title + rank badge
    mc.centered(draw, "CERTIFICATE OF ACHIEVEMENT", 725, mc.find_font(mc.BOLD, 118), NAVY, spacing=14)
    rank_badge(img, label, num, cy=950)
    draw = ImageDraw.Draw(img)

    # body
    mc.centered(draw, "This certificate is proudly presented to", 1070, mc.find_font(mc.ITAL, 60), GREY)
    nf = mc.fit_font(draw, name, mc.BOLDITAL, 150, W - 800)
    mc.centered(draw, name, 1140, nf, DARK)
    draw.line([(W // 2 - 950, 1335), (W // 2 + 950, 1335)], fill=NAVY, width=4)

    branch_txt = branch if branch else "______________"
    if num:
        achieve = f"for securing {label} in the competition"
    else:
        achieve = f"for achieving {label} in the competition"
    line = achieve
    mc.centered(draw, line, 1375, mc.fit_font(draw, line, mc.REG, 62, W - 600), DARK)

    comp_txt = f"\u201c{competition}\u201d"
    mc.centered(draw, comp_txt, 1465, mc.fit_font(draw, comp_txt, mc.BOLD, 100, W - 800), NAVY)
    held = mc.held_text(date, competition)
    mc.centered(draw, held, 1600, mc.fit_font(draw, held, mc.REG, 60, W - 600), DARK)

    # signatures (same as participation certificate)
    base_y = 2070
    cols = [W // 2 - 950, W // 2, W // 2 + 950]
    mc.signature(img, draw, mc.SIGN_TRAINING_HEAD, cols[0], base_y, box_h=300)
    mc.signature(img, draw, mc.SIGN_PRINCIPAL, cols[1], base_y, box_h=300)
    draw = ImageDraw.Draw(img)
    mc.centered(draw, issue, base_y - 75, mc.find_font(mc.BOLD, 64), DARK, cx=cols[2])
    for cx in cols:
        draw.line([(cx - 330, base_y), (cx + 330, base_y)], fill=DARK, width=4)
    lab, sub = mc.find_font(mc.BOLD, 56), mc.find_font(mc.REG, 48)

    def sign_label(cx, designation, person):
        if person:
            mc.centered(draw, person, base_y + 22, lab, NAVY, cx=cx)
            mc.centered(draw, f"{designation}, {mc.INSTITUTE_SHORT}", base_y + 85, sub, GREY, cx=cx)
        else:
            mc.centered(draw, designation, base_y + 22, lab, NAVY, cx=cx)
            mc.centered(draw, mc.INSTITUTE_SHORT, base_y + 85, sub, GREY, cx=cx)

    sign_label(cols[0], "Training Head", mc.TRAINING_HEAD_NAME)
    sign_label(cols[1], "Principal", mc.PRINCIPAL_NAME)
    mc.centered(draw, "Date of Issue", base_y + 22, lab, NAVY, cx=cols[2])

    if serial:
        mc.centered(draw, f"Certificate No: {mc.SERIAL_PREFIX}-A{serial:03d}", H - 245,
                    mc.find_font(mc.REG, 40), GREY)

    folder = mc.P(out_dir)
    os.makedirs(folder, exist_ok=True)
    tag = str(num) if num else mc.safe_filename(label)
    fname = f"A{serial:03d}_{mc.safe_filename(name)}_Rank{tag}.pdf" if serial \
        else f"{mc.safe_filename(name)}_Rank{tag}.pdf"
    out = os.path.join(folder, fname)
    img.save(out, "PDF", resolution=300.0)
    return out, label


# ---------------------------- finalist certificate ----------------------------
# A separate look from the 1st / 2nd / 3rd design: wine-red frame with corner brackets,
# and a swallow-tail ribbon framed by laurel sprigs in place of the medal pill.
WINE = (112, 24, 48)
WINE2 = (70, 12, 28)          # darker wine for ribbon tails
GOLD_LIGHT = (232, 196, 110)
FINALIST_LINE = "for being selected as a Finalist in the competition"


def draw_finalist_frame(draw):
    draw.rectangle([0, 0, W, H], fill=WINE)
    draw.rectangle([58, 58, W - 58, H - 58], outline=GOLD, width=4)
    draw.rectangle([74, 74, W - 74, H - 74], outline=GOLD, width=2)
    draw.rectangle([120, 120, W - 120, H - 120], fill=PAPER)
    draw.rectangle([150, 150, W - 150, H - 150], outline=GOLD, width=5)
    draw.rectangle([166, 166, W - 166, H - 166], outline=WINE, width=2)
    # L-shaped corner brackets with a small diamond at each corner
    arm, inset = 260, 196
    for sx, sy in [(1, 1), (-1, 1), (-1, -1), (1, -1)]:
        x = inset if sx > 0 else W - inset
        y = inset if sy > 0 else H - inset
        for off, wd, col in [(0, 9, GOLD), (26, 3, WINE)]:
            cx, cy = x + sx * off, y + sy * off
            draw.line([(cx, cy), (cx + sx * (arm - off), cy)], fill=col, width=wd)
            draw.line([(cx, cy), (cx, cy + sy * (arm - off))], fill=col, width=wd)
        d = 22
        cx, cy = x + sx * 60, y + sy * 60
        draw.polygon([(cx, cy - d), (cx + d, cy), (cx, cy + d), (cx - d, cy)], fill=GOLD)
    # small diamonds centred on the top and bottom gold rules
    for y in (150, H - 150):
        d = 26
        draw.polygon([(W // 2, y - d), (W // 2 + d, y), (W // 2, y + d), (W // 2 - d, y)], fill=GOLD, outline=WINE)


def _leaf(draw, x, y, angle, length, width, fill):
    """A pointed leaf whose base is at (x, y), pointing along `angle` (radians)."""
    ca, sa = math.cos(angle), math.sin(angle)
    pts = []
    for i in range(13):
        t = i / 12
        pts.append((t * length, width / 2 * math.sin(math.pi * t)))
    pts += [(t, -w) for t, w in reversed(pts[1:-1])]
    draw.polygon([(x + px * ca - py * sa, y + px * sa + py * ca) for px, py in pts], fill=fill)


def laurel(draw, x, cy, side, fill, r=95):
    """A laurel sprig curving around the end of the ribbon. `x` is the sprig's outermost point;
    side = -1 for the left sprig, +1 for the right one (mirror image)."""
    ccx = x - side * r                                   # centre of the stem's circle, towards the ribbon

    def at(deg):                                         # point on the stem and direction of travel (upwards)
        f = math.radians(deg)
        return (ccx + side * r * math.cos(f), cy - r * math.sin(f)), \
            math.atan2(-r * math.cos(f), -side * r * math.sin(f))

    draw.line([at(-62 + i * 3)[0] for i in range(42)], fill=fill, width=5, joint="curve")
    for i in range(6):
        (px, py), t = at(-52 + i * 20)
        k = 1.0 - i * 0.07
        _leaf(draw, px, py, t - 0.65, 62 * k, 25 * k, fill)
        _leaf(draw, px, py, t + 0.65, 62 * k, 25 * k, fill)
    (px, py), t = at(61)
    _leaf(draw, px, py, t, 52, 22, fill)


def finalist_ribbon(img, text, cy, h=130):
    d = ImageDraw.Draw(img)
    font = mc.find_font(mc.BOLD, 82)
    spacing = 16
    text_w = sum(mc.tw(d, c, font) + spacing for c in text) - spacing
    half = int(text_w / 2) + 170
    x0, x1, y0, y1 = W // 2 - half, W // 2 + half, cy - h // 2, cy + h // 2
    drop, tail = 30, 170
    # swallow tails, folded behind the band
    for s, xe in ((-1, x0), (1, x1)):
        outer = xe + s * tail
        d.polygon([(xe - s * 50, y0 + drop), (outer, y0 + drop), (outer - s * 60, cy + drop),
                   (outer, y1 + drop), (xe - s * 50, y1 + drop)], fill=WINE2)
        d.polygon([(xe, y1), (xe - s * 50, y1 + drop), (xe - s * 50, y1)], fill=(40, 6, 16))
    d.rectangle([x0, y0, x1, y1], fill=WINE)
    d.rectangle([x0 + 12, y0 + 12, x1 - 12, y1 - 12], outline=GOLD, width=4)
    for sx in (x0 + 75, x1 - 75):
        star(d, sx, cy, 30, GOLD_LIGHT)
    mc.centered(d, text, cy - 50, font, GOLD_LIGHT, spacing=spacing)
    for s, xe in ((-1, x0), (1, x1)):
        laurel(d, xe + s * (tail + 70), cy + 5, s, GOLD, r=95)


def make_finalist_certificate(name, branch="", competition="", date="", serial=None, out_dir=OUTPUT_DIR,
                              line=None, label="Finalist", serial_tag="F"):
    competition = competition or mc.DEFAULT_COMPETITION
    date = date or mc.DEFAULT_EVENT_DATE
    issue = mc.ISSUE_DATE or mc.datetime.today().strftime("%d %B %Y")

    img = Image.new("RGB", (W, H), PAPER)
    draw = ImageDraw.Draw(img)
    draw_finalist_frame(draw)
    mc.draw_watermark(img)
    draw = ImageDraw.Draw(img)

    # header
    mc.centered(draw, mc.CLUB_LINE, 205, mc.find_font(mc.BOLD, 105), WINE, spacing=14)
    mc.centered(draw, mc.COLLEGE_LINE, 335, mc.find_font(mc.BOLD, 60), GOLD, spacing=6)
    mc.paste_logos(img, 430, height=255, gap=180)
    draw = ImageDraw.Draw(img)

    # title + finalist ribbon
    mc.centered(draw, "CERTIFICATE OF ACHIEVEMENT", 725, mc.find_font(mc.BOLD, 118), WINE, spacing=14)
    finalist_ribbon(img, (label or "Finalist").upper(), cy=950)
    draw = ImageDraw.Draw(img)

    # body
    mc.centered(draw, "This certificate is proudly presented to", 1070, mc.find_font(mc.ITAL, 60), GREY)
    nf = mc.fit_font(draw, name, mc.BOLDITAL, 150, W - 800)
    mc.centered(draw, name, 1140, nf, DARK)
    cx = W // 2
    draw.line([(cx - 950, 1335), (cx - 40, 1335)], fill=GOLD, width=4)
    draw.line([(cx + 40, 1335), (cx + 950, 1335)], fill=GOLD, width=4)
    draw.polygon([(cx, 1335 - 16), (cx + 16, 1335), (cx, 1335 + 16), (cx - 16, 1335)], fill=WINE)

    line = line or FINALIST_LINE
    mc.centered(draw, line, 1375, mc.fit_font(draw, line, mc.REG, 62, W - 600), DARK)
    comp_txt = f"“{competition}”"
    mc.centered(draw, comp_txt, 1465, mc.fit_font(draw, comp_txt, mc.BOLD, 100, W - 800), WINE)
    held = mc.held_text(date, competition)
    mc.centered(draw, held, 1600, mc.fit_font(draw, held, mc.REG, 60, W - 600), DARK)

    # signatures
    base_y = 2070
    cols = [W // 2 - 950, W // 2, W // 2 + 950]
    mc.signature(img, draw, mc.SIGN_TRAINING_HEAD, cols[0], base_y, box_h=300)
    mc.signature(img, draw, mc.SIGN_PRINCIPAL, cols[1], base_y, box_h=300)
    draw = ImageDraw.Draw(img)
    mc.centered(draw, issue, base_y - 75, mc.find_font(mc.BOLD, 64), DARK, cx=cols[2])
    for c in cols:
        draw.line([(c - 330, base_y), (c + 330, base_y)], fill=DARK, width=4)
    lab, sub = mc.find_font(mc.BOLD, 56), mc.find_font(mc.REG, 48)

    def sign_label(c, designation, person):
        mc.centered(draw, person or designation, base_y + 22, lab, WINE, cx=c)
        mc.centered(draw, f"{designation}, {mc.INSTITUTE_SHORT}" if person else mc.INSTITUTE_SHORT,
                    base_y + 85, sub, GREY, cx=c)

    sign_label(cols[0], "Training Head", mc.TRAINING_HEAD_NAME)
    sign_label(cols[1], "Principal", mc.PRINCIPAL_NAME)
    mc.centered(draw, "Date of Issue", base_y + 22, lab, WINE, cx=cols[2])

    if serial:
        mc.centered(draw, f"Certificate No: {mc.SERIAL_PREFIX}-{serial_tag}{serial:03d}", H - 245,
                    mc.find_font(mc.REG, 40), GREY)

    folder = mc.P(out_dir)
    os.makedirs(folder, exist_ok=True)
    fname = f"{serial_tag}{serial:03d}_{mc.safe_filename(name)}_Finalist.pdf" if serial \
        else f"{mc.safe_filename(name)}_Finalist.pdf"
    out = os.path.join(folder, fname)
    img.save(out, "PDF", resolution=300.0)
    return out


# ---------------------------- Excel handling ----------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name")
    ap.add_argument("--branch", default="")
    ap.add_argument("--competition", default="")
    ap.add_argument("--rank", default="")
    ap.add_argument("--date", default="")
    a = ap.parse_args()

    if a.name:
        if not a.rank:
            sys.exit("Please give --rank (e.g. --rank 1)")
        print("Created:", make_achiever_certificate(a.name.strip(), a.branch, a.competition, a.rank, a.date)[0])
        return

    excel = mc.P(EXCEL_FILE)
    if not os.path.exists(excel):
        found = [f for f in os.listdir(mc.BASE_DIR) if f.lower().endswith((".xlsx", ".xls")) and not f.startswith("~$")]
        sys.exit(f"'{EXCEL_FILE}' not found in {mc.BASE_DIR}\nExcel files found there: {found}\n"
                 f"Name your sheet '{EXCEL_FILE}' (columns: Name, Branch, Competition, Rank, Date, Email).")
    print(f"Reading: {excel}")
    df = pd.read_excel(excel)
    df.columns = [mc.ALIASES.get(str(c).strip().lower(), str(c).strip().lower()) for c in df.columns]
    for need in ("name", "rank"):
        if need not in df.columns:
            sys.exit(f"Excel must have a '{need.title()}' column.")

    n, manifest, seen = 0, [], set()
    for i, r in df.iterrows():
        name = mc.clean(r["name"])
        if not name:
            continue
        get = lambda c: mc.clean(r[c]) if c in df.columns else ""
        rank = get("rank")
        if not rank:
            print(f"  [row {i + 2} skipped] {name}: Rank is empty")
            continue
        comp = get("competition") or mc.DEFAULT_COMPETITION
        key = (name.lower(), comp.lower())
        if key in seen:
            print(f"  [row {i + 2} skipped] {name} already has a certificate for '{comp}'")
            continue
        seen.add(key)
        n += 1
        out, label = make_achiever_certificate(name, get("branch"), comp, rank, get("date"), serial=n)
        manifest.append({"Type": "achiever", "Name": name, "Email": get("email"), "Competition": comp,
                         "Rank": rank, "RankText": label, "Date": get("date") or mc.DEFAULT_EVENT_DATE,
                         "File": os.path.basename(out)})
        print(f"[{n}] {name}  ->  {label}")

    mc.write_manifest(manifest, OUTPUT_DIR)
    print(f"\nDone! {n} achiever certificates saved in: {mc.P(OUTPUT_DIR)}")


if __name__ == "__main__":
    main()
