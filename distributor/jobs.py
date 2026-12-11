"""Jobs (one uploaded sheet each) and the single background worker that generates + emails."""
import logging
import os
import queue
import smtplib
import threading
import time
import uuid

from . import db, mailer, render, settings, sheet
from .config import DAILY_LIMIT, JOBS_DIR, SEND_DELAY, SERVERLESS, STEP_SECONDS
from .settings import mail_settings

log = logging.getLogger("distributor")
ROW_FIELDS = ["idx", "line", "level", "name", "email", "branch", "competition", "date", "rank", "rank_text",
              "reason", "key", "serial", "status", "note", "file"]
_queue = queue.Queue()
_worker = None
_worker_lock = threading.Lock()


def job_dir(job_id):
    return os.path.join(JOBS_DIR, job_id)


def pdf_dir(job_id):
    return os.path.join(job_dir(job_id), "pdfs")


# ---------------------------- storage ----------------------------
def create(filename, rows):
    job_id = uuid.uuid4().hex[:12]
    os.makedirs(pdf_dir(job_id), exist_ok=True)
    db.run("INSERT INTO jobs (id, created, filename, state) VALUES (?,?,?,?)",
           (job_id, db.now(), filename, "preview"))
    db.run_many(f"INSERT INTO rows (job_id, {','.join(ROW_FIELDS)}) VALUES (?{',?' * len(ROW_FIELDS)})",
                [(job_id, *[r.get(f) for f in ROW_FIELDS]) for r in rows])
    return job_id


def get(job_id):
    return db.q1("SELECT * FROM jobs WHERE id=?", (job_id,))


def rows(job_id):
    return db.q("SELECT * FROM rows WHERE job_id=? ORDER BY idx", (job_id,))


def recent(limit=8):
    return db.q("SELECT j.id, j.created, j.filename, j.state, COUNT(r.id) AS total, "
                "SUM(CASE WHEN r.status IN ('sent','done') THEN 1 ELSE 0 END) AS delivered, "
                "MAX(r.competition) AS event "
                "FROM jobs j LEFT JOIN rows r ON r.job_id=j.id "
                "GROUP BY j.id, j.created, j.filename, j.state ORDER BY j.created DESC LIMIT ?", (limit,))


def update(job_id, **kw):
    sets = ",".join(f"{k}=?" for k in kw)
    db.run(f"UPDATE jobs SET {sets} WHERE id=?", (*kw.values(), job_id))


def update_row(row_id, **kw):
    sets = ",".join(f"{k}=?" for k in kw)
    db.run(f"UPDATE rows SET {sets} WHERE id=?", (*kw.values(), row_id))


def counts(rs):
    c = {"total": len(rs), "ready": 0, "sent": 0, "done": 0, "failed": 0, "skip": 0, "uncertain": 0}
    for r in rs:
        c[r["status"]] = c.get(r["status"], 0) + 1
    c["levels"] = {lv: sum(1 for r in rs if r["level"] == lv) for lv in db.LEVELS}
    return c


def recheck(job_id):
    """Re-validate against the send log (something may have been sent from another sheet meanwhile)."""
    rs = rows(job_id)
    before = {r["id"]: (r["status"], r["note"]) for r in rs}
    sheet.check_rows(rs)
    for r in rs:
        if before[r["id"]] != (r["status"], r["note"]):
            update_row(r["id"], status=r["status"], note=r["note"])
    return rs


def delete(job_id):
    import shutil
    db.run("DELETE FROM rows WHERE job_id=?", (job_id,))
    db.run("DELETE FROM jobs WHERE id=?", (job_id,))
    shutil.rmtree(job_dir(job_id), ignore_errors=True)


# ---------------------------- starting / stopping ----------------------------
def enqueue(job_id):
    """Start sending. Locally a background thread does the work; on serverless the browser drives step()."""
    if SERVERLESS:
        update(job_id, state="running", stop=0, message="Starting ...")
        return
    update(job_id, state="queued", stop=0, message="Waiting in queue ...")
    _ensure_worker()
    _queue.put(job_id)


def request_stop(job_id):
    update(job_id, stop=1)


def step(job_id):
    """Serverless: send for a few seconds, then return so the browser can call again.
    A short lease makes sure two open tabs never send the same list at the same time."""
    now = time.time()
    got = db.run("UPDATE jobs SET lease=? WHERE id=? AND (lease IS NULL OR lease < ?)",
                 (f"{now + STEP_SECONDS + 60:017.3f}", job_id, f"{now:017.3f}"))
    if not got:
        return False
    try:
        _process(job_id, deadline=now + STEP_SECONDS)
    except Exception as e:
        log.exception("job %s crashed", job_id)
        update(job_id, state="error", message=f"Unexpected error: {e}")
    finally:
        update(job_id, lease=None)
    return True


def _ensure_worker():
    global _worker
    with _worker_lock:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_work_loop, name="mail-worker", daemon=True)
            _worker.start()


def _work_loop():
    while True:
        job_id = _queue.get()
        try:
            _process(job_id)
        except Exception as e:                       # never let the worker die
            log.exception("job %s crashed", job_id)
            update(job_id, state="error", message=f"Unexpected error: {e}")
        finally:
            _queue.task_done()


def _process(job_id, deadline=None):
    """Generate + email everything that is ready. With a deadline it stops early and leaves the job running."""
    job = get(job_id)
    if not job or job["stop"]:
        if job:
            update(job_id, state="stopped", message="Stopped before starting.")
        return
    todo = [r for r in recheck(job_id) if r["status"] in ("ready", "failed")]
    if not todo:
        update(job_id, state="done", message="Nothing left to send.")
        return
    room = DAILY_LIMIT - db.sent_last_24h()
    if room <= 0:
        update(job_id, state="stopped", message=f"Daily limit reached ({DAILY_LIMIT} emails in 24 hours). "
                                                "Send the rest later - those already sent are skipped.")
        return
    held = len(todo) - room
    todo = todo[:room]
    org = settings.get_all()
    cfg = mail_settings()
    update(job_id, state="running", message=f"Connecting to Gmail as {cfg['address']} ...")
    try:
        server = mailer.connect()
    except mailer.MailError as e:
        update(job_id, state="error", message=str(e))
        return
    log.info("job %s: sending %d", job_id, len(todo))
    fails_in_row, sent_now = 0, 0
    try:
        for n, row in enumerate(todo, 1):
            if deadline and n > 1 and time.time() + SEND_DELAY + 6 > deadline:
                update(job_id, message=f"Sending ... {len(todo) - n + 1} to go")
                return                                  # still "running": the browser asks for the next step
            if get(job_id)["stop"]:
                update(job_id, state="stopped", message=f"Stopped by you after {sent_now} email(s). "
                                                        "Press Send to continue.")
                return
            if db.latest_status([row["key"]]).get(row["key"]) in ("SENT", "UNCERTAIN"):
                update_row(row["id"], status="done", note="Already sent earlier")
                continue
            update(job_id, message=f"Preparing the certificate for {row['name']} ...")
            try:
                serial = int(row["serial"]) if row["serial"] else db.next_serial()
                pdf = render.render(row, pdf_dir(job_id), serial=serial, org=org)
                row["file"] = os.path.basename(pdf)
                update_row(row["id"], serial=str(serial), file=row["file"])
            except Exception as e:
                log.exception("render failed")
                update_row(row["id"], status="failed", note=f"Could not create the PDF: {e}"[:200])
                continue
            update(job_id, message=f"Emailing {row['name']} <{row['email']}> ...")
            try:
                server.send_message(mailer.build_message(cfg, org, row, pdf))
                db.log_send("SENT", row, job_id=job_id)
                update_row(row["id"], status="sent", note=time.strftime("Sent at %H:%M:%S"))
                if SERVERLESS:                          # temporary disk is small; the PDF can be re-created
                    try:
                        os.remove(pdf)
                    except OSError:
                        pass
                sent_now += 1
                fails_in_row = 0
            except smtplib.SMTPAuthenticationError:
                update(job_id, state="error", message="Gmail rejected the login during sending. Stopped.")
                return
            except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused, ValueError) as e:
                db.log_send("FAILED", row, str(e), job_id)
                update_row(row["id"], status="failed", note=f"Refused by Gmail: {str(e)[:150]}")
                fails_in_row += 1
            except smtplib.SMTPResponseException as e:
                text = (e.smtp_error or b"").decode(errors="ignore")
                db.log_send("FAILED", row, f"{e.smtp_code} {text}", job_id)
                update_row(row["id"], status="failed", note=f"{e.smtp_code} {text[:150]}")
                fails_in_row += 1
                if "quota" in text.lower() or "limit" in text.lower():
                    update(job_id, state="stopped", message="Gmail's daily sending limit was reached. Press Send "
                                                            "again tomorrow - sent ones are skipped.")
                    return
            except (smtplib.SMTPException, OSError, TimeoutError) as e:
                # connection dropped mid-send: Gmail may have accepted it -> never retry automatically
                db.log_send("UNCERTAIN", row, str(e), job_id)
                update_row(row["id"], status="uncertain",
                           note="Connection lost while sending - check Gmail 'Sent' before using Resend")
                try:
                    server = mailer.connect()
                except mailer.MailError as e2:
                    update(job_id, state="error", message=f"Connection lost and could not reconnect. {e2}")
                    return
            if fails_in_row >= 5:
                update(job_id, state="stopped", message="5 failures in a row - stopped to be safe.")
                return
            if n < len(todo):
                time.sleep(SEND_DELAY)
        c = counts(rows(job_id))
        left = c["ready"] + c["failed"]
        msg = f"Finished. {c['sent'] + c['done']} of {c['total']} delivered."
        if held > 0:
            msg += f" {held} held back by the daily limit."
        if left:
            msg += f" {left} still waiting: press Send again."
        update(job_id, state="done", message=msg)
    finally:
        try:
            server.quit()
        except Exception:
            pass
