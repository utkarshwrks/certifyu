"""Gmail sending (SMTP with App Password) and bounce detection (IMAP)."""
import html
import imaplib
import os
import re
import smtplib
import sys
from datetime import datetime, timedelta
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

from . import db, settings
from .config import CORE_DIR
from .settings import mail_settings

sys.path.insert(0, CORE_DIR)
import send_certificates as sc          # noqa: E402  connection with SSL->STARTTLS fallback, bounce parser


class MailError(Exception):
    pass


def build_message(cfg, org, row, pdf_path, subject_prefix=""):
    vals = {k: sc.one_line(v) for k, v in {
        "name": row["name"], "competition": row["competition"], "date": row.get("date", ""),
        "rank": row.get("rank_text") or row.get("rank") or "a top position", "branch": row.get("branch", ""),
        "reason": row.get("reason", ""), "level": db.LEVEL_LABEL[row["level"]]}.items()}
    level = row["level"]
    text = settings.fill(org[f"body_{level}"], vals)
    msg = EmailMessage()
    msg["Subject"] = subject_prefix + sc.one_line(settings.fill(org[f"subject_{level}"], vals))
    msg["From"] = formataddr((sc.one_line(org["sender_name"]), cfg["address"]))
    msg["To"] = formataddr((vals["name"], row["email"]))
    msg["Message-ID"] = make_msgid(domain=cfg["address"].split("@")[-1])
    if cfg.get("reply_to"):
        msg["Reply-To"] = cfg["reply_to"]
    msg.set_content(text)
    msg.add_alternative(
        "<!doctype html><html><body style=\"font-family:Arial,Helvetica,sans-serif;font-size:15px;"
        "line-height:1.55;color:#222\">" + html.escape(text).replace("\n", "<br>") + "</body></html>",
        subtype="html")
    with open(pdf_path, "rb") as f:
        label = "Achievement (Finalist)" if level == "finalist" else db.LEVEL_LABEL[level]
        fname = re.sub(r"[^A-Za-z0-9._ -]", "", f"Certificate of {label} - {vals['name']}")[:120] + ".pdf"
        msg.add_attachment(f.read(), maintype="application", subtype="pdf", filename=fname)
    return msg


def connect():
    cfg = mail_settings()
    if not cfg["configured"]:
        raise MailError("No sender account yet. Add the Gmail address and App Password under Settings.")
    try:
        return sc.connect(cfg["address"], cfg["password"])
    except smtplib.SMTPAuthenticationError:
        raise MailError("Gmail rejected the login. Use a 16-letter App Password (2-Step Verification must be ON) "
                        "for the same account as EMAIL_ADDRESS.")
    except sc.ConnectionProblem as e:
        raise MailError(f"Could not connect to Gmail ({type(e.args[0]).__name__}). Try another network, or turn "
                        "off antivirus email/SSL scanning or VPN.")


def test_login():
    connect().quit()


def check_bounces(days=7):
    """Read 'Mail Delivery Subsystem' notices; mark those certificates BOUNCED. Returns list of rows."""
    cfg = mail_settings()
    if not cfg["configured"]:
        raise MailError("No sender account yet. Add one under Settings.")
    try:
        M = imaplib.IMAP4_SSL("imap.gmail.com", 993, timeout=60)
        M.login(cfg["address"], cfg["password"])
    except imaplib.IMAP4.error:
        raise MailError("Gmail rejected the login for reading the inbox (check the App Password, and that IMAP "
                        "is enabled in Gmail settings).")
    except OSError as e:
        raise MailError(f"Could not reach Gmail ({type(e).__name__}).")
    bad = set()
    try:
        M.select("INBOX", readonly=True)
        d = datetime.now() - timedelta(days=days)
        since = f"{d.day:02d}-{sc.MONTHS[d.month - 1]}-{d.year}"
        _, data = M.search(None, f'(FROM "mailer-daemon" SINCE {since})')
        for num in (data[0].split() if data and data[0] else []):
            _, msgdata = M.fetch(num, "(RFC822)")
            try:
                bad |= sc.failed_recipients(message_from_bytes(msgdata[0][1], policy=policy.default))
            except Exception:
                continue
    finally:
        try:
            M.logout()
        except Exception:
            pass
    if not bad:
        return []
    marks = ",".join("?" * len(bad))
    latest = db.q(f"SELECT * FROM sends WHERE id IN (SELECT MAX(id) FROM sends GROUP BY key) "
                  f"AND status='SENT' AND lower(email) IN ({marks})", tuple(bad))
    for r in latest:
        db.log_send("BOUNCED", r, "Gmail reported: address not found / not deliverable", r.get("job_id"))
        db.run("UPDATE rows SET status='skip', note='BOUNCED - wrong address. Correct it and upload again' "
               "WHERE key=? AND status IN ('sent','done')", (r["key"],))
    return latest
