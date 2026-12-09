"""Per-game automatic FPS cap via RTSS (RivaTuner Statistics Server).

Defaults to OFF for every game. When switched on for a game, applies either:
  - Auto by display: the TV or monitor cap from Settings (fps_cap_tv / fps_cap_monitor). 0 means "just under the
    screen's refresh rate" (refresh - refresh²/3600: 138 on 144 Hz, 157 on 165 Hz, 224 on 240 Hz), the usual cap that
    keeps G-Sync/FreeSync engaged. A display counts as a TV when its PnP ID is listed in fps_cap_tv_pnps, or its
    name says it's a TV.
  - Custom: any chosen FPS limit (30–360)

When the game exits, restores RTSS to whatever limit it had before the game started."""
import ctypes
import json
import logging
import mmap
import os
import re
import struct
import subprocess
import threading
import time
from pathlib import Path

from . import apps, display, paths, store, winapi

log = logging.getLogger("gamelogger.fpscap")

_DLL_CANDIDATES = (
    Path(r"C:\Program Files (x86)\RivaTuner Statistics Server\RTSSHooks64.dll"),
    Path(r"C:\Program Files\RivaTuner Statistics Server\RTSSHooks64.dll"),
)
_RTSS_SIGS = (0x52545353, 0x53535452)
SAVED_FILE = paths.DATA / "rtss_cap_saved.json"
SETTING_KEY = "fps_cap_auto"

_lock = threading.Lock()
_dll_cache = None
_active = {"fps": None, "game_key": None, "mode": None, "display_kind": None}
_tasklist = {"ts": 0.0, "running": False}      # the slow fallback check, remembered for a few seconds
_dll_where = {"t": 0.0, "p": None}             # RTSS installed somewhere else, from its uninstall entry


def _dll_path():
    d = apps.rtss_dir()
    if d:
        p = Path(d) / "RTSSHooks64.dll"
        if p.is_file():
            return p
    for p in _DLL_CANDIDATES:
        if p.is_file():
            return p
    now = time.time()
    if now - _dll_where["t"] > 300:
        p = None
        try:
            from . import features
            d = features._uninstall_dir("RTSS")
            if d and (Path(d) / "RTSSHooks64.dll").is_file():
                p = Path(d) / "RTSSHooks64.dll"
        except Exception:
            log.debug("RTSS uninstall entry lookup failed", exc_info=True)
        _dll_where.update(t=now, p=p)
    return _dll_where["p"]


def _load_dll():
    global _dll_cache
    if _dll_cache is not None:
        return _dll_cache
    p = _dll_path()
    if p is None or not winapi.IS_WINDOWS:
        return None
    dll = ctypes.WinDLL(str(p))
    dll.LoadProfile.argtypes = [ctypes.c_char_p]
    dll.LoadProfile.restype = ctypes.c_int
    dll.SaveProfile.argtypes = [ctypes.c_char_p]
    dll.SaveProfile.restype = ctypes.c_int
    dll.GetProfileProperty.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.c_uint32]
    dll.GetProfileProperty.restype = ctypes.c_int
    dll.SetProfileProperty.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.c_uint32]
    dll.SetProfileProperty.restype = ctypes.c_int
    dll.UpdateProfiles.argtypes = []
    dll.UpdateProfiles.restype = ctypes.c_int
    _dll_cache = dll
    return dll


def rtss_running():
    if not winapi.IS_WINDOWS:
        return False
    try:
        mm = mmap.mmap(-1, 64, "RTSSSharedMemoryV2", access=mmap.ACCESS_READ)
        try:
            hdr = struct.unpack_from("<7I", mm, 0)
            if hdr[0] in _RTSS_SIGS:
                return True
        finally:
            mm.close()
    except OSError:
        pass
    # RTSS's shared memory isn't there (usually: RTSS is closed). Starting tasklist costs a process launch, and the
    # phone / iPad remote asks every 2-3.5 s, so the answer is reused for 10 s.
    now = time.time()
    if now - _tasklist["ts"] < 10:
        return _tasklist["running"]
    try:
        rc, out = winapi.run_quiet(["tasklist", "/FI", "IMAGENAME eq RTSS.exe", "/NH"], timeout=4)
        running = rc == 0 and "rtss.exe" in (out or "").lower()
    except Exception:
        running = False
    _tasklist.update(ts=time.time(), running=running)
    return running


def available():
    return _dll_path() is not None and rtss_running()


def get_limit():
    with _lock:
        dll = _load_dll()
        if dll is None:
            return None
        dll.LoadProfile(b"")
        val = ctypes.c_uint32(0)
        ok = dll.GetProfileProperty(b"FramerateLimit", ctypes.byref(val), 4)
        return int(val.value) if ok else None


def _save_prev(prev_limit):
    if SAVED_FILE.is_file():
        return
    paths.DATA.mkdir(parents=True, exist_ok=True)
    tmp = SAVED_FILE.with_name(f"{SAVED_FILE.stem}.{os.getpid()}.tmp")       # per process (logger and panel)
    tmp.write_text(json.dumps({"limit": int(prev_limit), "ts": time.time()}), encoding="utf-8")
    os.replace(str(tmp), str(SAVED_FILE))


def set_limit(fps, save_backup=True):
    target = max(0, min(1000, int(round(fps))))
    with _lock:
        dll = _load_dll()
        if dll is None:
            raise RuntimeError("RTSS isn't installed or RTSSHooks64.dll wasn't found")
        if save_backup and not SAVED_FILE.is_file():
            dll.LoadProfile(b"")
            cur = ctypes.c_uint32(0)
            ok = dll.GetProfileProperty(b"FramerateLimit", ctypes.byref(cur), 4)
            _save_prev(int(cur.value) if ok else 0)
        dll.LoadProfile(b"")
        val = ctypes.c_uint32(target)
        ok = dll.SetProfileProperty(b"FramerateLimit", ctypes.byref(val), 4)
        if not ok:
            raise RuntimeError("RTSS SetProfileProperty(FramerateLimit) failed")
        dll.SaveProfile(b"")
        dll.UpdateProfiles()
    return target


def restore():
    if not SAVED_FILE.is_file():
        return False
    try:
        prev = int(json.loads(SAVED_FILE.read_text(encoding="utf-8")).get("limit", 0))
    except Exception:
        prev = 0
    try:
        set_limit(prev, save_backup=False)
    except Exception:
        log.exception("RTSS restore failed")
        return False
    try:
        SAVED_FILE.unlink()
    except OSError:
        pass
    _active.update(fps=None, game_key=None, mode=None, display_kind=None)
    return True


def active_state():
    return dict(_active)


# ------------------------------------------------------------------ per-game preferences
def _all():
    raw = store.get_setting(SETTING_KEY, "")
    if not raw:
        return {}
    try:
        d = json.loads(raw)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def choice(game_key):
    """Per-game FPS cap setting. Always defaults to OFF."""
    c = _all().get(game_key)
    if not isinstance(c, dict):
        return {"on": False, "mode": "auto", "custom_fps": 120}
    mode = c.get("mode") if c.get("mode") in ("auto", "custom") else "auto"
    cfps = int(c.get("custom_fps") or 120)
    return {"on": bool(c.get("on", False)), "mode": mode, "custom_fps": max(30, min(360, cfps))}


def set_choice(game_key, on, mode="auto", custom_fps=120):
    mode = mode if mode in ("auto", "custom") else "auto"
    cfps = max(30, min(360, int(round(float(custom_fps or 120)))))
    d = _all()
    d[game_key] = {"on": bool(on), "mode": mode, "custom_fps": cfps}
    store.set_setting(SETTING_KEY, json.dumps(d))
    return d[game_key]


TV_NAME = re.compile(r"\bTV\b|\bS9[05][BCDF]\b|QCQ9\d|\bQN9\d|BRAVIA|\bOLED\d{2}[A-Z]")


def _is_tv_display(disp, cfg):
    """TV or desk monitor: the PnP IDs listed in Settings (fps_cap_tv_pnps), else a name that says TV."""
    if not isinstance(disp, dict):
        return False
    pnp = (disp.get("pnp") or "").upper()
    name = (disp.get("name") or "").upper()
    tv_pnps = {str(x).strip().upper() for x in (cfg.get("fps_cap_tv_pnps") or []) if str(x).strip()}
    if pnp and pnp in tv_pnps:
        return True
    return bool(name and TV_NAME.search(name))


def auto_fps(hz):
    """Just under the refresh rate, where G-Sync/FreeSync stays engaged: 144 Hz -> 138, 165 -> 157, 240 -> 224."""
    try:
        hz = int(hz or 0)
    except (TypeError, ValueError):
        return None
    if hz < 30:
        return None
    return max(30, int(hz - hz * hz / 3600.0))


def _setting(cfg, key):
    """fps_cap_tv / fps_cap_monitor: a fixed cap, or 0 for automatic (from the refresh rate)."""
    try:
        v = int(float((cfg or {}).get(key) or 0))
    except (TypeError, ValueError):
        v = 0
    return v if 30 <= v <= 360 else 0


def resolve_target(ch, disp, cfg):
    if ch["mode"] == "custom":
        return ch["custom_fps"], "custom"
    is_tv = _is_tv_display(disp, cfg)
    kind = "tv" if is_tv else "monitor"
    fixed = _setting(cfg, "fps_cap_tv" if is_tv else "fps_cap_monitor")
    if fixed:
        return fixed, kind
    hz = (disp or {}).get("hz") or (display.primary() or {}).get("hz")
    return (auto_fps(hz) or 120), kind


def caps(cfg):
    """The TV and monitor caps as numbers to show and apply: a fixed cap from Settings, else automatic (worked out
    from the main screen's refresh rate here; at game start it uses the screen the game is actually on)."""
    auto = auto_fps((display.primary() or {}).get("hz")) or 120
    tv, mon = _setting(cfg, "fps_cap_tv"), _setting(cfg, "fps_cap_monitor")
    return {"tv_fps": tv or auto, "monitor_fps": mon or auto, "tv_auto": not tv, "monitor_auto": not mon, "auto_fps": auto}


def info(game_key, cfg, playing_now=False):
    ch = choice(game_key)
    running = rtss_running()
    avail = running and _dll_path() is not None
    return {
        **ch,
        **caps(cfg),
        "rtss_running": running,
        "rtss_available": avail,
        "current_limit": get_limit() if avail else None,
        "active": active_state(),
        "playing": bool(playing_now),
    }


# ------------------------------------------------------------------ watcher lifecycle
def on_game_start(watcher, s):
    ch = choice(s.game.key)
    if not ch["on"]:
        return

    def run():
        if not available():
            log.warning("FPS cap skipped for %s: RTSS isn't running", s.game.name)
            with s.lock:
                s.meta["fps_cap_auto"] = {"ok": False, "error": "RTSS isn't running"}
            return
        # Give the game window a moment to appear so we know whether it opened on TV or Monitor
        disp = None
        for _ in range(10):
            with s.lock:
                if s.meta.get("end_ts"):
                    return
                pids = list(s.meta.get("pids") or ())
                disp = s.meta.get("display")
            if not disp:
                disp = display.for_pids(pids)
            if disp:
                break
            time.sleep(0.8)
        target, kind = resolve_target(ch, disp, watcher.cfg)
        with s.lock:
            if s.meta.get("end_ts"):
                return
        try:
            applied = set_limit(target, save_backup=True)
            _active.update(fps=applied, game_key=s.game.key, mode=ch["mode"], display_kind=kind)
            with s.lock:
                s.meta["fps_cap_auto"] = {"ok": True, "fps": applied, "mode": ch["mode"], "display_kind": kind}
            log.info("FPS cap applied for %s: %d fps (%s)", s.game.name, applied, kind)
        except Exception as e:
            log.warning("FPS cap failed for %s: %s", s.game.name, e)
            with s.lock:
                s.meta["fps_cap_auto"] = {"ok": False, "error": str(e)}

    threading.Thread(target=run, name="fps-cap", daemon=True).start()


def on_game_end(watcher, s):
    with s.lock:
        applied = (s.meta.get("fps_cap_auto") or {}).get("ok")
    if not applied and not SAVED_FILE.is_file():
        return
    if restore():
        log.info("FPS cap restored after %s closed", s.game.name)
