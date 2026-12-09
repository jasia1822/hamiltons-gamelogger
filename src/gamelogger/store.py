"""SQLite storage. One row per session; the detailed numbers live in JSON columns."""
import contextlib
import json
import math
import sqlite3
import threading
import time

from . import paths

_lock = threading.RLock()
_cache = {"key": None, "rows": None}

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
  id TEXT PRIMARY KEY, game_key TEXT, game_name TEXT, exe TEXT,
  start_ts REAL, end_ts REAL, duration_s REAL,
  profile TEXT, notes TEXT DEFAULT '', excluded INTEGER DEFAULT 0,
  status TEXT, crash_type TEXT,
  summary TEXT, context TEXT, insights TEXT, folder TEXT, updated_ts REAL
);
CREATE INDEX IF NOT EXISTS ix_sessions_game ON sessions(game_key, start_ts);
CREATE TABLE IF NOT EXISTS profiles (name TEXT PRIMARY KEY, description TEXT DEFAULT '', created_ts REAL);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS games (key TEXT PRIMARY KEY, name TEXT, source TEXT, appid TEXT, hidden INTEGER DEFAULT 0);
"""
MIGRATIONS = [  # (table, column, type) - added if missing, so old databases keep working
    ("sessions", "analysis_version", "INTEGER DEFAULT 0"),
    ("sessions", "score", "REAL"),
    ("sessions", "profile_source", "TEXT DEFAULT 'active'"),
    ("sessions", "play_s", "REAL"),
]
JSON_COLS = ("summary", "context", "insights")


def _clean(o):
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if hasattr(o, "item"):           # numpy scalars
        return _clean(o.item())
    return o


@contextlib.contextmanager
def connect():
    paths.DATA.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(paths.DB_PATH), timeout=30)
    c.row_factory = sqlite3.Row
    try:
        c.execute("PRAGMA journal_mode=WAL")
        with c:
            yield c
    finally:
        c.close()


def init():
    with _lock, connect() as c:
        c.executescript(SCHEMA)
        cols = {r["name"] for r in c.execute("PRAGMA table_info(sessions)")}
        for table, col, typ in MIGRATIONS:
            if col not in cols:
                c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
        if not c.execute("SELECT 1 FROM profiles").fetchone():
            c.execute("INSERT INTO profiles VALUES (?,?,?)", ("Default", "Whatever you're running now", time.time()))
        if not c.execute("SELECT 1 FROM settings WHERE key='active_profile'").fetchone():
            c.execute("INSERT INTO settings VALUES ('active_profile','Default')")


def _row(r):
    if r is None:
        return None
    d = dict(r)
    for k in JSON_COLS:
        if d.get(k):
            try:
                d[k] = json.loads(d[k])
            except Exception:
                d[k] = None
    return d


def _invalidate():
    _cache["key"] = None


def upsert_session(s: dict):
    s = dict(s)
    s["updated_ts"] = time.time()
    for k in JSON_COLS:
        if k in s and not isinstance(s[k], str):
            s[k] = json.dumps(_clean(s[k]))
    cols = list(s.keys())
    with _lock, connect() as c:
        existing = c.execute("SELECT id FROM sessions WHERE id=?", (s["id"],)).fetchone()
        if existing:
            sets = ", ".join(f"{k}=?" for k in cols if k != "id")
            c.execute(f"UPDATE sessions SET {sets} WHERE id=?", [s[k] for k in cols if k != "id"] + [s["id"]])
        else:
            c.execute(f"INSERT INTO sessions ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                      [s[k] for k in cols])
    _invalidate()


def get_session(sid):
    with connect() as c:
        return _row(c.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone())


def get_raw(sid):
    """The session's database row exactly as stored (JSON columns left as text), for Recently deleted."""
    with connect() as c:
        r = c.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()
        return dict(r) if r else None


def _version_key(c):
    r = c.execute("SELECT COUNT(*), MAX(updated_ts) FROM sessions").fetchone()
    return (r[0], r[1])


def data_version():
    """Changes whenever any session row is added, re-analysed or edited (by any process)."""
    with connect() as c:
        n, ts = _version_key(c)
    return f"{n}:{ts or 0:.3f}"


def all_sessions():
    """Every processed session, oldest first. Cached until the table changes (any process)."""
    with connect() as c:
        key = _version_key(c)
        if _cache["key"] == key and _cache["rows"] is not None:
            return _cache["rows"]
        rows = [_row(r) for r in c.execute("SELECT * FROM sessions WHERE status='processed' ORDER BY start_ts").fetchall()]
    _cache.update(key=key, rows=rows)
    return rows


def list_sessions(game_key=None, status="processed"):
    if status == "processed":
        rows = all_sessions()
        return [r for r in rows if r["game_key"] == game_key] if game_key else list(rows)
    q, args = "SELECT * FROM sessions WHERE 1=1", []
    if status:
        q += " AND status=?"
        args.append(status)
    if game_key:
        q += " AND game_key=?"
        args.append(game_key)
    with connect() as c:
        return [_row(r) for r in c.execute(q + " ORDER BY start_ts", args).fetchall()]


EDITABLE = {"profile", "notes", "excluded", "game_name", "profile_source"}


def update_session(sid, **fields):
    fields = {k: v for k, v in fields.items() if k in EDITABLE}
    if not fields:
        return
    with _lock, connect() as c:
        c.execute(f"UPDATE sessions SET {', '.join(f'{k}=?' for k in fields)}, updated_ts=? WHERE id=?",
                  list(fields.values()) + [time.time(), sid])
    _invalidate()


def set_summary_flag(sid, key, value):
    """Change one flag inside a session's saved summary (for example 'count this warm-up session anyway')."""
    with _lock, connect() as c:
        row = c.execute("SELECT summary FROM sessions WHERE id=?", (sid,)).fetchone()
        if not row:
            return False
        sm = json.loads(row[0] or "{}")
        if value is None:
            sm.pop(key, None)
        else:
            sm[key] = value
        c.execute("UPDATE sessions SET summary=?, updated_ts=? WHERE id=?", (json.dumps(sm), time.time(), sid))
    _invalidate()
    return True


def delete_session(sid):
    with _lock, connect() as c:
        c.execute("DELETE FROM sessions WHERE id=?", (sid,))
    _invalidate()


# ------------------------------------------------------------------ games
def upsert_game(key, name, source="", appid=""):
    with _lock, connect() as c:
        c.execute("INSERT INTO games (key, name, source, appid) VALUES (?,?,?,?) "
                  "ON CONFLICT(key) DO UPDATE SET source=excluded.source, appid=excluded.appid", (key, name, source, appid))


def games():
    with connect() as c:
        return {r["key"]: dict(r) for r in c.execute("SELECT * FROM games").fetchall()}


def rename_game(key, name):
    name = name.strip()[:80]
    with _lock, connect() as c:
        c.execute("INSERT INTO games (key, name) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET name=excluded.name", (key, name))
        c.execute("UPDATE sessions SET game_name=?, updated_ts=? WHERE game_key=?", (name, time.time(), key))
    _invalidate()


def display_name(key, fallback):
    g = games().get(key)
    return (g or {}).get("name") or fallback


# ------------------------------------------------------------------ profiles + settings
def profiles():
    with connect() as c:
        return [dict(r) for r in c.execute("SELECT * FROM profiles ORDER BY created_ts").fetchall()]


def add_profile(name, description=""):
    name = name.strip()[:60]
    if not name:
        raise ValueError("Give the profile a name")
    with _lock, connect() as c:
        c.execute("INSERT OR REPLACE INTO profiles VALUES (?,?,COALESCE((SELECT created_ts FROM profiles WHERE name=?),?))",
                  (name, description.strip()[:300], name, time.time()))


def rename_profile(old, new, description=None):
    new = new.strip()[:60]
    if not new:
        raise ValueError("Give the profile a name")
    with _lock, connect() as c:
        if new != old and c.execute("SELECT 1 FROM profiles WHERE name=?", (new,)).fetchone():
            raise ValueError(f"There's already a profile called {new}")
        c.execute("UPDATE profiles SET name=? WHERE name=?", (new, old))
        if description is not None:
            c.execute("UPDATE profiles SET description=? WHERE name=?", (description.strip()[:300], new))
        c.execute("UPDATE sessions SET profile=?, updated_ts=? WHERE profile=?", (new, time.time(), old))
        r = c.execute("SELECT value FROM settings WHERE key='active_profile'").fetchone()
        if r and r["value"] == old:
            c.execute("UPDATE settings SET value=? WHERE key='active_profile'", (new,))
    _invalidate()


def delete_profile(name):
    with _lock, connect() as c:
        used = c.execute("SELECT COUNT(*) FROM sessions WHERE profile=?", (name,)).fetchone()[0]
        if used:
            raise ValueError(f"{used} sessions use this profile - re-tag them first")
        c.execute("DELETE FROM profiles WHERE name=?", (name,))
        r = c.execute("SELECT value FROM settings WHERE key='active_profile'").fetchone()
        if r and r["value"] == name:
            c.execute("UPDATE settings SET value='Default' WHERE key='active_profile'")


def get_setting(key, default=None):
    with connect() as c:
        r = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return r["value"] if r else default


def set_setting(key, value):
    with _lock, connect() as c:
        c.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, str(value)))
