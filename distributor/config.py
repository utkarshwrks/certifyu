"""Paths and settings read from the environment (.env)."""
import os
import secrets

import hashlib
import tempfile

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORE_DIR = os.path.join(BASE_DIR, "core")
STATIC_DIR = os.path.join(BASE_DIR, "public", "static")

def load_dotenv(path):
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_dotenv(os.path.join(BASE_DIR, ".env"))


def env(name, default=""):
    return os.environ.get(name, default).strip()


# Serverless hosts (Vercel): no background threads, and only /tmp is writable and it is not permanent.
def _read_only_host():
    """Serverless bundles are mounted read-only: if the app folder cannot be written, only /tmp can be used."""
    if env("DATA_DIR"):
        return False
    try:
        os.makedirs(os.path.join(BASE_DIR, "data"), exist_ok=True)
        probe = os.path.join(BASE_DIR, "data", ".write-test")
        with open(probe, "w"):
            pass
        os.remove(probe)
        return False
    except OSError:
        return True


SERVERLESS = bool(env("VERCEL") or env("VERCEL_ENV") or env("VERCEL_URL") or env("AWS_LAMBDA_FUNCTION_NAME")
                  or env("SERVERLESS") == "1" or _read_only_host())
DATABASE_URL = env("DATABASE_URL") or env("POSTGRES_URL")
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = "postgresql://" + DATABASE_URL[len("postgres://"):]

DATA_DIR = env("DATA_DIR") or (os.path.join(tempfile.gettempdir(), "certificate-distributor") if SERVERLESS
                               else os.path.join(BASE_DIR, "data"))
JOBS_DIR = os.path.join(DATA_DIR, "jobs")
TEMPLATES_DIR = os.path.join(DATA_DIR, "templates")
DB_PATH = os.path.join(DATA_DIR, "distributor.db")
LOG_PATH = os.path.join(DATA_DIR, "app.log")
LEGACY_SENT_LOG = os.path.join(os.path.dirname(BASE_DIR), "sent_log.csv")   # old CLI log, imported once

for d in (DATA_DIR, JOBS_DIR, TEMPLATES_DIR):
    os.makedirs(d, exist_ok=True)


def _secret_key():
    key = env("SECRET_KEY")
    if key:
        return key
    if SERVERLESS:      # every instance must derive the same key, or logins would break between requests
        seed = "certificate-distributor|" + env("APP_ACCESS_PASSWORD") + "|" + DATABASE_URL
        return hashlib.sha256(seed.encode()).hexdigest()
    path = os.path.join(DATA_DIR, ".secret_key")          # generated once, kept across restarts
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write(secrets.token_hex(32))
        os.chmod(path, 0o600)
    with open(path) as f:
        return f.read().strip()


SECRET_KEY = _secret_key()
BUILD_ID = (env("VERCEL_GIT_COMMIT_SHA") or env("VERCEL_DEPLOYMENT_ID") or "1")[:10]
ACCESS_PASSWORD = env("APP_ACCESS_PASSWORD")             # empty = no login screen (local use only)
HOST = env("HOST", "127.0.0.1")
PORT = int(env("PORT", "8000") or 8000)
SEND_DELAY = float(env("SEND_DELAY", "3") or 3)          # seconds between emails
DAILY_LIMIT = int(env("DAILY_LIMIT", "450") or 450)      # Gmail personal accounts: ~500 / 24h
MAX_UPLOAD_MB = 4 if SERVERLESS else int(env("MAX_UPLOAD_MB", "15") or 15)   # Vercel caps requests at 4.5 MB
STEP_SECONDS = int(env("STEP_SECONDS", "20") or 20)     # serverless: how long one sending request may work

# What a serverless deployment still needs before it is safe to use (shown as a setup page)
SETUP_MISSING = []
if SERVERLESS:
    if not ACCESS_PASSWORD:
        SETUP_MISSING.append(("APP_ACCESS_PASSWORD", "A password for signing in. Without it anyone with the "
                              "link could send email from your account."))
    if not DATABASE_URL:
        SETUP_MISSING.append(("DATABASE_URL", "A Postgres database (add Neon from the Vercel Marketplace). "
                              "It keeps the register of issued certificates, so nobody is emailed twice."))
SECURE_COOKIES = env("SECURE_COOKIES", "0") == "1"       # set 1 when served over HTTPS


def env_mail():
    """Sender account from the environment (.env). The Settings page can override it."""
    return {"address": env("EMAIL_ADDRESS"), "password": env("EMAIL_APP_PASSWORD").replace(" ", ""),
            "reply_to": env("REPLY_TO")}
