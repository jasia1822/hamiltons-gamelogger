"""On/off control shared by the panel (normal rights), the agent (admin, via Task Scheduler) and the logger.

Scheduled tasks (created by Hamiltons GameLogger Setup, all on-demand except Autostart):
  GameLogger Agent      admin   runs `gamelogger agent` - starts the logger or shuts everything down (request file)
  GameLogger Autostart  admin   at sign-in; always starts the logger when you sign in
  GameLogger Panel      normal  opens the on/off panel (used by the logger's tray menu, which runs as admin)
  GameLogger Dashboard  normal  opens the dashboard window (same reason)
Running tasks this way means no UAC prompts, and anything we open for you never runs as admin.
"""
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import uuid

from . import paths, winapi

log = logging.getLogger("gamelogger.control")

TASK_AGENT = "GameLogger Agent"
TASK_AUTOSTART = "GameLogger Autostart"
TASK_PANEL = "GameLogger Panel"
TASK_DASHBOARD = "GameLogger Dashboard"
STATE = paths.CONTROL / "state.json"
REQUEST = paths.CONTROL / "request.json"
RESULT = paths.CONTROL / "result.json"


# ------------------------------------------------------------------ persistent on/off state
def _read(p, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def _write(p, obj):
    paths.CONTROL.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(f".{uuid.uuid4().hex[:6]}.tmp")
    tmp.write_text(json.dumps(obj, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def state():
    return _read(STATE, {"enabled": False})


def set_enabled(on: bool, reason=""):
    s = state()
    s.update(enabled=bool(on), changed=time.time(), reason=reason)
    _write(STATE, s)


def note(**kw):
    s = state()
    s.update(kw)
    _write(STATE, s)


# ------------------------------------------------------------------ requests to the elevated agent
def request(action, **extra):
    """Ask the admin agent to do something ('start', 'stop', 'doctor')."""
    req = {"action": action, "ts": time.time(), "id": uuid.uuid4().hex, **extra}
    _write(REQUEST, req)
    ok = run_task(TASK_AGENT)
    if not ok:
        try:
            REQUEST.unlink()
        except OSError:
            pass
    return ok, req["id"]


def take_request(max_age=180):
    try:
        taken = REQUEST.with_suffix(".taken")
        os.replace(REQUEST, taken)
        req = json.loads(taken.read_text(encoding="utf-8"))
        taken.unlink()
    except Exception:
        return None
    if time.time() - req.get("ts", 0) > max_age:
        return None
    return req


def write_result(req_id, action, **kw):
    _write(RESULT, {"id": req_id, "action": action, "ts": time.time(), **kw})


def result():
    return _read(RESULT, {})


# ------------------------------------------------------------------ Task Scheduler
def run_task(name):
    if os.environ.get("GAMELOGGER_DEV_TASKS"):          # test harness: run the agent directly (no Task Scheduler)
        if name == TASK_AGENT:
            subprocess.Popen([sys.executable, "-m", "gamelogger", "agent"], cwd=str(paths.ROOT))
        return True
    if not winapi.IS_WINDOWS:
        return False
    rc, out = winapi.run_quiet(["schtasks", "/Run", "/TN", name], timeout=20)
    if rc != 0:
        log.warning("schtasks /Run %s failed: %s", name, out.strip())
    return rc == 0


def task_exists(name):
    if not winapi.IS_WINDOWS:
        return False
    rc, _ = winapi.run_quiet(["schtasks", "/Query", "/TN", name], timeout=20)
    return rc == 0


def set_autostart(on: bool):
    """Enable/disable the sign-in task (needs admin - called by the agent/logger)."""
    if os.environ.get("GAMELOGGER_DEV_TASKS"):
        note(autostart=bool(on))
        return True
    if not winapi.IS_WINDOWS:
        return False
    rc, out = winapi.run_quiet(["schtasks", "/Change", "/TN", TASK_AUTOSTART, "/ENABLE" if on else "/DISABLE"], timeout=20)
    if rc != 0:
        log.warning("could not %s autostart: %s", "enable" if on else "disable", out.strip())
    return rc == 0


# ------------------------------------------------------------------ talking to the running logger
def logger_url(cfg, path=""):
    return f"http://127.0.0.1:{cfg.get('dashboard_port', 8765)}{path}"


def http_json(url, body=None, timeout=1.5):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method="POST" if body is not None else "GET",
                                 headers={"Content-Type": "application/json", "Origin": url.split("/api")[0]})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


def logger_status(cfg, timeout=1.0):
    try:
        st = http_json(logger_url(cfg, "/api/status"), timeout=timeout)
        return st if st.get("state") != "viewer" else None
    except Exception:
        return None


# ------------------------------------------------------------------ processes
def _hwinfo_is_ours(p):
    """GameLogger opens HWiNFO in its own log folder; a copy you started yourself is left alone."""
    try:
        return os.path.normcase(os.path.abspath(p.cwd())) == os.path.normcase(str(paths.HWINFO_LIVE))
    except Exception:
        return True


def our_processes(include_hwinfo=True):
    """Everything GameLogger may have running, except the panel (which is what the user is looking at)."""
    import psutil
    me = {os.getpid()}
    try:    # a venv's python.exe is a small launcher that runs the real interpreter as a child: spare our own parents
        me |= {p.pid for p in psutil.Process().parents()}
    except Exception:
        pass
    tools = os.path.normcase(str(paths.TOOLS))
    found = []
    for p in psutil.process_iter(["pid", "name", "exe", "cmdline"]):
        try:
            if p.info["pid"] in me:
                continue
            name = (p.info.get("name") or "").lower()
            exe = os.path.normcase(p.info.get("exe") or "")
            cmd = " ".join(p.info.get("cmdline") or []).lower()
            if name.startswith("presentmon") and (exe.startswith(tools) or "gamelogger" in cmd):
                found.append((p, "PresentMon"))
            elif include_hwinfo and name in ("hwinfo64.exe", "hwinfo.exe") and _hwinfo_is_ours(p):
                found.append((p, "HWiNFO"))
            elif name.startswith("python") and "-m gamelogger" in cmd and " panel" not in cmd:
                found.append((p, "GameLogger"))
        except Exception:
            continue
    return found


def kill(procs, timeout=8):
    import psutil
    for p, _ in procs:
        try:
            p.terminate()
        except Exception:
            pass
    gone, alive = psutil.wait_procs([p for p, _ in procs], timeout=timeout)
    for p in alive:
        try:
            p.kill()
        except Exception:
            pass
    return [k for p, k in procs]


def stop_everything(cfg, req_id=None):
    """Admin only. Graceful logger shutdown, then make sure nothing of ours is left running."""
    closed = []
    st = logger_status(cfg)
    if st:
        try:
            http_json(logger_url(cfg, "/api/control/off"), {}, timeout=5)
            t0 = time.time()        # the logger saves a running session first, so give it time
            while time.time() - t0 < 150 and logger_status(cfg, timeout=0.8):
                time.sleep(1)
        except Exception as e:
            log.warning("graceful off request failed: %s", e)
        closed.append("GameLogger")
    # PresentMon trace session (in case PresentMon was killed mid-capture)
    try:
        from . import presentmon
        exe = presentmon.find_exe(cfg)
        if exe:
            winapi.run_quiet([exe, "--session_name", presentmon.SESSION_NAME, "--terminate_existing_session"], timeout=20)
    except Exception:
        pass
    leftovers = our_processes(include_hwinfo=cfg.get("close_hwinfo_when_off", True))
    closed += kill(leftovers)
    cleanup_idle_logs()
    set_enabled(False, reason="turned off")
    closed = sorted(set(closed))
    if req_id:
        write_result(req_id, "stop", closed=closed, ok=True)
    log.info("everything stopped: %s", ", ".join(closed) or "nothing was running")
    return closed


def cleanup_idle_logs():
    """Remove HWiNFO logs from data/hwinfo_live unless an unfinished session might still need them."""
    try:
        for d in os.listdir(paths.SESSIONS):
            meta = _read(paths.SESSIONS / d / "session.json", {})
            if meta.get("status") == "recording":
                return
    except OSError:
        pass
    for f in paths.HWINFO_LIVE.glob("*"):
        if f.suffix.lower() == ".csv":
            try:
                f.unlink()
            except OSError:
                pass


# ------------------------------------------------------------------ opening windows (never as admin)
def find_browser(pref="auto"):
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    pfx = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    la = os.environ.get("LOCALAPPDATA", "")
    chrome = [os.path.join(pf, r"Google\Chrome\Application\chrome.exe"), os.path.join(pfx, r"Google\Chrome\Application\chrome.exe"),
              os.path.join(la, r"Google\Chrome\Application\chrome.exe")]
    edge = [os.path.join(pfx, r"Microsoft\Edge\Application\msedge.exe"), os.path.join(pf, r"Microsoft\Edge\Application\msedge.exe")]
    order = {"chrome": chrome + edge, "edge": edge + chrome}.get(pref, chrome + edge)
    for c in order:
        if c and os.path.isfile(c):
            return c
    return shutil.which("chrome") or shutil.which("msedge")


def open_window(url, cfg, size=(1600, 1000), app=True, maximized=False):
    """Open a URL as its own app window (Chrome/Edge --app) or a normal browser tab."""
    if app and cfg.get("dashboard_window", "app") == "app" and winapi.IS_WINDOWS:
        b = find_browser(cfg.get("app_browser", "auto"))
        if b:
            try:
                before = set(winapi.browser_windows()) if maximized else None
                cmd = [b, f"--app={url}"]
                if maximized:
                    cmd.append("--start-maximized")
                else:
                    cmd.append(f"--window-size={size[0]},{size[1]}")
                subprocess.Popen(cmd, creationflags=winapi.CREATE_NO_WINDOW if winapi.IS_WINDOWS else 0)
                if maximized:
                    threading.Thread(
                        target=winapi.maximize_new_window,
                        args=(before,),
                        name="maximize-dashboard",
                        daemon=True,
                    ).start()
                return True
            except OSError:
                pass
    import webbrowser
    return webbrowser.open(url)


def open_from_admin(task, fallback_url=None):
    """The logger runs as admin - ask Task Scheduler to open windows as the normal user instead."""
    if run_task(task):
        return True
    if fallback_url and winapi.IS_WINDOWS:
        # explorer hands the URL to the already-running (non-admin) shell
        subprocess.Popen(["explorer.exe", fallback_url])
        return True
    return False


def focus_window(title="GameLogger"):
    if not winapi.IS_WINDOWS:
        return False
    import ctypes
    hwnd = ctypes.windll.user32.FindWindowW(None, title)
    if hwnd:
        ctypes.windll.user32.ShowWindow(hwnd, 9)   # SW_RESTORE
        ctypes.windll.user32.SetForegroundWindow(hwnd)
        return True
    return False


def python_exe(windowless=True):
    exe = sys.executable
    if windowless and exe.lower().endswith("python.exe"):
        w = exe[:-10] + "pythonw.exe"
        if os.path.exists(w):
            return w
    return exe
