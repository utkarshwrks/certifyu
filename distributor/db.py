"""Storage: settings, templates, jobs, rows, files and the permanent send register.

SQLite by default (data/distributor.db). When DATABASE_URL is set (e.g. Neon Postgres on Vercel)
the same queries run on Postgres, so nothing is lost between serverless invocations.
"""
import csv
import json
import os
import re
import sqlite3
import threading
from datetime import datetime, timedelta

from .config import DATABASE_URL, DB_PATH, LEGACY_SENT_LOG, SERVERLESS

PG = bool(DATABASE_URL)
_local = threading.local()
_write_lock = threading.RLock()

LEVELS = ("participation", "achievement", "finalist", "appreciation")
LEVEL_LABEL = {"participation": "Participation", "achievement": "Achievement", "finalist": "Finalist",
               "appreciation": "Appreciation"}
# the key "type" stays compatible with the old command-line sent_log.csv
KEY_TYPE = {"participation": "participation", "achievement": "achiever", "finalist": "finalist",
            "appreciation": "appreciation"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS blobs (name TEXT PRIMARY KEY, data BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS templates (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, level TEXT NOT NULL, image TEXT NOT NULL,
    width INTEGER NOT NULL, height INTEGER NOT NULL, layout TEXT NOT NULL, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY, created TEXT NOT NULL, filename TEXT NOT NULL, state TEXT NOT NULL,
    message TEXT NOT NULL DEFAULT '', stop INTEGER NOT NULL DEFAULT 0, lease TEXT);
CREATE TABLE IF NOT EXISTS rows (
    id INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT NOT NULL,
    idx INTEGER NOT NULL, line INTEGER, level TEXT NOT NULL, name TEXT NOT NULL, email TEXT NOT NULL,
    branch TEXT, competition TEXT, date TEXT, rank TEXT, rank_text TEXT, reason TEXT,
    key TEXT NOT NULL, serial TEXT, status TEXT NOT NULL, note TEXT, file TEXT);
CREATE INDEX IF NOT EXISTS rows_job ON rows(job_id, idx);
CREATE TABLE IF NOT EXISTS sends (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, status TEXT NOT NULL, key TEXT NOT NULL,
    level TEXT, name TEXT, email TEXT, competition TEXT, rank TEXT, file TEXT, error TEXT, job_id TEXT);
CREATE INDEX IF NOT EXISTS sends_key ON sends(key, id);
CREATE INDEX IF NOT EXISTS sends_ts ON sends(ts)
"""


def _dialect(sql):
    if not PG:
        return sql
    return (sql.replace("?", "%s").replace("INTEGER PRIMARY KEY AUTOINCREMENT", "BIGSERIAL PRIMARY KEY")
            .replace("BLOB", "BYTEA"))


def conn():
    c = getattr(_local, "conn", None)
    if PG:
        if c is None or c.closed:
            import psycopg
            from psycopg.rows import dict_row
            c = psycopg.connect(DATABASE_URL, autocommit=True, row_factory=dict_row, connect_timeout=15)
            _local.conn = c
        return c
    if c is None:
        c = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False, isolation_level=None)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
        _local.conn = c
    return c


def _execute(sql, args=()):
    sql = _dialect(sql)
    try:
        return conn().execute(sql, tuple(args))
    except Exception as e:
        # a pooled Postgres connection can be closed while the function was idle: reconnect once
        if PG and type(e).__name__ in ("OperationalError", "InterfaceError"):
            _local.conn = None
            return conn().execute(sql, tuple(args))
        raise


def q(sql, args=()):
    return [dict(r) for r in _execute(sql, args).fetchall()]


def q1(sql, args=()):
    r = _execute(sql, args).fetchone()
    return dict(r) if r else None


def run(sql, args=()):
    """Execute a write. Returns the number of rows changed."""
    with _write_lock:
        return _execute(sql, args).rowcount


def run_many(sql, seq):
    seq = [tuple(s) for s in seq]
    if not seq:
        return
    with _write_lock:
        c = conn()
        if PG:
            with c.cursor() as cur:
                cur.executemany(_dialect(sql), seq)
        else:
            c.execute("BEGIN")
            c.executemany(sql, seq)
            c.execute("COMMIT")


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def norm(text):
    return re.sub(r"\s+", " ", str(text or "")).strip().lower()


def make_key(level, email, name, competition, rank):
    """Identity of one certificate for one person - used to never send the same thing twice."""
    return "|".join([KEY_TYPE.get(level, level), norm(email), norm(name), norm(competition), norm(rank)])


def init():
    for stmt in SCHEMA.split(";"):
        if stmt.strip():
            run(stmt)
    try:                                         # databases created before the lease column existed
        run("ALTER TABLE jobs ADD COLUMN IF NOT EXISTS lease TEXT" if PG else "ALTER TABLE jobs ADD COLUMN lease TEXT")
    except Exception:
        pass
    if not SERVERLESS:
        # a server restart interrupts any running job (serverless jobs are driven by the browser instead)
        run("UPDATE jobs SET state='stopped', message='The server restarted during sending. Press Send to "
            "continue.' WHERE state IN ('running','queued')")
        _import_legacy_log()


def _import_legacy_log():
    """Bring the old command-line sent_log.csv in once, so earlier recipients are not mailed again."""
    if get_setting("legacy_imported") or not os.path.exists(LEGACY_SENT_LOG):
        return
    level_of = {"participation": "participation", "achiever": "achievement"}
    rows = []
    with open(LEGACY_SENT_LOG, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rows.append((r.get("timestamp") or now(), r.get("status", ""), r.get("key", ""),
                         level_of.get(r.get("type", ""), r.get("type", "")), r.get("name", ""), r.get("email", ""),
                         r.get("competition", ""), r.get("rank", ""), r.get("file", ""),
                         (r.get("error") or "") + " [imported from sent_log.csv]", None))
    run_many("INSERT INTO sends (ts,status,key,level,name,email,competition,rank,file,error,job_id) "
             "VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
    set_setting("legacy_imported", now())


# ---------------------------- settings ----------------------------
def get_setting(key, default=None):
    r = q1("SELECT value FROM settings WHERE key=?", (key,))
    return json.loads(r["value"]) if r else default


def set_setting(key, value):
    run("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, json.dumps(value)))


def delete_setting(key):
    run("DELETE FROM settings WHERE key=?", (key,))


def next_serial():
    """Next certificate number - atomic, also across several serverless instances."""
    r = q1("INSERT INTO settings(key,value) VALUES('serial_counter','1') ON CONFLICT(key) DO UPDATE "
           "SET value = CAST(CAST(settings.value AS INTEGER) + 1 AS TEXT) RETURNING value")
    return int(r["value"])


# ---------------------------- files kept in the database ----------------------------
def put_blob(name, data):
    run("INSERT INTO blobs(name,data) VALUES(?,?) ON CONFLICT(name) DO UPDATE SET data=excluded.data",
        (name, bytes(data)))


def get_blob(name):
    r = q1("SELECT data FROM blobs WHERE name=?", (name,))
    return bytes(r["data"]) if r else None


def delete_blob(name):
    run("DELETE FROM blobs WHERE name=?", (name,))


# ---------------------------- send register ----------------------------
def log_send(status, row, error="", job_id=None):
    run("INSERT INTO sends (ts,status,key,level,name,email,competition,rank,file,error,job_id) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (now(), status, row["key"], row["level"], row["name"], row["email"], row.get("competition", ""),
         row.get("rank", ""), row.get("file", ""), (error or "")[:300], job_id))


def latest_status(keys=None):
    """{key: latest status}. SENT / UNCERTAIN block re-sending; RESEND clears that."""
    sql = "SELECT key, status FROM sends WHERE id IN (SELECT MAX(id) FROM sends GROUP BY key)"
    if keys is not None:
        keys = list(dict.fromkeys(keys))
        if not keys:
            return {}
        if len(keys) <= 400:
            marks = ",".join("?" * len(keys))
            sql = (f"SELECT key, status FROM sends WHERE id IN "
                   f"(SELECT MAX(id) FROM sends WHERE key IN ({marks}) GROUP BY key)")
            return {r["key"]: r["status"] for r in q(sql, keys)}
        wanted = set(keys)
        return {r["key"]: r["status"] for r in q(sql) if r["key"] in wanted}
    return {r["key"]: r["status"] for r in q(sql)}


def sent_last_24h():
    since = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
    return q1("SELECT COUNT(*) AS n FROM sends WHERE status='SENT' AND ts >= ?", (since,))["n"]
