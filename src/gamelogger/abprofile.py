"""Which MSI Afterburner profile is applied right now.

Afterburner publishes its live settings in the 'MACMSharedMemory' block (version 2.3 here): per GPU, groups of
(max, min, current, default) for power limit, core clock offset and memory clock offset, then the V/F curve as
(voltage uV, base kHz, offset kHz) records. The saved slots live in the GPU's Profiles\\VEN_*.cfg as [Profile1]..
[Profile5] (VFCurve blob: 12-byte header, then float mV / base MHz / offset MHz per point).
The live state is compared with each slot on offsets only (base clocks drift with temperature), so the match is
exact: two profiles 15 MHz apart at one voltage point are told apart.
"""
import logging
import mmap
import os
import struct
import time

from . import apps

log = logging.getLogger("gamelogger.abprofile")

TOL_MHZ = 2            # rounding slack between Afterburner's kHz and the cfg's float MHz
_W_POWER, _W_CORE, _W_MEM = 45, 49, 53     # 'current' words in a MACM 2.3 GPU entry
_cache = {"path": None, "mtime": None, "slots": None}


def ab_dir():
    """Afterburner's folder on this PC, wherever it was installed (None if it isn't)."""
    return apps.afterburner_dir()


def _cfg_path():
    """The profile file for the card in use only (never a file left from an older card)."""
    return apps.afterburner_profile_cfg()


def _ini(path):
    raw = open(path, "rb").read()
    text = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("cp1252")
    out, sec = {}, None
    for ln in text.splitlines():
        s = ln.strip()
        if s.startswith("[") and s.endswith("]"):
            sec = s[1:-1]
            out[sec] = {}
        elif sec and "=" in s:
            k, v = s.split("=", 1)
            out[sec][k.strip()] = v.strip()
    return out


def _curve_offsets(hexstr):
    b = bytes.fromhex(hexstr)
    _, count, _ = struct.unpack_from("<III", b, 0)
    if not 0 < count <= 1000 or 12 + count * 12 > len(b):
        return None
    return [struct.unpack_from("<fff", b, 12 + i * 12)[2] for i in range(count)]


def _num(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def saved_slots():
    """{1: {...}, 2: {...}} for the [ProfileN] sections in Afterburner's GPU profile file (cached by mtime)."""
    p = _cfg_path()
    if not p:
        return {}
    mt = os.path.getmtime(p)
    if _cache["path"] == p and _cache["mtime"] == mt:
        return _cache["slots"]
    slots = {}
    for sec, kv in _ini(p).items():
        if not (sec.lower().startswith("profile") and sec[7:].isdigit()):
            continue
        try:
            offs = _curve_offsets(kv["VFCurve"]) if kv.get("VFCurve") else None
        except Exception:
            offs = None
        slots[int(sec[7:])] = {"power": _num(kv.get("PowerLimit")), "core": _num(kv.get("CoreClkBoost")),
                               "mem": _num(kv.get("MemClkBoost")), "offsets": offs}
    _cache.update(path=p, mtime=mt, slots=slots)
    return slots


def _find_curve(words):
    """Index of the curve's point count: a count followed by (uV, kHz, kHz) records with rising voltage."""
    for i in range(20, min(len(words) - 7, 400)):
        n = words[i]
        if 0 < n <= 1000 and i + 1 + 3 * n <= len(words):
            v0, v1 = words[i + 1], words[i + 4]
            if 300_000 <= v0 <= 1_500_000 and v0 < v1 <= 1_500_000 and 0 < words[i + 2] < 5_000_000:
                return i
    return None


def live():
    """Afterburner's applied settings, or None when it isn't running."""
    try:
        m = mmap.mmap(-1, 36, tagname="MACMSharedMemory", access=mmap.ACCESS_READ)
        sig, ver, hs, n, es = struct.unpack_from("<5I", m[:36], 0)
        m.close()
        if sig != 0x4D41434D or not (0 < n <= 16) or not (64 <= es <= 65536) or hs < 20:
            return None
        m = mmap.mmap(-1, hs + n * es, tagname="MACMSharedMemory", access=mmap.ACCESS_READ)
        buf = bytes(m)
        m.close()
    except Exception:
        return None
    for e in range(n):
        w = struct.unpack_from("<%di" % (es // 4), buf, hs + e * es)
        ci = _find_curve(w)
        if ci is None:
            continue
        cnt = w[ci]
        out = {"version": ver, "offsets": [w[ci + 3 + 3 * k] / 1000.0 for k in range(cnt)]}
        if ver == 0x20003 and len(w) > _W_MEM:
            out.update(power=w[_W_POWER], core=w[_W_CORE], mem=w[_W_MEM])
        return out
    return None


def detect():
    """{'running': bool, 'slot': N or None, 'also': [other identical slots]}. slot None with running=True means the
    applied settings aren't saved in any profile slot."""
    cur = live()
    if not cur:
        return {"running": False, "slot": None}
    hits = []
    for slot, sv in sorted(saved_slots().items()):
        if not sv.get("offsets") or len(sv["offsets"]) != len(cur["offsets"]):
            continue
        if max(abs(a - b) for a, b in zip(cur["offsets"], sv["offsets"])) > TOL_MHZ:
            continue
        if "power" in cur and any(sv.get(k) is not None and sv[k] != cur[k] for k in ("power", "core", "mem")):
            continue
        hits.append(slot)
    return {"running": True, "slot": hits[0] if hits else None, "also": hits[1:]}


def name(slot):
    return "profile %d" % slot


def ensure_profile(store, slot):
    """GameLogger profile for Afterburner slot N ('profile N'), created if it doesn't exist yet."""
    nm = name(slot)
    try:
        if not any(p["name"].lower() == nm for p in store.profiles()):
            store.add_profile(nm, "MSI Afterburner Profile %d" % slot)
        else:
            nm = next(p["name"] for p in store.profiles() if p["name"].lower() == nm)
    except Exception:
        log.exception("could not create profile %s", nm)
    return nm


def majority(ab_log, now_rel):
    """Slot that was applied longest, from [[t_rel, slot_or_None], ...] change points."""
    tot = {}
    for i, (t, slot) in enumerate(ab_log):
        t1 = ab_log[i + 1][0] if i + 1 < len(ab_log) else now_rel
        if slot:
            tot[slot] = tot.get(slot, 0.0) + max(0.0, t1 - t)
    return max(tot, key=tot.get) if tot else None
