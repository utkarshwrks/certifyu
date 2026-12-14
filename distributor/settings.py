"""Editable organisation settings (stored in the database, changed on the Settings page)."""
from . import db
from .config import env_mail

SIGNOFF = ("Warm regards,\nThe Literature Club\n"
           "Gyan Ganga Institute of Technology and Sciences, Jabalpur\n")

DEFAULTS = {
    "club_line": "THE LITERATURE CLUB",
    "college_line": "GYAN GANGA INSTITUTE OF TECHNOLOGY AND SCIENCES",
    "organiser": "The Literature Club, GGITS",
    "institute_short": "GGITS",
    "serial_prefix": "LC",
    "training_head_name": "Mukta Dengra",
    "principal_name": "",
    "sender_name": "The Literature Club, GGITS",
    "participation_line": "has successfully participated in the competition",
    "appreciation_line": "in appreciation of the valuable contribution to",
    "finalist_line": "for being selected as a Finalist in the competition",
    "held_line": "organised by {organiser}, held on {date}.",
    # which design each level uses: "" = built-in design, otherwise a template id
    "level_template": {"participation": "", "achievement": "", "finalist": "", "appreciation": ""},
    "subject_participation": "Certificate of Participation - {competition} | The Literature Club, GGITS",
    "subject_achievement": "Congratulations! Certificate of Achievement - {competition} | The Literature Club, GGITS",
    "subject_finalist": "Congratulations, Finalist! Certificate of Achievement - {competition} | "
                        "The Literature Club, GGITS",
    "subject_appreciation": "Certificate of Appreciation - {competition} | The Literature Club, GGITS",
    "body_participation": ("Dear {name},\n\nThank you for participating in \"{competition}\" organised by "
                           "The Literature Club, Gyan Ganga Institute of Technology and Sciences (GGITS), "
                           "Jabalpur.\n\nPlease find your Certificate of Participation attached to this email.\n\n"
                           + SIGNOFF),
    "body_achievement": ("Dear {name},\n\nCongratulations on achieving {rank} in \"{competition}\" organised by "
                         "The Literature Club, Gyan Ganga Institute of Technology and Sciences (GGITS), Jabalpur!"
                         "\n\nPlease find your Certificate of Achievement attached to this email.\n\n" + SIGNOFF),
    "body_finalist": ("Dear {name},\n\nCongratulations on being selected as a Finalist in \"{competition}\" "
                      "organised by The Literature Club, Gyan Ganga Institute of Technology and Sciences (GGITS), "
                      "Jabalpur!\n\nPlease find your Certificate of Achievement attached to this email.\n\n" + SIGNOFF),
    "body_appreciation": ("Dear {name},\n\nThank you for your valuable contribution to \"{competition}\" organised "
                          "by The Literature Club, Gyan Ganga Institute of Technology and Sciences (GGITS), "
                          "Jabalpur.\n\nPlease find your Certificate of Appreciation attached to this email.\n\n"
                          + SIGNOFF),
}

TEXT_KEYS = [k for k in DEFAULTS if k != "level_template"]
PLACEHOLDERS = ["name", "competition", "date", "rank", "reason", "level"]


def get_all():
    saved = db.get_setting("org", {}) or {}
    out = dict(DEFAULTS)
    out.update({k: v for k, v in saved.items() if k in DEFAULTS})
    if "{branch}" in out["appreciation_line"] and out["appreciation_line"].startswith("from the branch of"):
        out["appreciation_line"] = DEFAULTS["appreciation_line"]      # old default wording
    lt = dict(DEFAULTS["level_template"])
    lt.update(out.get("level_template") or {})
    out["level_template"] = lt
    return out


def save(values):
    cur = get_all()
    for k in TEXT_KEYS:
        if k in values:
            cur[k] = str(values[k]).replace("\r\n", "\n")[:4000]
    if "level_template" in values:
        cur["level_template"].update({k: v for k, v in values["level_template"].items() if k in db.LEVELS})
    db.set_setting("org", cur)


class SafeDict(dict):
    def __missing__(self, key):          # unknown {placeholder} stays as typed instead of crashing
        return "{" + key + "}"


def fill(text, values):
    return str(text).format_map(SafeDict(values))


# ---------------------------- sender account ----------------------------
def mail_settings():
    """The Gmail account used for sending: saved on the Settings page, otherwise from the environment."""
    saved = db.get_setting("mail", {}) or {}
    base = env_mail()
    address = (saved.get("address") or base["address"]).strip()
    same_account = address.lower() == base["address"].strip().lower()
    cfg = {"address": address,
           "password": (saved.get("password") or (base["password"] if same_account else "")).replace(" ", ""),
           "reply_to": saved.get("reply_to", base["reply_to"]) or "",
           "source": "settings" if saved.get("address") else "environment"}
    cfg["configured"] = bool(cfg["address"] and cfg["password"]) and cfg["address"].lower() != "yourclub@gmail.com"
    return cfg


def save_mail(address, password, reply_to):
    """Empty password keeps the one already stored."""
    cur = db.get_setting("mail", {}) or {}
    address = address.strip().lower()
    if password.strip():
        cur["password"] = password.replace(" ", "").strip()
    elif address != cur.get("address"):
        cur.pop("password", None)                 # a different account needs its own password
    cur["address"], cur["reply_to"] = address, reply_to.strip()
    db.set_setting("mail", cur)


def clear_mail():
    db.delete_setting("mail")
