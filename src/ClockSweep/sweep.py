"""Clock Sweep engine - benchmark 3DMark over and over while stepping one GPU setting, then chart the result.
Also runs stability tests (stability.py): benchmarks and games looped for a set time, stopping at the first crash.

Driven from GameLogger's "Clock sweep" tab, which starts:   python sweep.py job <job.json>
The job writes status.json (progress, log, prompts) and watches stop.flag / continue.flag.

Also:  python sweep.py selftest   read-only checks
       python sweep.py restore    put Afterburner back from an interrupted sweep's backup
"""
import json
import os
import re
import shutil
import sys
import threading
import time
import traceback
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

import afterburner as ab
import absafe
import mvolt
import stability
import nvdrs
import report
import tdmark
import telemetry

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS = os.path.join(HERE, "settings.json")
RUNS = os.path.join(HERE, "sweeps")
PENDING = os.path.join(HERE, "pending_restore.json")
STATUS = os.path.join(HERE, "status.json")
STOP_FLAG = os.path.join(HERE, "stop.flag")
CONT_FLAG = os.path.join(HERE, "continue.flag")

try:                                   # stop limits for THIS card (memory type, hot-spot sensor, series ceiling)
    from gamelogger import hwlimits as _hwl   # afterburner.py put the GameLogger folder on sys.path
    _HW = _hwl.sweep_limits()
except Exception:
    _HW = {}

DEFAULTS = {
    # base / test slot / what goes back are decided per run by absafe.plan() from what Afterburner has applied;
    # lend_slot is only set when the user chose a profile slot for Clock sweep to borrow
    "base_profile": None,
    "work_slot": None,
    "restore_profile": None,
    "lend_slot": None,
    "runs_per_step": 3,
    "launch_settle_s": 7,
    "result_timeout_s": 600,
    "cooldown_min_s": 45,
    "cooldown_target_c": 45,
    "cooldown_max_s": 180,
    "stop_when_drop_pct": 1.0,
    "stop_after_drops": 2,
    # pin/connector limits only act when HWiNFO shows per-pin sensors; None = this card has no such sensor
    "limits": {"pin_a": 9.5, "connector_c": 67, "hotspot_c": _HW.get("hotspot_c", 102),
               "mem_junction_c": _HW.get("mem_junction_c", 100), "gpu_c": _HW.get("gpu_c", 88)},
    "max_core_shift_mhz": _HW.get("max_core_shift_mhz", 250),
    "max_vram_offset_mhz": 4000,
    "max_xbar_offset_mhz": 600,
    "sync_off_during_sweep": True,
    "power_limit_pct": None,          # None = keep the power limit already saved in the profile (never changed by GameLogger)
    "expect_power_limit_w": None,     # None = don't insist on a particular wattage
    "threedmark_exe": tdmark.DEFAULT_EXE,
}


def load_settings():
    s = json.loads(json.dumps(DEFAULTS))
    if os.path.exists(SETTINGS):
        with open(SETTINGS, encoding="utf-8") as f:
            user = json.load(f)
        for k, v in user.items():
            if k.startswith("_"):
                continue
            if isinstance(v, dict) and isinstance(s.get(k), dict):
                s[k].update(v)
            else:
                s[k] = v
    return s


# ---------------------------------------------------------------- status shared with the dashboard
ST = {"state": "idle", "log": []}
_ST_LOCK = threading.Lock()
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def _atomic_json(path, obj, indent=None):
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=indent)
    os.replace(tmp, path)


def _safe_id(sid):
    s = str(sid or "").strip()
    if not s or s in (".", "..") or not _SAFE_ID_RE.match(s):
        raise ValueError("Invalid sweep id: %r" % sid)
    base = Path(RUNS).resolve()
    target = (base / s).resolve()
    if target.parent != base:
        raise ValueError("Invalid sweep id: %r" % sid)
    return s


def _write_status_unlocked():
    ST["updated"] = time.time()
    try:
        _atomic_json(STATUS, dict(ST))
    except OSError:
        pass


def status(**kw):
    with _ST_LOCK:
        ST.update(kw)
        _write_status_unlocked()


def log(msg=""):
    try:
        print(msg, flush=True)
    except UnicodeEncodeError:
        print(str(msg).encode("ascii", "replace").decode("ascii"), flush=True)
    with _ST_LOCK:
        ST["log"] = (ST.get("log") or [])[-299:] + [time.strftime("%H:%M:%S ") + msg]
        _write_status_unlocked()
    try:
        with open(os.path.join(HERE, "sweep.log"), "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass


def stop_requested():
    return os.path.exists(STOP_FLAG)


def _clear_flags():
    for f in (STOP_FLAG, CONT_FLAG):
        try:
            os.remove(f)
        except OSError:
            pass


def wait_continue(prompt):
    """Show a prompt in the dashboard and wait for its Continue button (or Stop)."""
    try:
        os.remove(CONT_FLAG)
    except OSError:
        pass
    status(state="waiting", prompt=prompt)
    log(">>> " + prompt)
    while not os.path.exists(CONT_FLAG):
        if stop_requested():
            status(prompt=None)
            return False
        time.sleep(0.5)
    try:
        os.remove(CONT_FLAG)
    except OSError:
        pass
    status(state="running", prompt=None)
    return True


class Stopped(Exception):
    pass


def _live_dict(v):
    out = {}
    for k, d in (("gpu_temp", 1), ("hotspot", 1), ("mem_junction", 1), ("gpu_power", 0), ("pin_max", 2), ("conn_temp", 1), ("gpu_eff_mhz", 0)):
        if v.get(k) is not None:
            out[k] = round(float(v[k]), d)
    return out


# ---------------------------------------------------------------- one benchmark run
def one_run(cfg, cal, label, run_no):
    log("Run %d/%d at %s" % (run_no, cfg["runs_per_step"], label))
    hwpath = telemetry.find_active_log(wait_s=4.5)
    hw = telemetry.HwLog(hwpath) if hwpath else None
    if hw is None:
        raise RuntimeError("No live HWiNFO log found, so connector safety can't be watched. Make sure GameLogger is on.")
    smi = telemetry.nvsmi() or {}
    want = cfg.get("expect_power_limit_w")
    if want and smi.get("power_limit") is not None and smi["power_limit"] < want - 1:
        raise RuntimeError("GPU power limit is %.0f W, not the %d W set in Clock sweep's settings. "
                           "Stopped so no runs happen at the wrong limit." % (smi["power_limit"], want))
    log("Power limit %s W" % (smi.get("power_limit") if smi.get("power_limit") is not None else "?"))
    start_off = hw.size()
    dog = telemetry.Watchdog(hw, cfg["limits"], on_sample=lambda v: status(live=_live_dict(v)))
    dog.start()
    t0 = time.time()
    run = {"label": label, "run": run_no, "power_limit_w": smi.get("power_limit")}

    def abort():
        if dog.tripped:
            return "SAFETY STOP: " + dog.tripped
        if stop_requested():
            return "Stopped from the dashboard"
        return None

    try:
        why = tdmark.start_run(cal, cfg["threedmark_exe"], log=log, abort=abort)
        if why is None:
            timeout = max(cfg["result_timeout_s"], 2400) if "stress" in str((cal or {}).get("name") or "").lower() else cfg["result_timeout_s"]
            path, why = tdmark.wait_result(t0, timeout, abort=abort)
        if why:
            run.update(failed=True, error=why)
            log("!! " + why)
        else:
            run.update(tdmark.parse_result(path))
            log("Score: %s%s" % (run.get("score"), "  (3DMark marked it FAILED)" if run.get("failed") else ""))
    finally:
        dog.stop()
        dog.join(timeout=5)
        try:
            run.update(hw.summarise(hw.rows_between(start_off)))
        except Exception as e:
            log("(couldn't read HWiNFO rows: %s)" % e)
        tdmark.close()
    if dog.tripped:
        run.update(failed=True, safety_stop=dog.tripped)
    if stop_requested() and run.get("error") == "Stopped from the dashboard":
        run["stopped"] = True
    return run


# ---------------------------------------------------------------- settings snapshot (for the "best scores" board)
def snapshot(cfg, kind, step, extra=None):
    snap = {}
    try:
        c = ab.Cfg(ab.cfg_path())
        sec = "Profile%d" % cfg["work_slot"]
        delta = step.get("value") if kind == "core" else 0
        base_name = "Stock" if cfg["base_profile"] == "stock" else "Profile%d" % cfg["base_profile"]
        snap["Curve"] = "%s %s" % (base_name, ("%+d MHz" % delta) if delta else "as saved")
        if kind == "core" and (extra or {}).get("from_mv"):
            snap["Curve"] += " from %d mV up" % extra["from_mv"]
        snap["VRAM"] = "%+d MHz" % (int(c.get(sec, "MemClkBoost") or 0) // 1000)
        snap["Power"] = "%s%%" % c.get(sec, "PowerLimit")
    except Exception:
        pass
    for dom, name in (("xbar", "XBAR"), ("sys_clock", "SYS")):
        try:
            m = mvolt.current(dom)
            snap[name] = ("%+d MHz" % m["offset_mhz"]) if m["enabled"] else "off"
        except Exception:
            pass
    snap["G-SYNC/V-Sync"] = "off" if os.path.exists(nvdrs.SAVED) else "as normal"
    smi = telemetry.nvsmi() or {}
    if smi.get("power_limit"):
        snap["Power"] = "%s (%d W)" % (snap.get("Power", "?"), smi["power_limit"])
    try:
        import subprocess
        snap["Driver"] = subprocess.run(["nvidia-smi", "--query-gpu=driver_version", "--format=csv,noheader"], capture_output=True,
                                        text=True, timeout=10, creationflags=0x08000000).stdout.strip()
    except Exception:
        pass
    return snap


# ---------------------------------------------------------------- a sweep
def _extend_title(sweep, steps):
    kind = sweep.get("kind")
    existing = sweep.get("steps") or []
    if not existing or not steps:
        return sweep.get("title") or "Clock sweep"
    v0, v1 = existing[0].get("value"), steps[-1].get("value")
    if isinstance(v0, (int, float)) and isinstance(v1, (int, float)):
        v0, v1 = int(v0), int(v1)
        if kind == "core":
            from_mv = int((sweep.get("job") or {}).get("from_mv", 0))
            return "Core curve %+d to %+d MHz%s" % (v0, v1, (" from %d mV" % from_mv) if from_mv else "")
        if kind == "vram":
            return "VRAM offset +%d to +%d MHz" % (v0, v1)
        if kind in ("xbar", "sys"):
            return "%s offset %+d to %+d MHz" % (kind.upper(), v0, v1)
    return "%s → %s" % (sweep.get("title") or kind, steps[-1]["label"])


def run_sweep(cfg, cal, title, kind, steps, apply_step, job=None, benchmark_name=None, extend_id=None):
    os.makedirs(RUNS, exist_ok=True)
    orig_title = None
    planned_title = title
    if extend_id:
        sid = _safe_id(extend_id)
        folder = os.path.join(RUNS, sid)
        spath = os.path.join(folder, "sweep.json")
        if not os.path.isfile(spath):
            raise ValueError("Original sweep not found: %s" % sid)
        with open(spath, encoding="utf-8") as f:
            sweep = json.load(f)
        if sweep.get("kind") != kind:
            raise ValueError("Can only continue a %s sweep with %s steps" % (sweep.get("kind"), kind))
        orig_title = sweep.get("title")
        planned_title = _extend_title(sweep, steps)
        sweep["runs_per_step"] = cfg["runs_per_step"]
        sweep["settings"] = cfg
        title = planned_title
        prev_count = len(sweep["steps"])
        all_labels = [s["label"] for s in sweep["steps"]] + [s["label"] for s in steps]
        backup_tag = "before-extend"
    else:
        sid = time.strftime("%Y%m%d-%H%M%S")
        folder = os.path.join(RUNS, sid)
        os.makedirs(folder)
        sweep = {"id": sid, "title": title, "kind": kind, "started": time.strftime("%Y-%m-%d %H:%M"),
                 "benchmark": benchmark_name or "3DMark", "runs_per_step": cfg["runs_per_step"],
                 "settings": cfg, "job": job or {}, "steps": []}
        prev_count = 0
        all_labels = [s["label"] for s in steps]
        backup_tag = "before-sweep"

    total_steps = prev_count + len(steps)
    total_runs = len(steps) * cfg["runs_per_step"]
    completed_runs = 0
    run_durations = []
    status(state="running", id=sid, title=title, kind=kind, step=prev_count, steps=total_steps, run=0,
           runs=cfg["runs_per_step"], labels=all_labels, started=time.time(), prompt=None,
           eta_s=round(total_runs * 210), cool=None, live=None)

    def save():
        _atomic_json(os.path.join(folder, "sweep.json"), sweep, indent=1)
        status(partial=[{"label": e["label"], "scores": [r.get("score") if not r.get("failed") else None for r in e["runs"]]}
                        for e in sweep["steps"]])

    ab_closed = False
    backup = None
    mvolt_backup = None
    sync_turned_off = False
    rtss_turned_off = False
    stop_reason = None
    best, drops = None, 0
    if extend_id:
        prev_means = [s["mean"] for s in (report.step_stats(e) for e in sweep["steps"]) if s.get("mean") and not s["failed"]]
        if prev_means:
            best = max(prev_means)
    try:
        absafe.plan(cfg, log)                  # what's applied now -> base + what goes back; an empty slot to test in
        sweep["settings"] = cfg
        log("Closing Afterburner once to take a clean backup of your profiles...")
        if not ab.close():
            raise RuntimeError("Afterburner would not close - nothing was changed.")
        ab_closed = True
        _, backup = ab.backup(folder, backup_tag)
        _atomic_json(PENDING, absafe.pending_record(cfg, backup, folder))
        log("Backup saved to the sweep's folder.")
        if kind in ("xbar", "sys"):
            _, mvolt_backup = mvolt.backup(folder)
            _atomic_json(PENDING, absafe.pending_record(cfg, backup, folder, mvolt_backup=mvolt_backup,
                                                        mvolt_profile=mvolt.profile_file()))
            log("mVolt+ settings backed up too.")
        if cfg.get("sync_off_during_sweep"):
            try:
                r = nvdrs.bench_off()
                sync_turned_off = not r.get("already")
                log("V-Sync and G-SYNC: " + ("turned off for the sweep." if sync_turned_off else "already off (benchmark mode was on)."))
            except Exception as e:
                log("!! Couldn't turn off V-Sync/G-SYNC (%s) - scores may be capped." % e)
        if cfg.get("sync_off_during_sweep"):
            # RivaTuner's own frame cap holds 3DMark down too (and makes a crash test gentler): off for the sweep,
            # the old cap saved in rtss_saved.json first and put back at the end (or by GameLogger if this stops)
            try:
                import rtss
                cap = rtss.get_limit() if rtss.available() else None
                if cap:
                    rtss.set_limit(0)
                    rtss_turned_off = True
                    log("RivaTuner's %d fps frame cap: turned off for the sweep." % cap)
            except Exception as e:
                log("!! Couldn't check RivaTuner's frame cap (%s) - scores may be capped." % e)

        for i, step in enumerate(steps):
            if stop_requested():
                raise Stopped()
            status(step=prev_count + i + 1, run=0)
            log("=== Step %d/%d: %s ===" % (prev_count + i + 1, total_steps, step["label"]))
            entry = {"label": step["label"], "value": step.get("value"), "runs": []}
            sweep["steps"].append(entry)
            note = apply_step(step)
            if note:
                entry["note"] = note
            try:
                entry["config"] = snapshot(cfg, kind, step, sweep.get("job"))
            except Exception as e:
                log("(couldn't record a settings snapshot: %s)" % e)
            for r in range(1, cfg["runs_per_step"] + 1):
                iter_t0 = time.time()
                avg_dur = (sum(run_durations) / len(run_durations)) if run_durations else 210
                status(run=r, phase="cooling", eta_s=round((total_runs - completed_runs) * avg_dur))
                log("Cooling down...")

                def _cool_tick(el, ms, tc, s):
                    temp = s.get("temp") if s else None
                    patch = {"cool": {"elapsed": el, "min_s": ms, "target_c": tc, "temp": temp}}
                    if temp is not None:
                        patch["live"] = {"gpu_temp": round(float(temp), 1)}
                    status(**patch)

                telemetry.cool_down(cfg["cooldown_min_s"] if (prev_count or i or r > 1) else 5, cfg["cooldown_target_c"],
                                    cfg["cooldown_max_s"], log, should_stop=stop_requested, on_tick=_cool_tick)
                if stop_requested():
                    raise Stopped()
                status(phase="benchmark", cool=None)
                run = one_run(cfg, cal, step["label"], r)
                if run.get("stopped"):
                    raise Stopped()
                entry["runs"].append(run)
                if extend_id:
                    sweep["title"] = planned_title
                save()
                completed_runs += 1
                run_durations.append(time.time() - iter_t0)
                avg_dur = sum(run_durations) / len(run_durations)
                status(eta_s=round((total_runs - completed_runs) * avg_dur))
                if run.get("failed"):
                    entry["aborted"] = run.get("safety_stop") or run.get("error") or "3DMark reported a failed run"
                    stop_reason = "Step %s failed: %s" % (step["label"], entry["aborted"])
                    break
            if stop_reason:
                break
            s = report.step_stats(entry)
            if s.get("mean"):
                if best is None or s["mean"] > best:
                    best, drops = s["mean"], 0
                elif s["mean"] < best * (1 - cfg["stop_when_drop_pct"] / 100.0):
                    drops += 1
                    log("Score is %.1f%% below the best so far (%d drop(s) in a row)." % ((1 - s["mean"] / best) * 100, drops))
                    if drops >= cfg["stop_after_drops"]:
                        stop_reason = "Score fell for %d steps in a row - past the sweet spot." % drops
                        break
                else:
                    drops = 0
    except Stopped:
        stop_reason = "Stopped from the dashboard."
    except Exception as e:
        stop_reason = "Error: %s" % e
        log(traceback.format_exc())
    finally:
        status(phase="restoring", prompt=None, cool=None)
        tdmark.close()
        sweep["steps"] = [e for e in sweep["steps"] if e["runs"]]
        if extend_id:
            sweep["title"] = planned_title if len(sweep["steps"]) > prev_count else (orig_title or sweep.get("title"))
        sweep["stopped"] = stop_reason or "Finished all steps."
        save()
        log(sweep["stopped"])
        mvolt_ok = True
        if mvolt_backup:
            try:
                mvolt_ok = bool(mvolt.restore(mvolt_backup, log=log))
            except Exception as e:
                mvolt_ok = False
                log("!! Couldn't restore mVolt+ automatically: %s" % e)
        ab_ok = True
        if backup:
            try:
                ab_ok = bool(ab.restore(backup, cfg["restore_profile"], log=log, scratch=cfg.get("work_slot"),
                                        power=cfg.get("ab_power")))
            except Exception as e:
                ab_ok = False
                log("!! Couldn't restore Afterburner automatically: %s - use Restore Afterburner on the Clock sweep tab." % e)
        elif ab_closed:
            try:
                ab.start(cfg["restore_profile"])
            except Exception:
                pass
        if mvolt_ok and ab_ok and os.path.exists(PENDING):
            try:
                os.remove(PENDING)
            except OSError:
                pass
        if sync_turned_off:
            try:
                nvdrs.bench_on()
                log("V-Sync and G-SYNC settings put back.")
            except Exception as e:
                log("!! Couldn't put V-Sync/G-SYNC back (%s) - use the button on the Clock sweep tab." % e)
        if rtss_turned_off:
            try:
                import rtss
                log("RivaTuner's frame cap put back." if rtss.restore() else
                    "!! RivaTuner's frame cap couldn't be put back yet - GameLogger tries again while RivaTuner runs.")
            except Exception as e:
                log("!! Couldn't put RivaTuner's frame cap back (%s) - GameLogger tries again while RivaTuner runs." % e)
        path, verdict = report.write(sweep, folder)
        log("Verdict: " + verdict)
        status(state="finished", phase=None, verdict=verdict, stopped=sweep["stopped"], finished=time.time(),
               cool=None, live=None, eta_s=None)
    return sid


# ---------------------------------------------------------------- jobs from the dashboard
def build_steps(cfg, job):
    kind = job["kind"]
    if kind == "core":
        start, step, n, from_mv = int(job.get("start", 0)), int(job.get("step", 15)), int(job.get("count", 6)), int(job.get("from_mv", 0))
        vals = [start + step * k for k in range(n)]
        if max(abs(v) for v in vals) > cfg["max_core_shift_mhz"]:
            raise ValueError("Goes past the %d MHz safety cap" % cfg["max_core_shift_mhz"])
        title = "Core curve %+d to %+d MHz%s" % (vals[0], vals[-1], (" from %d mV" % from_mv) if from_mv else "")

        def apply_step(s):
            info = ab.apply(cfg["work_slot"], cfg["base_profile"], log=log, curve_delta=s["value"], from_mv=from_mv, power_pct=cfg.get("ab_power"))
            c = info.get("curve") or {}
            return "curve " + ", ".join("%s mV %s MHz" % (k, v) for k, v in c.items() if k in (950, 1000))
        return title, [{"label": "%+d MHz" % v, "value": v} for v in vals], apply_step
    if kind == "vram":
        start, step, n = int(job.get("start", 3000)), int(job.get("step", 250)), int(job.get("count", 5))
        vals = [start + step * k for k in range(n)]
        if max(vals) > cfg["max_vram_offset_mhz"] or min(vals) < 0:
            raise ValueError("VRAM offsets must be 0 to +%d MHz" % cfg["max_vram_offset_mhz"])
        title = "VRAM offset +%d to +%d MHz" % (vals[0], vals[-1])

        def apply_step(s):
            ab.apply(cfg["work_slot"], cfg["base_profile"], log=log, mem_mhz=s["value"], power_pct=cfg.get("ab_power"))
        return title, [{"label": "+%d MHz" % v, "value": v} for v in vals], apply_step
    if kind in ("xbar", "sys"):
        domain = "xbar" if kind == "xbar" else "sys_clock"
        start, step, n = int(job.get("start", 0)), int(job.get("step", 50)), int(job.get("count", 5))
        vals = [start + step * k for k in range(n)]
        if max(abs(v) for v in vals) > cfg["max_xbar_offset_mhz"]:
            raise ValueError("Goes past the %d MHz cap" % cfg["max_xbar_offset_mhz"])
        name = "XBAR" if kind == "xbar" else "SYS"
        title = "%s offset %+d to %+d MHz" % (name, vals[0], vals[-1])

        def apply_step(s):
            mvolt.apply(domain, s["value"], log=log)
            ab.apply(cfg["work_slot"], cfg["base_profile"], log=log, power_pct=cfg.get("ab_power"))   # Afterburner's curve last
        return title, [{"label": "%s %+d" % (name, v), "value": v} for v in vals], apply_step
    if kind == "manual":
        what = (job.get("what") or "XBAR").strip()[:40]
        vals = [str(v).strip()[:20] for v in job.get("values", []) if str(v).strip()]
        if not vals:
            raise ValueError("No values given")
        first = {"done": False}

        def apply_step(s):
            if not first["done"]:
                ab.apply(cfg["work_slot"], cfg["base_profile"], log=log, power_pct=cfg.get("ab_power"))
                first["done"] = True
            if not wait_continue("Set %s to %s now (for example in mVolt+), then press Continue." % (what, s["value"])):
                raise Stopped()
        return "%s: %s" % (what, ", ".join(vals)), [{"label": "%s %s" % (what, v), "value": v} for v in vals], apply_step
    raise ValueError("Unknown sweep kind %r" % kind)


def _apply_winner(cfg, job):
    sid = _safe_id(job.get("sweep_id"))
    folder = os.path.join(RUNS, sid)
    spath = os.path.join(folder, "sweep.json")
    if not os.path.isfile(spath):
        raise ValueError("Sweep not found: %s" % sid)
    with open(spath, encoding="utf-8") as f:
        sweep = json.load(f)
    steps = sweep.get("steps") or []
    idx = int(job.get("step_index", -1))
    if not (0 <= idx < len(steps)):
        raise ValueError("Step not found")
    step = steps[idx]
    skind = sweep.get("kind")
    if skind not in ("core", "vram", "xbar", "sys"):
        raise ValueError("Can't auto-apply a %s step" % skind)
    status(state="running", title="Applying " + step["label"], phase="applying", prompt=None)
    base = (sweep.get("settings") or {}).get("base_profile")        # what the sweep started from
    if base not in (1, 2, 3, 4, 5, "stock"):
        raise ValueError("This sweep is from before the safety changes; run it again to apply a result")
    target = job.get("target_slot")
    if skind in ("core", "vram") and not target:
        raise ValueError("Pick which Afterburner profile slot to save it in")
    try:                                        # what's applied now goes back if Apply fails
        now = absafe.snapshot()
        back = now["slot"] or ("stock" if now["stock"] else None)
    except Exception:
        back = None
    log("Applying %s from sweep %s%s..." % (step["label"], sid, (" to Profile %s" % target) if target else ""))
    if not ab.close():
        raise RuntimeError("Afterburner would not close")
    ab_bak = None
    mv_bak = None
    try:
        _, ab_bak = ab.backup(folder, "before-apply")
        if skind == "core":
            from_mv = int((sweep.get("job") or {}).get("from_mv", 0))
            absafe.save_result(target, base, curve_delta=step["value"], from_mv=from_mv,
                               overwrite=bool(job.get("overwrite")), log=log)
        elif skind == "vram":
            absafe.save_result(target, base, mem_mhz=step["value"], overwrite=bool(job.get("overwrite")), log=log)
        else:
            mv_bak = os.path.join(folder, "mvolt-before-apply.json")
            shutil.copy2(mvolt.profile_file(), mv_bak)
            mvolt.apply("xbar" if skind == "xbar" else "sys_clock", step["value"], log=log)
            ab.close()
            ab.start(back if back else None)
    except Exception:
        if mv_bak and os.path.exists(mv_bak):
            try:
                mvolt.restore(mv_bak, log=log)
            except Exception:
                pass
        if ab_bak and os.path.exists(ab_bak):
            try:
                ab.close()
                shutil.copy2(ab_bak, ab.cfg_path())
                ab.start(back if isinstance(back, int) else None)
            except Exception:
                pass
        else:
            try:
                ab.start(back if isinstance(back, int) else None)
            except Exception:
                pass
        raise
    sweep["applied"] = {"step": idx, "label": step["label"], "when": time.strftime("%Y-%m-%d %H:%M")}
    _atomic_json(spath, sweep, indent=1)
    report.write(sweep, folder)
    log("Applied %s." % step["label"])
    status(state="finished", phase=None, verdict="Applied %s." % step["label"], finished=time.time(), live=None, cool=None, eta_s=None)


def run_job(job_file):
    with open(job_file, encoding="utf-8") as f:
        job = json.load(f)
    _clear_flags()
    with _ST_LOCK:
        ST.clear()
        ST.update(state="starting", log=[], pid=os.getpid(), kind=job.get("kind"), started=time.time())
        _write_status_unlocked()
    cfg = load_settings()
    if "sync_off" in job:
        cfg["sync_off_during_sweep"] = bool(job["sync_off"])
    if job.get("runs_per_step"):
        cfg["runs_per_step"] = max(1, min(10, int(job["runs_per_step"])))
    try:
        if job["kind"] == "calibrate":
            cal_name = (job.get("cal_name") or "Steel Nomad").strip()[:40] or "Steel Nomad"
            status(state="running", title="Calibrating 3DMark (%s)" % cal_name)
            cal = tdmark.calibrate(cfg["threedmark_exe"], cfg["launch_settle_s"], log=log, ask=lambda q: "",
                                   should_stop=stop_requested, prompt=lambda t: status(prompt=t), name=cal_name)
            tdmark.close()
            status(state="finished", prompt=None,
                   verdict=("Saved '%s' (%d clicks)." % (cal_name, len(cal["steps"]))) if cal else "Calibration not saved.")
            return
        if job["kind"] == "restore":
            restore_pending(cfg)
            status(state="finished", verdict="Afterburner restored.")
            return
        if job["kind"] == "restore_backup":         # "Put my Afterburner profiles back"
            status(state="running", title="Putting your Afterburner profiles back")
            ab.restore_all(job.get("name") or None, log=log)
            status(state="finished", verdict="Your Afterburner profiles are back as they were in that backup.")
            return
        if job["kind"] == "apply":
            _apply_winner(cfg, job)
            return
        if job["kind"] == "stability":
            stability.run(cfg, job, sys.modules[__name__])
            return
        if job["kind"] == "teach":
            stability.teach(cfg, job, sys.modules[__name__])
            return
        if job["kind"] == "dryrun":
            stability.dry_run(cfg, job, sys.modules[__name__])
            return
        if job["kind"] == "stab_apply":
            stability.apply_found(cfg, job, sys.modules[__name__])
            return
        cal_name = job.get("cal_name")
        cal = tdmark.load_calibration(cal_name)
        if not cal:
            raise ValueError("Calibrate 3DMark first.")
        bench_name = cal_name or tdmark.load_calibrations().get("default") or "3DMark"
        title, steps, apply_step = build_steps(cfg, job)
        log("Plan: %s - %s, %d run(s) each." % (title, ", ".join(s["label"] for s in steps), cfg["runs_per_step"]))
        run_sweep(cfg, cal, title, job["kind"], steps, apply_step, job, benchmark_name=bench_name, extend_id=job.get("extend_id"))
    except Exception as e:
        log("!! %s" % e)
        log(traceback.format_exc())
        patch = {"state": "failed", "prompt": None, "verdict": str(e)}
        if job.get("kind") in ("stability", "teach", "dryrun", "stab_apply"):
            patch["notify"] = {"id": time.time(), "title": "Stability test could not start", "msg": str(e)[:250], "level": "failed"}
        status(**patch)
    finally:
        _clear_flags()


# ---------------------------------------------------------------- self-test / restore
def selftest(cfg):
    ok = True
    try:
        p = ab.cfg_path()
        c = ab.Cfg(p)
        print("Afterburner profiles: %s" % p)
        for prof in ab.saved_slots(c):
            h = c.get("Profile%d" % prof, "VFCurve")
            if h:
                cv = ab.Curve(h)
                assert cv.to_hex() == h.strip().upper(), "curve round-trip mismatch"
                print("  Profile%d curve: %d points, round-trip OK; %s" % (prof, cv.count, cv.summary()))
    except Exception as e:
        ok = False
        print("Afterburner check FAILED: %s" % e)
    print("3DMark exe: %s" % ("found" if os.path.exists(cfg["threedmark_exe"]) else "MISSING"))
    print("3DMark calibration: %s" % ("saved" if tdmark.load_calibration() else "not done yet"))
    last = tdmark.newest_result_since(0)
    if last:
        print("Latest 3DMark result: %s" % tdmark.parse_result(last))
    hwp = telemetry.find_active_log()
    print("Live HWiNFO log: %s" % hwp)
    if hwp:
        hw = telemetry.HwLog(hwp)
        rows = hw.rows_between(max(0, hw.size() - 40000))
        if rows:
            print("  latest: %s" % {k: v for k, v in hw.values(rows[-1]).items() if v is not None})
    else:
        ok = False
    print("nvidia-smi: %s" % telemetry.nvsmi())
    print("SELFTEST %s" % ("PASSED" if ok else "found problems"))


def restore_pending(cfg):
    if not os.path.exists(PENDING):
        log("Nothing to restore.")
        return
    with open(PENDING, encoding="utf-8") as f:
        p = json.load(f)
    mv_ok = True
    if p.get("mvolt_backup") and os.path.exists(p["mvolt_backup"]):
        mv_ok = bool(mvolt.restore(p["mvolt_backup"], log=log))
    ab_ok = bool(absafe.restore_from_record(p, log=log))
    if not (mv_ok and ab_ok):
        raise RuntimeError("Restore incomplete (Afterburner or mVolt+ did not close/restart) - keeping pending_restore.json.")
    os.remove(PENDING)


def boot_restore():
    """Run by the 'GameLogger Boot Guard' task at Windows start-up, before anyone signs in (so before Afterburner or
    mVolt+ start and apply anything). If a test was cut short by a crash or power cut, the user's own profile files go
    back in place, so their PC can't come up on a test setting. Only copies files; the full restore (re-applying
    what was applied before) still runs when GameLogger starts after sign-in."""
    if not os.path.exists(PENDING):
        return 0
    try:
        with open(PENDING, encoding="utf-8") as f:
            p = json.load(f)
    except Exception:
        return 1
    done = []
    for src, dst in ((p.get("backup"), p.get("cfg")), (p.get("mvolt_backup"), p.get("mvolt_profile"))):
        if src and dst and os.path.isfile(src) and os.path.isdir(os.path.dirname(dst)):
            try:
                shutil.copy2(src, dst)
                done.append(dst)
            except OSError:
                pass
    p["boot_restored"] = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "files": done}
    _atomic_json(PENDING, p)
    return 0


if __name__ == "__main__":
    cmd = sys.argv[1].lower() if len(sys.argv) > 1 else ""
    if cmd == "job":
        run_job(sys.argv[2])
    elif cmd == "selftest":
        selftest(load_settings())
    elif cmd == "restore":
        restore_pending(load_settings())
    elif cmd == "boot-restore":
        sys.exit(boot_restore())
    else:
        print(__doc__)
