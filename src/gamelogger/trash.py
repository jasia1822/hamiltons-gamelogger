"""Recently deleted sessions.

Deleting a session from the dashboard doesn't destroy it straight away. Its folder (analysis, HWiNFO and PresentMon
logs, frames) moves to data/deleted/<session id>/session/, any Ask Claude export of it moves alongside, and its
database row is saved to data/deleted/<session id>/record.json and taken out of the database. With the row gone,
nothing that reads sessions (stats, averages, Overclock lab, insights, briefs, power cost, alerts, exports, Ask Claude,
re-analyse) can see it; with the folder out of data/sessions/, re-analysing can't bring it back.

Settings, Recently deleted lists them with Restore and Delete permanently. Anything deleted more than KEEP_DAYS ago
is removed for good automatically."""
import json
import logging
import os
import shutil
import threading
import time

from . import paths, store

log = logging.getLogger("gamelogger.trash")

DELETED = paths.DATA / "deleted"
KEEP_DAYS = 30
_lock = threading.RLock()
_busy = {}             # session id -> refcount of active processor.process() calls


class TrashError(ValueError):
    """Shown to the user as-is (the server answers 400 with the message)."""


def _safe_id(sid):
    sid = str(sid or "")
    if not sid or sid != os.path.basename(sid) or sid in (".", "..") or "/" in sid or "\\" in sid:
        raise TrashError("Not a session id")
    return sid


def _move(src, dst):
    """Rename a folder, riding out a moment where Windows holds one of its files open (a reader, antivirus)."""
    last = None
    for _ in range(40):
        try:
            os.replace(src, dst)
            return
        except PermissionError as e:
            last = e
            time.sleep(0.1)
    raise TrashError(f"Windows is holding a file in {os.path.basename(str(src))} open. Try again in a moment. ({last})")


def _session_dir(folder):
    return paths.DATA / folder.replace("\\", os.sep).replace("/", os.sep) if folder else None


def _export_items(sid):
    exp = paths.DATA / "exports"
    if not exp.is_dir():
        return []
    short = sid[:15]
    out = []
    for p in exp.iterdir():
        n = p.name
        if n in (sid, f"gamelogger-{sid}.zip", f"{sid}.zip") or (n.startswith("compare-") and short in n):
            out.append(p)
    return out


def mark_busy(sid, on):
    with _lock:
        if on:
            _busy[sid] = _busy.get(sid, 0) + 1
        else:
            n = _busy.get(sid, 0) - 1
            if n <= 0:
                _busy.pop(sid, None)
            else:
                _busy[sid] = n


def is_trashed(sid):
    try:
        return (DELETED / _safe_id(sid) / "record.json").exists()
    except TrashError:
        return False


def delete(sid, watcher=None):
    """Move one session to Recently deleted. Returns its list entry."""
    sid = _safe_id(sid)
    with _lock:
        if sid in _busy:
            raise TrashError("This session is being analysed right now. Try again in a minute.")
        if watcher is not None and getattr(watcher, "session", None) is not None and getattr(watcher.session, "id", None) == sid:
            raise TrashError("This session is still being recorded.")
        raw = store.get_raw(sid)
        if not raw:
            raise TrashError("Session not found")
        if raw.get("status") not in (None, "processed", "failed", "ended"):
            raise TrashError("This session is still being recorded.")
        box = DELETED / sid
        if box.exists():               # left over from an earlier attempt: start clean
            shutil.rmtree(box, ignore_errors=True)
        box.mkdir(parents=True, exist_ok=True)
        rec = {"row": raw, "deleted_ts": time.time(), "folder": raw.get("folder"), "exports": []}
        _write(box, rec)
        src = _session_dir(raw.get("folder"))
        moved = False
        try:
            if src is not None and src.exists() and paths.SESSIONS in src.resolve().parents:
                _move(src, box / "session")
                moved = True
            for p in _export_items(sid):
                (box / "exports").mkdir(exist_ok=True)
                try:
                    _move(p, box / "exports" / p.name)
                    rec["exports"].append(p.name)
                except TrashError:
                    log.warning("could not move export %s with deleted session %s", p, sid)
            rec["has_folder"] = moved
            _write(box, rec)
            store.delete_session(sid)
        except Exception:
            # put things back the way they were
            if moved and not src.exists():
                try:
                    _move(box / "session", src)
                except Exception:
                    log.exception("could not undo moving %s", sid)
            shutil.rmtree(box, ignore_errors=True)
            raise
        log.info("session %s (%s) moved to Recently deleted", sid, raw.get("game_name"))
        return _entry(box, rec)


def restore(sid):
    sid = _safe_id(sid)
    with _lock:
        box = DELETED / sid
        rec = _read(box)
        if rec is None:
            raise TrashError("That session isn't in Recently deleted any more")
        row = dict(rec["row"])
        if store.get_raw(sid):
            raise TrashError("A session with this id is already in your sessions")
        dst = _session_dir(row.get("folder"))
        if (box / "session").exists():
            if dst is None:
                dst = paths.SESSIONS / sid
                row["folder"] = os.path.relpath(dst, paths.DATA)
            if dst.exists():
                raise TrashError(f"There's already a folder called {dst.name} in data\\sessions")
            dst.parent.mkdir(parents=True, exist_ok=True)
            _move(box / "session", dst)
        exp = paths.DATA / "exports"
        for name in rec.get("exports") or []:
            p = box / "exports" / name
            if p.exists() and not (exp / name).exists():
                exp.mkdir(parents=True, exist_ok=True)
                try:
                    _move(p, exp / name)
                except TrashError:
                    pass
        # its overclock profile may have been deleted while it was away (it had no sessions then)
        if row.get("profile") and row["profile"] not in {p["name"] for p in store.profiles()}:
            try:
                store.add_profile(row["profile"])
            except Exception:
                log.exception("could not re-create profile %s", row.get("profile"))
        store.upsert_session(row)
        shutil.rmtree(box, ignore_errors=True)
        log.info("session %s restored from Recently deleted", sid)
        return {"id": sid, "game_key": row.get("game_key"), "game_name": row.get("game_name")}


def purge(sid):
    """Delete permanently."""
    sid = _safe_id(sid)
    with _lock:
        box = DELETED / sid
        if not box.exists():
            raise TrashError("That session isn't in Recently deleted any more")
        shutil.rmtree(box, ignore_errors=True)
        if box.exists():
            raise TrashError("Windows is holding one of its files open. Try again in a moment.")
        log.info("session %s deleted permanently", sid)


def purge_expired(days=KEEP_DAYS):
    if not DELETED.is_dir():
        return 0
    cut = time.time() - days * 86400
    n = 0
    with _lock:
        for d in os.listdir(DELETED):
            box = DELETED / d
            rec = _read(box)
            ts = rec.get("deleted_ts") if rec else None
            if ts is None:
                try:
                    ts = os.path.getmtime(box)
                except OSError:
                    continue
            if ts < cut:
                shutil.rmtree(box, ignore_errors=True)
                n += 1
    if n:
        log.info("removed %d sessions deleted more than %d days ago", n, days)
    return n


def listing():
    """Recently deleted, newest first."""
    try:
        purge_expired()
    except Exception:
        log.exception("tidying Recently deleted failed")
    if not DELETED.is_dir():
        return []
    out = []
    for d in os.listdir(DELETED):
        rec = _read(DELETED / d)
        if rec:
            out.append(_entry(DELETED / d, rec))
    return sorted(out, key=lambda e: -(e["deleted_ts"] or 0))


def size_bytes():
    n = 0
    if DELETED.is_dir():
        for root, _, files in os.walk(DELETED):
            for f in files:
                try:
                    n += os.path.getsize(os.path.join(root, f))
                except OSError:
                    pass
    return n


# ------------------------------------------------------------------ helpers
def _entry(box, rec):
    row = rec.get("row") or {}
    size = 0
    for root, _, files in os.walk(box):
        for f in files:
            try:
                size += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    ts = rec.get("deleted_ts") or 0
    return {"id": row.get("id"), "game_key": row.get("game_key"), "game_name": row.get("game_name"),
            "start_ts": row.get("start_ts"), "duration_s": row.get("duration_s"), "profile": row.get("profile"),
            "deleted_ts": ts, "expires_ts": ts + KEEP_DAYS * 86400, "bytes": size}


def _write(box, rec):
    tmp = box / "record.json.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1)
    os.replace(tmp, box / "record.json")


def _read(box):
    try:
        with open(box / "record.json", encoding="utf-8") as f:
            rec = json.load(f)
        return rec if isinstance(rec, dict) and isinstance(rec.get("row"), dict) else None
    except (OSError, ValueError):
        return None
