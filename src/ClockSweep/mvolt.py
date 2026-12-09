"""mVolt+ control: change the XBAR (or SYS) offset in mVolt+'s startup profile and restart it so it applies.

mVolt+ keeps its profiles in %LOCALAPPDATA%\\mVolt+\\profiles\\<vbios>-<adapter>.json and applies the startup
profile when started with --apply-startup-profile (that's how it applies at Windows sign-in).
The file is backed up before any change and put back at the end of a sweep.
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time

NOWIN = 0x08000000
DATA = os.path.join(os.environ.get("LOCALAPPDATA", ""), "mVolt+")
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the GameLogger folder
if _ROOT not in sys.path:
    sys.path.append(_ROOT)
from gamelogger import apps  # noqa: E402  (finds mVolt+ wherever its installer put it)


def profile_file():
    files = [f for f in glob.glob(os.path.join(DATA, "profiles", "*.json")) if re.search(r"-s\d+\.json$", f)]
    if not files:
        raise RuntimeError("mVolt+ profile file not found in %s" % os.path.join(DATA, "profiles"))
    return max(files, key=os.path.getmtime)


def exe_path():
    p = apps.mvolt_exe()
    if not p:
        raise RuntimeError("mVolt+ isn't installed on this PC")
    return p


def _load():
    p = profile_file()
    with open(p, encoding="utf-8") as f:
        return p, json.load(f)


def _startup(doc):
    sid = doc.get("startup_profile_id")
    for pr in doc.get("profiles", []):
        if pr.get("id") == sid:
            return pr
    raise RuntimeError("mVolt+ has no startup profile set")


def current(domain="xbar"):
    _, doc = _load()
    c = _startup(doc)["controls"].get(domain) or {}
    return {"enabled": bool(c.get("enabled")), "offset_mhz": c.get("offset_mhz", 0), "profile": _startup(doc).get("name")}


def _pids():
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq mVolt+.exe", "/FO", "CSV", "/NH"],
                         capture_output=True, text=True, creationflags=NOWIN).stdout
    res = []
    for ln in out.splitlines():
        parts = [x.strip('"') for x in ln.split('","')]
        if len(parts) > 1 and parts[0].lower() == "mvolt+.exe":
            try:
                res.append(int(parts[1]))
            except ValueError:
                pass
    return res


def close(timeout=20):
    pids = _pids()
    for pid in pids:
        subprocess.run(["taskkill", "/PID", str(pid)], capture_output=True, creationflags=NOWIN)
    t0 = time.time()
    while time.time() - t0 < timeout and _pids():
        time.sleep(1)
    for pid in _pids():
        subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, creationflags=NOWIN)
    time.sleep(2)
    return not _pids()


def start(settle_s=10):
    _, doc = _load()
    args = [exe_path(), "--apply-startup-profile", "--start-in-tray", "--gpu", str(doc.get("gpu_index", 0))]
    if doc.get("adapter_id"):
        args += ["--gpu-id", doc["adapter_id"]]
    subprocess.Popen(args, cwd=os.path.dirname(args[0]))
    time.sleep(settle_s)
    return bool(_pids())


def backup(dest_dir):
    p = profile_file()
    dst = os.path.join(dest_dir, "mvolt-before-sweep.json")
    shutil.copy2(p, dst)
    return p, dst


def set_offset(domain, mhz):
    """Write the offset into the startup profile (mVolt+ must be closed)."""
    p, doc = _load()
    pr = _startup(doc)
    pr["controls"][domain] = dict(pr["controls"].get(domain) or {}, enabled=True, offset_mhz=int(mhz))
    applied = doc.setdefault("ui", {}).setdefault("applied_controls", [])
    if domain not in applied:
        applied.append(domain)
    doc["ui"]["%s_enabled" % domain] = True
    doc["revision"] = int(doc.get("revision", 0)) + 1
    tmp = p + ".sweep-tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2)
    os.replace(tmp, p)


def apply(domain, mhz, log=print):
    log("  Closing mVolt+...")
    if not close():
        raise RuntimeError("mVolt+ would not close")
    set_offset(domain, mhz)
    log("  Starting mVolt+ with %s %+d MHz..." % (domain.upper(), mhz))
    if not start():
        raise RuntimeError("mVolt+ did not start")


def restore(backup_file, log=print):
    log("Restoring mVolt+ settings and restarting it...")
    # check everything before closing mVolt+: a missing backup used to leave it closed
    if not backup_file or not os.path.isfile(backup_file):
        log("WARNING: the mVolt+ backup %s is missing - mVolt+ left as it is." % backup_file)
        return False
    try:
        dst = profile_file()
    except Exception as e:
        log("WARNING: %s - mVolt+ left as it is." % e)
        return False
    if not close():
        log("WARNING: mVolt+ would not close cleanly - skipping profile restore.")
        return False
    try:
        shutil.copy2(backup_file, dst)
    except OSError as e:
        log("WARNING: could not put the mVolt+ settings back (%s) - restarting mVolt+ as it is." % e)
        start()
        return False
    ok = start()
    log("mVolt+ restarted with your original settings." if ok else "WARNING: mVolt+ did not restart - start it yourself.")
    return bool(ok)
