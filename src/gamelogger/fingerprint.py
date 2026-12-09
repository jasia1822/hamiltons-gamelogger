"""Recognise which overclock profile was really running, from what the hardware did.

Each session gets a 'fingerprint' measured while the GPU was busy: memory clock, the highest core voltage,
the clock reached at that voltage, the power limit and the fastest CPU core clock. Profiles learn their
usual fingerprint from the sessions tagged with them, so if you forget to switch profile GameLogger can
spot it and re-tag the session (or tell you the settings matched nothing you've saved).
"""
import statistics

import numpy as np

# feature -> (label, unit, how far apart two settings must be to count as 'different')
FEATURES = {
    "mem_clock": ("GPU memory clock", "MHz", 40.0),
    "v_max": ("Highest GPU voltage", "V", 0.012),
    "clk_at_vmax": ("GPU clock at that voltage", "MHz", 35.0),
    "power_limit": ("GPU power limit", "W", 15.0),
    "cpu_boost": ("Fastest CPU core", "MHz", 60.0),
}


def extract(series, metrics, ctx, cfg):
    load = series.get("gpu_load")
    if load is None:
        return None
    busy = np.isfinite(load) & (load >= max(80, cfg.get("gpu_load_threshold", 70)))
    if busy.sum() < 20:
        return None
    fp = {}
    mc = series.get("gpu_mem_clock")
    if mc is not None and np.isfinite(mc[busy]).sum() >= 10:
        fp["mem_clock"] = float(np.nanmedian(mc[busy]))
    v = series.get("gpu_voltage")
    clk = series.get("gpu_clock") if "gpu_clock" in series else series.get("gpu_eff_clock")
    if v is not None and np.isfinite(v[busy]).sum() >= 10:
        vb = v[busy]
        vb = vb[np.isfinite(vb)]
        vmax = float(np.percentile(vb, 99, method="nearest"))
        fp["v_max"] = vmax
        if clk is not None:
            top = busy & np.isfinite(v) & (v >= vmax - 0.006) & np.isfinite(clk)
            if top.sum() >= 3:
                fp["clk_at_vmax"] = float(np.nanmedian(clk[top]))
    if ctx and ctx.get("power_limit_w"):
        fp["power_limit"] = float(ctx["power_limit_w"])
    cm = (metrics or {}).get("cpu_core_max") or {}
    if cm.get("p99"):
        fp["cpu_boost"] = float(cm["p99"])
    return {k: round(v, 3 if k == "v_max" else 0) for k, v in fp.items()} or None


def distance(fp, sig):
    terms = [((fp[k] - sig[k]) / FEATURES[k][2]) ** 2 for k in FEATURES if k in fp and k in sig]
    if len(terms) < 2:
        return None
    return (sum(terms) / len(terms)) ** 0.5


def signatures(rows, exclude_id=None):
    """Median fingerprint per profile, from sessions whose tag the user chose (not auto-corrected ones)."""
    by = {}
    for s in rows:
        if s["id"] == exclude_id or s.get("excluded"):
            continue
        fp = ((s.get("summary") or {}).get("fingerprint")) or None
        if not fp or (s.get("profile_source") == "auto"):
            continue
        by.setdefault(s["profile"] or "Default", []).append(fp)
    out = {}
    for prof, fps in by.items():
        sig = {}
        for k in FEATURES:
            vals = [f[k] for f in fps if k in f]
            if vals:
                sig[k] = statistics.median(vals)
        out[prof] = {"sig": sig, "n": len(fps)}
    return out


def classify(fp, active, sigs):
    """Decide whether the session's tag looks right. Returns a dict describing the decision."""
    if not fp or not sigs:
        return {"decision": "keep"}
    d = {p: distance(fp, s["sig"]) for p, s in sigs.items()}
    d = {p: x for p, x in d.items() if x is not None}
    if not d:
        return {"decision": "keep"}
    ranked = sorted(d.items(), key=lambda kv: kv[1])
    best, best_d = ranked[0]
    second_d = ranked[1][1] if len(ranked) > 1 else 99
    act_d = d.get(active)
    if act_d is None:                 # the active profile hasn't learned a fingerprint yet - trust the user
        return {"decision": "keep", "distances": d}
    if act_d <= 2.5:
        return {"decision": "keep", "distances": d}
    if best != active and best_d <= 1.2 and second_d >= best_d + 0.8:
        return {"decision": "retag", "to": best, "distances": d}
    return {"decision": "mismatch", "distances": d}


def describe(fp):
    if not fp:
        return ""
    bits = []
    if "mem_clock" in fp:
        bits.append(f"memory {fp['mem_clock']:.0f} MHz")
    if "v_max" in fp:
        bits.append(f"max {fp['v_max']:.3f} V")
    if "clk_at_vmax" in fp:
        bits.append(f"{fp['clk_at_vmax']:.0f} MHz at that voltage")
    if "power_limit" in fp:
        bits.append(f"{fp['power_limit']:.0f} W power limit")
    if "cpu_boost" in fp:
        bits.append(f"CPU up to {fp['cpu_boost']:.0f} MHz")
    return ", ".join(bits)
