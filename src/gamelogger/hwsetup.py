"""Setting up HWiNFO's Sensor Logging hotkey without anyone opening HWiNFO's settings (used by setup).

The free HWiNFO is driven by a global hotkey that toggles its CSV log. HWiNFO keeps that hotkey in
HKCU\\Software\\HWiNFO64\\Sensors (AutoLoggingHotKey, with EnableLogging for its tick box) and registers it with
Windows when it starts. Its number format isn't documented, so setup tries the usual ways a hotkey is stored, one at
a time, and asks Windows which one HWiNFO actually took: once HWiNFO holds the combo, nobody else can register it.

HWiNFO must be closed while the values are written: it saves its own settings over them when it exits normally (it's
closed here with TerminateProcess, which doesn't save). If no format works, the old values are put back and setup
shows the simple manual steps instead."""
import ctypes
import logging
import os
import subprocess
import threading
import time

from . import config, paths, winapi

log = logging.getLogger("gamelogger.hwsetup")

REG_PATH = r"Software\HWiNFO64\Sensors"
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
# combos tried in turn when another program already owns one
FALLBACKS = ["CTRL+ALT+SHIFT+F9", "CTRL+ALT+SHIFT+F10", "CTRL+ALT+SHIFT+F11", "CTRL+ALT+SHIFT+F12",
             "CTRL+ALT+SHIFT+F8", "CTRL+ALT+SHIFT+F7"]


def _mods(combo):
    mods, vk = winapi.parse_hotkey(combo)
    m = 0
    for k in mods:
        m |= {0x12: MOD_ALT, 0x11: MOD_CONTROL, 0x10: MOD_SHIFT, 0x5B: MOD_WIN}[k]
    return m, vk


def encodings(combo):
    """The ways a program usually stores a hotkey as one number, most likely first.
    HWiNFO 8.x uses (modifiers << 16) | key (CTRL+ALT+SHIFT+F9 = 0x70078), so that goes first: each wrong number
    makes HWiNFO pop up "Failed to register hotkey" on the user's screen before setup moves on."""
    m, vk = _mods(combo)
    delphi = vk | (0x2000 if m & MOD_SHIFT else 0) | (0x4000 if m & MOD_CONTROL else 0) | (0x8000 if m & MOD_ALT else 0)
    hotkeyf = vk | (((1 if m & MOD_SHIFT else 0) | (2 if m & MOD_CONTROL else 0) | (4 if m & MOD_ALT else 0)) << 8)
    out = []
    for v in ((m << 16) | vk, delphi, hotkeyf, (vk << 16) | m):
        if v not in out:
            out.append(v)
    return out


ERROR_HOTKEY_ALREADY_REGISTERED = 1409


def hotkey_free(combo):
    """True when no program holds this combo as a global hotkey (Windows lets us register it, or fails for some
    other reason, which says nothing about who holds it)."""
    if not winapi.IS_WINDOWS:
        return True
    m, vk = _mods(combo)
    res = {}

    def probe():                    # its own thread: a hotkey registered with no window belongs to the thread
        u = ctypes.WinDLL("user32", use_last_error=True)
        ok = u.RegisterHotKey(None, 0x6A7, m | MOD_NOREPEAT, vk)
        res["free"] = bool(ok)
        res["err"] = ctypes.get_last_error()
        if ok:
            u.UnregisterHotKey(None, 0x6A7)
    t = threading.Thread(target=probe)
    t.start()
    t.join(5)
    return res.get("free", True) or res.get("err") != ERROR_HOTKEY_ALREADY_REGISTERED


def _read():
    import winreg
    vals = {}
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_PATH) as k:
            for n in ("AutoLoggingHotKey", "EnableLogging"):
                try:
                    vals[n] = winreg.QueryValueEx(k, n)[0]
                except OSError:
                    vals[n] = None
    except OSError:
        vals = {"AutoLoggingHotKey": None, "EnableLogging": None}
    return vals


def _write(vals):
    import winreg
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, REG_PATH, 0, winreg.KEY_SET_VALUE) as k:
        for n, v in vals.items():
            if v is None:
                try:
                    winreg.DeleteValue(k, n)
                except OSError:
                    pass
            else:
                winreg.SetValueEx(k, n, 0, winreg.REG_DWORD, int(v) & 0xFFFFFFFF)


def existing_combo():
    """HWiNFO's own Sensor Logging hotkey, when one is set and stored the way HWiNFO 8.x stores it
    ((modifiers << 16) | key), as a combo GameLogger can press, such as CTRL+ALT+SHIFT+L. Otherwise None."""
    vals = _read()
    try:
        val = int(vals.get("AutoLoggingHotKey") or 0)
    except (TypeError, ValueError):
        return None
    m, vk = (val >> 16) & 0xFFFF, val & 0xFFFF
    if not val or not m or m & ~(MOD_ALT | MOD_CONTROL | MOD_SHIFT | MOD_WIN):     # (EnableLogging can read 0 while it works)
        return None
    names = {}
    for name, code in winapi.VK.items():         # the first name each key has (CTRL, not CONTROL)
        names.setdefault(code, name)
    if vk not in names or vk in winapi.MODIFIERS:
        return None
    combo = "+".join([n for bit, n in ((MOD_CONTROL, "CTRL"), (MOD_ALT, "ALT"), (MOD_SHIFT, "SHIFT"), (MOD_WIN, "WIN"))
                      if m & bit] + [names[vk]])
    try:
        winapi.check_hotkey(combo)
    except ValueError:
        return None
    return combo


def _hwinfo_procs():
    import psutil
    return [p for p in psutil.process_iter(["name"]) if (p.info.get("name") or "").lower() in ("hwinfo64.exe", "hwinfo.exe")]


def _kill_hwinfo():
    """Close HWiNFO without letting it save its settings over ours."""
    for p in _hwinfo_procs():
        try:
            p.kill()
            p.wait(8)
        except Exception:
            pass
    time.sleep(1)


def _start(exe, timeout=75):
    """Start HWiNFO in GameLogger's log folder and wait for its sensors to finish loading."""
    paths.HWINFO_LIVE.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.Popen([exe], cwd=str(paths.HWINFO_LIVE))
    except OSError:
        ok, _ = winapi.shell_open(exe, str(paths.HWINFO_LIVE))
        if not ok:
            return False
    t0 = time.time()
    while time.time() - t0 < timeout:
        time.sleep(2)
        procs = _hwinfo_procs()
        if procs and any("sensor" in t.lower() for p in procs for t in winapi.window_titles_for_pid(p.pid)):
            time.sleep(3)               # it registers the hotkey as the sensors window comes up
            return True
    return bool(_hwinfo_procs())


def auto_hotkey(cfg, exe, say=print):
    """Find a free combo and the number format HWiNFO reads, leaving HWiNFO running with it.
    Returns the combo that works, or None (old values restored)."""
    if not winapi.IS_WINDOWS:
        return None
    from . import hwinfo
    _kill_hwinfo()
    # If an existing HWiNFO opens to its startup dialog (SensorsOnly not set), temporarily set SensorsOnly=1 and
    # AutoUpdate=0 so HWiNFO opens its Sensors window instead of sitting on a prompt during setup.
    hw = hwinfo.HWiNFO(cfg, {})
    hw.exe = exe
    ini_path = hw.ini_path()
    orig_ini = None
    temp_ini = False
    if ini_path:
        try:
            raw = open(ini_path, "rb").read() if os.path.isfile(ini_path) else None
            txt = hw._decode(raw)[0] if raw is not None else ""
            if not any(ln.strip().lower() == "sensorsonly=1" for ln in txt.splitlines()):
                orig_ini = raw
                hw.write_settings({"SensorsOnly": 1, "ShowWelcomeAndProgress": 0, "OpenSystemSummary": 0, "AutoUpdate": 0})
                temp_ini = True
        except OSError:
            pass
    want = cfg.get("hwinfo_hotkey") or FALLBACKS[0]
    combos = [want] + [c for c in FALLBACKS if c != want]
    combo = next((c for c in combos if hotkey_free(c)), None)
    if not combo:
        say("Every combo GameLogger tries is already taken by another program.")
        if temp_ini:
            try:
                if orig_ini is None:
                    os.remove(ini_path)
                else:
                    open(ini_path, "wb").write(orig_ini)
            except OSError:
                pass
        return None
    if combo != want:
        say(f"{want} is already used by another program, so GameLogger will use {combo}.")
    old = _read()
    for i, val in enumerate(encodings(combo), 1):
        say(f"Trying way {i} of {len(encodings(combo))}...")
        _write({"AutoLoggingHotKey": val, "EnableLogging": 1})
        if not _start(exe):
            say("HWiNFO didn't start.")
            _kill_hwinfo()
            continue
        if not hotkey_free(combo):       # HWiNFO holds it now
            if combo != want:
                config.update(cfg, {"hwinfo_hotkey": combo})
            if cfg.get("hwinfo_minimise", True):
                for p in _hwinfo_procs():
                    winapi.minimise_windows(p.pid, "sensor")
            log.info("HWiNFO took %s stored as 0x%X", combo, val)
            return combo
        _kill_hwinfo()
    _write(old)
    if temp_ini:
        try:
            if orig_ini is None:
                os.remove(ini_path)
            else:
                open(ini_path, "wb").write(orig_ini)
        except OSError:
            pass
    return None
