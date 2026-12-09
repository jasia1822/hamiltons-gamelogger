"""Clock sweep tab: starts/stops the ClockSweep engine (the ClockSweep folder inside GameLogger) and serves its results.

The engine runs as a child of the logger, which already has admin rights, so restarting MSI Afterburner
needs no UAC prompt. All state lives in the ClockSweep folder (status.json, flags, sweeps/<id>/sweep.json).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time

from . import paths

DIR = paths.ROOT / "ClockSweep"                 # shipped inside GameLogger; its results and backups stay in it
_lock = threading.Lock()
_proc = None
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def _safe_id(sid):
    s = str(sid or "").strip()
    if not s or s in (".", "..") or not _SAFE_ID_RE.match(s):
        raise ValueError("Invalid sweep id")
    base = (DIR / "sweeps").resolve()
    target = (base / s).resolve()
    if target.parent != base:
        raise ValueError("Invalid sweep id")
    return s


def _tdmark():
    d = str(DIR)
    if d not in sys.path:
        sys.path.insert(0, d)
    import tdmark  # noqa: E402
    return tdmark


def _engine():
    d = str(DIR)
    if d not in sys.path:
        sys.path.insert(0, d)
    import report  # noqa: E402  (ClockSweep/report.py)
    return report


def _read(p, default=None):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _alive(pid):
    """Is the engine that wrote status.json still running? Its PID can be reused after a crash or restart, and
    other Python programs run on this PC too, so a python process only counts if it is running sweep.py."""
    if not pid:
        return False
    try:
        import psutil
        p = psutil.Process(int(pid))
        if "python" not in p.name().lower():
            return False
        try:
            return any(os.path.basename(str(a)).lower() == "sweep.py" for a in p.cmdline())
        except psutil.AccessDenied:          # can't read its command line: go by the name, as before
            return True
    except Exception:
        return False


def _running_unlocked():
    if _proc is not None and _proc.poll() is None:
        return True
    st = _read(DIR / "status.json", {}) or {}
    return st.get("state") in ("starting", "running", "waiting") and _alive(st.get("pid"))


def running():
    with _lock:
        return _running_unlocked()


def _profile_info():
    try:
        d = str(DIR)
        if d not in sys.path:
            sys.path.insert(0, d)
        import afterburner as ab
        from . import hwlimits
        hw = hwlimits.sweep_limits()            # same per-card defaults as the engine (ClockSweep/sweep.py)
        cfg = {"lend_slot": None, "runs_per_step": 3, "cooldown_min_s": 45,
               "cooldown_target_c": 45, "cooldown_max_s": 180, "stop_when_drop_pct": 1.0, "stop_after_drops": 2,
               "power_limit_pct": None, "expect_power_limit_w": None,
               "limits": {"pin_a": 9.5, "connector_c": 67, "hotspot_c": hw.get("hotspot_c"),
                          "mem_junction_c": hw.get("mem_junction_c"), "gpu_c": hw.get("gpu_c")}}
        user = _read(DIR / "settings.json", {}) or {}
        for k, v in user.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            elif not k.startswith("_"):
                cfg[k] = v
        from . import abprofile                 # what's applied now is what a test starts from and puts back
        det = abprofile.detect()
        c = ab.Cfg(ab.cfg_path())
        saved = ab.saved_slots(c)
        free = [n for n in range(5, 0, -1) if n not in saved]
        start_slot = det.get("slot")
        base = ("Profile%d" % start_slot) if start_slot else None
        h = c.get(base, "VFCurve") if base else None
        from . import features
        return {"profile": start_slot, "running": det.get("running"), "saved_slots": saved,
                "has_pins": bool(features.has_pins()),
                "work_slot": cfg.get("lend_slot") or (free[0] if free else None), "lend_slot": cfg.get("lend_slot"),
                "restore_profile": start_slot,
                "runs_per_step": cfg["runs_per_step"],
                "limits": cfg["limits"], "curve": ab.Curve(h).summary() if h else None,
                "vram": (int(c.get(base, "MemClkBoost") or 0) // 1000) if base else 0, "cooldown": cfg["cooldown_min_s"],
                "cooldown_target_c": cfg["cooldown_target_c"], "cooldown_max_s": cfg["cooldown_max_s"],
                "stop_when_drop_pct": cfg["stop_when_drop_pct"], "stop_after_drops": cfg["stop_after_drops"],
                "power_pct": cfg["power_limit_pct"], "power_w": cfg["expect_power_limit_w"], "xbar": _mvolt("xbar"),
                "sys": _mvolt("sys_clock")}
    except Exception as e:
        return {"error": str(e)}


def _mvolt(domain):
    try:
        import mvolt
        return mvolt.current(domain)
    except Exception as e:
        return {"error": str(e)}


def history():
    rep = _engine()
    out = []
    root = DIR / "sweeps"
    if not root.is_dir():
        return out
    for d in sorted(os.listdir(root), reverse=True):
        sw = _read(root / d / "sweep.json")
        if not sw:
            continue
        try:
            stats, base, best_i, noise, verdict, cls = rep.analyse(sw)
        except Exception:
            continue
        best = stats[best_i] if best_i is not None else None
        out.append({"id": d, "title": sw.get("title"), "kind": sw.get("kind"), "started": sw.get("started"),
                    "steps": len(sw.get("steps") or []), "benchmark": sw.get("benchmark"), "applied": sw.get("applied"),
                    "verdict": verdict, "cls": cls,
                    "gain": (best["mean"] / base["mean"] - 1) * 100 if best and base else None,
                    "best": sw["steps"][best_i]["label"] if best_i is not None else None})
    return out


def overview():
    st = _read(DIR / "status.json", {}) or {}
    cals = {"default": None, "presets": {}}
    try:
        if (DIR / "tdmark.py").is_file():
            cals = _tdmark().load_calibrations()
    except Exception:
        pass
    presets = cals.get("presets") or {}
    default_cal = cals.get("default")
    return {
        "installed": (DIR / "sweep.py").is_file(),
        "dir": str(DIR),
        "running": running(),
        "status": st,
        "calibrated": bool(presets),
        "calibration": presets.get(default_cal),
        "calibrations": presets,
        "default_cal": default_cal,
        "pending_restore": (DIR / "pending_restore.json").is_file(),
        "bench_mode": (DIR / "sync_saved.json").is_file(),
        "info": _profile_info(),
        "history": history(),
        "tdmark": _tdmark_edition(),
        "rtss_cap": _rtss_cap(),
    }


_cap_cache = {"t": 0.0, "v": None}


def _rtss_cap():
    """RivaTuner's global frame cap in fps while RivaTuner runs (0 = none, None = not running or unreadable), read
    from its Global profile file ([Framerate] Limit / LimitDenominator), so RivaTuner's DLL is never loaded into
    GameLogger. At most every 10 s: the Clock sweep page asks every few seconds."""
    if time.time() - _cap_cache["t"] < 10:
        return _cap_cache["v"]
    v = None
    try:
        from . import apps
        d = apps.rtss_dir()
        p = os.path.join(d, "Profiles", "Global") if d else None
        if p and os.path.isfile(p) and _rtss().running():
            lim, den, sec = 0, 1, None
            with open(p, encoding="utf-8", errors="replace") as f:
                for line in f:
                    s = line.strip()
                    if s.startswith("["):
                        sec = s.lower()
                    elif sec == "[framerate]" and "=" in s:
                        k, val = (x.strip() for x in s.split("=", 1))
                        if k.lower() == "limit":
                            lim = int(val or 0)
                        elif k.lower() == "limitdenominator":
                            den = int(val or 1) or 1
            v = round(lim / den, 1) if lim > 0 else 0
    except Exception:
        v = None
    _cap_cache.update(t=time.time(), v=v)
    return v


def _tdmark_edition():
    """Which 3DMark this PC has: 'advanced' (scores saved), 'free' (Steam's 3DMark Demo: runs, but no scores),
    or None when it isn't installed."""
    try:
        from . import apps
        t = apps.threedmark() or {}
    except Exception:
        return None
    if not t.get("exe"):
        return None
    return {"edition": "free" if t.get("demo") else "advanced", "store": t.get("store")}


def detail(sid):
    sid = _safe_id(sid)
    sw = _read(DIR / "sweeps" / sid / "sweep.json")
    if not sw:
        raise KeyError("No such sweep")
    rep = _engine()
    stats, base, best_i, noise, verdict, cls = rep.analyse(sw)
    return {"sweep": {k: v for k, v in sw.items() if k != "settings"}, "stats": stats, "base_i": 0 if base else None,
            "best_i": best_i, "noise": noise, "verdict": verdict, "cls": cls}


def report_path(sid):
    try:
        sid = _safe_id(sid)
    except ValueError:
        return None
    p = DIR / "sweeps" / sid / "report.html"
    return p if p.is_file() else None


def start(job):
    global _proc
    kind = job.get("kind")
    if kind not in ("core", "vram", "xbar", "sys", "manual", "calibrate", "restore", "restore_backup", "apply",
                    "stability", "teach", "dryrun", "stab_apply"):
        raise ValueError("Unknown sweep type")
    with _lock:
        if _running_unlocked():
            raise ValueError("A sweep is already running")
        jf = DIR / "job.json"
        with open(jf, "w", encoding="utf-8") as f:
            json.dump(job, f)
        exe = sys.executable
        flags = 0x08000000 if os.name == "nt" else 0          # CREATE_NO_WINDOW
        with open(DIR / "engine-stderr.log", "w", encoding="utf-8") as err_f:
            _proc = subprocess.Popen([exe, "sweep.py", "job", str(jf)], cwd=str(DIR), creationflags=flags,
                                     stdout=subprocess.DEVNULL, stderr=err_f)
        pid = _proc.pid
    t0 = time.time()
    while time.time() - t0 < 5:
        st = _read(DIR / "status.json", {}) or {}
        if st.get("pid") == pid:
            break
        time.sleep(0.2)
    return {"ok": True, "pid": pid}


def _flag(name):
    with open(DIR / name, "w") as f:
        f.write(str(time.time()))


def stop():
    _flag("stop.flag")
    return {"ok": True}


def cont():
    _flag("continue.flag")
    return {"ok": True}


# ---------------------------------------------------------------- V-Sync / G-SYNC benchmark mode (NVIDIA driver settings)
def _nvdrs(action):
    flags = 0x08000000 if os.name == "nt" else 0
    r = subprocess.run([sys.executable, "nvdrs.py", action], cwd=str(DIR), capture_output=True, text=True,
                       timeout=60, creationflags=flags)
    try:
        return json.loads(r.stdout)
    except ValueError:
        return {"ok": False, "error": (r.stderr or r.stdout or "no output").strip()[-400:]}


def sync_status():
    return _nvdrs("status")


def sync_set(bench):
    if running():
        raise ValueError("A sweep is running - it handles V-Sync/G-SYNC itself")
    res = _nvdrs("off" if bench else "on")
    if res.get("error"):
        raise ValueError(res["error"])
    return res


# ---------------------------------------------------------------- best scores board
def _3dmark_results_dir():
    """The real Documents\\3DMark folder (OneDrive moves Documents on many Windows 11 PCs)."""
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(520)
        if ctypes.windll.shell32.SHGetFolderPathW(0, 0x05, 0, 0, buf) == 0 and buf.value:
            d = os.path.join(buf.value, "3DMark")
            if os.path.isdir(d):
                return d
    except Exception:
        pass
    return os.path.join(os.path.expanduser("~"), "Documents", "3DMark")


RESULTS_DIR = _3dmark_results_dir()
TEST_NAMES = {"SteelNomadDx12": "Steel Nomad", "SteelNomadVulkan": "Steel Nomad (Vulkan)", "SteelNomadLight": "Steel Nomad Light",
              "PortRoyal": "Port Royal", "SpeedWay": "Speed Way", "TimeSpy": "Time Spy", "TimeSpyExtreme": "Time Spy Extreme",
              "FireStrike": "Fire Strike", "SolarBay": "Solar Bay"}
_res_cache = {}


def _test_name(key):
    if key in TEST_NAMES:
        return TEST_NAMES[key]
    import re
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", key or "3DMark")


def _parse_result(path):
    """Score, test and 3DMark's own monitoring averages from a .3dmark-result (zip). Cached by mtime."""
    import re
    import zipfile
    mt = os.path.getmtime(path)
    hit = _res_cache.get(path)
    if hit and hit[0] == mt:
        return hit[1]
    out = {"file": os.path.basename(path), "failed": "FAILED" in os.path.basename(path).upper()}
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("Result.xml").decode("utf-8", "replace")
            m = re.search(r"<(\w*?)3DMarkScore>([\d.]+)<", xml) or re.search(r"<(\w*?)GraphicsScore>([\d.]+)<", xml)
            if m:
                out["test"], out["score"] = m.group(1) or "3DMark", float(m.group(2))
            else:
                out["failed"] = True
            if "Monitoring.csv" in z.namelist():
                lines = [ln for ln in z.read("Monitoring.csv").decode("utf-8", "replace").splitlines() if ln.strip()]
                if len(lines) >= 2:
                    head = [h.rsplit(":", 1)[0] for h in lines[0].split(";")]
                    rows = [ln.split(";") for ln in lines[1:]]
                    fi = next((i for i, h in enumerate(head) if h.startswith("BM/FramesPerSecond")), None)

                    def num(x):
                        try:
                            return float(x)
                        except ValueError:
                            return None
                    act = [r for r in rows if fi is not None and fi < len(r) and num(r[fi])]
                    for key, pre in (("tdm_core_mhz", "GPUZ/GpuCoreClock/0/"), ("tdm_xbar_mhz", "GPUZ/CrossbarClock/0/"),
                                     ("tdm_mem_mhz", "GPUZ/GpuMemoryClock/0/"), ("tdm_gpu_temp", "GPUZ/GpuTemperature/0/")):
                        i = next((k for k, h in enumerate(head) if h.startswith(pre)), None)
                        vals = [num(r[i]) for r in act if i is not None and i < len(r)]
                        vals = [v for v in vals if v]
                        if vals:
                            out[key] = round(sum(vals) / len(vals), 1)
    except Exception:
        out["failed"] = True
    _res_cache[path] = (mt, out)
    return out


def _when_from_file(name, fallback):
    import re
    m = re.search(r"(\d{14})", name or "")
    if m:
        t = m.group(1)
        return "%s-%s-%s %s:%s" % (t[0:4], t[4:6], t[6:8], t[8:10], t[10:12])
    return fallback


def _fallback_config(sw, st, run):
    """Settings for sweeps recorded before per-step snapshots existed."""
    kind, v = sw.get("kind"), st.get("value")
    base = sw.get("base_profile") or 1
    cfg = {"Curve": ("Profile %s " % base) + (("%+d MHz" % v) if kind == "core" and v else "as saved")}
    if kind == "vram":
        cfg["VRAM"] = "%+d MHz" % v
    elif run.get("tdm_mem_mhz"):
        cfg["VRAM"] = "%d MHz (measured)" % round(run["tdm_mem_mhz"])
    if kind in ("xbar", "sys"):
        cfg["XBAR" if kind == "xbar" else "SYS"] = "%+d MHz" % v
    if kind == "manual":
        cfg["Manual"] = st.get("label")
    if run.get("power_limit_w"):
        cfg["Power"] = "%d W" % run["power_limit_w"]
    cfg["Other settings"] = "as they were at the time"
    return cfg


def _write_json(p, obj):
    tmp = str(p) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2)
    os.replace(tmp, p)


def _bound(val, lo, hi, label, as_int=True):
    try:
        x = float(val)
    except (TypeError, ValueError):
        raise ValueError(f"{label} must be a number")
    if not (lo <= x <= hi):
        raise ValueError(f"{label} must be between {lo:g} and {hi:g}")
    return int(round(x)) if as_int else round(x, 2)


def update_settings(changes):
    if running():
        raise ValueError("Stop the running sweep before changing settings")
    p = DIR / "settings.json"
    doc = _read(p, {}) or {}
    if "_help" not in doc:
        doc["_help"] = "Clock Sweep settings. Profiles are MSI Afterburner profile numbers. work_slot is used as scratch during a sweep and restored afterwards."
    if "lend_slot" in changes:                  # a profile slot the user lets Clock sweep borrow (0 / None = an empty one)
        v = changes["lend_slot"]
        doc["lend_slot"] = None if v in (None, "", 0, "0") else _bound(v, 1, 5, "Slot to lend", True)
    for k in ("base_profile", "work_slot", "restore_profile", "power_limit_pct", "expect_power_limit_w"):
        doc.pop(k, None)                        # decided per test from what's applied now; power never changed
    spec = {
        "runs_per_step": (1, 10, "Runs per step", True),
        "cooldown_min_s": (5, 300, "Minimum cooldown (s)", True),
        "cooldown_target_c": (25, 75, "Cooldown target (°C)", True),
        "cooldown_max_s": (30, 600, "Maximum cooldown (s)", True),
        # no power-limit settings: GameLogger never changes a card's power limit (a rule of this edition)
        "stop_when_drop_pct": (0.1, 20.0, "Stop drop threshold (%)", False),
        "stop_after_drops": (1, 5, "Drops in a row to stop", True),
    }
    for k, (lo, hi, label, as_int) in spec.items():
        if k in changes:
            doc[k] = _bound(changes[k], lo, hi, label, as_int)
    if isinstance(changes.get("limits"), dict):
        lim = dict(doc.get("limits") or {})
        lspec = {
            "pin_a": (5.0, 15.0, "Max pin current (A)"),
            "connector_c": (35.0, 100.0, "Max connector temp (°C)"),
            "hotspot_c": (60.0, 115.0, "Max GPU hotspot (°C)"),
            "mem_junction_c": (60.0, 115.0, "Max VRAM junction (°C)"),
            "gpu_c": (60.0, 95.0, "Max GPU temperature (°C)"),
        }
        for k, (lo, hi, label) in lspec.items():
            if k in changes["limits"]:
                lim[k] = _bound(changes["limits"][k], lo, hi, label, as_int=False)
        doc["limits"] = lim
    _write_json(p, doc)
    return {"ok": True, "info": _profile_info()}


def delete_sweep(sid):
    sid = _safe_id(sid)
    if running() and (_read(DIR / "status.json", {}) or {}).get("id") == sid:
        raise ValueError("Can't delete a sweep while it is running")
    p = DIR / "sweeps" / sid
    if not p.is_dir():
        raise KeyError("No such sweep")
    shutil.rmtree(p)
    _engine().write_index(str(DIR / "sweeps"))
    return {"ok": True}


def delete_calibration(name):
    if running():
        raise ValueError("Stop the running sweep before deleting a calibration")
    _tdmark().delete_calibration(str(name or ""))
    return {"ok": True}


def set_note(filename, note):
    fn = os.path.basename(str(filename or ""))
    if not fn:
        raise ValueError("Missing result file")
    p = DIR / "notes.json"
    notes = _read(p, {}) or {}
    txt = str(note or "").strip()[:160]
    if txt:
        notes[fn] = txt
    else:
        notes.pop(fn, None)
    _write_json(p, notes)
    return {"ok": True}


def best(top=3):
    notes = _read(DIR / "notes.json", {}) or {}
    entries, seen = [], set()
    root = DIR / "sweeps"
    if root.is_dir():
        for d in sorted(os.listdir(root)):
            sw = _read(root / d / "sweep.json")
            if not sw:
                continue
            for st in sw.get("steps", []):
                for r in st.get("runs", []):
                    if r.get("file"):
                        seen.add(r.get("file"))
                    if r.get("failed") or not r.get("score"):
                        continue
                    entries.append({
                        "test": r.get("test") or "SteelNomadDx12", "score": r["score"], "fps": r.get("fps"),
                        "when": _when_from_file(r.get("file"), sw.get("started")), "file": r.get("file"),
                        "source": "Sweep: %s · %s" % (sw.get("title"), st.get("label")), "sweep_id": d,
                        "note": notes.get(r.get("file"), ""),
                        "config": st.get("config") or _fallback_config(sw, st, r),
                        "measured": {k: r.get(k) for k in ("avg_eff_mhz", "tdm_core_mhz", "tdm_xbar_mhz", "tdm_mem_mhz", "avg_core_v",
                                                            "avg_power_w", "max_hotspot_c", "max_pin_a") if r.get(k) is not None}})
    if os.path.isdir(RESULTS_DIR):
        for f in os.listdir(RESULTS_DIR):
            if not f.endswith(".3dmark-result") or f in seen:
                continue
            r = _parse_result(os.path.join(RESULTS_DIR, f))
            if r.get("failed") or not r.get("score"):
                continue
            entries.append({"test": r.get("test"), "score": r["score"], "when": _when_from_file(f, ""), "file": f,
                            "source": "Run by hand in 3DMark", "note": notes.get(f, ""),
                            "config": {"Settings": "not recorded (run outside a sweep)"},
                            "measured": {k: r.get(k) for k in ("tdm_core_mhz", "tdm_xbar_mhz", "tdm_mem_mhz") if r.get(k) is not None}})
    boards = {}
    for e in entries:
        boards.setdefault(e["test"], []).append(e)
    out = []
    for key, es in boards.items():
        es.sort(key=lambda e: e["score"], reverse=True)
        out.append({"key": key, "name": _test_name(key), "kind": "benchmark", "unit": "points", "runs": len(es), "top": es[:top]})
    out.sort(key=lambda b: (-b["runs"], b["name"]))
    return out


# ---------------------------------------------------------------- stability tests (ClockSweep/stability.py runs them)
def _stabdata():
    d = str(DIR)
    if d not in sys.path:
        sys.path.insert(0, d)
    import stabdata  # noqa: E402  (ClockSweep/stabdata.py: file work only)
    return stabdata


def _rtss():
    d = str(DIR)
    if d not in sys.path:
        sys.path.insert(0, d)
    import rtss  # noqa: E402
    return rtss


def _ab():
    d = str(DIR)
    if d not in sys.path:
        sys.path.insert(0, d)
    import afterburner  # noqa: E402
    return afterburner


def stability_overview():
    sd = _stabdata()
    cals = {}
    try:
        cals = _tdmark().load_calibrations().get("presets") or {}
    except Exception:
        pass
    curve_pts = []
    curve_profiles = {}
    try:
        from . import abprofile
        ab = _ab()
        ab_cfg = ab.Cfg(ab.cfg_path())
        secs = ab_cfg.sections()
        base = abprofile.detect().get("slot") or (ab.saved_slots(ab_cfg) or [1])[0]   # the profile applied now
        for p in range(1, 6):
            hx = ab_cfg.get("Profile%d" % p, "VFCurve")
            if hx:
                curve_profiles[str(p)] = ab.Curve(hx).points_in(825, 1090)
        hx_now = ab_cfg.get("Startup", "VFCurve") if "Startup" in secs else None
        if hx_now:
            curve_profiles["now"] = ab.Curve(hx_now).points_in(825, 1090)
        elif str(base) in curve_profiles:
            curve_profiles["now"] = curve_profiles[str(base)]
        hx_base = ab_cfg.get("Profile%d" % base, "VFCurve")
        if hx_base:
            cv_stock = ab.Curve(hx_base)
            for pt in cv_stock.points:
                pt[2] = 0.0
            curve_profiles["stock"] = cv_stock.points_in(825, 1090)
        curve_pts = curve_profiles.get("now") or curve_profiles.get(str(base)) or []
    except Exception:
        pass
    rtss_ok = False
    try:
        rtss_ok = bool(_rtss().available())
    except Exception:
        pass
    info = _profile_info()
    return {"games": sd.public_games(), "cals": sorted(cals), "history": sd.history(), "plans": sd.load_plans(),
            "push": sd.push_cfg(), "backups_dir": sd.SAVE_BACKUPS, "running": running(),
            "curve_pts": curve_pts, "curve_profiles": curve_profiles, "rtss": rtss_ok,
            "info": {k: info.get(k) for k in ("profile", "vram", "xbar", "power_w", "limits")} if isinstance(info, dict) else {}}


def stability_plan(b):
    sd = _stabdata()
    if b.get("action") == "delete":
        sd.delete_plan(str(b.get("name") or ""))
    else:
        sd.save_plan(b.get("plan") or {})
    return {"ok": True, "plans": sd.load_plans()}


def stability_push(b):
    sd = _stabdata()
    if b.get("action") == "test":
        ok, err = sd.push("GameLogger test", "Phone alerts work. You'll get one when a stability test fails or finishes.", "passed", force=True)
        if not ok:
            raise ValueError("Couldn't send it: %s" % err)
        return {"ok": True, "push": sd.push_cfg()}
    return {"ok": True, "push": sd.set_push(b)}


def stability_brief(sid, attached=None):
    return {"text": _stabdata().brief(sid, attached), "has_logs": True}


def stability_export(sid, root, zip_it=False):
    return _stabdata().export(sid, root, zip_it)


def running_label():
    st = _read(DIR / "status.json", {}) or {}
    return {"stability": "Stability test running", "teach": "Teaching a game", "dryrun": "Stability dry run",
            "stab_apply": "Applying stability setting"}.get(st.get("kind"), "Clock sweep running")


def stability_detail(sid):
    return _stabdata().detail(sid)


def stability_telemetry(sid):
    return _stabdata().telemetry_series(sid)


def stability_game(changes):
    if running():
        raise ValueError("Wait for the running job to finish before changing tests")
    return {"ok": True, "game": _stabdata().update_game(changes or {})}


def stability_game_delete(gid):
    if running():
        raise ValueError("Wait for the running job to finish before removing a test")
    _stabdata().delete_game(str(gid or ""))
    return {"ok": True}


def stability_delete(sid):
    _stabdata().delete_test(sid)
    return {"ok": True}


_pump = {"mt": None, "last": None, "pm_t": 0.0, "alert": None, "rt_t": 0.0}


def _push_async(title, msg, level):
    def go():
        try:
            _stabdata().push(title, msg, level)
        except Exception:
            pass
    threading.Thread(target=go, daemon=True).start()


def pump(notify, wstatus=None):
    """Called from the watcher's loop: shows the engine's notifications (a stability test failing or finishing) as
    Windows notifications and phone alerts, sends GameLogger's sensor alerts to the phone too (if you chose that),
    and notices a stability test the PC or GameLogger went down in the middle of (then puts your clocks back)."""
    if wstatus is not None:
        a = wstatus.get("alert")
        if isinstance(a, dict) and a.get("ts") != _pump["alert"]:
            _pump["alert"] = a.get("ts")
            if time.time() - float(a.get("ts") or 0) < 120:
                try:
                    pc = _stabdata().push_cfg()
                    if pc["enabled"] and pc["all_alerts"]:
                        _push_async("GameLogger alert", a.get("msg") or str(a.get("where") or "sensor alert"), "alert")
                except Exception:
                    pass
    p = DIR / "status.json"
    try:
        mt = p.stat().st_mtime
    except OSError:
        mt = None
    if mt is not None and mt != _pump["mt"]:
        first = _pump["mt"] is None
        _pump["mt"] = mt
        n = (_read(p, {}) or {}).get("notify")
        if isinstance(n, dict) and n.get("id") != _pump["last"]:
            _pump["last"] = n.get("id")
            try:
                fresh = time.time() - float(n.get("id") or 0) < 180
            except (TypeError, ValueError):
                fresh = False
            if fresh and not (first and time.time() - mt > 60):
                notify(n.get("title") or "GameLogger", n.get("msg") or "")
                _push_async(n.get("title") or "GameLogger", n.get("msg") or "", n.get("level") or "info")
    if (DIR / "stability_running.json").is_file() and time.time() - _pump["pm_t"] > 15:
        _pump["pm_t"] = time.time()
        if not running():
            res = _stabdata().post_mortem()
            if res:
                notify(res[0], res[1])
                _push_async(res[0], res[1], "failed" if "failed" in res[0] else "interrupted")
                if (DIR / "cap_saved.json").is_file():          # the test had the frame limiter set: put it back
                    try:
                        _nvdrs("caprestore")
                    except Exception:
                        pass
                if (DIR / "rtss_saved.json").is_file():         # the test had RTSS frame limiter set: put it back
                    try:
                        _rtss().restore()
                    except Exception:
                        pass
                if (DIR / "lgc_saved.json").is_file():          # the test had a GPU clock lock set: reset it
                    try:
                        d = str(DIR)
                        if d not in sys.path:
                            sys.path.insert(0, d)
                        import gpuclock  # noqa: E402
                        gpuclock.restore_if_needed()
                    except Exception:
                        pass
                if (DIR / "sync_saved.json").is_file():         # G-SYNC/V-Sync was turned off: put it back too
                    try:
                        _nvdrs("on")
                    except Exception:
                        pass
                if (DIR / "pending_restore.json").is_file():    # the test had other clocks on: put yours back
                    try:
                        start({"kind": "restore"})
                    except Exception:
                        pass
    # a sweep that stopped before it could put RivaTuner's frame cap back (PC restart, GameLogger closed): put it
    # back once nothing is running; retried every 30 s until it works (RivaTuner may not have started yet)
    if ((DIR / "rtss_saved.json").is_file() and not (DIR / "stability_running.json").is_file()
            and time.time() - _pump["rt_t"] > 30):
        _pump["rt_t"] = time.time()
        if not running():
            try:
                if _rtss().running():               # its own Python, so RivaTuner's DLL stays out of GameLogger
                    flags = 0x08000000 if os.name == "nt" else 0
                    subprocess.run([sys.executable, "rtss.py", "restore"], cwd=str(DIR), capture_output=True,
                                   timeout=30, creationflags=flags)
            except Exception:
                pass
