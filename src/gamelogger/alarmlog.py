"""Alarm log: every alarm GameLogger sounds (sensor guard: 12V pin current, pin balance, WireView temperature, WHEA,
your own sensor limits) and every Stability test failure alarm, kept in data/alarms.jsonl - one JSON object per line,
newest at the bottom - so the dashboard's Alarms page can show what happened and when, even outside a session.

The Stability engine (ClockSweep\\stability.py) runs as its own process and appends to data/alarms_stability.jsonl,
which is merged in here.
The first time the log is read or written it is seeded from the alarms already stored on your sessions."""
import json
import logging
import os
import threading
import time

from . import paths

log = logging.getLogger("gamelogger.alarmlog")

FILE = paths.DATA / "alarms.jsonl"
STAB_FILE = paths.DATA / "alarms_stability.jsonl"   # written by the Stability engine (its own process)
KEEP = 3000                                     # newest alarms kept; older ones are dropped when the file is tidied
_lock = threading.Lock()


def _backfill():
    """Seed a new log with the alarms recorded on existing sessions (they were only kept per session before)."""
    if FILE.exists():
        return
    from . import processor
    out = []
    try:
        names = os.listdir(paths.SESSIONS)
    except OSError:
        names = []
    for d in names:
        try:
            meta = processor.load_meta(os.path.join(paths.SESSIONS, d))
        except Exception:
            continue
        for a in (meta.get("conn_alerts") or []) + (meta.get("alerts") or []):
            if isinstance(a, dict) and a.get("ts"):
                out.append(dict(a, session=meta.get("id") or d, game=meta.get("game_name"), source="sensor"))
    out.sort(key=lambda a: a["ts"])
    paths.DATA.mkdir(parents=True, exist_ok=True)
    with open(FILE, "w", encoding="utf-8") as f:
        for a in out:
            f.write(json.dumps(a, ensure_ascii=False) + "\n")
    log.info("alarm log started with %d alarms from existing sessions", len(out))


def add(ev):
    """Append one alarm. ev needs at least ts and kind; msg, where, value, limit, unit, game, session are shown."""
    rec = {k: v for k, v in dict(ev).items() if v is not None}
    rec.setdefault("ts", time.time())
    try:
        with _lock:
            _backfill()
            with open(FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        log.exception("could not write the alarm log")


def listing(limit=1000):
    """Alarms newest first (at most limit), and the total count."""
    with _lock:
        try:
            _backfill()
        except Exception:
            log.exception("could not seed the alarm log")
        try:
            with open(FILE, encoding="utf-8") as f:
                lines = f.read().splitlines()
        except OSError:
            lines = []
        if len(lines) > KEEP * 1.2:              # tidy now and then so the file can't grow forever
            lines = lines[-KEEP:]
            try:
                tmp = str(FILE) + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write("\n".join(lines) + "\n")
                os.replace(tmp, FILE)
            except OSError:
                pass
    try:
        with open(STAB_FILE, encoding="utf-8") as f:
            lines = lines + f.read().splitlines()[-KEEP:]
    except OSError:
        pass
    out = []
    for ln in lines:
        try:
            a = json.loads(ln)
        except ValueError:
            continue
        if isinstance(a, dict) and a.get("ts"):
            out.append(a)
    out.sort(key=lambda a: a["ts"], reverse=True)
    return out[:limit], len(out)
