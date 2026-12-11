"""Certificate Distributor - Flask application factory."""
import hashlib
import hmac
import logging
import os
import secrets
import time
from logging.handlers import RotatingFileHandler

from flask import Flask, abort, jsonify, redirect, request, session, url_for

from . import config, db, settings


def create_app():
    app = Flask(__name__, template_folder=os.path.join(config.BASE_DIR, "templates"),
                static_folder=config.STATIC_DIR, static_url_path="/static")
    app.config.update(
        SECRET_KEY=config.SECRET_KEY,
        MAX_CONTENT_LENGTH=config.MAX_UPLOAD_MB * 1024 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=config.SECURE_COOKIES,
        PERMANENT_SESSION_LIFETIME=60 * 60 * 12,
        SEND_FILE_MAX_AGE_DEFAULT=0,
        JSON_SORT_KEYS=False,
        COMPRESS_MIMETYPES=["text/html", "text/css", "application/javascript", "application/json", "text/csv"],
        COMPRESS_MIN_SIZE=600,
    )
    _setup_logging(app)
    if not config.SETUP_MISSING:
        db.init()

    try:
        from flask_compress import Compress
        Compress(app)
    except ImportError:
        pass

    # cache-busting: static URLs carry a hash of the file, so browsers may cache them for a year
    asset_hash = {}

    def asset(filename):
        path = os.path.join(app.static_folder, filename)
        if not os.path.exists(path):          # static files served by the host's CDN, not bundled with the app
            return url_for("static", filename=filename, v=config.BUILD_ID)
        mtime = os.path.getmtime(path)
        if asset_hash.get(filename, (0,))[0] != mtime:
            with open(path, "rb") as f:
                asset_hash[filename] = (mtime, hashlib.md5(f.read()).hexdigest()[:10])
        return url_for("static", filename=filename, v=asset_hash[filename][1])

    @app.context_processor
    def globals_():
        return {"asset": asset, "csrf_token": csrf_token, "login_enabled": bool(config.ACCESS_PASSWORD),
                "LEVELS": db.LEVELS, "LEVEL_LABEL": db.LEVEL_LABEL,
                "org_name": settings.DEFAULTS["organiser"] if config.SETUP_MISSING
                else settings.get_all()["organiser"]}

    # ---------------- login + CSRF ----------------
    failed_logins = {}

    def csrf_token():
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(32)
        return session["csrf"]

    @app.before_request
    def guard():
        ep = request.endpoint or ""
        if ep in ("static", "healthz"):
            return
        if config.SETUP_MISSING:                       # a hosted deployment that is not safe to use yet
            from flask import render_template
            return render_template("setup.html", missing=config.SETUP_MISSING), 503
        if config.ACCESS_PASSWORD and not session.get("auth") and ep != "login":
            if request.path.startswith("/api/"):
                return jsonify(error="Please log in again."), 401
            return redirect(url_for("login", next=request.full_path if request.method == "GET" else "/"))
        if request.method == "POST":
            sent = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token", "")
            if not sent or not hmac.compare_digest(sent, session.get("csrf", "")):
                if request.path.startswith("/api/"):
                    return jsonify(error="Session expired - reload the page."), 400
                abort(400, "Session expired - go back and reload the page.")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        from flask import render_template
        if not config.ACCESS_PASSWORD:
            return redirect("/")
        error = None
        if request.method == "POST":
            ip = request.remote_addr or "?"
            recent = [t for t in failed_logins.get(ip, []) if t > time.time() - 300]
            if len(recent) >= 5:
                error = "Too many wrong attempts. Wait 5 minutes."
            elif hmac.compare_digest(request.form.get("password", ""), config.ACCESS_PASSWORD):
                session.clear()
                session.permanent = True
                session["auth"] = True
                nxt = request.args.get("next", "/")
                return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else "/")
            else:
                recent.append(time.time())
                error = "Wrong password."
            failed_logins[ip] = recent
        return render_template("login.html", error=error)

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.get("/healthz")
    def healthz():
        if not config.SETUP_MISSING:
            db.q1("SELECT 1 AS ok")
        return {"ok": True}

    @app.after_request
    def headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        resp.headers.setdefault("Content-Security-Policy",
                                "default-src 'self'; img-src 'self' data: blob:; style-src 'self'; "
                                "script-src 'self'; frame-src 'self'; object-src 'self'; base-uri 'self'; "
                                "form-action 'self'; frame-ancestors 'self'")
        if request.path.startswith("/static/") and request.args.get("v"):
            resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        elif resp.mimetype in ("text/html", "application/json"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    from .web import register
    register(app)
    return app


def _setup_logging(app):
    if config.SERVERLESS:                     # the host collects standard output; there is no lasting log file
        handler = logging.StreamHandler()
    else:
        handler = RotatingFileHandler(config.LOG_PATH, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    for name in ("distributor", "waitress"):
        lg = logging.getLogger(name)
        lg.setLevel(logging.INFO)
        lg.addHandler(handler)
    app.logger.addHandler(handler)
