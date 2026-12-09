"""3DMark (Steam edition) driver: launch, click through a calibrated sequence, wait for the auto-saved
result file, read score + 3DMark's own monitoring, close.

The Steam edition has no command line, so runs are started by clicking at positions recorded once with
'Calibrate 3DMark' (stored relative to the 3DMark window, so moving/resizing is tolerated).
"""
import ctypes
import ctypes.wintypes as wt
import glob
import json
import os
import re
import subprocess
import sys
import time

NOWIN = 0x08000000  # CREATE_NO_WINDOW: no console flash for tasklist/taskkill/nvidia-smi
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
CALIB_FILE = os.path.join(HERE, "calibration.json")
CALIBS_FILE = os.path.join(HERE, "calibrations.json")
_ROOT = os.path.dirname(HERE)                         # the GameLogger folder
if _ROOT not in sys.path:
    sys.path.append(_ROOT)
from gamelogger import apps  # noqa: E402  (finds 3DMark in any Steam library, the free demo or UL's installer)

_FOUND = apps.threedmark() or {}
DEFAULT_EXE = _FOUND.get("exe") or os.path.join(apps.PFX, "Steam", "steamapps", "common", "3DMark", "bin", "x64",
                                                 "3DMark.exe")
INSTALLED = bool(_FOUND.get("exe"))
IS_DEMO = bool(_FOUND.get("demo"))

user32 = ctypes.windll.user32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass

VK_F8, VK_F9, VK_ESC = 0x77, 0x78, 0x1B
user32.WindowFromPoint.argtypes = [wt.POINT]
user32.WindowFromPoint.restype = wt.HWND
user32.GetAncestor.argtypes = [wt.HWND, ctypes.c_uint]
user32.GetAncestor.restype = wt.HWND


# ---------------------------------------------------------------- processes / windows
def pids(image="3DMark.exe"):
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq " + image, "/FO", "CSV", "/NH"],
                         capture_output=True, text=True, creationflags=NOWIN).stdout
    res = []
    for ln in out.splitlines():
        parts = [p.strip('"') for p in ln.split('","')]
        if len(parts) > 1 and parts[0].lower() == image.lower():
            try:
                res.append(int(parts[1]))
            except ValueError:
                pass
    return res


def main_window():
    """Largest visible titled top-level window owned by a 3DMark.exe process."""
    want = set(pids())
    if not want:
        return None
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    def cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in want:
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                r = wt.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(r))
                if (r.right - r.left) >= 800 and (r.bottom - r.top) >= 500:     # skip dialogs / splash
                    found.append(((r.right - r.left) * (r.bottom - r.top), hwnd))
        return True

    user32.EnumWindows(cb, 0)
    return max(found)[1] if found else None


def window_rect(hwnd):
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def focus(hwnd):
    user32.ShowWindow(hwnd, 9)                     # SW_RESTORE
    user32.keybd_event(0x12, 0, 0, 0)              # ALT tap lets a background process take focus
    user32.keybd_event(0x12, 0, 2, 0)
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.6)


def click_at(x, y):
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.15)
    user32.mouse_event(0x0002, 0, 0, 0, 0)         # left down
    time.sleep(0.08)
    user32.mouse_event(0x0004, 0, 0, 0, 0)         # left up


STEAM_APP_ID = _FOUND.get("appid") or (223850 if _FOUND.get("store", "steam") == "steam" else None)


def _sleep_abort(sec, abort=None):
    deadline = time.time() + max(0.0, float(sec or 0))
    while time.time() < deadline:
        if abort:
            why = abort()
            if why:
                return why
        time.sleep(min(0.5, max(0.0, deadline - time.time())))
    return abort() if abort else None


def launch(exe=DEFAULT_EXE, wait_window_s=90, settle_s=7, log=print, abort=None):
    if abort:
        why = abort()
        if why:
            return None
    if not pids():
        left = kill_leftovers(exe)
        if left:
            log("  Closed leftover 3DMark helper(s): %s" % ", ".join(left))
            if _sleep_abort(3, abort):
                return None
        # Through Steam (via Explorer, so it runs with normal rights like Steam itself). Started directly from
        # GameLogger's admin process, 3DMark can't talk to the non-admin Steam client and says Steam isn't running.
        if STEAM_APP_ID:
            subprocess.Popen(["explorer.exe", "steam://rungameid/%d" % STEAM_APP_ID])
        else:                                   # UL's own installer: start the exe without admin rights
            subprocess.Popen(["explorer.exe", exe])
    t0 = time.time()
    while time.time() - t0 < wait_window_s:
        if abort and abort():
            return None
        hwnd = main_window()
        if hwnd:
            if settle_s:
                log("  3DMark window found - letting it finish loading (%ds)..." % settle_s)
                if _sleep_abort(settle_s, abort):
                    return None
            return main_window() or hwnd
        if _sleep_abort(2, abort):
            return None
    raise RuntimeError("3DMark window did not appear within %ds" % wait_window_s)


HELPERS = ("SystemInfoHelper.exe", "adapter_info.exe", "dxinfo.exe", "DXR_info.exe", "StorageReader.exe",
           "DirectStorageCollector.exe", "DetectArchitecture.exe")


def kill_leftovers(exe=DEFAULT_EXE):
    """Close stray processes running from the 3DMark folder (a hung SystemInfoHelper makes Steam think
    3DMark is still running, so it won't start again). Returns names closed."""
    d = os.path.dirname(exe)                             # ...\3DMark\bin\x64 (Steam) or ...\UL\3DMark
    if os.path.basename(d).lower() == "x64" and os.path.basename(os.path.dirname(d)).lower() == "bin":
        d = os.path.dirname(os.path.dirname(d))
    root = os.path.normcase(d)
    if "3dmark" not in os.path.basename(root):           # never sweep a wider folder like Program Files
        return []
    root = root.rstrip("\\/") + os.sep
    closed = []
    try:
        import psutil
        for p in psutil.process_iter(["pid", "name", "exe"]):
            try:
                path = os.path.normcase(p.info.get("exe") or "")
                if path.startswith(root) and p.info["name"].lower() != "3dmark.exe":
                    p.kill()
                    closed.append(p.info["name"])
            except Exception:
                pass
    except ImportError:
        for name in HELPERS:
            for pid in pids(name):
                subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, creationflags=NOWIN)
                closed.append(name)
    return closed


def close(timeout=20):
    for pid in pids():
        subprocess.run(["taskkill", "/PID", str(pid)], capture_output=True, creationflags=NOWIN)
    t0 = time.time()
    while time.time() - t0 < timeout:
        time.sleep(1)
        if not pids():
            kill_leftovers()
            return True
    for pid in pids():
        subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, creationflags=NOWIN)
    time.sleep(2)
    kill_leftovers()
    return not pids()


# ---------------------------------------------------------------- calibration
def load_calibrations():
    if os.path.exists(CALIBS_FILE):
        with open(CALIBS_FILE, encoding="utf-8") as f:
            doc = json.load(f)
        presets = dict(doc.get("presets") or {})
        default = doc.get("default")
        if default not in presets:
            default = next(iter(presets), None)
        return {"default": default, "presets": presets}
    if os.path.exists(CALIB_FILE):
        with open(CALIB_FILE, encoding="utf-8") as f:
            cal = json.load(f)
        return {"default": "Steel Nomad", "presets": {"Steel Nomad": cal}}
    return {"default": None, "presets": {}}


def save_calibrations(data):
    presets = dict(data.get("presets") or {})
    default = data.get("default")
    if default not in presets:
        default = next(iter(presets), None)
    doc = {"default": default, "presets": presets}
    tmp = CALIBS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2)
    os.replace(tmp, CALIBS_FILE)
    if default and default in presets:
        tmp2 = CALIB_FILE + ".tmp"
        with open(tmp2, "w", encoding="utf-8") as f:
            json.dump(presets[default], f, indent=2)
        os.replace(tmp2, CALIB_FILE)
    elif os.path.exists(CALIB_FILE):
        try:
            os.remove(CALIB_FILE)
        except OSError:
            pass
    return doc


def load_calibration(name=None):
    data = load_calibrations()
    presets = data["presets"]
    if name:
        if name not in presets:
            raise ValueError("Calibration '%s' not found" % name)
        return {**presets[name], "name": name}
    if data["default"] and data["default"] in presets:
        return {**presets[data["default"]], "name": data["default"]}
    first = next(iter(presets), None)
    return {**presets[first], "name": first} if first else None


def delete_calibration(name):
    data = load_calibrations()
    if name not in data["presets"]:
        raise KeyError("No such calibration")
    data["presets"].pop(name, None)
    if data["default"] == name:
        data["default"] = next(iter(data["presets"]), None)
    return save_calibrations(data)


def _wait_key(keys, should_stop=lambda: False):
    """Block until one of keys is pressed; returns the key (None if stopped)."""
    for k in keys:
        user32.GetAsyncKeyState(k)                 # clear stale state
    while True:
        if should_stop():
            return None
        for k in keys:
            if user32.GetAsyncKeyState(k) & 0x8000:
                while user32.GetAsyncKeyState(k) & 0x8000:
                    time.sleep(0.05)
                return k
        time.sleep(0.05)


def _in_3dmark(x, y):
    """True if screen point x,y is on a 3DMark window."""
    hwnd = user32.WindowFromPoint(wt.POINT(int(x), int(y)))
    if not hwnd:
        return False
    root = user32.GetAncestor(hwnd, 2) or hwnd            # GA_ROOT
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(root, ctypes.byref(pid))
    return pid.value in set(pids())


def calibrate(exe=DEFAULT_EXE, settle_s=7, log=print, ask=input, should_stop=lambda: False, prompt=lambda text: None, name=None):
    """Records the clicks you make in 3DMark (just click as normal). F9 = done, Esc = cancel.
    F8 also records the point under the mouse and clicks it for you."""
    preset = (name or "Steel Nomad").strip()[:40] or "Steel Nomad"
    log("Calibration (%s): 3DMark is opening. Once it's loaded, click your way to the benchmark as normal (e.g. Steel Nomad, then Run)." % preset)
    hwnd = launch(exe, settle_s=0, log=log)
    t_ready = time.time()
    msg = ("3DMark is open. Click through to your benchmark as you normally would - every click on 3DMark is recorded. "
           "Press F9 straight after you click Run (Esc cancels).")
    log(msg)
    prompt(msg)
    steps = []
    last_t = t_ready
    for k in (0x01, VK_F8, VK_F9, VK_ESC):
        user32.GetAsyncKeyState(k)
    was_down = False
    while True:
        if should_stop() or (user32.GetAsyncKeyState(VK_ESC) & 0x8000):
            log("Calibration cancelled - nothing saved.")
            return None
        if user32.GetAsyncKeyState(VK_F9) & 0x8000:
            break
        down = bool(user32.GetAsyncKeyState(0x01) & 0x8000)          # left mouse button
        f8 = bool(user32.GetAsyncKeyState(VK_F8) & 0x8000)
        if (down and not was_down) or f8:
            pt = wt.POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            if _in_3dmark(pt.x, pt.y):
                hwnd = main_window() or hwnd
                l, t, r, b = window_rect(hwnd)
                now = time.time()
                gap = now - last_t
                if steps:
                    steps[-1]["wait_s"] = round(min(15.0, max(2.0, gap)), 1)
                first_delay = round(min(30.0, max(settle_s, gap)), 1) if not steps else None
                steps.append({"label": "Click %d" % (len(steps) + 1), "fx": round((pt.x - l) / max(1, r - l), 5),
                              "fy": round((pt.y - t) / max(1, b - t), 5), "wait_s": 4.0})
                if first_delay is not None:
                    steps[0]["first_delay_s"] = first_delay
                last_t = now
                log("Recorded click %d at (%d, %d)" % (len(steps), pt.x, pt.y))
                status_msg = "%d click(s) recorded. Keep clicking, or press F9 right after the Run click." % len(steps)
                prompt(status_msg)
                if f8:
                    focus(hwnd)
                    click_at(pt.x, pt.y)
                    while user32.GetAsyncKeyState(VK_F8) & 0x8000:
                        time.sleep(0.05)
                    down = False
        was_down = down
        time.sleep(0.02)
    if not steps:
        log("No clicks on 3DMark were recorded - calibration not saved. Try again and click inside the 3DMark window.")
        return None
    cal = {"steps": steps, "settle_s": steps[0].get("first_delay_s", settle_s), "saved": time.strftime("%Y-%m-%d %H:%M")}
    data = load_calibrations()
    data["presets"][preset] = cal
    data["default"] = preset
    save_calibrations(data)
    log("Saved '%s' (%d click(s)). Each sweep run waits %.0f s for 3DMark to load, then repeats them with the same gaps."
        % (preset, len(steps), cal["settle_s"]))
    log("The benchmark you started is probably running now - let it finish or close 3DMark.")
    return cal


def start_run(cal, exe=DEFAULT_EXE, log=print, abort=None):
    hwnd = launch(exe, settle_s=cal.get("settle_s", 7), log=log, abort=abort)
    if not hwnd:
        return (abort() if abort else None) or "Aborted before starting 3DMark"
    for s in cal["steps"]:
        if abort:
            why = abort()
            if why:
                return why
        hwnd = main_window() or hwnd
        l, t, r, b = window_rect(hwnd)
        x, y = l + s["fx"] * (r - l), t + s["fy"] * (b - t)
        log("  Clicking '%s'" % s["label"])
        focus(hwnd)
        click_at(x, y)
        why = _sleep_abort(s.get("wait_s", 4), abort)
        if why:
            return why
    return None


# ---------------------------------------------------------------- results
def _documents_dir():
    """The real Documents folder (OneDrive moves it on many Windows 11 PCs)."""
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(520)
        if ctypes.windll.shell32.SHGetFolderPathW(0, 0x05, 0, 0, buf) == 0 and buf.value:
            return buf.value
    except Exception:
        pass
    return os.path.join(os.path.expanduser("~"), "Documents")


def results_dir():
    d = os.path.join(_documents_dir(), "3DMark")
    if os.path.isdir(d):
        return d
    fallback = os.path.join(os.path.expanduser("~"), "Documents", "3DMark")
    return fallback if os.path.isdir(fallback) else d


def newest_result_since(t0, folder=None):
    folder = folder or results_dir()
    files = []
    for f in glob.glob(os.path.join(folder, "*.3dmark-result")):
        try:
            if os.path.getmtime(f) >= t0:
                files.append(f)
        except OSError:
            continue
    def _mtime(p):
        try:
            return os.path.getmtime(p)
        except OSError:
            return 0.0
    return max(files, key=_mtime) if files else None


def wait_result(t0, timeout_s, abort=lambda: None, folder=None, power_fn=None):
    """Returns (path, reason). reason is None on a result file, else why waiting stopped.

    power_fn (GPU watts now): also lets a run pass with no result file - the free 3DMark (Basic Edition) can't save
    results offline. The run counts as finished once the GPU has been busy (60%+ of the run's peak power) for 30 s
    in total and then sits below 35% of that peak for 20 s in a row while 3DMark stays open (its results screen).
    Returns (None, None) then: a clean run with no score, which is all a crash test needs."""
    seen_running = False
    deadline = time.time() + timeout_s
    peak, busy_s, quiet_since, last_t = 0.0, 0.0, None, time.time()
    while time.time() < deadline:
        why = abort()
        if why:
            return None, why
        if power_fn is not None:
            now = time.time()
            try:
                w = float(power_fn() or 0.0)
            except Exception:
                w = 0.0
            peak = max(peak, w)
            if peak > 0 and w >= 0.6 * peak:
                busy_s += now - last_t
                quiet_since = None
            elif busy_s >= 30 and peak > 0 and w < 0.35 * peak and pids():
                quiet_since = quiet_since or now
                if now - quiet_since >= 20:
                    f = newest_result_since(t0, folder)
                    return (f, None) if f else (None, None)
            last_t = now
        f = newest_result_since(t0, folder)
        if f:
            try:
                s1 = os.path.getsize(f)
            except OSError:
                s1 = 0
            if s1 > 0:
                why = _sleep_abort(2, abort)
                if why:
                    return None, why
                try:
                    s2 = os.path.getsize(f)
                except OSError:
                    s2 = -1
                if s2 == s1:
                    return f, None
        running = bool(pids())
        seen_running = seen_running or running
        if seen_running and not running:
            why = _sleep_abort(4, abort)
            if why:
                return None, why
            f = newest_result_since(t0, folder)
            return (f, None) if f else (None, "3DMark closed or crashed without saving a result")
        why = _sleep_abort(2, abort)
        if why:
            return None, why
    return None, "no result after %d s" % timeout_s


def _num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def parse_result(path):
    out = {"file": os.path.basename(path), "failed": "FAILED" in os.path.basename(path).upper()}
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        out["failed"] = True
        return out
    names = z.namelist()
    if "Result.xml" in names:
        xml = z.read("Result.xml").decode("utf-8", "replace")
        m = re.search(r"<(\w*?)3DMarkScore>([\d.]+)<", xml) or re.search(r"<(\w*?)GraphicsScore>([\d.]+)<", xml)
        if m:
            out["test"] = m.group(1) or "3DMark"
            out["score"] = float(m.group(2))
        else:
            ms = (re.search(r"<(\w*?)FrameRateStability>([\d.]+)<", xml)
                  or re.search(r"<(\w*?)LoopStability>([\d.]+)<", xml)
                  or re.search(r"<(\w*?)BestLoopScore>([\d.]+)<", xml))
            if ms:
                out["test"] = ms.group(1) or "3DMarkStress"
                out["score"] = float(ms.group(2))
                out["stress"] = True
        if re.search(r"<Passed>\s*false\s*</Passed>", xml, re.I):
            out["failed"] = True
        m = re.search(r"<\w*?GraphicsTest\d*>([\d.]+)<", xml)
        if m:
            out["fps"] = float(m.group(1))
    if "score" not in out:
        out["failed"] = True
    if "Monitoring.csv" in names:
        out.update(_monitoring(z.read("Monitoring.csv").decode("utf-8", "replace")))
    return out


def _monitoring(text):
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) < 3:
        return {}
    head = [h.rsplit(":", 1)[0] for h in lines[0].split(";")]
    rows = [ln.split(";") for ln in lines[1:]]

    def col(prefix):
        for i, h in enumerate(head):
            if h.startswith(prefix):
                return i
        return None

    fps_i = col("BM/FramesPerSecond")
    active = [r for r in rows if fps_i is not None and fps_i < len(r) and _num(r[fps_i])]
    if not active:
        return {}
    res = {}
    for key, prefix in (("tdm_core_mhz", "GPUZ/GpuCoreClock/0/"), ("tdm_xbar_mhz", "GPUZ/CrossbarClock/0/"),
                        ("tdm_mem_mhz", "GPUZ/GpuMemoryClock/0/"), ("tdm_gpu_temp", "GPUZ/GpuTemperature/0/")):
        i = col(prefix)
        if i is None:
            continue
        vals = [_num(r[i]) for r in active if i < len(r)]
        vals = [v for v in vals if v is not None and v > 0]
        if vals:
            res[key] = round(sum(vals) / len(vals), 1)
    return res
