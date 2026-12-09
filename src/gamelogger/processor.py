"""Turn a finished session folder into stored results.

Folder contents: session.json (metadata), hwinfo.csv (sensor slice), presentmon.csv (raw frames).
After processing: frames.npz (compact per-frame data, ~10x smaller than the CSV), hwinfo.csv.gz,
timeseries.json (chart data) and a row in the database."""
import gzip
import json
import logging
import os
import shutil
import threading
import time
import uuid
import warnings

import numpy as np

from . import (config, context, events, fingerprint, frames, gameplay, gamesettings, hdr, insights, kernel, parse_hwinfo,
               parse_presentmon, paths, power, sensors, stats, store, trash)

log = logging.getLogger("gamelogger.processor")
warnings.filterwarnings("ignore", category=RuntimeWarning)
ANALYSIS_VERSION = 13           # 13: PC latency averages; settings changes sorted into graphics / look-only / ignored
                                # 12: pause/map screens left out; sensor numbers skip the same non-gameplay stretches
                                # 11: FG 3x/4x block detection, REDEngineErrorReporter watchdog, real voltage steps, HDR mode strings
GTS_PER_GEN = {1: 2.5, 2: 5.0, 3: 8.0, 4: 16.0, 5: 32.0, 6: 64.0}


def _gen_from_gts(gts):
    """PCIe generation from a link speed in GT/s (HWiNFO reports the speed, not the generation)."""
    if not gts or gts <= 0:
        return None
    return float(min(GTS_PER_GEN, key=lambda g: abs(GTS_PER_GEN[g] - gts)))


def _replace(tmp, dst):
    """os.replace that rides out a reader holding the file for a moment (Windows refuses to replace an open file)."""
    for _ in range(40):
        try:
            os.replace(tmp, dst)
            return
        except PermissionError:
            time.sleep(0.05)
    os.replace(tmp, dst)


def load_meta(folder):
    with open(os.path.join(folder, "session.json"), encoding="utf-8") as f:
        return json.load(f)


def save_meta(folder, meta):
    tmp = os.path.join(folder, f"session.{uuid.uuid4().hex[:8]}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dict(meta), f, indent=2)       # a copy: another thread adding a key mid-write would abort the save
    _replace(tmp, os.path.join(folder, "session.json"))


def _find(folder, base):
    for name in (base, base + ".gz"):
        p = os.path.join(folder, name)
        if os.path.exists(p):
            return p
    return None


def _gunzip_tmp(p):
    if not p.endswith(".gz"):
        return p, False
    tmp = f"{p[:-3]}.{uuid.uuid4().hex[:8]}.tmp"
    with gzip.open(p, "rb") as src, open(tmp, "wb") as dst:
        shutil.copyfileobj(src, dst)
    return tmp, True


def _compress(p):
    if p and os.path.exists(p) and not p.endswith(".gz"):
        with open(p, "rb") as src, gzip.open(p + ".gz", "wb", compresslevel=6) as dst:
            shutil.copyfileobj(src, dst)
        os.remove(p)


def load_frames(folder, meta):
    """Per-frame data with t = seconds since session start. Converts presentmon.csv to frames.npz once."""
    npz = os.path.join(folder, "frames.npz")
    csv_path = _find(folder, "presentmon.csv")
    if os.path.exists(npz):
        try:
            return frames.load_npz(npz)
        except Exception as e:
            if not csv_path:
                raise
            log.warning("frames.npz in %s can't be read (%s): rebuilding it from PresentMon's log", folder, e)
    if not csv_path:
        return None
    tmp, is_tmp = _gunzip_tmp(csv_path)
    try:
        pm = parse_presentmon.parse(tmp, meta.get("pids"), meta.get("exe_names"))
    finally:
        if is_tmp:
            os.remove(tmp)
    if not pm:
        return None
    offset = (meta.get("pm_started_at") or meta["start_ts"]) - meta["start_ts"]
    pm = frames.normalize_time(pm, offset)
    if len(pm["t"]) > 1 and np.any(np.diff(pm["t"]) < 0):
        order = np.argsort(pm["t"], kind="stable")
        pm = {k: (v[order] if isinstance(v, np.ndarray) and len(v) == len(order) else v) for k, v in pm.items()}
    frames.save_npz(npz, pm)
    return pm


def _sensor_window(times, series, t0, t1, keys=("gpu_eff_clock", "gpu_clock", "gpu_power", "gpu_temp", "gpu_mem_temp",
                                                  "gpu_voltage", "cpu_temp", "cpu_power", "gpu_load", "cpu_usage")):
    sel = (times >= t0) & (times <= t1)
    out = {}
    if sel.sum() < 2:
        return out
    for k in keys:
        if k in series:
            v = series[k][sel]
            v = v[np.isfinite(v)]
            if v.size:
                out[k] = {"avg": float(v.mean()), "max": float(v.max())}
    return out


def _changes(prev, ctx, profile, fp, sens=None):
    if not prev:
        return []
    pc = prev.get("context") or {}
    out = []

    def add(what, a, b, unit=""):
        if a is not None and b is not None and a != b and a != "" and b != "":
            out.append({"what": what, "from": f"{a}{unit}", "to": f"{b}{unit}"})

    add(context.driver_label(ctx), pc.get("driver"), ctx.get("driver"))
    add("Game version", pc.get("game_exe_version"), ctx.get("game_exe_version"))
    pd, cd = pc.get("upscaler_dlls") or {}, ctx.get("upscaler_dlls") or {}
    for k in sorted(set(pd) | set(cd)):
        add(k, pd.get(k, "not present"), cd.get(k, "not present"))
    add("GPU power limit", pc.get("power_limit_w"), ctx.get("power_limit_w"), " W")
    add("Overclock profile", prev.get("profile"), profile)
    pm_, cm_ = set(pc.get("mods_detected") or []), set(ctx.get("mods_detected") or [])
    if pm_ != cm_ and (pm_ or cm_):
        add("Mods spotted", ", ".join(sorted(pm_)) or "none", ", ".join(sorted(cm_)) or "none")
    if pc.get("rebar") is not None and ctx.get("rebar") is not None:
        add("Resizable BAR", "on" if pc["rebar"] else "off", "on" if ctx["rebar"] else "off")
    pfp = ((prev.get("summary") or {}).get("fingerprint")) or {}
    if fp and pfp and prev.get("profile") == profile:
        p_lim = ((((prev.get("summary") or {}).get("sensors") or {}).get("metrics") or {}).get("lim_power") or {}).get("pct") or 0
        c_lim = (((sens or {}).get("metrics") or {}).get("lim_power") or {}).get("pct") or 0
        power_limited = max(p_lim, c_lim) >= 50
        for k, (label, unit, tol) in fingerprint.FEATURES.items():
            if k in fp and k in pfp and abs(fp[k] - pfp[k]) > tol * 1.5 and k != "power_limit":
                if power_limited and k in ("v_max", "clk_at_vmax"):
                    continue
                d = 3 if unit == "V" else 0
                add(label, f"{pfp[k]:.{d}f}", f"{fp[k]:.{d}f}", f" {unit}")
    return out


def _drop_stretches(hw, start, excl):
    """HWiNFO samples outside the stretches that weren't gameplay (gameplay.find_exclusions), by the frame numbers'
    own rule: all of them if a quarter of the samples is left, otherwise only the ones you excluded by hand.
    -> (HwLog, seconds dropped)"""
    if not excl or len(hw.times) < 3:
        return hw, 0.0
    rel = hw.times - start

    def keep_for(items):
        k = np.ones(len(rel), dtype=bool)
        for e in items:
            try:
                a, b = float(e["t0"]), float(e["t1"])
            except (KeyError, TypeError, ValueError):
                continue
            if b > a:
                k &= ~((rel >= a) & (rel <= b))
        return k

    keep = keep_for(excl)
    if keep.sum() < max(3, 0.25 * len(rel)):
        keep = keep_for([e for e in excl if e.get("why") == "manual"])
        if keep.sum() < 3:
            return hw, 0.0
    if keep.all():
        return hw, 0.0
    cols = [parse_hwinfo.Column(c.label, c.group, c.name, c.unit, c.values[keep]) for c in hw.columns]
    dropped = float((~keep).sum()) * float(hw.sample_interval_s or 0)
    return parse_hwinfo.HwLog(hw.times[keep], cols, hw.sample_interval_s), round(dropped, 1)


def _records(prev_rows, res):
    if not res or len(prev_rows) < 3:
        return []
    out = []
    for key, label in (("avg_fps", "average FPS"), ("p1_low_fps", "1% low"), ("score", "smoothness score")):
        vals = [((s.get("summary") or {}).get("frames") or {}).get(key) for s in prev_rows]
        vals = [v for v in vals if v is not None]
        if vals and res.get(key) is not None and res[key] > max(vals) * 1.005:
            out.append({"key": key, "label": label, "value": res[key], "previous": max(vals)})
    return out


def _crash_type(crash):
    if not crash:
        return None
    return "mod_crash" if crash.get("counts") is False else crash["type"]


# Crash handlers that many games start alongside themselves and keep running all session (Gears of War: E-Day starts
# crashpad_handler.exe with the game; Cyberpunk 2077 starts REDEngineErrorReporter.exe): only one that appears well
# after the start counts as a crash.
WATCHDOGS = ["*crashpad_handler*", "*sentry*", "*crash_handler*", "*crashhandler*", "*redengineerrorreporter*"]
WATCHDOG_GRACE_S = 90


def crash_reporter(meta):
    """The crash reporter the watcher saw, unless it was a crash handler that simply runs alongside the game
    (sessions recorded before v2.4 flagged crashpad_handler.exe the moment a game like Gears of War: E-Day started)."""
    name = meta.get("crash_reporter")
    if not name:
        return None
    import fnmatch
    if any(fnmatch.fnmatch(name.lower(), x) for x in WATCHDOGS) and (meta.get("crash_reporter_at") or 0) < WATCHDOG_GRACE_S:
        return None
    return name


def _short_but_crashed(meta, start, end):
    """A too-short session is still kept if the game crashed, the driver reset or the PC went down:
    a crash in the first minute is exactly what an unstable overclock looks like."""
    if crash_reporter(meta) or meta.get("interrupted"):
        return True
    ev = meta.get("events")
    if ev is None:
        try:
            ev = events.query(start - 5, end + 90, meta.get("exe_names") or [meta.get("exe", "")])
            meta["events"] = ev
        except Exception as e:
            log.warning("event log query failed: %s", e)
            return False
    return bool(ev.get("crash") or ev.get("driver_resets"))


def _crash_vf(ev, meta, start, pm, hw_times, hw_series):
    """The GPU's voltage, clock and power in the last busy sample before a crash or driver reset during play (not
    one at exit, and not one Windows blamed on a mod): the point on the V/F curve to look at."""
    c = ev.get("crash") or {}
    if not c or c.get("on_exit") or c.get("counts") is False or hw_series is None or hw_times is None:
        return None
    if c["type"] not in ("game_crash", "game_hang", "gpu_driver_reset", "system_crash", "crash_reporter"):
        return None
    kind = "game_crash" if c["type"] in ("game_crash", "game_hang") else c["type"]
    ct = None
    want = ("gpu_driver_reset",) if c["type"] == "gpu_driver_reset" else ("game_crash", "game_hang")
    for e in ev.get("events") or []:
        if e.get("kind") in want and events.event_ts(e):
            ct = events.event_ts(e) - start
            break
    if ct is None and c["type"] == "crash_reporter" and meta.get("crash_reporter_at") is not None:
        ct = float(meta["crash_reporter_at"])
    if pm is not None and len(pm.get("t", [])):
        last = float(pm["t"][-1])
        ct = last if ct is None else min(ct, last + 1.0)   # the last frame shown is when play stopped
    if ct is None:
        ct = (meta.get("end_ts") or start) - start
    v, clk = hw_series.get("gpu_voltage"), hw_series.get("gpu_clock")
    if clk is None:
        clk = hw_series.get("gpu_eff_clock")
    if v is None or clk is None:
        return None
    pw, ld = hw_series.get("gpu_power"), hw_series.get("gpu_load")
    t = np.asarray(hw_times, dtype=float)
    win = np.nonzero((t <= ct + 0.5) & (t >= ct - 20))[0]
    ok = [i for i in win if np.isfinite(v[i]) and np.isfinite(clk[i]) and v[i] > 0.5 and clk[i] > 300
          and (ld is None or not np.isfinite(ld[i]) or ld[i] >= 40)]
    if not ok:
        return None
    i = ok[-1]
    hi = max(ok, key=lambda j: (v[j], clk[j]))
    r = lambda a, j, d=0: None if a is None or not np.isfinite(a[j]) else round(float(a[j]), d)   # noqa: E731
    return {"kind": kind, "t": round(float(ct), 1), "v": r(v, i, 3), "clk": r(clk, i), "w": r(pw, i),
            "load": r(ld, i), "peak_v": r(v, hi, 3), "peak_clk": r(clk, hi), "secs_before": round(float(ct - t[i]), 1),
            "blame": c.get("blame"), "module": c.get("module")}


def process(folder, cfg, requery_events=False):
    meta = load_meta(folder)
    sid = meta["id"]
    if trash.is_trashed(sid):                     # deleted from the dashboard: never brought back by re-analysing
        return None
    trash.mark_busy(sid, True)                    # so it can't be moved to Recently deleted half-way through
    try:
        return _process(folder, cfg, meta, sid, requery_events)
    finally:
        trash.mark_busy(sid, False)


def _process(folder, cfg, meta, sid, requery_events=False):
    start, end = meta["start_ts"], meta.get("end_ts") or meta.get("last_seen") or meta["start_ts"]
    duration = end - start
    fresh = meta.get("status") != "processed"      # re-analysing a kept session must never delete it
    if not fresh and meta.get("raw_purged"):
        # its frame and sensor detail was removed after the retention period: re-analysing would replace the saved
        # numbers and charts with nothing, so the session is kept exactly as it is
        return None
    if fresh and duration < cfg.get("min_session_minutes", 2) * 60 and not _short_but_crashed(meta, start, end):
        log.info("session %s too short (%.0fs) - discarded", sid, duration)
        shutil.rmtree(folder, ignore_errors=True)
        store.delete_session(sid)
        return None

    ctx = meta.get("context") or {}
    summary = {"frames": None, "sensors": None, "events": None, "notes": []}
    ts_out = {"t0": start, "duration": duration}
    hw_times, hw_series, win_series = None, None, None
    # the part of the session that counts: the first and last minute and a half (menus, loading, quitting) is left out
    w0, w1 = frames.analysis_window(duration, cfg)
    summary["window"] = {"t0": round(w0, 1), "t1": round(w1, 1), "duration": round(duration, 1)}

    # ---- frames first, for what isn't gameplay: those stretches are left out of the sensor numbers too, so power,
    #      clocks and temperatures describe the same play the frame numbers do
    pm, pm_error, excl = None, None, []
    try:
        pm = load_frames(folder, meta)
    except Exception as e:
        log.exception("PresentMon parse failed")
        pm_error = e
    if pm is not None:
        try:
            excl = gameplay.find_exclusions(pm, meta, (w0, w1), cfg)
        except Exception:
            log.exception("finding non-gameplay stretches failed")
            excl = []
    elif meta.get("manual_exclusions"):
        excl = gameplay.find_exclusions({}, meta, (w0, w1), cfg)

    # ---- sensors
    hw_path = _find(folder, "hwinfo.csv")
    if hw_path:
        tmp, is_tmp = _gunzip_tmp(hw_path)
        try:
            hw = parse_hwinfo.parse(tmp, start, end)
            if len(hw.times) >= 3:
                whole, hw_series = sensors.summarise(hw, cfg)      # whole session: charts and benchmark runs
                hw_win = hw.window(start + w0, start + w1)
                if len(hw_win.times) < 3:
                    hw_win = hw
                hw_win, dropped = _drop_stretches(hw_win, start, excl)
                if dropped:
                    summary["sensor_excluded_s"] = dropped
                sens, win_series = sensors.summarise(hw_win, cfg)  # counted part: the numbers
                sensors.whole_session_peaks(sens, whole)           # ...except connector peaks, which count everywhere
                hw_times = hw.times - start
                ts_out["vf"] = sens.pop("vf", None)
                summary["sensors"] = sens
                try:                                                # whole-PC power: the measured parts
                    summary["power"] = power.measure(hw_win, win_series)
                    pa = power.measure(hw, hw_series)
                    summary["power_all"] = {k: pa.get(k) for k in ("gpu_w", "cpu_w", "ram_w")}
                except Exception:
                    log.exception("power measurement failed")
                ts_out["sensors"] = sensors.timeseries(hw, hw_series, start)
                link = (sens["metrics"].get("gpu_pcie_speed") or {}).get("load_avg")
                if _gen_from_gts(link):
                    ctx["pcie_gen_now"] = _gen_from_gts(link)       # measured while the GPU was busy
                    ctx["pcie_under_load"] = True
            else:
                summary["notes"].append("HWiNFO log had no samples inside this session")
        except Exception as e:
            log.exception("HWiNFO parse failed")
            summary["notes"].append(f"HWiNFO log could not be read: {e}")
        finally:
            if is_tmp:
                os.remove(tmp)
    elif not meta.get("raw_purged"):
        summary["notes"].append(meta.get("hwinfo_error") or "No HWiNFO data for this session")

    # ---- driver time per CPU core (kernel.py), for the stutter check and its own chart
    kd = None
    try:
        kd = kernel.load(folder)
        if kd:
            summary["kernel"] = kernel.analyse(kd, w0, w1)
            ts_out["kernel"] = kernel.timeseries(kd)
    except Exception:
        log.exception("driver time analysis failed")

    # ---- real Windows HDR brightness (hdr.py), over the counted gameplay stretches
    try:
        hd = hdr.load(folder)
        if hd:
            hres = hdr.analyse(hd, w0, w1, excl, meta.get("display"), cfg)
            if hres:
                summary["hdr"] = hres
            hts = hdr.timeseries(hd)
            if hts:
                ts_out["hdr"] = hts
    except Exception:
        log.exception("HDR analysis failed")

    # ---- frames
    if pm_error is not None:
        summary["notes"].append(f"Frame data could not be read: {pm_error}")
    if pm is not None:
        # gameplay only: alt-tab, cutscenes, uncapped menus and pause screens inside the window (found above)
        hwd = None
        if hw_series is not None:                     # disk reads and VRAM for the stutter-cause check
            hwd = {"t": hw_times, "disk_read": hw_series.get("disk_read"), "gpu_vram": hw_series.get("gpu_vram")}
        if kd:                                        # and driver bursts
            hwd = hwd or {"t": None}
            hwd["kernel"] = {"t": kd["t"], "core": kd["core"], "thr": kernel.threshold(kd["core"])}
        res, fseries = frames.analyse(pm, cfg, window=(w0, w1), samples=hw_times,   # samples: HWiNFO's polls
                                      exclude=excl, hw=hwd)
        if res:
            res["process"] = pm.get("meta", {}).get("application", "")
            gaps = pm["ft"][np.isfinite(pm["ft"]) & (pm["ft"] >= 60000)]
            res["idle_gap_s"] = round(float(gaps.sum() / 1000.0), 1)
            summary["frames"] = res
            ts_out["frames"] = fseries
            summary["presentmon_meta"] = {"other_processes": pm.get("meta", {}).get("other_processes", [])}
        else:
            summary["notes"].append("PresentMon captured too few frames from the game")
    elif not meta.get("raw_purged"):
        summary["notes"].append(meta.get("presentmon_error") or "No frame data for this session")

    # ---- the monitor, other programs, alt-tab (captured by the watcher)
    if meta.get("display"):
        summary["display"] = meta["display"]
    if meta.get("hogs"):
        summary["hogs"] = meta["hogs"]
    if meta.get("conn_alerts"):                 # the connector guard went off while you played
        summary["conn_alerts"] = meta["conn_alerts"]
    if meta.get("alerts"):                      # WHEA errors and your own sensor limits
        summary["alerts"] = meta["alerts"]

    # ---- benchmark runs marked with the hotkey (or saved from a dragged stretch on the session page)
    segs = []
    for i, seg in enumerate(meta.get("segments") or []):
        s0 = seg["start"] - start
        s1 = (seg.get("end") or end) - start
        item = {"index": i, "name": seg.get("name") or f"Run {i + 1}", "t0": round(s0, 1), "t1": round(s1, 1),
                "length_s": round(s1 - s0, 1), "manual": bool(seg.get("manual"))}
        if pm is not None:
            r = frames.range_stats(pm, s0, s1, cfg)
            if r:
                item["frames"] = {k: r.get(k) for k in ("avg_fps", "p1_low_fps", "p01_low_fps", "hitches_per_min",
                                                         "big_hitches", "score", "grade", "smooth_pct", "gpu_bound_pct",
                                                         "limiter", "frames", "active_s")}
        if hw_series is not None:
            item["sensors"] = _sensor_window(hw_times, hw_series, s0, s1)
        segs.append(item)
    summary["segments"] = segs
    if meta.get("manual_exclusions"):
        summary["manual_exclusions"] = list(meta["manual_exclusions"])

    # ---- crashes / WHEA (queried once, then cached in session.json)
    ev = meta.get("events")
    if ev is None or requery_events:
        names = meta.get("exe_names") or [meta.get("exe", "")]
        try:
            ev = events.query(start - 5, end + 90, names)
            if meta.get("interrupted") and not ev.get("crash"):
                later = events.query(end, min(time.time(), end + 3600), names)   # Kernel-Power 41 is logged on next boot
                if (later.get("crash") or {}).get("type") == "system_crash":
                    ev["crash"] = later["crash"]
                    ev["events"] += [e for e in later["events"] if e.get("kind") == "system_crash"]
        except Exception as e:
            log.warning("event log query failed: %s", e)
            ev = {"events": [], "crash": None, "whea": 0, "driver_resets": 0}
        meta["events"] = ev
    if (ev.get("crash") or {}).get("type") == "crash_reporter" and not crash_reporter(meta):
        ev["crash"] = None                      # an earlier analysis took a standby crash handler for a crash
    if not ev.get("crash") and crash_reporter(meta):
        ev["crash"] = {"type": "crash_reporter", "detail": f"{crash_reporter(meta)} was launched by the game"}
    ev["interrupted"] = bool(meta.get("interrupted"))
    if ev.get("crash"):
        ev["crash"] = events.classify(ev["crash"], ctx.get("mods_detected"))
        ct = next((events.event_ts(e) for e in ev.get("events") or []
                   if e.get("kind") in ("game_crash", "game_hang") and events.event_ts(e)), None)
        if ct and pm is not None and len(pm.get("t", [])):
            gap = ct - (start + float(pm["t"][-1]))
            ev["crash"]["after_last_frame_s"] = round(gap, 2)
            ev["crash"]["on_exit"] = bool(gap >= 1.0)
    summary["events"] = ev
    try:                                        # where on the V/F curve the GPU was when it went down
        cv = _crash_vf(ev, meta, start, pm, hw_times, hw_series)
        if cv:
            summary["crash_vf"] = cv
    except Exception:
        log.exception("crash V/F point failed")

    # ---- which overclock profile was this really?
    fp = None
    if win_series is not None:
        fp = fingerprint.extract(win_series, (summary["sensors"] or {}).get("metrics"), ctx, cfg)
    summary["fingerprint"] = fp
    existing = store.get_session(sid) or {}
    if (existing.get("summary") or {}).get("crash_ignored"):
        summary["crash_ignored"] = True
    if (existing.get("summary") or {}).get("warmup_counted"):
        summary["warmup_counted"] = True
    rows = store.all_sessions()
    profile = meta.get("profile") or "Default"
    source = "active"
    if meta.get("afterburner"):
        summary["afterburner"] = meta["afterburner"]
    if existing.get("profile_source") == "manual":
        profile, source = existing["profile"], "manual"
    elif meta.get("profile_source") == "afterburner":
        source = "afterburner"                  # read from MSI Afterburner while playing: no guessing needed
    elif cfg.get("auto_correct_profile", True) and fp:
        dec = fingerprint.classify(fp, profile, fingerprint.signatures(rows, exclude_id=sid))
        if dec["decision"] == "retag":
            summary["profile_auto"] = {"from": profile, "to": dec["to"], "why": fingerprint.describe(fp)}
            profile, source = dec["to"], "auto"
        elif dec["decision"] == "mismatch":
            summary["profile_mismatch"] = {"profile": profile, "why": fingerprint.describe(fp)}

    # ---- compared with earlier sessions of this game
    earlier = [s for s in rows if s["game_key"] == meta["game_key"] and s["id"] != sid and s["start_ts"] < start]
    prev = earlier[-1] if earlier else None
    summary["changes"] = _changes(prev, ctx, profile, fp, summary.get("sensors"))
    # the game's own graphics settings, compared with the last session that had them
    cur_set = gamesettings.load(folder)
    try:                                        # resolution, upscaler, frame generation, HDR, monitor
        summary["setup"] = gamesettings.setup(cur_set, summary["frames"], meta.get("display"))
    except Exception:
        log.exception("setup labels failed")
    start_set = gamesettings.load_start(folder)
    if start_set and cur_set:                   # settings changed while you played: the session is a mix of both
        mid = gamesettings.graphics_only(gamesettings.diff(start_set, cur_set))   # only graphics changes split a session
        if mid:
            summary["settings_mid"] = mid[:20]
    if cur_set:
        summary["settings_files"] = [f["name"] for f in cur_set.get("files", [])]
        for p in reversed(earlier):
            prev_set = gamesettings.load(str(paths.DATA / p["folder"])) if p.get("folder") else None
            if prev_set:
                # graphics changes plus brightness-type ones (listed, never compared); accessibility, input, audio,
                # gameplay and the like are dropped here so they never show up as a 'settings change'
                ch = [c for c in gamesettings.diff(prev_set, cur_set) if c["cat"] in ("graphics", "display")]
                summary["settings_changes"] = ch
                summary["settings_vs"] = p["id"]
                gch = [c for c in ch if c["cat"] == "graphics"]
                if gch:
                    c0 = gch[0]
                    summary["changes"].append({"what": "Graphics settings", "from": f"{c0['name']} {c0['from_txt']}",
                                               "to": f"{c0['to_txt']}" + (f" (and {len(gch) - 1} more)" if len(gch) > 1 else "")})
                break
    # first session after a driver or game update: shader caches are rebuilt, so it doesn't count towards averages
    whats = {c["what"]: c for c in summary["changes"]}
    drv = next((whats[k] for k in context.DRIVER_LABELS if k in whats), None)
    if drv or "Game version" in whats:
        c = drv or whats["Game version"]
        summary["warmup"] = {"what": c["what"], "from": c["from"], "to": c["to"]}
    if prev and summary["frames"]:
        pf = (prev.get("summary") or {}).get("frames") or {}

        def pct(a, b):
            return (a / b - 1) * 100 if a is not None and b else None
        summary["vs_prev"] = {"id": prev["id"], "start_ts": prev["start_ts"], "profile": prev.get("profile"),
                              "avg_fps": pct(summary["frames"].get("avg_fps"), pf.get("avg_fps")),
                              "p1_low_fps": pct(summary["frames"].get("p1_low_fps"), pf.get("p1_low_fps")),
                              "score": (summary["frames"].get("score") or 0) - (pf.get("score") or 0) if pf.get("score") is not None else None}
    stats.MIN_PERF_S = float(cfg.get("min_perf_s", 180) or 0)
    too_short = stats.short({"summary": summary})          # a minute of gameplay can't set a fair record
    summary["records"] = [] if summary.get("warmup") or too_short else _records(
        stats.perf([s for s in earlier if stats.counted(s)]), summary["frames"])

    base = stats.baseline(meta["game_key"], exclude_id=sid, before_ts=start, setup_key=(summary.get("setup") or {}).get("key"))
    pbase = stats.baseline(meta["game_key"], exclude_id=sid, before_ts=start, profile=profile)
    ins = insights.build(summary, base, pbase, ctx)
    summary["headline"] = insights.headline(summary, ctx, meta.get("game_name"))

    tmp_ts = os.path.join(folder, f"timeseries.{uuid.uuid4().hex[:8]}.tmp")      # unique: two analyses can overlap
    with open(tmp_ts, "w", encoding="utf-8") as f:
        json.dump(store._clean(ts_out), f, separators=(",", ":"))
    _replace(tmp_ts, os.path.join(folder, "timeseries.json"))

    idle = (summary["frames"] or {}).get("idle_gap_s") or 0
    if not os.path.exists(os.path.join(folder, "session.json")) or trash.is_trashed(sid):
        log.info("session %s was deleted while it was being analysed - not saved", sid)
        return None
    store.upsert_session({
        "id": sid, "game_key": meta["game_key"],
        "game_name": store.display_name(meta["game_key"], existing.get("game_name") or meta["game_name"]),
        "exe": meta.get("exe", ""), "start_ts": start, "end_ts": end, "duration_s": duration,
        "play_s": max(0.0, duration - idle),
        "profile": profile, "profile_source": source,
        "notes": existing.get("notes") or "", "excluded": existing.get("excluded") or 0,
        "status": "processed", "crash_type": _crash_type(ev.get("crash")),
        "score": (summary["frames"] or {}).get("score"),
        "summary": summary, "context": ctx, "insights": ins,
        "folder": os.path.relpath(folder, paths.DATA), "analysis_version": ANALYSIS_VERSION,
    })
    meta["status"] = "processed"
    save_meta(folder, meta)

    _compress(_find(folder, "hwinfo.csv"))
    _compress(os.path.join(folder, "kernel.csv"))
    _compress(os.path.join(folder, "hdr.csv"))
    pmcsv = _find(folder, "presentmon.csv")
    if pmcsv and pm_error is None and os.path.exists(os.path.join(folder, "frames.npz")):   # never drop it if the frames didn't load
        if cfg.get("presentmon_csv_days", 14) > 0:    # PresentMon's own log, kept a while for "Ask Claude" (the big one)
            _compress(pmcsv)
        elif not pmcsv.endswith(".gz"):
            os.remove(pmcsv)
    if not cfg.get("keep_raw_logs", True):
        for b in ("hwinfo.csv.gz", "frames.npz"):
            p = os.path.join(folder, b)
            if os.path.exists(p):
                os.remove(p)
        meta["raw_purged"] = True
        save_meta(folder, meta)
    log.info("processed session %s (%s)", sid, meta["game_name"])
    return {"summary": summary, "insights": ins, "meta": meta, "profile": profile}


def _ts_sensor_window(folder, t0, t1):
    """Fast sensor window averages/maxes from saved timeseries.json (used when adding a segment interactively)."""
    p = os.path.join(folder, "timeseries.json")
    if not os.path.exists(p):
        return {}
    try:
        se = (json.loads(open(p, encoding="utf-8").read()).get("sensors") or {})
    except Exception:
        return {}
    if not se.get("t"):
        return {}
    t = np.asarray(se["t"], dtype=float)
    sel = (t >= t0) & (t <= t1)
    if sel.sum() < 2:
        return {}
    out = {}
    for k in ("gpu_eff_clock", "gpu_clock", "gpu_power", "gpu_temp", "gpu_mem_temp",
              "gpu_voltage", "cpu_temp", "cpu_power", "gpu_load", "cpu_usage"):
        if k in se:
            arr = np.array([np.nan if x is None else x for x in se[k]], dtype=float)[sel]
            arr = arr[np.isfinite(arr)]
            if arr.size:
                out[k] = {"avg": float(arr.mean()), "max": float(arr.max())}
    return out


def _rebuild_segments(folder, meta, cfg):
    start, end = meta["start_ts"], meta.get("end_ts") or meta.get("last_seen") or meta["start_ts"]
    pm = None
    npz = os.path.join(folder, "frames.npz")
    if os.path.exists(npz):
        try:
            pm = frames.load_npz(npz)
        except Exception:
            pm = None
    segs = []
    for i, seg in enumerate(meta.get("segments") or []):
        s0 = seg["start"] - start
        s1 = (seg.get("end") or end) - start
        item = {"index": i, "name": seg.get("name") or f"Run {i + 1}", "t0": round(s0, 1), "t1": round(s1, 1),
                "length_s": round(s1 - s0, 1), "manual": bool(seg.get("manual"))}
        if pm is not None:
            r = frames.range_stats(pm, s0, s1, cfg)
            if r:
                item["frames"] = {k: r.get(k) for k in ("avg_fps", "p1_low_fps", "p01_low_fps", "hitches_per_min",
                                                         "big_hitches", "score", "grade", "smooth_pct", "gpu_bound_pct",
                                                         "limiter", "frames", "active_s")}
        sens = _ts_sensor_window(folder, s0, s1)
        if sens:
            item["sensors"] = sens
        segs.append(item)
    return segs


def add_segment(sid, t0, t1, name, cfg):
    """Save a dragged telemetry stretch (t0..t1 seconds from session start) as a retroactive benchmark run."""
    s = store.get_session(sid)
    if not s or not s.get("folder"):
        raise ValueError("Session not found")
    t0, t1 = float(t0), float(t1)
    if t1 <= t0 + 1.0:
        raise ValueError("Select at least a couple of seconds to save a run")
    folder = str(paths.DATA / s["folder"])
    meta = load_meta(folder)
    start = float(meta["start_ts"])
    segs = list(meta.get("segments") or [])
    clean_name = (name or "").strip()[:60] or f"Run {len(segs) + 1}"
    segs.append({"start": start + t0, "end": start + t1, "name": clean_name, "manual": True})
    segs.sort(key=lambda x: x["start"])
    meta["segments"] = segs
    save_meta(folder, meta)
    built = _rebuild_segments(folder, meta, cfg)
    store.set_summary_flag(sid, "segments", built)
    return built


def remove_segment(sid, index, cfg):
    """Remove a saved benchmark run by index."""
    s = store.get_session(sid)
    if not s or not s.get("folder"):
        raise ValueError("Session not found")
    folder = str(paths.DATA / s["folder"])
    meta = load_meta(folder)
    segs = list(meta.get("segments") or [])
    idx = int(index)
    if not (0 <= idx < len(segs)):
        raise ValueError("Run not found")
    segs.pop(idx)
    meta["segments"] = segs
    save_meta(folder, meta)
    built = _rebuild_segments(folder, meta, cfg)
    store.set_summary_flag(sid, "segments", built)
    return built


def add_manual_exclusion(sid, t0, t1, cfg):
    """Exclude a stretch (t0..t1 seconds from session start) from the session's averages and re-analyse."""
    s = store.get_session(sid)
    if not s or not s.get("folder"):
        raise ValueError("Session not found")
    t0, t1 = float(t0), float(t1)
    if t1 <= t0 + 1.0:
        raise ValueError("Select at least a couple of seconds to exclude")
    folder = str(paths.DATA / s["folder"])
    meta = load_meta(folder)
    if meta.get("raw_purged") or not (os.path.exists(os.path.join(folder, "frames.npz")) or _find(folder, "presentmon.csv") or _find(folder, "hwinfo.csv")):
        raise ValueError("Per-frame data for this session has been tidied away, so it can't be recalculated")
    ex = list(meta.get("manual_exclusions") or [])
    ex.append({"t0": round(t0, 1), "t1": round(t1, 1)})
    ex.sort(key=lambda x: x["t0"])
    meta["manual_exclusions"] = ex
    save_meta(folder, meta)
    res = process(folder, cfg)
    if not res:
        raise ValueError("Could not re-analyse this session")
    return meta["manual_exclusions"]


def remove_manual_exclusion(sid, index, cfg):
    """Restore a previously excluded stretch and re-analyse."""
    s = store.get_session(sid)
    if not s or not s.get("folder"):
        raise ValueError("Session not found")
    folder = str(paths.DATA / s["folder"])
    meta = load_meta(folder)
    if meta.get("raw_purged") or not (os.path.exists(os.path.join(folder, "frames.npz")) or _find(folder, "presentmon.csv") or _find(folder, "hwinfo.csv")):
        raise ValueError("Raw data for this session has been tidied away, so it can't be recalculated")
    ex = list(meta.get("manual_exclusions") or [])
    idx = int(index)
    if not (0 <= idx < len(ex)):
        raise ValueError("Exclusion not found")
    ex.pop(idx)
    if ex:
        meta["manual_exclusions"] = ex
    else:
        meta.pop("manual_exclusions", None)
    save_meta(folder, meta)
    res = process(folder, cfg)
    if not res:
        raise ValueError("Could not re-analyse this session")
    return meta.get("manual_exclusions") or []


def needs_reprocess():
    """Sessions analysed by an older GameLogger that still have their raw data."""
    out = []
    for s in store.list_sessions():
        if (s.get("analysis_version") or 0) < ANALYSIS_VERSION and s.get("folder"):
            folder = paths.DATA / s["folder"]
            if (folder / "frames.npz").exists() or _find(str(folder), "presentmon.csv") or _find(str(folder), "hwinfo.csv"):
                out.append(str(folder))
    return out


def reprocess_outdated(cfg, stop=None):
    """Re-analyse sessions saved by an older GameLogger (already-processed ones only; stops early if asked)."""
    n = 0
    for folder in needs_reprocess():
        if stop is not None and stop.is_set():
            break
        try:
            if load_meta(folder).get("status") != "processed":
                continue
            if process(folder, cfg):
                n += 1
        except Exception:
            log.exception("reprocess failed for %s", folder)
    if n:
        log.info("re-analysed %d sessions saved by an older version", n)
    return n


def reprocess_all(cfg, only_outdated=False):
    folders = needs_reprocess() if only_outdated else [
        os.path.join(paths.SESSIONS, d) for d in sorted(os.listdir(paths.SESSIONS))
        if os.path.exists(os.path.join(paths.SESSIONS, d, "session.json"))]
    n = 0
    for folder in sorted(folders):
        try:
            meta = load_meta(folder)
            if meta.get("status") not in ("processed", "ended", "failed"):
                continue
            if process(folder, cfg):
                n += 1
        except Exception:
            log.exception("reprocess failed for %s", folder)
    return n


def purge_old_raw(cfg):
    """Drop per-frame/sensor raw files past the retention period. Charts and summaries are kept."""
    pm_days = cfg.get("presentmon_csv_days", 14)
    if pm_days and pm_days > 0:                         # PresentMon's full CSV goes sooner: frames.npz keeps every frame
        pm_cut = time.time() - pm_days * 86400
        for d in os.listdir(paths.SESSIONS):
            p = os.path.join(paths.SESSIONS, d, "presentmon.csv.gz")
            try:
                if os.path.exists(p) and os.path.exists(os.path.join(paths.SESSIONS, d, "frames.npz")) and os.path.getmtime(p) < pm_cut:
                    os.remove(p)
            except OSError:
                pass
    days = cfg.get("raw_retention_days", 120)
    if not days or days <= 0:
        return 0
    cutoff = time.time() - days * 86400
    n = 0
    for d in os.listdir(paths.SESSIONS):
        folder = os.path.join(paths.SESSIONS, d)
        try:
            meta = load_meta(folder)
        except Exception:
            continue
        if meta.get("status") != "processed" or meta.get("raw_purged") or (meta.get("end_ts") or 0) > cutoff:
            continue
        for b in ("frames.npz", "hwinfo.csv.gz", "presentmon.csv.gz"):
            p = os.path.join(folder, b)
            if os.path.exists(p):
                os.remove(p)
        meta["raw_purged"] = True
        save_meta(folder, meta)
        n += 1
    return n


STORE_KINDS = [
    ("hwinfo", "HWiNFO logs", ("hwinfo.csv.gz", "hwinfo.csv")),
    ("presentmon", "PresentMon logs", ("presentmon.csv.gz", "presentmon.csv")),
    ("frames", "Per-frame data", ("frames.npz",)),
    ("analysis", "Charts and analysis", ("timeseries.json", "session.json", "settings.json", "settings_start.json",
                                         "kernel.csv", "kernel.csv.gz", "hdr.csv", "hdr.csv.gz")),
]


def _dir_size(p):
    n = 0
    for root, _, files in os.walk(p):
        for f in files:
            try:
                n += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return n


def storage_bytes(detail=False):
    """Disk space GameLogger uses: totals, and with detail=True what it is, which games, and where it's heading."""
    kinds = {k: 0 for k, _, _ in STORE_KINDS}
    kinds["other"] = 0
    total = raw = 0
    by_folder, pm_folder, has_raw = {}, {}, {}
    oldest = None
    for root, _, files in os.walk(paths.SESSIONS):
        sub = os.path.relpath(root, paths.SESSIONS).split(os.sep)[0]
        for f in files:
            try:
                sz = os.path.getsize(os.path.join(root, f))
            except OSError:
                continue
            total += sz
            if f in ("frames.npz", "hwinfo.csv.gz", "presentmon.csv", "presentmon.csv.gz", "hwinfo.csv"):
                raw += sz
                if f in ("frames.npz", "hwinfo.csv.gz", "hwinfo.csv"):
                    has_raw[sub] = True
            kind = "other"
            for k, _, names in STORE_KINDS:
                if f in names or (k == "hwinfo" and f.startswith("hwinfo_part")):
                    kind = k
                    break
            kinds[kind] += sz
            if sub and sub != ".":
                by_folder[sub] = by_folder.get(sub, 0) + sz
                if kind == "presentmon":
                    pm_folder[sub] = pm_folder.get(sub, 0) + sz
    out = {"total": total, "raw": raw}
    if not detail:
        return out
    extra = [("screenshots", "Screenshots", paths.SCREENSHOTS),
             ("exports", "Ask Claude exports", paths.DATA / "exports"), ("live", "HWiNFO live log", paths.HWINFO_LIVE),
             ("logs", "GameLogger's own logs", paths.LOGS), ("art", "Game artwork", paths.ART),
             ("deleted", "Recently deleted", trash.DELETED)]
    rows = [{"key": k, "name": n, "bytes": kinds[k]} for k, n, _ in STORE_KINDS]
    if kinds["other"]:
        rows.append({"key": "other", "name": "Other session files", "bytes": kinds["other"]})
    for k, n, p in extra:
        rows.append({"key": k, "name": n, "bytes": _dir_size(p) if os.path.isdir(p) else 0})
    db = 0
    for f in os.listdir(paths.DATA) if os.path.isdir(paths.DATA) else []:
        if f.startswith("gamelogger.db"):
            db += os.path.getsize(paths.DATA / f)
    rows.append({"key": "db", "name": "Session database", "bytes": db})
    everything = sum(r["bytes"] for r in rows)
    # per game, and how fast it grows: bytes per hour played over sessions that still have their logs
    games, hours, pm_hours, growth_bytes, pm_bytes = {}, 0.0, 0.0, 0, 0
    all_hours = 0.0
    for s in store.all_sessions():
        name = os.path.basename(s.get("folder") or "")
        b = by_folder.get(name, 0)
        g = games.setdefault(s["game_key"], {"name": s["game_name"], "bytes": 0, "sessions": 0})
        g["bytes"] += b
        g["sessions"] += 1
        h = (s.get("duration_s") or 0) / 3600.0
        all_hours += h
        if b and has_raw.get(name) and h:      # sessions that still have their logs (raw_purged is only in session.json)
            hours += h
            growth_bytes += b - pm_folder.get(name, 0)
        if pm_folder.get(name) and h:
            pm_hours += h
            pm_bytes += pm_folder[name]
        oldest = s["start_ts"] if oldest is None else min(oldest, s["start_ts"])
    rest_ph = growth_bytes / hours if hours >= 0.5 else None          # sensor logs, frames, charts per hour played
    pm_ph = pm_bytes / pm_hours if pm_hours >= 0.5 else None          # PresentMon's own logs per hour played
    per_hour = (rest_ph or 0) + (pm_ph or 0) or None
    cfg = config.load()
    raw_d, pm_d = int(cfg.get("raw_retention_days", 120) or 0), int(cfg.get("presentmon_csv_days", 14) or 0)
    proj = None
    if per_hour and oldest:
        span_d = max(7.0, (time.time() - oldest) / 86400.0)
        h_per_day = all_hours / span_d
        if raw_d:                       # older detail is removed, so it levels off
            proj = {"hours_per_day": round(h_per_day, 2), "days": raw_d, "pm_days": pm_d,
                    "bytes": int(h_per_day * ((rest_ph or 0) * raw_d + (pm_ph or 0) * min(pm_d, raw_d)))}
        else:                           # kept for ever: it keeps growing
            proj = {"hours_per_day": round(h_per_day, 2), "days": 0, "pm_days": pm_d,
                    "per_year": int(h_per_day * 365 * (rest_ph or 0)) + int(h_per_day * (pm_ph or 0) * pm_d)}
    try:
        du = shutil.disk_usage(paths.DATA)
        disk = {"total": du.total, "free": du.free, "drive": os.path.splitdrive(str(paths.DATA))[0] or str(paths.DATA)}
    except OSError:
        disk = None
    out.update(everything=everything, kinds=rows, disk=disk, per_hour=int(per_hour) if per_hour else None,
               projection=proj, folder=str(paths.DATA),
               games=sorted(({"key": k, **v} for k, v in games.items() if v["bytes"]), key=lambda g: -g["bytes"])[:12])
    return out
