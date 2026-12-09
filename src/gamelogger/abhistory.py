"""Afterburner profile history, for the Overclock lab's Curve history tab.

Read-only: watches MSI Afterburner's GPU profile file and never writes to it. Each time the file changes, every
slot (Profile1-5) whose settings changed gets a new version, and a copy of the whole file is kept in
data/abhistory/raw. The first run also reads the dated copies already on disk (GameLogger's daily backups), so the
history starts with what's already known.

A version keeps every curve point as [mV, base MHz, offset MHz]. Afterburner shows base + offset; the base moves a
little with temperature, so a version only counts as changed when a setting or an offset changed."""
import hashlib
import json
import logging
import os
import re
import shutil
import struct
import threading
import time
from pathlib import Path

from . import abprofile, paths, store

log = logging.getLogger("gamelogger.abhistory")

ROOT = paths.DATA / "abhistory"
HIST = ROOT / "history.json"
RAW = ROOT / "raw"
SLOTS = (1, 2, 3, 4, 5)
POLL_S = 15
_lock = threading.RLock()
_state = {"mtime": None, "thread": None}
_start_lock = threading.Lock()
_DRAFT_SLOT = re.compile(r"^profile\s*(\d)\b", re.I)


def _backup_dirs():
    """Dated copies already on this PC: GameLogger's own daily backups."""
    return [(paths.DATA / "backups" / "snapshots", "daily")]


def _num(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _curve(hexstr):
    b = bytes.fromhex(hexstr)
    _, n, _ = struct.unpack_from("<III", b, 0)
    if not 0 < n <= 1000 or 12 + n * 12 > len(b):
        return None
    pts = []
    for i in range(n):
        mv, base, off = struct.unpack_from("<fff", b, 12 + i * 12)
        if mv > 0:
            pts.append([round(mv, 1), round(base, 1), round(off, 1)])
    return pts or None


def parse(path):
    """{slot: {power, core, mem, volt, points}} from the [Profile1]..[Profile5] sections of an Afterburner GPU cfg."""
    out = {}
    for sec, kv in abprofile._ini(path).items():
        if not (sec.lower().startswith("profile") and sec[7:].isdigit()) or int(sec[7:]) not in SLOTS:
            continue
        try:
            pts = _curve(kv["VFCurve"]) if kv.get("VFCurve") else None
        except Exception:
            pts = None
        out[int(sec[7:])] = {"power": _num(kv.get("PowerLimit")), "core": _num(kv.get("CoreClkBoost")),
                             "mem": _num(kv.get("MemClkBoost")), "volt": _num(kv.get("CoreVoltageBoost")),
                             "points": pts}
    return out


def _sig(d):
    """Fingerprint of what you set: power limit, offsets, voltage boost and every point's offset (not the base)."""
    key = [d.get("power"), d.get("core"), d.get("mem"), d.get("volt"),
           [[p[0], round(p[2])] for p in (d.get("points") or [])]]
    return hashlib.sha1(json.dumps(key).encode()).hexdigest()[:12]


def _version(slot, ts, d, sig, source, where, raw=None):
    return {"id": "%d-%d-%s" % (slot, int(ts), sig[:6]), "slot": slot, "ts": round(ts, 1), "sig": sig,
            "power": d.get("power"), "core": d.get("core"), "mem": d.get("mem"), "volt": d.get("volt"),
            "points": d.get("points"), "source": source, "where": where, "raw": raw}


def _empty():
    return {"format": 1, "versions": [], "library": [], "notes": {}, "imported": False}


def _load():
    try:
        h = json.loads(HIST.read_text("utf-8"))
        if isinstance(h, dict) and isinstance(h.get("versions"), list):
            for k, v in _empty().items():
                h.setdefault(k, v)
            return h
    except FileNotFoundError:
        pass
    except Exception:
        log.exception("profile history unreadable - starting a new one (old file kept as history.bad)")
        try:
            shutil.copy2(HIST, HIST.with_suffix(".bad"))
        except OSError:
            pass
    return _empty()


def _save(h):
    ROOT.mkdir(parents=True, exist_ok=True)
    tmp = HIST.with_name(f"history.{os.getpid()}.{threading.get_ident()}.tmp")    # unique: two writers can't collide
    tmp.write_text(json.dumps(h, separators=(",", ":")), "utf-8")
    os.replace(tmp, HIST)


def _rebuild(obs):
    """Versions from observations [(ts, slot, data, source, where)]: a new version each time a slot's settings
    differ from the copy before it in time. At the same time stamp the live file wins over a backup of it."""
    out, last = [], {}
    for ts, slot, d, source, where in sorted(obs, key=lambda o: (o[0], o[3] != "live", o[1])):
        s = _sig(d)
        if last.get(slot) == s:
            continue
        last[slot] = s
        out.append(_version(slot, ts, d, s, source, where))
    return out


def _scan_backups(cfg_name):
    """(observations, saved copies) from the copies of the profile file already on disk. Only copies for the same
    graphics card (same file name) count."""
    obs, lib = [], []
    for root, kind in _backup_dirs():
        if not root.is_dir():
            continue
        for dirpath, _dirs, files in os.walk(root):
            if cfg_name not in files:
                continue
            f = os.path.join(dirpath, cfg_name)
            try:
                mt = os.path.getmtime(f)
                slots = parse(f)
            except Exception:
                log.warning("couldn't read the Afterburner copy %s", f)
                continue
            folder = os.path.basename(dirpath)
            rel = [x.lower() for x in Path(dirpath).relative_to(root).parts]
            if kind == "desktop" and "edited" in rel and not folder.lower().startswith("live backup"):
                m = _DRAFT_SLOT.match(folder)        # a draft made for one slot: keep that slot only
                if m and int(m.group(1)) in slots:
                    n = int(m.group(1))
                    v = _version(n, mt, slots[n], _sig(slots[n]), "draft", folder)
                    v["id"] = "lib-%d-%s" % (n, hashlib.sha1(f.lower().encode()).hexdigest()[:8])
                    v["path"] = f
                    lib.append(v)
                continue
            where = "GameLogger daily backup" if kind == "daily" else folder
            obs.extend((mt, n, d, "backup", where) for n, d in slots.items())
    return obs, sorted(lib, key=lambda v: v["ts"])


def _keep_raw(cfg, mt):
    """A copy of the whole profile file as it was at this change (one per change, named by its save time)."""
    RAW.mkdir(parents=True, exist_ok=True)
    name = time.strftime("%Y-%m-%d %H%M%S", time.localtime(mt)) + ".cfg"
    dst = RAW / name
    if not dst.exists():
        shutil.copy2(cfg, dst)
    return name


def _latest(h, slot):
    vs = [v for v in h["versions"] if v["slot"] == slot]
    return max(vs, key=lambda v: v["ts"]) if vs else None


def check(force=False):
    """Record any change to Afterburner's profile file. Costs one stat call when nothing changed."""
    cfg = abprofile._cfg_path()
    if not cfg:
        return False
    try:
        mt = os.path.getmtime(cfg)
    except OSError:
        return False
    if not force and _state["mtime"] == mt:
        return False
    if time.time() - mt < 2:                 # Afterburner may still be writing it: look again next time
        return False
    with _lock:
        try:
            slots = parse(cfg)
        except Exception:
            log.exception("couldn't read %s", cfg)
            return False
        if not slots:
            return False
        h = _load()
        changed = []
        if not h.get("imported"):
            obs, lib = _scan_backups(os.path.basename(cfg))
            n_copies = len({o[0] for o in obs})
            obs += [(mt, n, d, "live", "Afterburner") for n, d in slots.items()]
            h["versions"] = _rebuild(obs)
            h["library"] = lib
            h["imported"] = True
            h["imported_ts"] = time.time()
            changed = sorted({v["slot"] for v in h["versions"]})
            log.info("profile history started: %d versions from the live file and %d dated copies, %d saved drafts",
                     len(h["versions"]), n_copies, len(lib))
        else:
            for n, d in sorted(slots.items()):
                last = _latest(h, n)
                s = _sig(d)
                if last and last["sig"] == s:
                    continue
                h["versions"].append(_version(n, mt, d, s, "live", "Afterburner"))
                changed.append(n)
        if changed:
            try:
                raw = _keep_raw(cfg, mt)
            except OSError:
                log.exception("couldn't keep a copy of the profile file")
                raw = None
            for v in h["versions"]:
                if v["source"] == "live" and v["ts"] == round(mt, 1) and not v.get("raw"):
                    v["raw"] = raw
            log.info("Afterburner profiles changed: %s", ", ".join("Profile%d" % n for n in changed))
        if changed or h.get("live_mtime") != mt:
            h["live_mtime"] = mt
            _save(h)
        _state["mtime"] = mt
        return bool(changed)


def start_watch():
    """Look at the profile file every few seconds in the background (started once)."""
    with _start_lock:
        t = _state["thread"]
        if t and t.is_alive():
            return

        def run():
            while True:
                try:
                    check()
                except Exception:
                    log.exception("profile history check failed")
                time.sleep(POLL_S)
        _state["thread"] = threading.Thread(target=run, name="ab-history", daemon=True)
        _state["thread"].start()


def view():
    """Everything the Curve history tab shows: each slot's versions (oldest first), saved drafts, what's applied."""
    start_watch()
    try:
        check()
    except Exception:
        log.exception("profile history check failed")
    with _lock:
        h = _load()
    notes = h.get("notes") or {}
    try:
        det = abprofile.detect()
    except Exception:
        det = {"running": False, "slot": None}
    applied = ({det.get("slot")} | set(det.get("also") or [])) - {None}
    try:
        from . import abswitch
        labels = {x["slot"]: x["label"] for x in abswitch.slot_labels()}
    except Exception:
        labels = {}
    first = {}                               # sig -> earliest version with it, to spot a slot put back as it was
    for v in sorted(h["versions"], key=lambda v: v["ts"]):
        first.setdefault(v["sig"], v)
    slots = []
    for n in SLOTS:
        vs = []
        for v in sorted((v for v in h["versions"] if v["slot"] == n), key=lambda v: v["ts"]):
            v = dict(v, note=notes.get(v["id"], ""))
            f = first.get(v["sig"])
            if f and f["id"] != v["id"]:
                v["same_as"] = f["id"]
            vs.append(v)
        slots.append({"slot": n, "label": labels.get(n, ""), "applied": n in applied, "versions": vs})
    lib = []
    for x in h.get("library") or []:
        f = first.get(x["sig"])
        lib.append(dict(x, note=notes.get(x["id"], ""), in_history=f["id"] if f else None))
    return {"slots": slots, "library": lib, "running": bool(det.get("running")),
            "unsaved": bool(det.get("running")) and det.get("slot") is None,
            "cfg": abprofile._cfg_path(), "imported_ts": h.get("imported_ts"), "raw_dir": str(RAW)}


def set_note(vid, note):
    note = str(note or "").strip()[:200]
    with _lock:
        h = _load()
        if not any(v["id"] == vid for v in h["versions"] + (h.get("library") or [])):
            raise ValueError("That version isn't in the history")
        if note:
            h["notes"][vid] = note
        else:
            h["notes"].pop(vid, None)
        _save(h)
    return {"ok": True}


def set_label(slot, label):
    """What a slot is for, e.g. 'Main overclock'. Kept as the description of GameLogger's 'profile N', so the
    Profiles tab, per-game switching and session tags all show the same name."""
    slot = int(slot)
    if slot not in SLOTS:
        raise ValueError("Pick a profile from 1 to 5")
    nm = abprofile.ensure_profile(store, slot)
    store.add_profile(nm, str(label or "").strip()[:300] or "MSI Afterburner Profile %d" % slot)
    try:
        store._invalidate()
    except Exception:
        pass
    return {"ok": True}
