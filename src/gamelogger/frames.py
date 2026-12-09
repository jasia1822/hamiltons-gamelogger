"""Frame-time statistics from PresentMon data: FPS, lows, stutter, pacing, bottleneck, latency and the
0-100 smoothness score. Time ('t') is always seconds since the session started."""
import json
import math
import os
import time
import uuid

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

STALL_MS = 1000.0        # gaps longer than this are loading / alt-tab / pause, not gameplay frames
ARRAYS = ("t", "ft", "disp", "gpu_busy", "gpu_wait", "cpu_busy", "cpu_wait", "pc_latency", "input_latency",
          "click_latency", "displayed_time", "dropped", "display_latency", "display_latency_v2", "mode_code")


# ------------------------------------------------------------------ storage
def normalize_time(pm, offset_s):
    """PresentMon's CPUStartTime may be seconds or ms since capture start; make it seconds since session start."""
    ft = pm["ft"]
    cum = np.cumsum(np.nan_to_num(ft)) / 1000.0
    t = pm.get("t")
    if t is None or not np.isfinite(t).any():
        t = cum
    else:
        t = t.astype(float)
        span = np.nanmax(t) - np.nanmin(t)
        total = cum[-1] if len(cum) else 0
        if total > 0 and span > 0 and abs(span / 1000.0 - total) < abs(span - total):
            t = t / 1000.0
        if np.isnan(t).any():
            t = np.where(np.isnan(t), np.nanmin(t) + cum, t)
    pm["t"] = t + offset_s
    return pm


def save_npz(path, pm):
    """Compact per-frame store. Timestamps are kept as microsecond steps (lossless to 1 us, about a third the
    size of raw float64 seconds); the other columns as float32."""
    arrs = {}
    for k in ARRAYS:
        if k not in pm:
            continue
        if k == "t":
            t = np.asarray(pm["t"], dtype=np.float64)
            if len(t):
                us = np.round((t - t[0]) * 1e6).astype(np.int64)
                arrs["t_us"] = np.diff(us, prepend=us[:1])
                arrs["t0"] = t[:1]
            else:
                arrs["t"] = t
        else:
            arrs[k] = np.asarray(pm[k], dtype=np.float32)
    meta = json.dumps(pm.get("meta", {}), default=str)
    # written to a temporary name and swapped in, so a crash or power cut mid-write can't leave a broken frames.npz
    path = str(path)
    tmp = f"{path[:-4] if path.endswith('.npz') else path}.{uuid.uuid4().hex[:8]}.tmp.npz"
    try:
        np.savez_compressed(tmp, meta=np.array(meta), **arrs)
        for i in range(40):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:          # the dashboard reading the old file for a moment
                if i == 39:
                    raise
                time.sleep(0.05)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def load_npz(path):
    with np.load(path, allow_pickle=False) as z:
        pm = {k: z[k].astype(float) for k in z.files if k not in ("meta", "t_us", "t0")}
        if "t_us" in z.files:
            pm["t"] = float(z["t0"][0]) + np.cumsum(z["t_us"]) / 1e6
        pm["meta"] = json.loads(str(z["meta"])) if "meta" in z.files else {}
    return pm


# ------------------------------------------------------------------ helpers
def rolling_median(x, w=61):
    n = len(x)
    if n == 0:
        return x
    if n < w:
        return np.full(n, np.median(x), dtype=np.float32)
    h = w // 2
    pad = np.pad(x.astype(np.float32), (h, h), mode="edge")
    out = np.empty(n, dtype=np.float32)
    chunk = 100_000
    for s in range(0, n, chunk):
        e = min(n, s + chunk)
        out[s:e] = np.median(sliding_window_view(pad[s:e + 2 * h], w), axis=1)
    return out


def _clamp(x, lo=0.0, hi=1.0):
    return max(lo, min(hi, x))


def score(res):
    """0-100 smoothness score with the reasons that pulled it down."""
    avg, p1 = res.get("avg_fps"), res.get("p1_low_fps")
    if not avg or not p1:
        return None
    ratio = p1 / avg
    hpm = res.get("hitches_per_min", 0) or 0
    hours = max(res.get("active_s", 0) / 3600.0, 1 / 60)
    big_ph = (res.get("big_hitches", 0) or 0) / hours
    pace = res.get("pace10_pct", 100.0)
    parts = [
        ("lows", 30 * _clamp((0.80 - ratio) / 0.35), f"1% lows are {ratio * 100:.0f}% of the average"),
        ("hitches", 25 * _clamp(math.log10(1 + hpm) / math.log10(21)), f"{hpm:.1f} hitches a minute"),
        ("freezes", 20 * _clamp(math.log10(1 + big_ph) / math.log10(601)), f"{res.get('big_hitches', 0)} frames of 50 ms or more"),
        ("pacing", 25 * _clamp((97 - pace) / 30), f"{pace:.0f}% of frames evenly paced"),
    ]
    s = max(0.0, 100 - sum(p for _, p, _ in parts))
    grade = "Excellent" if s >= 90 else "Good" if s >= 75 else "Fair" if s >= 60 else "Rough"
    return {"score": round(s, 1), "grade": grade,
            "parts": [{"key": k, "penalty": round(p, 1), "text": t} for k, p, t in sorted(parts, key=lambda x: -x[1])]}


# ------------------------------------------------------------------ main analysis
FG_SHORT = 0.30        # a present under 30% of the local typical frame time is a generated frame's partner
FG_MIN_SHARE = 0.25    # frame generation is on when at least a quarter of presents look like that
FG_LONG = 0.60         # presents over 60% of the typical frame time are the real (rendered) frames
_SMOOTH_COLS = ("ft", "gpu_busy", "gpu_wait", "cpu_busy", "cpu_wait")


def _trailing_mean(v, k):
    ok = np.isfinite(v)
    cs = np.cumsum(np.r_[0.0, np.where(ok, v, 0.0)])
    cn = np.cumsum(np.r_[0.0, ok.astype(float)])
    i = np.arange(len(v))
    lo = np.maximum(0, i + 1 - k)
    cnt = cn[i + 1] - cn[lo]
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(cnt > 0, (cs[i + 1] - cs[lo]) / np.maximum(cnt, 1), np.nan)


def collapse_frame_gen(pm):
    """Frame generation (DLSS FG/MFG, FSR FG, Smooth Motion, Lossless Scaling...) presents generated and real frames
    back to back, so frame times alternate like 0.15 / 14.2 / 0.15 ms, or 4.6 / 9.7 ms when the generated frame
    lands later. Judged raw, every real frame looks like a hitch and the 1% lows halve. Each present is averaged with
    its partners (the last k presents, k = 2 for 2x, 4 for 4x): FPS stays what you saw on screen, while lows, hitches
    and pacing follow the real rendered frames. Returns (pm, info) - info is None without frame generation."""
    ft = pm.get("ft")
    if ft is None or len(ft) < 240 or (pm.get("meta") or {}).get("frame_gen"):
        return pm, None
    n = len(ft)
    typ = np.empty(n)
    fg_ks = []
    for i in range(0, n, 240):
        blk = ft[i:i + 240]
        # 90th percentile stays on real rendered frames even for 4x MFG (where only 25% of presents are real)
        t90 = float(np.percentile(blk, 90))
        typ[i:i + 240] = t90
        if len(blk) >= 120 and float(np.mean(blk < FG_SHORT * t90)) >= FG_MIN_SHARE:
            n_long = int(np.sum(blk > FG_LONG * t90))
            if n_long > 0:
                fg_ks.append(len(blk) / n_long)
    share = float(np.mean(ft < FG_SHORT * typ))
    if share < FG_MIN_SHARE or not fg_ks:
        return pm, None
    # compute multiplier from FG-active blocks only, so menus/cutscenes (where FG pauses) don't pull 3x/4x down to 2x
    k = int(min(4, max(2, round(float(np.median(fg_ks))))))
    out = {k2: v for k2, v in pm.items()}
    for c in _SMOOTH_COLS:
        if isinstance(pm.get(c), np.ndarray) and len(pm[c]) == n:
            out[c] = _trailing_mean(pm[c], k)
    info = {"on": True, "factor": k, "generated_share": round(share * 100, 1)}
    out["meta"] = dict(pm.get("meta") or {}, frame_gen=info)
    return out, info


def _events(mask):
    """Runs of consecutive flagged frames count once (one stutter can span several displayed frames)."""
    return int(np.sum(mask & ~np.r_[False, mask[:-1]])) if mask.size else 0


def _rayleigh(phase):
    """Concentration r (0 = random, 1 = all at the same phase) and its p-value (Rayleigh test, phases in turns)."""
    n = phase.size
    if not n:
        return 0.0, 1.0
    r = float(np.hypot(np.cos(2 * np.pi * phase).mean(), np.sin(2 * np.pi * phase).mean()))
    return r, float(np.exp(-n * r * r))


def _merge(t, gap):
    """A burst of hitches is one event: otherwise bursts (streaming, traversal) fake a rhythm."""
    return t[np.r_[True, np.diff(t) > gap]] if t.size else t


def rhythm(times, samples=None, alpha=0.001):
    """Do hitches come at a steady beat? Something polled on a timer (sensor readers, RGB and fan tools) makes
    hitches line up with its period; a game's own stutter (streaming, shader compiles) doesn't.
    'poll': where each hitch fell inside HWiNFO's polling cycle, measured against the real sample times (HWiNFO's
    period wobbles by ~1%, which a fixed period would smear out over a long session).
    'scan': any other beat from 1 to 10 s, with a strict threshold because many periods are tried.
    Needs a dozen hitches to say anything; beat=True only when the pattern is very unlikely to be chance."""
    t = np.sort(np.asarray(times, dtype=float))
    t = t[np.isfinite(t)]
    out = {"events": int(_merge(t, 0.25).size)}
    if samples is not None and len(samples) >= 12:
        sm = np.sort(np.asarray(samples, dtype=float))
        sm = sm[np.isfinite(sm)]
        d = np.diff(sm)
        per = float(np.median(d[d > 0])) if (d > 0).any() else 0.0
        if per >= 0.25:
            te = _merge(t, min(0.25, 0.4 * per))
            i = np.searchsorted(sm, te, side="right")
            ok = (i >= 1) & (i < sm.size)
            i, te = i[ok], te[ok]
            gap = sm[i] - sm[i - 1]
            ok = (gap > 0.5 * per) & (gap < 1.5 * per)
            ph = (te[ok] - sm[i - 1][ok]) / gap[ok]
            if ph.size >= 12:
                r, pv = _rayleigh(ph)
                out["poll"] = {"period": round(per, 3), "events": int(ph.size), "r": round(r, 3), "p": pv,
                               "beat": bool(pv < alpha and r >= 0.25)}
    te = _merge(t, 0.5)
    span = float(te[-1] - te[0]) if te.size else 0.0
    if te.size >= 20 and span >= 120:
        if te.size > 600:                                   # plenty for the test, and keeps it quick
            te = te[np.linspace(0, te.size - 1, 600).round().astype(int)]
        n = te.size

        def conc(freqs):
            freqs = np.atleast_1d(freqs)
            res = []
            for c in np.array_split(freqs, max(1, freqs.size // 300)):
                ph = 2 * np.pi * np.outer(c, te)
                res.append(np.hypot(np.cos(ph).mean(axis=1), np.sin(ph).mean(axis=1)))
            return np.concatenate(res)

        step = 0.5 / span                                   # 2x finer than independent frequencies
        freqs = np.arange(0.1, 1.0 + step, step)
        rr = conc(freqs)
        f = float(freqs[int(np.argmax(rr))])
        fine = np.linspace(f - step, f + step, 21)          # refine the peak
        rf = conc(fine)
        f, r = float(fine[int(np.argmax(rf))]), float(rf.max())
        for k in range(int(f / 0.1), 1, -1):                # a 6 s beat also lines up every 3 s: report the slowest
            cand = np.linspace(f / k - step / k, f / k + step / k, 9)
            rc = conc(cand)
            if rc.max() >= 0.9 * r:
                f = float(cand[int(np.argmax(rc))])
                break
        pv = min(1.0, 2 * 0.9 * span * float(np.exp(-n * r * r)))   # ~0.9*span independent periods were tried
        out["scan"] = {"period": round(1.0 / f, 2), "events": int(n), "r": round(r, 3), "p": pv,
                       "beat": bool(pv < alpha / 10 and r >= 0.3)}
    return out


def analysis_window(duration, cfg, keep_min=60.0):
    """(t0, t1) in seconds since the session started: the part whose numbers count. The first and last
    trim_start_s / trim_end_s (menus, loading, quitting) are left out. Short sessions are trimmed less, so at least
    a minute (or the whole session, if it's shorter) is analysed."""
    a = max(0.0, float(cfg.get("trim_start_s", 90) or 0))
    b = max(0.0, float(cfg.get("trim_end_s", 90) or 0))
    duration = max(0.0, float(duration or 0))
    if a + b > 0 and duration - a - b < keep_min:
        scale = max(0.0, duration - keep_min) / (a + b)
        a, b = a * scale, b * scale
    return a, max(a, duration - b)


def analyse(pm, cfg, with_series=True, window=None, samples=None, exclude=None, hw=None):
    """Frame statistics. With window=(t0, t1) the numbers only count frames inside it, while the chart series still
    cover the whole capture (the UI shades the parts that weren't counted). exclude: stretches inside the window
    that aren't gameplay (gameplay.find_exclusions). hw: HWiNFO series for the stutter-cause check."""
    from . import gameplay
    ft_all = pm["ft"]
    good = np.isfinite(ft_all) & (ft_all > 0)
    n0 = len(ft_all)
    pm = {k: (v[good] if isinstance(v, np.ndarray) and len(v) == n0 else v) for k, v in pm.items()}
    raw_ft, raw_cpu, raw_dl, raw_dl2 = pm["ft"], pm.get("cpu_busy"), pm.get("display_latency"), pm.get("display_latency_v2")
    pm, fg = collapse_frame_gen(pm)
    ft_all = pm["ft"]
    t_all = pm["t"]
    play = ft_all < STALL_MS
    if play.sum() < 60:
        return None, None
    ft_play, t_play = ft_all[play], t_all[play]
    # stutter & pacing, relative to the local median so 60 fps and 200 fps games are judged fairly. Worked out on
    # every frame, so frames at the edge of the window are judged against their real neighbours.
    local_play = rolling_median(ft_play, 61)
    hitch_play = (ft_play > local_play * cfg.get("stutter_factor", 2.0)) & ((ft_play - local_play) > cfg.get("stutter_min_ms", 4.0))
    keep_all = np.ones(len(ft_all), dtype=bool)
    if window is not None:
        keep_all = (t_all >= window[0]) & (t_all <= window[1])
        if int((keep_all & play).sum()) < 60:          # too little inside the window: use everything
            keep_all = np.ones(len(ft_all), dtype=bool)
            window = None
    used_ex = []
    if exclude:
        manual_ex = [e for e in exclude if e.get("why") == "manual"]
        cand = exclude if window is not None else manual_ex
        if cand:
            ex = np.zeros(len(ft_all), dtype=bool)
            for e in cand:
                ex |= (t_all >= e["t0"]) & (t_all <= e["t1"])
            trial = keep_all & ~ex
            base_n = int((keep_all & play).sum())
            min_need = 60 if cand == manual_ex else max(60, int(0.25 * base_n))
            if int((trial & play).sum()) >= min_need:
                keep_all, used_ex = trial, cand
            elif manual_ex and cand != manual_ex:
                ex_m = np.zeros(len(ft_all), dtype=bool)
                for e in manual_ex:
                    ex_m |= (t_all >= e["t0"]) & (t_all <= e["t1"])
                trial_m = keep_all & ~ex_m
                if int((trial_m & play).sum()) >= 60:
                    keep_all, used_ex = trial_m, manual_ex
    sel = keep_all & play                               # counted frames (index into the whole capture)
    w = keep_all[play]                                  # counted frames (index into the playable frames)
    ft, t, local, hitch = ft_play[w], t_play[w], local_play[w], hitch_play[w]

    total_s = float(ft.sum() / 1000.0)
    srt = np.sort(ft)
    res = {
        "frames": int(ft.size),
        "active_s": round(total_s, 1),
        "avg_fps": float(ft.size / total_s),
        "median_fps": float(1000.0 / np.median(ft)),
        "p1_low_fps": float(1000.0 / np.percentile(ft, 99)),
        "p01_low_fps": float(1000.0 / np.percentile(ft, 99.9)),
        "low1_avg_fps": float(1000.0 / np.mean(srt[-max(1, ft.size // 100):])),
        "ft_avg_ms": float(np.mean(ft)),
        "ft_p99_ms": float(np.percentile(ft, 99)),
        "ft_max_ms": float(srt[-1]),
        "stalls": int(np.sum(keep_all & (ft_all >= STALL_MS))),
        "stall_s": round(float(ft_all[keep_all & (ft_all >= STALL_MS)].sum() / 1000.0), 1),
        "t_start": round(float(t[0]), 2), "t_end": round(float(t[-1]), 2),
    }
    if window is not None:
        res["window"] = [round(float(window[0]), 1), round(float(window[1]), 1)]
    if used_ex:
        res["excluded"] = used_ex
        ivs = sorted((float(e["t0"]), float(e["t1"])) for e in used_ex if e["t1"] > e["t0"])
        merged = []
        for a, b in ivs:
            if merged and a <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], b))
            else:
                merged.append((a, b))
        res["excluded_s"] = round(sum(b - a for a, b in merged), 1)
    if fg:
        res["frame_gen"] = dict(fg, render_fps=round(res["avg_fps"] / fg["factor"], 1))

    minutes = total_s / 60.0
    dev = np.abs(ft - local)
    n_hitch = _events(hitch)
    res.update(
        hitches=n_hitch,
        hitches_per_min=float(n_hitch / minutes) if minutes > 0 else 0.0,
        stutter_time_pct=float(ft[hitch].sum() / ft.sum() * 100),
        big_hitches=_events(ft >= 50),
        smooth_pct=float(np.mean(dev <= cfg.get("on_pace_tolerance", 0.20) * local) * 100),
        pace10_pct=float(np.mean(dev <= 0.10 * local) * 100),
        jitter_ms=float(np.mean(np.abs(np.diff(ft)))) if ft.size > 1 else 0.0,
    )
    if with_series:                     # the full analysis of a session, not a selected stretch
        starts = np.nonzero(hitch & ~np.r_[False, hitch[:-1]])[0]
        res["rhythm"] = rhythm(t[starts], samples)
        cols = {k: pm[k][sel] for k in ("cpu_busy", "gpu_busy", "cpu_wait") if isinstance(pm.get(k), np.ndarray)}
        causes = gameplay.stutter_causes(t, ft, local, hitch, cols, hw)
        if causes:
            res["stutter"] = causes

    med = float(np.median(ft))
    tight = float(np.mean(np.abs(ft - med) <= 0.03 * med))
    gpu_bound = None
    if "gpu_busy" in pm and np.isfinite(pm["gpu_busy"][sel]).sum() > ft.size * 0.5:
        gb = pm["gpu_busy"][sel]
        ratio = gb / ft
        ok = np.isfinite(ratio)
        gpu_bound = float(np.mean(ratio[ok] >= 0.90) * 100)
        res["gpu_busy_ratio"] = float(np.nanmedian(ratio) * 100)
        res["gpu_bound_pct"] = gpu_bound
        res["gpu_busy_ms"] = float(np.nanmedian(gb))
        if "cpu_busy" in pm and np.isfinite(pm["cpu_busy"][sel]).sum() > ft.size * 0.5:
            res["cpu_busy_ms"] = float(np.nanmedian(pm["cpu_busy"][sel]))
    if tight >= 0.70 and (gpu_bound is None or gpu_bound < 50):
        res["limiter"], res["cap_fps"] = "fps_cap", round(1000.0 / med)
    elif gpu_bound is not None and gpu_bound >= 75:
        res["limiter"] = "gpu"
    elif gpu_bound is not None and gpu_bound <= 35:
        res["limiter"] = "cpu"
    elif gpu_bound is not None:
        res["limiter"] = "mixed"
    else:
        res["limiter"] = "unknown"
    res["pacing_tightness_pct"] = tight * 100
    ct = _cap_time(t, ft, pm["gpu_busy"][sel] if isinstance(pm.get("gpu_busy"), np.ndarray) else None)
    if ct:
        res["cap_time"] = ct

    if "disp" in pm:
        d = pm["disp"][sel]
        dv = d[np.isfinite(d) & (d > 0) & (d < STALL_MS)]
        if dv.size > 100:
            res["displayed_fps"] = float(dv.size / (dv.sum() / 1000.0))
            res["displayed_p1_fps"] = float(1000.0 / np.percentile(dv, 99))
    if "displayed_time" in pm:
        dt = pm["displayed_time"][sel]
        res["dropped_pct"] = float(np.mean(~np.isfinite(dt) | (dt <= 0)) * 100)
    elif "dropped" in pm:
        res["dropped_pct"] = float(np.nanmean(pm["dropped"][sel] > 0) * 100)
    if "pc_latency" in pm:                       # NVIDIA Reflex / Intel markers: input sampled -> frame sent to display
        v = pm["pc_latency"][sel]
        v = v[np.isfinite(v) & (v > 0)]
        if v.size > 50:
            res["pc_latency_ms"] = float(np.median(v))
            vt = v[v <= np.percentile(v, 99.5)]
            res["pc_latency_avg_ms"] = float(np.mean(vt if vt.size else v))     # what NVIDIA's overlay averages
    inp = gameplay.input_to_photon(pm, sel, raw_ft, bool(fg))
    if inp:
        res["input"] = inp
        if inp.get("input_ms") is not None:
            res["input_latency_ms"] = inp["input_ms"]
        if inp.get("click_ms") is not None:
            res["click_latency_ms"] = inp["click_ms"]

    lat = gameplay.latency(raw_ft, raw_cpu, raw_dl, sel, bool(fg), raw_dl2)
    if lat:
        res["latency"] = lat
    meta = pm.get("meta", {})
    txt = meta.get("text", {})
    pres, composed_runs = gameplay.present_modes(pm.get("mode_code"), sel, t_all)
    pres = pres or gameplay.modes_from_counts(txt)
    if pres:
        res["present"] = pres
    for k in ("mode", "runtime", "frame_type"):
        if txt.get(k):
            res[f"present_{k}"] = txt[k][0][0]
    if txt.get("tearing"):
        res["tearing"] = txt["tearing"][0][0] in ("1", "True", "true")

    sc = score(res)
    if sc:
        res["score"], res["grade"], res["score_parts"] = sc["score"], sc["grade"], sc["parts"]

    if not with_series:
        return res, None
    # timeline charts cover the whole capture; the spread and percentiles describe the counted frames
    gb = pm["gpu_busy"][play] if "gpu_busy" in pm else None
    series = _bucket(t_play, ft_play, gb, hitch_play)
    series["hist"] = _hist(ft)
    series["pct_curve"] = [[p, round(float(np.percentile(ft, p)), 3)] for p in
                           (0, 1, 5, 10, 20, 30, 40, 50, 60, 70, 80, 90, 95, 97, 98, 99, 99.5, 99.8, 99.9, 100)]
    series["percentiles"] = {str(p): round(float(np.percentile(ft, p)), 2) for p in (50, 75, 90, 95, 99, 99.9)}
    # the biggest spikes, for markers on the timeline
    big = np.nonzero(hitch_play & (ft_play >= 33))[0]
    if big.size:
        top = big[np.argsort(ft_play[big])[-120:]]
        top.sort()
        series["spikes"] = [[round(float(t_play[i]), 2), round(float(ft_play[i]), 1)] for i in top]
    else:
        series["spikes"] = []
    stall_idx = np.nonzero(ft_all >= STALL_MS)[0]
    series["stalls"] = [[round(float(t_all[i]) - float(ft_all[i]) / 1000.0, 1), round(float(ft_all[i]) / 1000.0, 1)]
                        for i in stall_idx[:200]]
    series["composed"] = composed_runs
    series["excluded"] = used_ex
    return res, series


def range_stats(pm, t0, t1, cfg):
    sel = (pm["t"] >= t0) & (pm["t"] <= t1)
    if sel.sum() < 60:
        return None
    sub = {k: (v[sel] if isinstance(v, np.ndarray) and len(v) == len(sel) else v) for k, v in pm.items()}
    res, _ = analyse(sub, cfg, with_series=False)
    return res


def _bucket(t, ft, gpu_busy, hitch, max_points=1800):
    t0 = float(t[0]) if len(t) else 0.0
    dur = float(t[-1] - t0) if len(t) else 0.0
    size = max(1.0, float(np.ceil(dur / max_points)))
    b = np.floor((t - t0) / size).astype(int)
    nb = int(b.max()) + 1 if len(b) else 0
    cnt = np.bincount(b, minlength=nb)
    s = np.bincount(b, weights=ft, minlength=nb)
    mx = np.zeros(nb)
    np.maximum.at(mx, b, ft)
    hc = np.bincount(b, weights=hitch.astype(float), minlength=nb)
    # median frame time per bucket (frames are already in time order, so buckets are contiguous)
    edges = np.concatenate([[0], np.cumsum(cnt)])
    med = np.full(nb, np.nan)
    for i in range(nb):
        if cnt[i]:
            med[i] = np.median(ft[edges[i]:edges[i + 1]])
    with np.errstate(all="ignore"):
        fps = np.where(cnt > 0, cnt / (s / 1000.0), np.nan)

    def r(a, d=1):
        return [None if not np.isfinite(x) else round(float(x), d) for x in a]

    out = {"bucket_s": size, "t": [round(t0 + i * size, 1) for i in range(nb)], "fps": r(fps),
           "ft_med": r(med, 2), "ft_max": [None if c == 0 else round(float(x), 1) for x, c in zip(mx, cnt)],
           "hitches": [int(x) for x in hc]}
    if gpu_busy is not None:
        g = np.nan_to_num(gpu_busy)
        gs = np.bincount(b, weights=g, minlength=nb)
        with np.errstate(all="ignore"):
            out["gpu_busy_pct"] = [None if c == 0 else round(float(min(100, x / y * 100)), 1) for x, y, c in zip(gs, s, cnt)]
    return out


CAP_NEAR = 0.015       # a second within 1.5% of the cap rate is sitting on it
CAP_HELD = 0.985       # a second at 98.5% of the cap or better counts as holding it (138 cap -> 136 fps)
CAP_MIN_SHARE = 0.15   # the cap is only reported when at least 15% of the time sits on it


def _cap_time(t, ft, gpu_busy=None):
    """Share of the counted time spent holding an fps cap (Reflex, in-game limit, RTSS, V-Sync), judged on 1-second
    windows of the frames shown (with frame generation, the output rate). The cap is the rate the fastest seconds
    cluster at; it only counts when enough seconds sit right on it and the GPU wasn't flat out there (a GPU-bound
    game that happens to be steady isn't capped). below_cap_gpu_pct: time under the cap with the GPU maxed out,
    the part a lower render resolution or DLSS step could win back."""
    if ft.size < 600:
        return None
    sec = np.floor(t - t[0]).astype(int)
    n = np.bincount(sec).astype(float)
    tm = np.bincount(sec, weights=ft) / 1000.0
    ok = tm > 0.5
    if ok.sum() < 30:
        return None
    fps, w = n[ok] / tm[ok], tm[ok]
    cand = float(np.percentile(fps, 90))
    near = np.abs(fps - cand) <= cand * CAP_NEAR
    share = w[near].sum() / w.sum()
    if share < CAP_MIN_SHARE:
        return None
    busy = None
    if gpu_busy is not None and np.isfinite(gpu_busy).sum() > ft.size * 0.5:
        busy = np.bincount(sec, weights=np.nan_to_num(gpu_busy))[ok] / 1000.0 / tm[ok]
        if np.median(busy[near]) >= 0.95 and share < 0.40:    # a GPU-bound game that's briefly steady, not a cap
            return None
    cap = float(np.median(fps[near]))
    held = fps >= cap * CAP_HELD
    out = {"cap_fps": round(cap, 1), "at_cap_pct": round(float(w[held].sum() / w.sum() * 100), 1),
           "seconds": int(ok.sum())}
    if busy is not None:
        out["below_cap_gpu_pct"] = round(float(w[~held & (busy >= 0.95)].sum() / w.sum() * 100), 1)
    return out


def _hist(ft):
    edges = [0, 4, 5, 6, 7, 8, 10, 12, 14, 17, 20, 25, 33, 50, 100, STALL_MS]
    c, _ = np.histogram(ft, bins=edges)
    tot = c.sum() or 1
    return [{"lo": edges[i], "hi": edges[i + 1], "pct": round(float(c[i] / tot * 100), 2)} for i in range(len(c))]
