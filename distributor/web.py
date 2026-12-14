"""Pages and JSON endpoints."""
import csv
import io
import json
import logging
import os
import re
import shutil
import tempfile
import zipfile

from flask import (Response, abort, jsonify, redirect, render_template, request, send_file, url_for)

from . import db, jobs, mailer, render, settings, sheet
from .config import DAILY_LIMIT, MAX_UPLOAD_MB, SERVERLESS
from .settings import mail_settings

log = logging.getLogger("distributor")
ID_RE = re.compile(r"^[a-f0-9]{12}$")
SHEET_EXT = (".xlsx", ".xls", ".csv")
TEMPLATE_EXT = (".png", ".jpg", ".jpeg", ".pdf", ".webp")
FONTS = ["serif", "serif-bold", "serif-italic", "serif-bolditalic", "sans", "sans-bold", "script"]


def _job_or_404(job_id):
    job = jobs.get(job_id) if ID_RE.match(job_id or "") else None
    if not job:
        abort(404)
    return job


def _template_or_404(tid):
    t = render.get_template(tid) if ID_RE.match(tid or "") else None
    if not t:
        abort(404)
    return t


def nice_date(value):
    """'2026-12-18' (date picker) -> '18 December 2026'. Anything else is kept as typed."""
    from datetime import datetime
    value = str(value or "").strip()[:60]
    try:
        return datetime.strptime(value, "%Y-%m-%d").strftime("%d %B %Y")
    except ValueError:
        return value


def _mail_public():
    cfg = mail_settings()
    return {"configured": cfg["configured"], "address": cfg["address"], "reply_to": cfg["reply_to"],
            "source": cfg["source"], "has_password": bool(cfg["password"])}


def register(app):
    # ---------------------------- dashboard + upload ----------------------------
    @app.get("/")
    def index():
        org = settings.get_all()
        designs = {lv: (render.get_template(org["level_template"][lv]) if org["level_template"][lv] else None)
                   for lv in db.LEVELS}
        return render_template("index.html", mail=_mail_public(), recent=jobs.recent(),
                               sent_today=db.sent_last_24h(), daily_limit=DAILY_LIMIT, designs=designs,
                               max_upload=MAX_UPLOAD_MB,
                               today=__import__("datetime").date.today().isoformat(),
                               error=request.args.get("error"))

    @app.post("/upload")
    def upload():
        comp = re.sub(r"\s+", " ", request.form.get("competition", "")).strip()[:200]
        date = nice_date(request.form.get("date", ""))
        level = request.form.get("level", "").strip()
        level = level if level in db.LEVELS else ""
        f = request.files.get("sheet")
        pasted = request.form.get("pasted", "").strip()
        try:
            if f and f.filename:
                ext = os.path.splitext(f.filename)[1].lower()
                if ext not in SHEET_EXT:
                    raise ValueError("Please upload an .xlsx, .xls or .csv file.")
                with tempfile.TemporaryDirectory() as tmp:
                    path = os.path.join(tmp, "sheet" + ext)
                    f.save(path)
                    df = sheet.read_file(path)
                name = re.sub(r"[^\w .()-]", "", f.filename)[:80] or "sheet"
            elif pasted:
                df = sheet.read_pasted(pasted[:500_000])
                name = "Pasted list"
            else:
                raise ValueError("Add the people first: type their names and emails, or upload an Excel sheet.")
            rows = sheet.build_rows(df, comp, date, level)
            if not rows:
                raise ValueError("No names were found.")
        except ValueError as e:
            return redirect(url_for("index", error=str(e)))
        except Exception as e:
            log.exception("sheet read failed")
            return redirect(url_for("index", error=f"Could not read the sheet ({type(e).__name__}). "
                                                   "Is it a normal Excel file with a header row?"))
        job_id = jobs.create(name, rows)
        log.info("job %s created from %s with %d rows", job_id, name, len(rows))
        return redirect(url_for("job_page", job_id=job_id))

    @app.get("/sample-sheet.xlsx")
    def sample_sheet():
        import pandas as pd
        df = pd.DataFrame([
            {"Name": "Riya Sharma", "Email": "riya@example.com", "Competition": "Debate",
             "Date": "08 December 2026", "Level": "Participation", "Rank": "", "Reason": ""},
            {"Name": "Aman Verma", "Email": "aman@example.com", "Competition": "Debate",
             "Date": "08 December 2026", "Level": "Achievement", "Rank": "1", "Reason": ""},
            {"Name": "Kavya Singh", "Email": "kavya@example.com", "Competition": "Debate",
             "Date": "08 December 2026", "Level": "Finalist", "Rank": "", "Reason": ""},
            {"Name": "Neha Patel", "Email": "neha@example.com", "Competition": "Debate",
             "Date": "08 December 2026", "Level": "Appreciation", "Rank": "", "Reason": "anchoring the event"},
        ])
        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine="openpyxl") as xw:
            df.to_excel(xw, index=False, sheet_name="Certificates")
            ws = xw.sheets["Certificates"]
            for col, width in zip("ABCDEFG", (22, 28, 22, 18, 15, 8, 26)):
                ws.column_dimensions[col].width = width
        buf.seek(0)
        return send_file(buf, as_attachment=True, download_name="certificate_sheet_sample.xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    # ---------------------------- jobs ----------------------------
    @app.get("/job/<job_id>")
    def job_page(job_id):
        job = _job_or_404(job_id)
        rs = jobs.recheck(job_id) if job["state"] in ("preview", "done", "stopped", "error") else jobs.rows(job_id)
        return render_template("job.html", job=job, rows=rs, c=jobs.counts(rs), mail=_mail_public(),
                               serverless=SERVERLESS,
                               now_iso=__import__("datetime").date.today().isoformat())

    def _status(job_id):
        job = _job_or_404(job_id)
        rs = jobs.rows(job_id)
        return jsonify(state=job["state"], message=job["message"], counts=jobs.counts(rs),
                       mode="step" if SERVERLESS else "poll",
                       rows=[[r["id"], r["status"], r["note"] or "", r["file"] or ""] for r in rs])

    @app.get("/api/job/<job_id>")
    def job_status(job_id):
        return _status(job_id)

    @app.post("/api/job/<job_id>/step")
    def job_step(job_id):
        """Serverless hosts cannot run background work: the open page asks for one batch at a time."""
        job = _job_or_404(job_id)
        if SERVERLESS and job["state"] == "running":
            jobs.step(job_id)
        return _status(job_id)

    @app.post("/api/job/<job_id>/send")
    def job_send(job_id):
        job = _job_or_404(job_id)
        if not mail_settings()["configured"]:
            return jsonify(error="No sender account yet. Add the Gmail address and App Password in Settings."), 400
        if job["state"] in ("running", "queued") and not SERVERLESS:
            return jsonify(error="This list is already being sent."), 409
        jobs.enqueue(job_id)
        return jsonify(ok=True, mode="step" if SERVERLESS else "poll")

    @app.post("/api/job/<job_id>/stop")
    def job_stop(job_id):
        _job_or_404(job_id)
        jobs.request_stop(job_id)
        return jsonify(ok=True)

    @app.post("/api/job/<job_id>/delete")
    def job_delete(job_id):
        job = _job_or_404(job_id)
        if job["state"] in ("running", "queued"):
            return jsonify(error="Stop sending first."), 409
        jobs.delete(job_id)
        return jsonify(ok=True, redirect=url_for("index"))

    @app.post("/api/job/<job_id>/row/<int:row_id>/resend")
    def row_resend(job_id, row_id):
        job = _job_or_404(job_id)
        row = db.q1("SELECT * FROM rows WHERE id=? AND job_id=?", (row_id, job_id))
        if not row or job["state"] in ("running", "queued"):
            abort(400)
        if row["status"] in ("done", "sent", "uncertain"):
            db.log_send("RESEND", row, "marked for resend by user", job_id)
            jobs.update_row(row_id, status="ready", note="Will be sent again")
        return jsonify(ok=True)

    @app.post("/api/job/<job_id>/row/<int:row_id>/edit")
    def row_edit(job_id, row_id):
        """Fix one person's details right in the browser, without re-uploading."""
        job = _job_or_404(job_id)
        row = db.q1("SELECT * FROM rows WHERE id=? AND job_id=?", (row_id, job_id))
        if not row or job["state"] in ("running", "queued"):
            return jsonify(error="Please wait until sending has finished."), 409
        data = request.get_json(silent=True) or {}
        txt = lambda k, n=200: re.sub(r"\s+", " ", str(data.get(k, row[k]) or "")).strip()[:n]   # noqa: E731
        name = txt("name") or row["name"]
        email = txt("email").lower().replace(" ", "")
        level = data.get("level", row["level"])
        level = level if level in db.LEVELS else row["level"]
        rank = txt("rank", 60)
        competition = txt("competition")
        date = nice_date(data.get("date", row["date"]))
        from .sheet import ac
        rank_text = ac.parse_rank(rank)[1] if rank else ""
        key = db.make_key(level, email, name, competition, rank)
        jobs.update_row(row_id, name=name, email=email, level=level, rank=rank, rank_text=rank_text,
                        competition=competition, date=date, key=key, status="ready", note="", file="", serial="")
        rs = jobs.recheck(job_id)
        r = next(x for x in rs if x["id"] == row_id)
        return jsonify(ok=True, row={k: r[k] for k in ("name", "email", "level", "rank", "rank_text", "competition",
                                                       "date", "status", "note")})

    @app.post("/api/job/<job_id>/fill")
    def job_fill(job_id):
        """Fill a missing event name / date for every person that lacks it."""
        job = _job_or_404(job_id)
        if job["state"] in ("running", "queued"):
            return jsonify(error="Please wait until sending has finished."), 409
        data = request.get_json(silent=True) or {}
        comp = re.sub(r"\s+", " ", str(data.get("competition", ""))).strip()[:200]
        date = nice_date(data.get("date", ""))
        changed = 0
        for r in jobs.rows(job_id):
            if r["status"] in ("sent", "done"):
                continue
            upd = {}
            if comp and not r["competition"]:
                upd["competition"] = comp
            if date and not r["date"]:
                upd["date"] = date
            if upd:
                key = db.make_key(r["level"], r["email"], r["name"], upd.get("competition", r["competition"]), r["rank"])
                jobs.update_row(r["id"], key=key, status="ready", note="", **upd)
                changed += 1
        jobs.recheck(job_id)
        return jsonify(ok=True, changed=changed)

    @app.get("/job/<job_id>/row/<int:row_id>/certificate.pdf")
    def row_pdf(job_id, row_id):
        _job_or_404(job_id)
        row = db.q1("SELECT * FROM rows WHERE id=? AND job_id=?", (row_id, job_id))
        if not row:
            abort(404)
        if row["file"]:                                  # the exact PDF that was emailed
            path = os.path.join(jobs.pdf_dir(job_id), os.path.basename(row["file"]))
            if os.path.isfile(path):
                return send_file(path, mimetype="application/pdf", download_name=row["file"])
        tmp = tempfile.mkdtemp()
        try:
            path = render.render(row, tmp, serial=int(row["serial"]) if row["serial"] else None)
            with open(path, "rb") as f:
                data = f.read()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        return Response(data, mimetype="application/pdf",
                        headers={"Content-Disposition": f'inline; filename="preview_{row_id}.pdf"'})

    @app.post("/api/job/<job_id>/test")
    def job_test(job_id):
        _job_or_404(job_id)
        to = str((request.get_json(silent=True) or {}).get("to", "")).strip().lower()
        if not sheet.sc.EMAIL_RE.match(to):
            return jsonify(error="Enter a valid email address."), 400
        rs = jobs.rows(job_id)
        rid = (request.get_json(silent=True) or {}).get("row")
        row = next((r for r in rs if r["id"] == rid), None) or next((r for r in rs if r["status"] != "skip"), None)
        if not row:
            return jsonify(error="No valid row to test with."), 400
        row = dict(row, email=to)
        tmp = tempfile.mkdtemp()
        try:
            pdf = render.render(row, tmp, serial=None)
            server = mailer.connect()
            try:
                server.send_message(mailer.build_message(mail_settings(), settings.get_all(), row, pdf, "[TEST] "))
            finally:
                server.quit()
        except mailer.MailError as e:
            return jsonify(error=str(e)), 400
        except Exception as e:
            log.exception("test mail failed")
            return jsonify(error=f"Sending failed: {e}"), 500
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        return jsonify(ok=True, message=f"Test email with {row['name']}'s certificate sent to {to}. "
                                        "Nothing was recorded.")

    @app.get("/job/<job_id>/certificates.zip")
    def job_zip(job_id):
        _job_or_404(job_id)
        folder = jobs.pdf_dir(job_id)
        files = sorted(f for f in os.listdir(folder) if f.endswith(".pdf")) if os.path.isdir(folder) else []
        if not files or SERVERLESS:
            abort(404)
        tmp = tempfile.SpooledTemporaryFile(max_size=50 * 1024 * 1024)
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as z:     # PDFs are already compressed
            for fn in files:
                z.write(os.path.join(folder, fn), fn)
        tmp.seek(0)
        return send_file(tmp, mimetype="application/zip", as_attachment=True,
                         download_name=f"certificates_{job_id}.zip")

    # ---------------------------- designs / templates ----------------------------
    @app.get("/designs")
    def designs():
        org = settings.get_all()
        tpls = db.q("SELECT id, name, level, width, height, created FROM templates ORDER BY created DESC")
        return render_template("designs.html", org=org, templates=tpls, error=request.args.get("error"))

    @app.get("/designs/preview/<level>.png")
    def design_preview(level):
        if level not in db.LEVELS:
            abort(404)
        date = nice_date(request.args.get("date", "")[:20]) if request.args.get("date") else None
        comp = re.sub(r"\s+", " ", request.args.get("competition", "")).strip()[:200] or None
        resp = send_file(render.sample_preview(level, date=date, competition=comp), mimetype="image/png")
        resp.headers["Cache-Control"] = "private, max-age=60"
        return resp

    @app.post("/designs/upload")
    def design_upload():
        f = request.files.get("file")
        level = request.form.get("level", "")
        name = re.sub(r"\s+", " ", request.form.get("name", "")).strip()[:80]
        if level not in db.LEVELS:
            return redirect(url_for("designs", error="Choose the level this template is for."))
        if not f or not f.filename or os.path.splitext(f.filename)[1].lower() not in TEMPLATE_EXT:
            return redirect(url_for("designs", error="Upload the template as PNG, JPG, WEBP or PDF."))
        try:
            tid, w, h = render.import_template_file(f.read(), f.filename)
        except Exception as e:
            log.exception("template import failed")
            return redirect(url_for("designs", error=f"Could not read that file as an image or PDF ({e})."))
        db.run("INSERT INTO templates (id,name,level,image,width,height,layout,created) VALUES (?,?,?,?,?,?,?,?)",
               (tid, name or f"{db.LEVEL_LABEL[level]} template", level, f"{tid}.png", w, h,
                json.dumps(render.default_layout(level)), db.now()))
        return redirect(url_for("design_edit", tid=tid))

    @app.get("/designs/<tid>/edit")
    def design_edit(tid):
        t = _template_or_404(tid)
        org = settings.get_all()
        sample = render.values_for(render.sample_row(t["level"]), org, 1)
        return render_template("editor.html", t=t, sample=sample, fonts=FONTS,
                               in_use=org["level_template"].get(t["level"]) == tid)

    @app.get("/designs/<tid>/image.jpg")
    def design_image(tid):
        _template_or_404(tid)
        resp = send_file(render.template_file(f"{tid}_web.jpg"), mimetype="image/jpeg")
        resp.headers["Cache-Control"] = "private, max-age=31536000, immutable"
        return resp

    @app.post("/api/designs/<tid>/layout")
    def design_save(tid):
        _template_or_404(tid)
        data = request.get_json(silent=True) or {}
        fields = []
        for f in (data.get("fields") or [])[:40]:
            try:
                fields.append({
                    "text": str(f.get("text", ""))[:300],
                    "x": min(max(float(f.get("x", 0.5)), 0), 1), "y": min(max(float(f.get("y", 0.5)), 0), 1),
                    "size": min(max(float(f.get("size", 0.04)), 0.005), 0.3),
                    "max_w": min(max(float(f.get("max_w", 0.8)), 0.05), 1),
                    "font": f.get("font") if f.get("font") in FONTS else "serif",
                    "color": f.get("color") if re.fullmatch(r"#[0-9a-fA-F]{6}", str(f.get("color"))) else "#222222",
                    "align": f.get("align") if f.get("align") in ("left", "center", "right") else "center",
                    "upper": bool(f.get("upper")),
                })
            except (TypeError, ValueError):
                return jsonify(error="Invalid field values."), 400
        name = re.sub(r"\s+", " ", str(data.get("name", ""))).strip()[:80]
        db.run("UPDATE templates SET layout=?" + (", name=?" if name else "") + " WHERE id=?",
               (json.dumps({"fields": fields}), *([name] if name else []), tid))
        return jsonify(ok=True)

    @app.get("/designs/<tid>/sample.pdf")
    def design_sample(tid):
        t = _template_or_404(tid)
        org = settings.get_all()
        org["level_template"] = dict(org["level_template"], **{t["level"]: tid})
        tmp = tempfile.mkdtemp()
        try:
            path = render.render(render.sample_row(t["level"]), tmp, serial=1, org=org)
            with open(path, "rb") as f:
                data = f.read()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        return Response(data, mimetype="application/pdf", headers={"Content-Disposition": "inline"})

    @app.post("/designs/<tid>/use")
    def design_use(tid):
        t = _template_or_404(tid)
        settings.save({"level_template": {t["level"]: tid}})
        return redirect(url_for("designs"))

    @app.post("/designs/builtin/<level>")
    def design_builtin(level):
        if level in db.LEVELS:
            settings.save({"level_template": {level: ""}})
        return redirect(url_for("designs"))

    @app.post("/designs/<tid>/delete")
    def design_delete(tid):
        t = _template_or_404(tid)
        if settings.get_all()["level_template"].get(t["level"]) == tid:
            settings.save({"level_template": {t["level"]: ""}})
        db.run("DELETE FROM templates WHERE id=?", (tid,))
        render.delete_template_files(tid)
        return redirect(url_for("designs"))

    # ---------------------------- settings ----------------------------
    @app.route("/settings", methods=["GET", "POST"])
    def settings_page():
        saved = False
        if request.method == "POST":
            settings.save({k: request.form.get(k, "") for k in settings.TEXT_KEYS if k in request.form})
            saved = True
        sample = {"name": "Riya Sharma", "competition": "Debate Competition", "date": "18 December 2026",
                  "rank": "First Position", "reason": "anchoring the event", "level": ""}
        return render_template("settings.html", org=settings.get_all(), mail=_mail_public(), saved=saved,
                               placeholders=settings.PLACEHOLDERS, sample=sample, serverless=SERVERLESS,
                               mail_note=request.args.get("mail"), mail_why=request.args.get("why", ""),
                               sign_note=request.args.get("sign"),
                               signers=[(w, label, bool(render.signature_file(w)), bool(db.get_setting(f"sign_{w}")))
                                        for w, label in render.SIGNERS.items()])

    @app.post("/settings/signature/<who>")
    def settings_signature(who):
        if who not in render.SIGNERS:
            abort(404)
        if request.form.get("action") == "remove":
            render.remove_signature(who)
        else:
            f = request.files.get("image")
            if not f or not f.filename:
                return redirect(url_for("settings_page", sign="none") + "#signatures")
            crop = request.form.get("crop", "").split(",")
            try:
                render.save_signature(who, f.stream, crop=crop if len(crop) == 4 else None,
                                      angle=request.form.get("angle", "0"),
                                      clean=request.form.get("clean") == "1")
            except render.NoSignatureFound:
                return redirect(url_for("settings_page", sign="empty") + "#signatures")
            except Exception:
                return redirect(url_for("settings_page", sign="bad") + "#signatures")
        return redirect(url_for("settings_page", sign="ok") + "#signatures")

    @app.get("/settings/signature/<who>.png")
    def signature_image(who):
        path = render.signature_file(who)
        if not path:
            abort(404)
        resp = send_file(path, mimetype="image/png")
        resp.headers["Cache-Control"] = "private, no-store"
        return resp

    @app.post("/settings/mail")
    def settings_mail():
        """Change the sending account from the browser. The password is stored, never shown again."""
        if request.form.get("action") == "reset":
            settings.clear_mail()
            return redirect(url_for("settings_page", mail="reset") + "#sender")
        address = request.form.get("address", "").strip().lower()
        reply_to = request.form.get("reply_to", "").strip().lower()
        if not sheet.sc.EMAIL_RE.match(address) or (reply_to and not sheet.sc.EMAIL_RE.match(reply_to)):
            return redirect(url_for("settings_page", mail="invalid") + "#sender")
        settings.save_mail(address, request.form.get("password", ""), reply_to)
        if not mail_settings()["configured"]:
            return redirect(url_for("settings_page", mail="nopass") + "#sender")
        try:
            mailer.test_login()
        except mailer.MailError as e:
            return redirect(url_for("settings_page", mail="failed", why=str(e)[:300]) + "#sender")
        return redirect(url_for("settings_page", mail="ok") + "#sender")

    @app.post("/api/mail/test-login")
    def mail_test_login():
        try:
            mailer.test_login()
        except mailer.MailError as e:
            return jsonify(error=str(e)), 400
        return jsonify(ok=True, message=f"Login OK for {mail_settings()['address']}.")

    @app.post("/api/bounces")
    def bounces():
        try:
            marked = mailer.check_bounces()
        except mailer.MailError as e:
            return jsonify(error=str(e)), 400
        return jsonify(ok=True, bounced=[{"name": r["name"], "email": r["email"], "competition": r["competition"]}
                                         for r in marked])

    # ---------------------------- history ----------------------------
    @app.get("/history")
    def history():
        qtext = request.args.get("q", "").strip()[:100]
        page = max(int(request.args.get("page", 1) or 1), 1)
        per = 100
        where, args = "", ()
        if qtext:
            where = ("WHERE LOWER(name) LIKE ? OR LOWER(email) LIKE ? OR LOWER(competition) LIKE ? "
                     "OR LOWER(status) LIKE ?")
            args = (f"%{qtext.lower()}%",) * 4
        total = db.q1(f"SELECT COUNT(*) AS n FROM sends {where}", args)["n"]
        rs = db.q(f"SELECT * FROM sends {where} ORDER BY id DESC LIMIT ? OFFSET ?", (*args, per, (page - 1) * per))
        return render_template("history.html", rows=rs, q=qtext, page=page, pages=max((total + per - 1) // per, 1),
                               total=total)

    @app.get("/history.csv")
    def history_csv():
        buf = io.StringIO()
        w = csv.writer(buf)
        cols = ["ts", "status", "level", "name", "email", "competition", "rank", "file", "error"]
        w.writerow(cols)
        for r in db.q("SELECT * FROM sends ORDER BY id"):
            w.writerow([r[c] for c in cols])
        return Response(buf.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": "attachment; filename=send_history.csv"})

    @app.errorhandler(413)
    def too_big(_):
        return redirect(url_for("index", error=f"That file is too big (the limit is {MAX_UPLOAD_MB} MB)."))

    @app.errorhandler(404)
    def not_found(_):
        if request.path.startswith("/api/"):
            return jsonify(error="Not found"), 404
        return render_template("message.html", title="Not found", text="That page does not exist."), 404

    @app.errorhandler(500)
    def server_error(_):
        log.exception("server error")
        if request.path.startswith("/api/"):
            return jsonify(error="Something went wrong on the server. See data/app.log."), 500
        return render_template("message.html", title="Something went wrong",
                               text="The error was written to data/app.log."), 500
