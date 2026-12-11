"""
SEND CERTIFICATES BY EMAIL (Gmail + App Password)
Sends each student their own certificate PDF. Safe to run again and again:
a certificate that was already sent is NEVER sent twice.

STEP 1  Generate certificates first (make_certificates.py or achievers_certificate.py).
        Your Excel sheet needs an "Email" column. A manifest.csv is created in the output folder.
STEP 2  Create a Gmail App Password and put it in email_settings.txt (instructions are inside that file)
STEP 3  Run:
            python send_certificates.py --folder certificates --dry-run                 (preview only)
            python send_certificates.py --folder certificates --test-to you@gmail.com   (sends ONE test mail to you)
            python send_certificates.py --folder certificates                           (real sending)
            python send_certificates.py --folder achievers_certificates

Other options:
    --limit 300        send at most 300 mails in this run (Gmail allows ~500/day; default 400)
    --delay 3          seconds to wait between mails (default 3)
    --resend a@b.com   deliberately send again to this address (can be repeated)
    --yes              skip the "type SEND" confirmation
    --check-login      only test the Gmail login (sends nothing)
    --check-bounces    find wrong/non-existent emails (reads Gmail's bounce notices) and mark them
    --sheet file.xlsx  take emails from this sheet (default: students.xlsx / achievers.xlsx)
"""
import argparse
import csv
import getpass
import html
import os
import re
import smtplib
import ssl
import sys
import time
from datetime import datetime
from email.message import EmailMessage
from email.utils import formataddr

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ======================= SETTINGS YOU CAN EDIT =======================
SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 465                      # SSL
DEFAULT_SENDER_NAME = "The Literature Club, GGITS"
REPLY_TO = ""                        # optional, e.g. "literatureclub@college.edu"
DEFAULT_LIMIT = 400                  # Gmail limit is about 500 recipients per day
DEFAULT_DELAY = 3                    # seconds between emails

SUBJECT = {
    "participation": "Certificate of Participation - {competition} | The Literature Club, GGITS",
    "achiever": "Congratulations! Your Certificate of Achievement - {competition} | The Literature Club, GGITS",
}
BODY = {
    "participation": (
        "Dear {name},\n\n"
        "Thank you for participating in \"{competition}\" organised by The Literature Club, "
        "Gyan Ganga Institute of Technology and Sciences (GGITS), Jabalpur.\n\n"
        "Please find your Certificate of Participation attached to this email.\n\n"
        "Warm regards,\n"
        "The Literature Club\n"
        "Gyan Ganga Institute of Technology and Sciences, Jabalpur\n"
    ),
    "achiever": (
        "Dear {name},\n\n"
        "Congratulations on achieving {rank_text} in \"{competition}\" organised by The Literature Club, "
        "Gyan Ganga Institute of Technology and Sciences (GGITS), Jabalpur!\n\n"
        "Please find your Certificate of Achievement attached to this email.\n\n"
        "Warm regards,\n"
        "The Literature Club\n"
        "Gyan Ganga Institute of Technology and Sciences, Jabalpur\n"
    ),
}
# =====================================================================

LOG_FILE = os.path.join(BASE_DIR, "sent_log.csv")       # keep this file! it remembers who got what
LOCK_FILE = os.path.join(BASE_DIR, ".send_certificates.lock")
LOG_FIELDS = ["timestamp", "status", "key", "type", "name", "email", "competition", "rank", "file", "error"]
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-']+@[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}$")
MAX_PDF_BYTES = 20 * 1024 * 1024


# ---------------------------- credentials ----------------------------
def load_env():
    """Read KEY=VALUE lines from email_settings.txt (or .env) next to this script."""
    for fname in ("email_settings.txt", ".env"):
        path = os.path.join(BASE_DIR, fname)
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def get_credentials():
    load_env()
    addr = os.environ.get("EMAIL_ADDRESS", "").strip() or input("Gmail address: ").strip()
    pwd = os.environ.get("EMAIL_APP_PASSWORD", "") or getpass.getpass("Gmail App Password (hidden): ")
    pwd = pwd.replace(" ", "").strip()
    if addr.lower() == "yourclub@gmail.com" or pwd.lower() == "abcdefghijklmnop":
        sys.exit("email_settings.txt still contains the SAMPLE values.\n"
                 "Put your real Gmail address and your own App Password there, save the file, and run again.")
    if not (len(pwd) == 16 and pwd.isalnum()):
        print("  [note] A Gmail App Password is exactly 16 letters (shown as 4 groups of 4). "
              "Yours looks different - if login fails, create a new one.")
    return addr, pwd


# ---------------------------- helpers ----------------------------
def one_line(text):
    """Remove line breaks / control characters (blocks header-injection tricks)."""
    return re.sub(r"[\x00-\x1f\x7f]+", " ", str(text)).strip()


def norm(text):
    return re.sub(r"\s+", " ", str(text)).strip().lower()


def make_key(row):
    """Identity of a certificate - independent of file numbering, so re-generating never causes a re-send."""
    return "|".join([norm(row["Type"]), norm(row["Email"]), norm(row["Name"]),
                     norm(row["Competition"]), norm(row.get("Rank", ""))])


def read_log():
    """Latest status of every certificate. Returns (blocked, bounced, failed) sets of keys."""
    last = {}
    if os.path.exists(LOG_FILE):
        with open(LOG_FILE, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                last[r["key"]] = r["status"]            # later rows overwrite earlier ones
    blocked = {k for k, v in last.items() if v in ("SENT", "UNCERTAIN")}
    bounced = {k for k, v in last.items() if v == "BOUNCED"}
    failed = {k for k, v in last.items() if v == "FAILED"}
    return blocked, bounced, failed


def log_rows():
    if not os.path.exists(LOG_FILE):
        return []
    with open(LOG_FILE, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def append_log(**vals):
    new = not os.path.exists(LOG_FILE)
    with open(LOG_FILE, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=LOG_FIELDS)
        if new:
            w.writeheader()
        vals.setdefault("timestamp", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        w.writerow({k: vals.get(k, "") for k in LOG_FIELDS})
        f.flush()
        os.fsync(f.fileno())               # written to disk immediately, even if the program crashes


def build_message(sender_addr, sender_name, row, pdf_path, subject_prefix=""):
    kind = row["Type"] if row["Type"] in BODY else "participation"
    vals = {"name": one_line(row["Name"]), "competition": one_line(row["Competition"]),
            "rank_text": one_line(row.get("RankText", "")) or "a top position"}
    text = BODY[kind].format(**vals)
    msg = EmailMessage()
    msg["Subject"] = subject_prefix + one_line(SUBJECT[kind].format(**vals))
    msg["From"] = formataddr((sender_name, sender_addr))
    msg["To"] = formataddr((vals["name"], row["Email"]))
    if REPLY_TO:
        msg["Reply-To"] = REPLY_TO
    msg.set_content(text)
    msg.add_alternative("<html><body style='font-family:Arial,sans-serif;font-size:15px'>"
                        + html.escape(text).replace("\n", "<br>") + "</body></html>", subtype="html")
    with open(pdf_path, "rb") as f:
        pdf_name = re.sub(r"[^A-Za-z0-9._ -]", "", f"Certificate - {vals['name']} - {vals['competition']}") + ".pdf"
        msg.add_attachment(f.read(), maintype="application", subtype="pdf", filename=pdf_name)
    return msg


class ConnectionProblem(Exception):
    pass


def connect(addr, pwd):
    """Log in to Gmail. Tries SSL (port 465) first, then STARTTLS (port 587), 2 tries each."""
    mode_pref = os.environ.get("SMTP_MODE", "auto").lower()          # auto | ssl | starttls
    attempts = []
    if mode_pref in ("auto", "ssl"):
        attempts.append(("ssl", 465))
    if mode_pref in ("auto", "starttls"):
        attempts.append(("starttls", 587))
    last = None
    for mode, port in attempts:
        for _ in range(2):
            server = None
            try:
                ctx = ssl.create_default_context()
                if mode == "ssl":
                    server = smtplib.SMTP_SSL(SMTP_HOST, port, context=ctx, timeout=60)
                else:
                    server = smtplib.SMTP(SMTP_HOST, port, timeout=60)
                    server.ehlo()
                    server.starttls(context=ctx)
                    server.ehlo()
                server.login(addr, pwd)
                return server
            except smtplib.SMTPAuthenticationError:
                raise                                         # wrong password: retrying will not help
            except (smtplib.SMTPException, OSError, ssl.SSLError) as e:
                last = e
                try:
                    server.close()
                except Exception:
                    pass
                time.sleep(2)
        print(f"  (connection via {mode.upper()} port {port} failed: {type(last).__name__}) ...")
    raise ConnectionProblem(last)


def connect_or_exit(addr, pwd):
    """Same as connect() but ends with a plain-English message instead of a traceback."""
    try:
        return connect(addr, pwd)
    except smtplib.SMTPAuthenticationError:
        sys.exit("Gmail rejected the login.\n"
                 "  - Use a Gmail APP PASSWORD (16 letters), not your normal password.\n"
                 "  - 2-Step Verification must be ON for that Google account.\n"
                 "  - Check EMAIL_ADDRESS is the same account that created the App Password.\n"
                 "  - College / Google Workspace accounts may have App Passwords disabled by the admin: "
                 "use a personal Gmail instead.")
    except ConnectionProblem as e:
        sys.exit(f"Could not log in to Gmail ({type(e.args[0]).__name__}: the connection was closed or blocked).\n"
                 "Your sheet and certificates are fine. Try these, in order:\n"
                 "  1. Switch to another network (mobile hotspot). College/office Wi-Fi often blocks e-mail sending.\n"
                 "  2. Temporarily turn off antivirus 'Email/Mail Shield' or 'SSL scanning' "
                 "(Avast, Kaspersky, Quick Heal, Norton ...) and the VPN, if any.\n"
                 "  3. Create a NEW App Password and paste it in email_settings.txt.\n"
                 "  4. If you tried many times, wait 30-60 minutes (Google pauses repeated failed logins).\n"
                 "Test only the login any time with:  python send_certificates.py --check-login")


# ---------------------------- emails straight from the Excel sheet ----------------------------
SHEET_FOR_TYPE = {"participation": "students.xlsx", "achiever": "achievers.xlsx"}
COL_ALIASES = {"name": "name", "student name": "name", "participant": "name",
               "competition": "competition", "competition name": "competition", "event": "competition",
               "email": "email", "e-mail": "email", "email id": "email", "email address": "email", "mail": "email"}


def load_sheet_emails(path):
    """{name: [(competition, email), ...]} read from the Excel sheet (the single source of truth)."""
    import pandas as pd
    df = pd.read_excel(path)
    df.columns = [COL_ALIASES.get(str(c).strip().lower(), str(c).strip().lower()) for c in df.columns]
    if "name" not in df.columns or "email" not in df.columns:
        return None
    out = {}
    for _, r in df.iterrows():
        if pd.isna(r["name"]) or not norm(r["name"]):
            continue
        comp = norm(r["competition"]) if "competition" in df.columns and not pd.isna(r["competition"]) else ""
        em = "" if pd.isna(r["email"]) else one_line(r["email"]).lower()
        out.setdefault(norm(r["name"]), []).append((comp, em))
    return out


def sheet_email(sheet, row):
    for comp, em in sheet.get(norm(row["Name"]), []):
        if comp == norm(row["Competition"]) or comp == "":      # blank competition cell = default competition
            return em
    return None


# ---------------------------- typo protection ----------------------------
TYPO_DOMAINS = {
    "gmial.com": "gmail.com", "gmai.com": "gmail.com", "gamil.com": "gmail.com", "gmali.com": "gmail.com",
    "gnail.com": "gmail.com", "gmaill.com": "gmail.com", "gmail.co": "gmail.com", "gmail.con": "gmail.com",
    "gmail.cm": "gmail.com", "gmail.comm": "gmail.com", "gmail.in": "gmail.com", "gmail.om": "gmail.com",
    "yahho.com": "yahoo.com", "yaho.com": "yahoo.com", "yahoo.con": "yahoo.com", "yahoo.comm": "yahoo.com",
    "hotmial.com": "hotmail.com", "hotmal.com": "hotmail.com", "hotmail.con": "hotmail.com",
    "outlok.com": "outlook.com", "outllok.com": "outlook.com", "outlook.con": "outlook.com",
}


def typo_hint(email):
    local, _, domain = email.partition("@")
    fix = TYPO_DOMAINS.get(domain)
    return f"{local}@{fix}" if fix else None


# ---------------------------- bounce detection (reads Gmail's "Mail Delivery Subsystem" notices) ----------------------------
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def failed_recipients(msg):
    """Addresses that a bounce message says could not be delivered."""
    found, status_failed = set(), None
    for part in msg.walk():
        if part.get_content_type() == "message/delivery-status":
            payload = part.get_payload()
            subs = payload if isinstance(payload, list) else []
            for sub in subs:
                action = str(sub.get("Action", "")).strip().lower()
                if action:
                    status_failed = status_failed or action.startswith("failed")
                fr = str(sub.get("Final-Recipient", ""))
                m = re.search(r"([A-Za-z0-9._%+\-']+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,})", fr)
                if m and action.startswith("failed"):
                    found.add(m.group(1).lower())
    hdr = msg.get("X-Failed-Recipients")
    if hdr and status_failed is not False:
        for x in str(hdr).replace(";", ",").split(","):
            if "@" in x:
                found.add(x.strip().lower())
    return found


def check_bounces(days):
    import imaplib
    import email as emaillib
    from email import policy
    from datetime import timedelta
    addr, pwd = get_credentials()
    try:
        M = imaplib.IMAP4_SSL("imap.gmail.com", 993)
        M.login(addr, pwd)
    except imaplib.IMAP4.error:
        sys.exit("Gmail rejected the login for reading your inbox. Check email_settings.txt (App Password).")
    except OSError as e:
        sys.exit(f"Could not reach Gmail to read bounce notices ({type(e).__name__}). Try another network.")
    M.select("INBOX", readonly=True)
    d = datetime.now() - timedelta(days=days)
    since = f"{d.day:02d}-{MONTHS[d.month - 1]}-{d.year}"
    typ, data = M.search(None, f'(FROM "mailer-daemon" SINCE {since})')
    bad = set()
    for num in (data[0].split() if data and data[0] else []):
        typ, msgdata = M.fetch(num, "(RFC822)")
        try:
            msg = emaillib.message_from_bytes(msgdata[0][1], policy=policy.default)
            bad |= failed_recipients(msg)
        except Exception:
            continue
    M.logout()

    rows = log_rows()
    last = {}
    for r in rows:
        last[r["key"]] = r
    marked = []
    for em in sorted(bad):
        # most recent SENT entry for that address
        cands = [r for r in last.values() if r["email"].lower() == em and r["status"] == "SENT"]
        if not cands:
            continue
        r = max(cands, key=lambda x: x["timestamp"])
        append_log(status="BOUNCED", key=r["key"], type=r["type"], name=r["name"], email=r["email"],
                   competition=r["competition"], rank=r["rank"], file=r["file"],
                   error="Gmail reported: address not found / not deliverable")
        marked.append(r)
    print(f"Checked bounce notices of the last {days} day(s): {len(bad)} undeliverable address(es) reported.")
    if not marked:
        print("No new bounced certificates found.")
        return 0
    print("\nThese certificates were NOT delivered (wrong or non-existent email):")
    for r in marked:
        print(f"   {r['name']}  <{r['email']}>  - {r['competition']}")
    print("\nFix those emails in your Excel sheet, save it, then run the same send command again.\n"
          "Only the corrected ones will be sent (no need to generate certificates again).")
    return 0


class Lock:
    """Stops two copies of this program running at the same time (a classic cause of double sending)."""
    def __enter__(self):
        try:
            self.fd = os.open(LOCK_FILE, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(self.fd, str(os.getpid()).encode())
        except FileExistsError:
            sys.exit("Another sending run seems to be active (lock file exists).\n"
                     f"If you are sure none is running, delete: {LOCK_FILE}")
        return self

    def __exit__(self, *exc):
        os.close(self.fd)
        try:
            os.remove(LOCK_FILE)
        except OSError:
            pass


# ---------------------------- main ----------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(description="Email certificates safely (no duplicates).")
    ap.add_argument("--folder", default="certificates", help="certificates folder that has manifest.csv")
    ap.add_argument("--dry-run", action="store_true", help="show what would be sent, send nothing")
    ap.add_argument("--test-to", help="send ONE sample mail to this address only (not recorded as sent)")
    ap.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    ap.add_argument("--delay", type=float, default=DEFAULT_DELAY)
    ap.add_argument("--resend", action="append", default=[], help="send again to this email (repeatable)")
    ap.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    ap.add_argument("--check-login", action="store_true", help="only test the Gmail login, send nothing")
    ap.add_argument("--check-bounces", action="store_true",
                    help="read Gmail's bounce notices and mark undeliverable certificates")
    ap.add_argument("--days", type=int, default=7, help="how many days back --check-bounces looks (default 7)")
    ap.add_argument("--sheet", help="Excel sheet to take emails from (default: students.xlsx / achievers.xlsx)")
    a = ap.parse_args(argv)

    if a.check_bounces:
        return check_bounces(a.days)

    if a.check_login:
        addr, pwd = get_credentials()
        connect_or_exit(addr, pwd).quit()
        print(f"Login OK for {addr}. You can start sending.")
        return 0

    folder = a.folder if os.path.isabs(a.folder) else os.path.join(BASE_DIR, a.folder)
    manifest = os.path.join(folder, "manifest.csv")
    if not os.path.exists(manifest):
        sys.exit(f"manifest.csv not found in {folder}\nRun the certificate generator first.")
    with open(manifest, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        manifest_fields = reader.fieldnames
        rows = list(reader)
    emails_changed = False

    # Emails are always taken from the Excel sheet (so fixing an email there is enough)
    sheet = None
    if rows:
        kind = rows[0].get("Type", "participation")
        sheet_path = a.sheet or os.path.join(BASE_DIR, SHEET_FOR_TYPE.get(kind, "students.xlsx"))
        if os.path.exists(sheet_path):
            try:
                sheet = load_sheet_emails(sheet_path)
                if sheet is None:
                    print(f"  [note] {os.path.basename(sheet_path)} has no Name/Email columns - using emails from manifest")
                else:
                    print(f"Emails read from: {sheet_path}")
                    if os.path.getmtime(sheet_path) > os.path.getmtime(manifest) + 1:
                        print("  [note] The sheet was changed after the certificates were generated. New emails are used.\n"
                              "         If you changed a NAME, RANK or COMPETITION, run the generator again first.")
                    manifest_names = {norm(r["Name"]) for r in rows}
                    new_names = [n for n in sheet if n not in manifest_names]
                    if new_names:
                        print(f"  [note] {len(new_names)} name(s) in the sheet have no certificate yet "
                              f"(run the generator): {', '.join(new_names[:5])}{' ...' if len(new_names) > 5 else ''}")
            except Exception as e:
                print(f"  [warning] could not read {sheet_path} ({type(e).__name__}: is it open/locked?). "
                      f"Using emails from manifest.")
        else:
            print(f"  [note] {os.path.basename(sheet_path)} not found - using emails from manifest")

    blocked, bounced, _failed = read_log()
    resend = {e.strip().lower() for e in a.resend}
    todo, batch_keys = [], set()
    already = invalid = missing = dup = bounce_skip = 0
    for r in rows:
        r["Email"] = one_line(r.get("Email", "")).lower()
        if sheet is not None:
            se = sheet_email(sheet, r)
            if se is not None and se != r["Email"]:
                print(f"  [email updated from sheet] {r['Name']}: {r['Email'] or 'none'} -> {se or 'none'}")
                r["Email"] = se
                emails_changed = True
        label = f"{r['Name']} <{r['Email'] or 'no email'}>"
        if not EMAIL_RE.match(r["Email"]):
            invalid += 1
            print(f"  [skip - invalid/missing email] {label}")
            continue
        hint = typo_hint(r["Email"])
        if hint:
            invalid += 1
            print(f"  [skip - looks like a typo] {label}  -> did you mean {hint} ?")
            continue
        pdf = os.path.join(folder, os.path.basename(r["File"]))       # basename: no path tricks
        if not os.path.isfile(pdf) or os.path.getsize(pdf) > MAX_PDF_BYTES:
            missing += 1
            print(f"  [skip - PDF missing/too big] {label}")
            continue
        key = make_key(r)
        if key in batch_keys:
            dup += 1
            print(f"  [skip - duplicate row in sheet] {label}")
            continue
        batch_keys.add(key)
        if key in bounced and r["Email"] not in resend:
            bounce_skip += 1
            print(f"  [skip - this address bounced earlier, correct it in the sheet] {label}")
            continue
        if key in blocked and r["Email"] not in resend:
            already += 1
            continue
        r["_pdf"], r["_key"] = pdf, key
        todo.append(r)

    if emails_changed and not a.dry_run:          # keep manifest.csv in step with the sheet
        with open(manifest, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=manifest_fields, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)

    print(f"\nCertificates in folder : {len(rows)}")
    print(f"Already sent (skipped) : {already}")
    print(f"Invalid / missing email: {invalid}   Missing PDF: {missing}   Duplicate rows: {dup}")
    if bounce_skip:
        print(f"Bounced earlier (fix email in sheet): {bounce_skip}")
    print(f"Ready to send now      : {len(todo)}")
    if len(todo) > a.limit:
        print(f"Limit {a.limit} per run -> {len(todo) - a.limit} will wait for the next run.")
    todo = todo[:a.limit]

    if a.dry_run or not todo:
        for r in todo:
            print(f"   would send: {r['Name']} <{r['Email']}>  {r['File']}")
        print("\nDry run - nothing was sent." if a.dry_run else "\nNothing to send.")
        return 0

    addr, pwd = get_credentials()
    sender_name = os.environ.get("SENDER_NAME", DEFAULT_SENDER_NAME)

    # ---- test mode: one mail to yourself, not recorded ----
    if a.test_to:
        if not EMAIL_RE.match(a.test_to):
            sys.exit("--test-to is not a valid email address")
        r = dict(todo[0])
        r["Email"] = a.test_to.strip().lower()
        server = connect_or_exit(addr, pwd)
        server.send_message(build_message(addr, sender_name, r, r["_pdf"], "[TEST] "))
        server.quit()
        print(f"Test mail with '{r['File']}' sent to {a.test_to}. Check your inbox/spam. Nothing was recorded.")
        return 0

    if not a.yes:
        if input(f"\nSend {len(todo)} emails from {addr}? Type SEND to continue: ").strip() != "SEND":
            print("Cancelled.")
            return 0

    sent = failed = uncertain = 0
    with Lock():
        server = connect_or_exit(addr, pwd)
        consecutive_fail = 0
        try:
            for i, r in enumerate(todo, 1):
                common = dict(key=r["_key"], type=r["Type"], name=r["Name"], email=r["Email"],
                              competition=r["Competition"], rank=r.get("Rank", ""), file=r["File"])
                try:
                    server.send_message(build_message(addr, sender_name, r, r["_pdf"]))
                    append_log(status="SENT", **common)          # logged immediately after acceptance
                    sent += 1
                    consecutive_fail = 0
                    print(f"[{i}/{len(todo)}] sent      -> {r['Name']} <{r['Email']}>")
                except smtplib.SMTPAuthenticationError:
                    print("Login rejected by Gmail. Stopping.")
                    break
                except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused, ValueError) as e:
                    append_log(status="FAILED", error=str(e)[:300], **common)
                    failed += 1
                    consecutive_fail += 1
                    print(f"[{i}/{len(todo)}] FAILED    -> {r['Name']} <{r['Email']}>: {str(e)[:100]}")
                except smtplib.SMTPResponseException as e:
                    text = (e.smtp_error or b"").decode(errors="ignore")
                    append_log(status="FAILED", error=f"{e.smtp_code} {text}"[:300], **common)
                    failed += 1
                    consecutive_fail += 1
                    print(f"[{i}/{len(todo)}] FAILED    -> {r['Name']}: {e.smtp_code} {text[:100]}")
                    if "quota" in text.lower() or "limit" in text.lower():
                        print("Gmail daily sending limit reached. Run again tomorrow - sent ones are skipped.")
                        break
                except (smtplib.SMTPException, OSError, TimeoutError) as e:
                    # connection dropped mid-send: we cannot know if Gmail accepted it -> never auto-retry
                    append_log(status="UNCERTAIN", error=str(e)[:300], **common)
                    uncertain += 1
                    print(f"[{i}/{len(todo)}] UNCERTAIN -> {r['Name']} <{r['Email']}> "
                          f"(connection lost; check your Gmail 'Sent' folder)")
                    try:
                        server = connect(addr, pwd)
                    except Exception:
                        print("Could not reconnect. Stopping.")
                        break
                if consecutive_fail >= 5:
                    print("5 failures in a row - stopping to be safe.")
                    break
                if i < len(todo):
                    time.sleep(a.delay)
        except KeyboardInterrupt:
            print("\nStopped by you (Ctrl+C). Progress is saved.")
        finally:
            try:
                server.quit()
            except Exception:
                pass

    print(f"\nFinished. Sent: {sent}   Failed: {failed}   Uncertain: {uncertain}")
    print(f"Log: {LOG_FILE}")
    print("\nNOTE: 'sent' means Gmail accepted the mail - it does not prove the address exists.\n"
          f"In 2-5 minutes run:  python send_certificates.py --folder {a.folder} --check-bounces")
    if failed:
        print("Failed ones will be retried automatically next time you run the same command.")
    if uncertain:
        print("UNCERTAIN ones are NOT retried automatically. Check Gmail 'Sent'; if missing, use --resend email.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
