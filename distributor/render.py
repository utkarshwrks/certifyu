"""Draws certificates: built-in designs for each level, or text placed on an uploaded template."""
import hashlib
import io
import json
import os
import sys
import threading
import uuid
from datetime import datetime

from PIL import Image, ImageDraw

from . import db, settings
from .config import CORE_DIR, DATA_DIR, TEMPLATES_DIR

sys.path.insert(0, CORE_DIR)
import make_certificates as mc          # noqa: E402  (original drawing code, unchanged look)
import achievers_certificate as ac      # noqa: E402

RENDER_LOCK = threading.Lock()          # the drawing code uses module settings: one render at a time
PREVIEW_DIR = os.path.join(DATA_DIR, "previews")
os.makedirs(PREVIEW_DIR, exist_ok=True)
Image.MAX_IMAGE_PIXELS = 60_000_000     # refuse decompression bombs

SERIAL_TAG = {"participation": "", "achievement": "A", "finalist": "F", "appreciation": "AP"}
TITLE = {"participation": "CERTIFICATE OF PARTICIPATION", "achievement": "CERTIFICATE OF ACHIEVEMENT",
         "finalist": "CERTIFICATE OF ACHIEVEMENT", "appreciation": "CERTIFICATE OF APPRECIATION"}

SANS = ["Arial.ttf", "Helvetica.ttc", "LiberationSans-Regular.ttf", "DejaVuSans.ttf"]
SANS_BOLD = ["Arial Bold.ttf", "arialbd.ttf", "LiberationSans-Bold.ttf", "DejaVuSans-Bold.ttf"]
SCRIPT = ["Apple Chancery.ttf", "SnellRoundhand.ttc", "Brush Script.ttf", "BRUSHSCI.TTF"] + mc.BOLDITAL
FONTS = {
    "serif": mc.REG, "serif-bold": mc.BOLD, "serif-italic": mc.ITAL, "serif-bolditalic": mc.BOLDITAL,
    "sans": SANS, "sans-bold": SANS_BOLD, "script": SCRIPT,
}
ANCHOR = {"center": "mm", "left": "lm", "right": "rm"}


# ---------------------------- values for {placeholders} ----------------------------
def serial_text(org, level, serial):
    return f"{org['serial_prefix']}-{SERIAL_TAG.get(level, '')}{int(serial):03d}" if serial else ""


def values_for(row, org, serial=None):
    return {
        "name": row.get("name", ""), "branch": row.get("branch") or "",
        "competition": row.get("competition", ""), "date": row.get("date", ""),
        "rank": row.get("rank_text") or row.get("rank", ""), "reason": row.get("reason", ""),
        "serial": serial_text(org, row["level"], serial), "level": db.LEVEL_LABEL.get(row["level"], ""),
        "issue_date": datetime.today().strftime("%d %B %Y"),
    }


def _apply_org(org):
    mc.CLUB_LINE, mc.COLLEGE_LINE = org["club_line"], org["college_line"]
    mc.ORGANISER, mc.INSTITUTE_SHORT = org["organiser"], org["institute_short"]
    mc.SERIAL_PREFIX = org["serial_prefix"]
    mc.HELD_LINE = org["held_line"]
    mc.TRAINING_HEAD_NAME, mc.PRINCIPAL_NAME = org["training_head_name"], org["principal_name"]
    mc.SIGN_TRAINING_HEAD = signature_file("training_head") or ""
    mc.SIGN_PRINCIPAL = signature_file("principal") or ""


# ---------------------------- signatures ----------------------------
SIGNERS = {"training_head": "Training Head", "principal": "Principal"}
SIGN_DIR = os.path.join(DATA_DIR, "signatures")


def signature_file(who):
    """Signature image of a signer: uploaded on the Settings page (kept in the database),
    otherwise a file placed in core/signatures/. None = the line is left empty."""
    if who not in SIGNERS:
        return None
    version = db.get_setting(f"sign_{who}")
    if version:
        path = os.path.join(SIGN_DIR, f"{who}_{version}.png")
        if not os.path.exists(path):
            data = db.get_blob(f"sign_{who}.png")
            if data is None:
                return None
            os.makedirs(SIGN_DIR, exist_ok=True)
            with open(path, "wb") as f:
                f.write(data)
        return path
    local = os.path.join(CORE_DIR, "signatures", f"{who}.png")
    return local if os.path.exists(local) else None


class NoSignatureFound(ValueError):
    """The uploaded picture has no visible pen strokes."""


def _crop_fraction(img, crop):
    """Cut the picture down to the part chosen in the browser: (x, y, w, h) as fractions of the image."""
    try:
        x, y, w, h = (min(1.0, max(0.0, float(v))) for v in crop)
    except (TypeError, ValueError):
        return img
    if w < 0.01 or h < 0.01 or (w > 0.99 and h > 0.99):
        return img
    box = (int(x * img.width), int(y * img.height),
           min(img.width, int(round((x + w) * img.width))), min(img.height, int(round((y + h) * img.height))))
    return img.crop(box) if box[2] - box[0] > 4 and box[3] - box[1] > 4 else img


def _trim(img, alpha, pad=0.04):
    """Crop to the strokes, leaving a small margin."""
    strong = alpha.point(lambda v: 255 if v > 90 else 0)
    box = strong.getbbox()
    if box is None:
        raise NoSignatureFound("no ink")
    m = int(max(box[2] - box[0], box[3] - box[1]) * pad) + 2
    return img.crop((max(0, box[0] - m), max(0, box[1] - m),
                     min(img.width, box[2] + m), min(img.height, box[3] + m)))


def digitize_signature(img, trim=True):
    """Turn a photo or scan of a signature into clean ink on a transparent background.

    The paper (including uneven lighting and soft shadows) is estimated and removed, the strokes
    are redrawn in the pen's own colour, and the empty margins are trimmed away (unless `trim`
    is off, when the result keeps the size of the picture).
    """
    import numpy as np
    from PIL import ImageFilter

    rgba = img.convert("RGBA")
    rgba.thumbnail((1800, 1800), Image.LANCZOS)
    a = np.asarray(rgba.getchannel("A"))
    if (a < 128).mean() > 0.10:                     # already a cut-out: keep its look, only trim it
        return _trim(rgba, rgba.getchannel("A")) if trim else rgba

    flat = Image.new("RGB", rgba.size, (255, 255, 255))
    flat.paste(rgba, mask=rgba.getchannel("A"))
    rgb = np.asarray(flat, dtype=np.float32)
    gray = np.asarray(flat.convert("L"), dtype=np.float32)
    if np.median(gray) < 110:                       # light ink on a dark background
        gray = 255.0 - gray

    # paper brightness around every pixel: strokes vanish under a max filter on a small copy
    small = Image.fromarray(gray.astype(np.uint8)).copy()
    small.thumbnail((220, 220), Image.BILINEAR)
    small = small.filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.GaussianBlur(4))
    paper = np.asarray(small.resize(flat.size, Image.BICUBIC), dtype=np.float32)
    paper = np.maximum(paper, gray)
    dark = (paper - gray) / np.maximum(paper, 1.0)  # 0 = paper, 1 = black ink

    lo = 0.10
    inked = dark[dark > lo]
    if inked.size < 30:
        raise NoSignatureFound("no ink")
    hi = max(lo + 0.08, 0.55 * float(np.percentile(inked, 90)))
    alpha = np.clip((dark - lo) / (hi - lo), 0.0, 1.0)
    alpha_img = Image.fromarray((alpha * 255).astype(np.uint8)).filter(ImageFilter.MedianFilter(3))
    alpha = np.asarray(alpha_img, dtype=np.float32) / 255.0

    core = alpha > 0.85                             # one ink colour: the pen's, kept dark enough to print
    if core.sum() < 20:
        raise NoSignatureFound("no ink")
    ink = np.median(rgb[core], axis=0)
    if np.median(np.asarray(flat.convert("L"))) < 110:
        ink = np.array([25.0, 25.0, 35.0])
    lum = float(ink @ np.array([0.299, 0.587, 0.114]))
    if lum > 85:
        ink *= 85 / lum

    out = np.empty(alpha.shape + (4,), dtype=np.uint8)
    out[..., :3] = ink.astype(np.uint8)
    out[..., 3] = (alpha * 255).astype(np.uint8)
    res = Image.fromarray(out, "RGBA")
    return _trim(res, alpha_img) if trim else res


def _crop_values(crop):
    """(x, y, w, h) fractions from the browser, or None when nothing (or everything) was selected."""
    try:
        x, y, w, h = (min(1.0, max(0.0, float(v))) for v in crop)
    except (TypeError, ValueError):
        return None
    return None if w < 0.01 or h < 0.01 or (w > 0.99 and h > 0.99) else (x, y, w, h)


def _source_box(size, angle, crop):
    """The part of the unturned picture that a selection made on the turned picture covers."""
    import math
    w, h = size
    t = math.radians(angle)
    c, s = math.cos(t), math.sin(t)
    rw, rh = abs(w * c) + abs(h * s), abs(w * s) + abs(h * c)      # size after turning
    x, y, cw, ch = crop
    xs, ys = [], []
    for px, py in ((x, y), (x + cw, y), (x, y + ch), (x + cw, y + ch)):
        dx, dy = (px - 0.5) * rw, (py - 0.5) * rh
        xs.append(dx * c + dy * s + w / 2)
        ys.append(-dx * s + dy * c + h / 2)
    box = (max(0, int(min(xs))), max(0, int(min(ys))), min(w, int(max(xs)) + 1), min(h, int(max(ys)) + 1))
    return box if box[2] - box[0] > 4 and box[3] - box[1] > 4 else None


def prepare_signature(img, crop=None, angle=0.0, clean=True):
    """Apply what the uploader chose: turn the picture by `angle` degrees clockwise, keep the selected
    part (`crop`, fractions of the turned picture) and, with `clean`, remove the paper."""
    img = img.convert("RGBA")
    img.thumbnail((1800, 1800), Image.LANCZOS)
    try:
        angle = float(angle or 0)
    except (TypeError, ValueError):
        angle = 0.0
    angle = ((angle + 180) % 360) - 180 if abs(angle) < 3600 else 0.0
    crop = _crop_values(crop) if crop else None

    if abs(angle) < 0.05:
        if crop:
            img = _crop_fraction(img, crop)
        return digitize_signature(img) if clean else img

    if clean:
        # Clean before turning, so that the empty corners a turn adds are never mistaken for paper,
        # and only inside the selection, so that nothing else in the photo sets the ink colour.
        box = _source_box(img.size, angle, crop) if crop else None
        if box:
            part = digitize_signature(img.crop(box), trim=False)
            img = Image.new("RGBA", img.size, (0, 0, 0, 0))
            img.paste(part, box[:2])
        else:
            img = digitize_signature(img, trim=False)
    img = img.rotate(-angle, resample=Image.BICUBIC, expand=True)
    if crop:
        img = _crop_fraction(img, crop)
    return _trim(img, img.getchannel("A")) if clean else img


def save_signature(who, src, crop=None, angle=0.0, clean=True):
    """Store an uploaded signature. `crop` and `angle` are the part and the turn picked in the
    browser; `clean` removes the paper so that only the pen strokes are printed on the certificate."""
    from PIL import ImageOps
    img = prepare_signature(ImageOps.exif_transpose(Image.open(src)), crop=crop, angle=angle, clean=clean)
    img.thumbnail((1400, 700), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    db.put_blob(f"sign_{who}.png", buf.getvalue())
    db.set_setting(f"sign_{who}", uuid.uuid4().hex[:8])


def remove_signature(who):
    db.delete_blob(f"sign_{who}.png")
    db.delete_setting(f"sign_{who}")


# ---------------------------- public entry point ----------------------------
def render(row, out_dir, serial=None, org=None):
    """Create the PDF for one row. Returns its path."""
    org = org or settings.get_all()
    os.makedirs(out_dir, exist_ok=True)
    tpl_id = org["level_template"].get(row["level"]) or ""
    tpl = get_template(tpl_id) if tpl_id else None
    with RENDER_LOCK:
        if tpl:
            return _render_on_template(tpl, row, out_dir, serial, org)
        return _render_builtin(row, out_dir, serial, org)


def _render_builtin(row, out_dir, serial, org):
    _apply_org(org)
    level = row["level"]
    name, branch, comp, date = row["name"], row.get("branch", ""), row["competition"], row["date"]
    if level == "achievement":
        path, _ = ac.make_achiever_certificate(name, branch, comp, row.get("rank") or "Winner", date,
                                               serial=serial, out_dir=out_dir)
        return path
    if level == "finalist":
        return ac.make_finalist_certificate(name, branch, comp, date, serial=serial, out_dir=out_dir,
                                            line=settings.fill(org["finalist_line"], values_for(row, org, serial)),
                                            serial_tag=SERIAL_TAG["finalist"])
    if level == "appreciation":
        vals = values_for(row, org, serial)
        if row.get("reason"):
            line = settings.fill("in appreciation of {reason}, in", vals)
        else:
            line = settings.fill(org["appreciation_line"], vals)
        return mc.make_certificate(name, branch, comp, date, serial=serial, out_dir=out_dir,
                                   title=TITLE["appreciation"], intro="This certificate is proudly presented to",
                                   body_line=line, serial_tag=SERIAL_TAG["appreciation"])
    return mc.make_certificate(name, branch, comp, date, serial=serial, out_dir=out_dir,
                               body_line=settings.fill(org["participation_line"], values_for(row, org, serial)))


def _font(kind, px):
    return mc.find_font(FONTS.get(kind, mc.REG), max(8, int(px)))


def _render_on_template(tpl, row, out_dir, serial, org):
    img = Image.open(template_file(tpl["image"])).convert("RGB")
    W, H = img.size
    draw = ImageDraw.Draw(img)
    vals = values_for(row, org, serial)
    for f in tpl["layout"].get("fields", []):
        text = settings.fill(f.get("text", ""), vals).strip()
        if not text:
            continue
        if f.get("upper"):
            text = text.upper()
        px = float(f.get("size", 0.04)) * H
        max_w = float(f.get("max_w", 0.8)) * W
        font = _font(f.get("font", "serif"), px)
        while draw.textlength(text, font=font) > max_w and px > 10:     # shrink long names to fit
            px *= 0.94
            font = _font(f.get("font", "serif"), px)
        draw.text((float(f.get("x", 0.5)) * W, float(f.get("y", 0.5)) * H), text, font=font,
                  fill=f.get("color", "#222222"), anchor=ANCHOR.get(f.get("align"), "mm"))
    fname = f"{int(serial):03d}_{mc.safe_filename(row['name'])}_{row['level']}.pdf" if serial \
        else f"{mc.safe_filename(row['name'])}_{row['level']}.pdf"
    out = os.path.join(out_dir, fname)
    img.save(out, "PDF", resolution=max(W, H) / 11.69)      # prints as A4
    return out


# ---------------------------- templates ----------------------------
def default_layout(level):
    base = [
        {"text": "{name}", "x": 0.5, "y": 0.47, "size": 0.07, "font": "serif-bolditalic", "color": "#232323",
         "align": "center", "max_w": 0.7},
        {"text": "“{competition}”", "x": 0.5, "y": 0.62, "size": 0.045, "font": "serif-bold", "color": "#142658",
         "align": "center", "max_w": 0.75},
        {"text": "held on {date}", "x": 0.5, "y": 0.69, "size": 0.028, "font": "serif", "color": "#232323",
         "align": "center", "max_w": 0.8},
        {"text": "Certificate No: {serial}", "x": 0.1, "y": 0.92, "size": 0.018, "font": "serif",
         "color": "#696969", "align": "left", "max_w": 0.4},
    ]
    line = {
        "participation": "has successfully participated in",
        "achievement": "for securing {rank} in",
        "finalist": "for being selected as a Finalist in",
        "appreciation": "in appreciation of the valuable contribution to",
    }[level]
    base.insert(1, {"text": line, "x": 0.5, "y": 0.555, "size": 0.028, "font": "serif", "color": "#232323",
                    "align": "center", "max_w": 0.85})
    if level == "achievement":
        base.insert(0, {"text": "{rank}", "x": 0.5, "y": 0.37, "size": 0.05, "font": "serif-bold",
                        "color": "#b88e32", "align": "center", "max_w": 0.6, "upper": True})
    if level == "finalist":
        base.insert(0, {"text": "Finalist", "x": 0.5, "y": 0.37, "size": 0.05, "font": "serif-bold",
                        "color": "#701830", "align": "center", "max_w": 0.6, "upper": True})
    return {"fields": base}


def import_template_file(data, filename):
    """PDF / PNG / JPG bytes -> stored high-res PNG + light JPEG for the editor. Returns (name, w, h)."""
    ext = os.path.splitext(filename)[1].lower()
    if ext == ".pdf":
        import pymupdf
        doc = pymupdf.open(stream=data, filetype="pdf")
        page = doc[0]
        zoom = 3508 / max(page.rect.width, page.rect.height)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        img = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
    else:
        img = Image.open(io.BytesIO(data))
        img.verify()                                    # rejects broken / disguised files
        img = Image.open(io.BytesIO(data))
        if img.mode in ("RGBA", "LA", "P"):
            img = img.convert("RGBA")
            bg = Image.new("RGB", img.size, (255, 255, 255))
            bg.paste(img, mask=img.split()[-1])
            img = bg
        img = img.convert("RGB")
    long_side = max(img.size)
    if long_side < 2400 or long_side > 7000:            # good print quality, sane memory use
        scale = 3508 / long_side
        img = img.resize((int(img.width * scale), int(img.height * scale)), Image.LANCZOS)
    tid = uuid.uuid4().hex[:12]
    img.save(os.path.join(TEMPLATES_DIR, f"{tid}.png"), optimize=True)
    web = img.copy()
    web.thumbnail((1600, 1600), Image.LANCZOS)
    web.save(os.path.join(TEMPLATES_DIR, f"{tid}_web.jpg"), quality=85, optimize=True, progressive=True)
    for name in (f"{tid}.png", f"{tid}_web.jpg"):          # the database copy survives serverless restarts
        with open(os.path.join(TEMPLATES_DIR, name), "rb") as f:
            db.put_blob(name, f.read())
    return tid, img.width, img.height


def template_file(name):
    """Path of a stored template image; restored from the database when the local copy is gone."""
    name = os.path.basename(name)
    path = os.path.join(TEMPLATES_DIR, name)
    if not os.path.exists(path):
        data = db.get_blob(name)
        if data is None:
            raise FileNotFoundError(f"Template image {name} is missing")
        with open(path, "wb") as f:
            f.write(data)
    return path


def delete_template_files(tid):
    for name in (f"{tid}.png", f"{tid}_web.jpg"):
        db.delete_blob(name)
        try:
            os.remove(os.path.join(TEMPLATES_DIR, name))
        except OSError:
            pass


def get_template(tid):
    t = db.q1("SELECT * FROM templates WHERE id=?", (tid,))
    if t:
        t["layout"] = json.loads(t["layout"])
    return t


# ---------------------------- PNG previews (for the gallery and editor) ----------------------------
SAMPLE = {
    "participation": {"name": "Riya Sharma", "branch": "CSE", "competition": "Debate", "date": "08 December 2026",
                      "rank": "", "rank_text": "", "reason": ""},
    "achievement": {"name": "Aman Verma", "branch": "ECE", "competition": "Debate", "date": "08 December 2026",
                    "rank": "1", "rank_text": "First Position", "reason": ""},
    "finalist": {"name": "Kavya Singh", "branch": "CSE", "competition": "Debate", "date": "08 December 2026",
                 "rank": "", "rank_text": "", "reason": ""},
    "appreciation": {"name": "Neha Patel", "branch": "IT", "competition": "Debate", "date": "08 December 2026",
                     "rank": "", "rank_text": "", "reason": ""},
}


def sample_row(level):
    """Sample details for a level, dated today."""
    return dict(SAMPLE[level], level=level, date=datetime.today().strftime("%d %B %Y"))


def pdf_to_png(pdf_path, width=1100):
    import pymupdf
    doc = pymupdf.open(pdf_path)
    page = doc[0]
    zoom = width / page.rect.width
    return page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).tobytes("png")


def _prune_previews(max_age=2 * 86400):
    """Previews for other dates and names pile up: drop the ones not made in the last two days."""
    import time
    cutoff = time.time() - max_age
    for f in os.listdir(PREVIEW_DIR):
        path = os.path.join(PREVIEW_DIR, f)
        try:
            if f.endswith(".png") and os.path.getmtime(path) < cutoff:
                os.remove(path)
        except OSError:
            pass


def sample_preview(level, org=None, date=None, competition=None):
    """PNG of the current design of a level with sample data (cached until settings/template change).
    `date` and `competition` replace the sample's, so the preview can show the event being prepared;
    without a date the preview shows today's."""
    org = org or settings.get_all()
    sample = dict(SAMPLE[level], date=date or datetime.today().strftime("%d %B %Y"))
    if competition:
        sample["competition"] = competition
    tid = org["level_template"].get(level) or ""
    tpl = get_template(tid) if tid else None
    code = [os.path.getmtime(os.path.join(CORE_DIR, f)) for f in ("make_certificates.py", "achievers_certificate.py")]
    code.append(os.path.getmtime(os.path.join(CORE_DIR, mc.WATERMARK_LOGO)) if mc.WATERMARK_LOGO else 0)
    code += [signature_file(w) for w in SIGNERS]
    sig = hashlib.sha1(json.dumps([org, tpl, code, sample], sort_keys=True, default=str).encode()).hexdigest()[:16]
    png = os.path.join(PREVIEW_DIR, f"{level}_{sig}.png")
    if not os.path.exists(png):
        _prune_previews()
        row = dict(sample, level=level)
        tmp = os.path.join(PREVIEW_DIR, "tmp_" + uuid.uuid4().hex[:8])
        pdf = render(row, tmp, serial=1, org=org)
        with open(png, "wb") as f:
            f.write(pdf_to_png(pdf))
        os.remove(pdf)
        os.rmdir(tmp)
    return png
