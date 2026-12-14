"""Reads an uploaded Excel / CSV sheet (or a pasted list) into certificate rows and checks each one."""
import csv
import io
import re
import sys

import pandas as pd

from . import db
from .config import CORE_DIR

sys.path.insert(0, CORE_DIR)
import achievers_certificate as ac      # noqa: E402  rank parsing ("1", "1st", "Winner" ...)
import send_certificates as sc          # noqa: E402  email regex + typo list

ALIASES = {
    "name": "name", "student name": "name", "participant": "name", "full name": "name", "participant name": "name",
    "branch": "branch", "department": "branch", "dept": "branch", "class": "branch",
    "competition": "competition", "competition name": "competition", "event": "competition",
    "event name": "competition",
    "date": "date", "event date": "date",
    "email": "email", "e-mail": "email", "email id": "email", "email address": "email", "mail": "email",
    "mail id": "email", "gmail": "email",
    "rank": "rank", "position": "rank", "place": "rank",
    "level": "level", "type": "level", "certificate": "level", "certificate type": "level", "category": "level",
    "reason": "reason", "remark": "reason", "remarks": "reason", "contribution": "reason", "role": "reason",
}


def level_of(value, rank):
    v = str(value or "").strip().lower()
    if v.startswith("apprec"):
        return "appreciation"
    if v.startswith("final"):
        return "finalist"
    if v.startswith("achiev") or v in ("winner", "rank", "merit"):
        return "achievement"
    if v.startswith("partic"):
        return "participation"
    if is_finalist(rank):
        return "finalist"
    return "achievement" if rank else "participation"


def is_finalist(rank):
    """'Finalist' written in the Rank column means the finalist certificate, not a ranked position."""
    return str(rank or "").strip().lower().startswith("final")


def clean(v):
    if v is None or (not isinstance(v, str) and pd.isna(v)):
        return ""
    if hasattr(v, "strftime"):
        return v.strftime("%d %B %Y")
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return re.sub(r"\s+", " ", str(v)).strip()


def read_file(path):
    if path.lower().endswith(".csv"):
        df = pd.read_csv(path, dtype=object, keep_default_na=False)
    else:
        df = pd.read_excel(path, dtype=object)
    return _normalise(df)


def read_pasted(text):
    """One person per line:  Name, Email[, Level][, Rank]   (a header line is optional)."""
    lines = [l for l in text.strip().splitlines() if l.strip()]
    if not lines:
        return pd.DataFrame()
    first = [c.strip().lower() for c in next(csv.reader([lines[0]]))]
    if any(ALIASES.get(c) == "email" for c in first):
        return _normalise(pd.read_csv(io.StringIO("\n".join(lines)), dtype=object, keep_default_na=False))
    recs = []
    for parts in csv.reader(lines, skipinitialspace=True):
        parts = [p.strip() for p in parts]
        email = next((p for p in parts if "@" in p), "")
        others = [p for p in parts if p and p != email]
        rec = {"name": others[0] if others else "", "email": email}
        for extra in others[1:]:
            if extra.lower().startswith(("partic", "achiev", "apprec", "final")):
                rec["level"] = extra
            elif ac.parse_rank(extra)[0]:
                rec["rank"] = extra
        recs.append(rec)
    return pd.DataFrame(recs)


def _normalise(df):
    df = df.dropna(how="all")
    df.columns = [ALIASES.get(str(c).strip().lower(), str(c).strip().lower()) for c in df.columns]
    return df.loc[:, ~df.columns.duplicated()]


def build_rows(df, default_comp="", default_date="", default_level=""):
    if df.empty:
        raise ValueError("The sheet is empty.")
    if "name" not in df.columns:
        raise ValueError("The sheet needs a 'Name' column.")
    if "email" not in df.columns:
        raise ValueError("The sheet needs an 'Email' column.")
    rows = []
    for i, r in df.iterrows():
        get = lambda c: clean(r[c]) if c in df.columns else ""     # noqa: E731
        name = get("name")
        if not name:
            continue
        rank = get("rank")
        if get("level"):
            level = level_of(get("level"), rank)          # the row says which level
            if level == "achievement" and is_finalist(rank):
                level = "finalist"                         # "Achievement" + rank "Finalist"
        elif is_finalist(rank) and default_level != "appreciation":
            level = "finalist"
        elif rank and default_level != "appreciation":
            level = "achievement"                          # a rank means a winner
        else:
            level = default_level or "participation"
        if level == "finalist" and is_finalist(rank):
            rank = ""                                      # the design already says Finalist
        rank_text = ac.parse_rank(rank)[1] if rank else ""
        email = sc.one_line(get("email")).lower().replace(" ", "")
        row = {"idx": len(rows), "line": int(i) + 2 if isinstance(i, int) else None, "level": level, "name": name,
               "email": email, "branch": get("branch"), "competition": get("competition") or default_comp,
               "date": get("date") or default_date, "rank": rank, "rank_text": rank_text, "reason": get("reason"),
               "status": "ready", "note": "", "file": "", "serial": ""}
        row["key"] = db.make_key(level, email, name, row["competition"], rank)
        rows.append(row)
    check_rows(rows)
    return rows


def check_rows(rows):
    """Mark each row ready / skip / done. Run again before sending (the log may have changed)."""
    latest = db.latest_status([r["key"] for r in rows])
    seen = set()
    for r in rows:
        if r["status"] in ("sent", "uncertain"):
            continue
        email = r["email"]
        hint = sc.typo_hint(email) if email else None
        dup = (r["level"], r["name"].lower(), r["competition"].lower())
        state = latest.get(r["key"])
        problem = None
        if not email or not sc.EMAIL_RE.match(email):
            problem = "Email is missing" if not email else "This email address doesn't look right"
        elif hint:
            problem = f"Typo? Did you mean {hint}"
        elif not r["competition"]:
            problem = "Event name is missing"
        elif not r["date"]:
            problem = "Event date is missing"
        elif r["level"] == "achievement" and not r["rank"]:
            problem = "Achievement needs a rank (1, 2, 3, Winner…)"
        elif dup in seen:
            problem = "Listed twice - this copy is skipped"
        seen.add(dup)
        if problem:
            r["status"], r["note"] = "skip", problem
        elif state in ("SENT", "UNCERTAIN"):
            r["status"] = "done"
            r["note"] = "Already sent earlier" if state == "SENT" else "Maybe sent earlier - check Gmail Sent folder"
        elif state == "BOUNCED":
            r["status"], r["note"] = "skip", "This address bounced before - fix the email"
        elif r["status"] != "failed":           # failed rows keep their error note and are retried
            r["status"], r["note"] = "ready", ""
    return rows
