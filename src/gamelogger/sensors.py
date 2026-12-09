"""Map HWiNFO's hundreds of columns onto the handful of metrics that matter, and summarise them.

Patterns are matched against the sensor NAME (case-insensitive). GPU metrics are restricted to the main
(highest-power) GPU so an integrated GPU never gets picked. NVIDIA, AMD Radeon and Intel Arc cards and AMD and Intel
CPUs are covered; edit METRICS to add or tweak sensors.
"""
import re

import numpy as np

# key, label, unit, name patterns (first match wins), scope, kind
#   scope: gpu (main GPU groups only) / cpu / any
#   kind:  value (avg/max/min/p95) / flag (Yes/No -> % of time) / min (care about the lowest) / meanall (mean of all matching)
METRICS = [
    ("gpu_temp", "GPU temperature", "°C", [r"^GPU Temperature"], "gpu", "value"),
    ("gpu_hotspot", "GPU hot spot", "°C", [r"^GPU Hot ?Spot Temperature"], "gpu", "value"),
    ("gpu_mem_temp", "GPU memory junction", "°C", [r"^GPU Memory Junction Temperature", r"^GPU Memory Temperature"], "gpu", "value"),
    ("gpu_clock", "GPU clock", "MHz", [r"^GPU Clock \["], "gpu", "value"),
    ("gpu_eff_clock", "GPU effective clock", "MHz", [r"^GPU Effective Clock"], "gpu", "value"),
    ("gpu_mem_clock", "GPU memory clock", "MHz", [r"^GPU Memory Clock"], "gpu", "value"),
    ("gpu_voltage", "GPU core voltage", "V", [r"^GPU Core Voltage", r"^GPU Core \(NVVDD\) Output Voltage"], "gpu", "value"),
    ("gpu_power", "GPU power", "W", [r"^GPU Power \[W\]", r"^Total Board Power", r"^GPU ASIC Power", r"^GPU PPT \[W\]",
                                     r"^Total Graphics Power", r"^GPU Power"], "gpu", "value"),
    ("gpu_power_pct", "GPU power (% of TDP)", "%", [r"^Total GPU Power \[% of TDP\]", r"^Total GPU Power"], "gpu", "value"),
    ("gpu_load", "GPU load", "%", [r"^GPU Core Load", r"^GPU Utilization", r"^GPU D3D Usage"], "gpu", "value"),
    ("gpu_vram", "VRAM in use", "MB", [r"^GPU Memory Allocated", r"^GPU D3D Memory Dedicated", r"^GPU Memory Used",
                                       r"^GPU Memory Usage \[MB\]"], "gpu", "value"),
    ("gpu_fan", "GPU fan", "RPM", [r"^GPU Fan ?1? \[RPM\]", r"^GPU Fan"], "gpu", "value"),
    ("gpu_16pin_v", "GPU 12 V input", "V", [r"16-?pin.*Voltage", r"12V-?HPWR.*Voltage", r"12V-?2x6.*Voltage",
                                             r"8-?pin #?1.*Voltage", r"^GPU Input Voltage"], "gpu", "min"),
    ("gpu_pcie_v", "PCIe slot 12 V", "V", [r"PCIe \+12V Input Voltage"], "gpu", "min"),
    ("gpu_pcie_speed", "PCIe link speed", "GT/s", [r"^PCIe Link Speed"], "gpu", "value"),
    ("lim_power", "Power limit active", "%", [r"^Performance Limit - Power"], "gpu", "flag"),
    ("lim_thermal", "Thermal limit active", "%", [r"^Performance Limit - Thermal"], "gpu", "flag"),
    ("lim_rel_volt", "Reliability voltage limit", "%", [r"^Performance Limit - Reliability Voltage"], "gpu", "flag"),
    ("lim_max_volt", "Max operating voltage limit", "%", [r"^Performance Limit - Max Operating Voltage"], "gpu", "flag"),
    ("lim_util", "Utilisation limit", "%", [r"^Performance Limit - Utilization"], "gpu", "flag"),

    ("cpu_temp", "CPU temperature", "°C", [r"^CPU \(Tctl/Tdie\)", r"^CPU Package \[", r"^CPU Die \(average\)", r"^Core Max"], "any", "value"),
    ("cpu_ccd_temp", "CPU CCD temperature", "°C", [r"^CPU CCD1 \(Tdie\)", r"^CPU CCD"], "any", "value"),
    ("cpu_power", "CPU package power", "W", [r"^CPU Package Power", r"^CPU PPT \[W\]"], "any", "value"),
    ("cpu_eff_clock", "CPU effective clock (avg)", "MHz", [r"^Average Effective Clock", r"^Core Effective Clocks"], "any", "value"),
    ("cpu_clock", "CPU core clock (avg)", "MHz", [r"^Core Clocks \(avg\)"], "any", "value"),
    ("cpu_usage", "CPU usage", "%", [r"^Total CPU Usage"], "any", "value"),
    ("cpu_max_thread", "Busiest CPU thread", "%", [r"^Max CPU/Thread Usage"], "any", "value"),
    ("cpu_vcore", "CPU core voltage", "V", [r"^CPU Core Voltage \(SVI3 TFN\)", r"^CPU Core Voltage", r"^Vcore"], "any", "value"),
    ("cpu_ppt_pct", "CPU PPT limit used", "%", [r"^CPU PPT Limit"], "any", "value"),
    ("ram_used", "System RAM used", "MB", [r"^Physical Memory Used"], "any", "value"),
    ("ram_load", "System RAM load", "%", [r"^Physical Memory Load"], "any", "value"),
    ("commit", "Virtual memory committed", "MB", [r"^Virtual Memory Committed"], "any", "value"),
]
FALLBACK_MEANALL = {"cpu_eff_clock": r"^(?:[PE]-)?[Cc]ore \d+ (T0 )?Effective Clock"}    # Intel: "P-core 0", "E-core 8"
THROTTLE_FLAGS = r"Thermal Throttling|PROCHOT"

GPU_IDX_RE = re.compile(r"GPU \[#(\d+)\]")


def _main_gpu_prefix(cols):
    """Pick the GPU group with the highest average power (falls back to load)."""
    best, best_v = None, -1
    for c in cols:
        m = GPU_IDX_RE.search(c.group)
        if not m:
            continue
        if re.match(r"(?i)^(GPU Power|Total Board Power|GPU ASIC Power|GPU PPT|Total Graphics Power|GPU Core Load|GPU Utilization)", c.name):
            v = np.nanmean(c.values) if np.isfinite(c.values).any() else -1
            if v > best_v:
                best, best_v = m.group(0), v
    return best


def find_columns(hw):
    """-> {metric_key: Column}, plus extras."""
    cols = hw.columns
    gpu_prefix = _main_gpu_prefix(cols)
    mapping = {}
    for key, label, unit, pats, scope, kind in METRICS:
        pool = cols
        if scope == "gpu" and gpu_prefix:
            pool = [c for c in cols if gpu_prefix in c.group] or cols
        elif scope == "gpu":
            pool = [c for c in cols if not re.search(r"(?i)radeon\(tm\) graphics|intel.*graphics", c.group)]
        for pat in pats:
            rx = re.compile(pat, re.I)
            hits = [c for c in pool if rx.search(c.name) and np.isfinite(c.values).any()]
            if hits:
                # duplicates without group info: take the busiest
                mapping[key] = max(hits, key=lambda c: np.nanmean(c.values)) if scope == "gpu" and not gpu_prefix else hits[0]
                break
    for key, pat in FALLBACK_MEANALL.items():
        if key not in mapping:
            hits = [c for c in cols if re.search(pat, c.name, re.I)]
            if hits:
                mapping[key] = ("meanall", hits)
    return mapping, gpu_prefix


PIN_RE = re.compile(r"(?i)\bpin\s*#?\s*\d+\b")          # "Pin 1 Current", "12V-2x6 Pin #3 Current"
NOT_PIN_RE = re.compile(r"(?i)total|avg|average|sum|imbalance")
PIN_RATING_A = 9.2          # 12V-2x6 per-pin rating
PIN_LOADED_A = 3.0          # balance only means something once the average pin carries this much (~215 W)


def _is_f(unit):
    return bool(re.search(r"°?\s*F\s*$", str(unit or ""), re.I))


def _to_c(vals, unit):
    return (vals - 32.0) * (5.0 / 9.0) if _is_f(unit) else vals


def _connector_columns(cols):
    """Per-pin 12V currents only (WireView Pro II, ASUS Astral...). Totals and averages are not pins."""
    pins = [c for c in cols if c.unit == "A" and PIN_RE.search(c.name) and not NOT_PIN_RE.search(c.name)
            and np.isfinite(c.values).any()]
    wv_temp = [c for c in cols if "wireview" in c.group.lower() and re.search(r"°?\s*[CF]\s*$", c.unit or "", re.I)]
    wv_power = [c for c in cols if "wireview" in c.group.lower() and c.unit == "W"]
    return pins, wv_temp, wv_power


def _stats(v, load_mask=None):
    f = v[np.isfinite(v)]
    if f.size == 0:
        return None
    s = {"avg": float(np.mean(f)), "min": float(np.min(f)), "max": float(np.max(f)),
         "p95": float(np.percentile(f, 95))}
    if load_mask is not None:
        lv = v[load_mask & np.isfinite(v)]
        if lv.size >= 5:
            s["load_avg"] = float(np.mean(lv))
    return s


def summarise(hw, cfg):
    mapping, gpu_prefix = find_columns(hw)
    out = {"metrics": {}, "matched": {}, "gpu_group": gpu_prefix, "samples": int(len(hw.times)),
           "sample_interval_s": round(hw.sample_interval_s, 2)}
    series = {}

    def values(entry):
        if isinstance(entry, tuple):
            return np.nanmean(np.vstack([c.values for c in entry[1]]), axis=0)
        return entry.values

    load_mask = None
    if "gpu_load" in mapping:
        load_mask = values(mapping["gpu_load"]) >= cfg.get("gpu_load_threshold", 70)
    meta = {m[0]: m for m in METRICS}
    for key, entry in mapping.items():
        _, label, unit, _, _, kind = meta[key]
        v = values(entry)
        if unit == "°C" and not isinstance(entry, tuple):
            v = _to_c(v, entry.unit)
        series[key] = v
        out["matched"][key] = entry.label if not isinstance(entry, tuple) else f"mean of {len(entry[1])} columns"
        if kind == "flag":
            f = v[np.isfinite(v)]
            if f.size:
                out["metrics"][key] = {"label": label, "unit": "%", "pct": float(np.mean(f > 0.5) * 100)}
            continue
        st = _stats(v, load_mask)
        if st:
            st.update(label=label, unit=unit, kind=kind)
            out["metrics"][key] = st

    # every drive's read rate added up: for the stutter-cause check (streaming shows up as disk reads)
    reads = [c for c in hw.columns if c.group.lower().startswith("drive") and re.match(r"(?i)read rate", c.name)]
    if reads:
        v = np.nansum(np.vstack([np.where(np.isfinite(c.values), c.values, 0.0) for c in reads]), axis=0)
        series["disk_read"] = v
        st = _stats(v, load_mask)
        if st:
            st.update(label="Disk reads (all drives)", unit="MB/s", kind="value")
            out["metrics"]["disk_read"] = st

    thr = [c for c in hw.columns if re.search(THROTTLE_FLAGS, c.name, re.I)]
    if thr:
        any_thr = np.nanmax(np.vstack([c.values for c in thr]), axis=0)
        out["metrics"]["cpu_throttle"] = {"label": "CPU thermal throttling", "unit": "%",
                                          "pct": float(np.nanmean(any_thr > 0.5) * 100)}

    pins, wv_temp, wv_power = _connector_columns(hw.columns)
    if pins:
        m = np.vstack([c.values for c in pins])
        with np.errstate(all="ignore"):
            per_row_max = np.nanmax(m, axis=0)
            spread = per_row_max - np.nanmin(m, axis=0)
            mean_pin = np.nanmean(m, axis=0)
        loaded = np.isfinite(mean_pin) & (mean_pin >= PIN_LOADED_A)
        series["conn_pin_max"] = per_row_max
        pm = dict(_stats(per_row_max) or {}, label="Highest 12V pin current", unit="A", kind="value", pins=len(pins))
        fin = np.isfinite(per_row_max)
        if fin.any():                           # how long the busiest pin spent over its rating
            pm["over_rating_s"] = round(float(np.sum(per_row_max[fin] > PIN_RATING_A)) * float(hw.sample_interval_s or 1), 1)
        out["metrics"]["conn_pin_max"] = pm
        # the gap between the busiest and quietest pin; "while busy" (load_avg) is with the average pin over PIN_LOADED_A,
        # since at idle the pins carry a fraction of an amp and the gap shrinks with them
        out["metrics"]["conn_pin_spread"] = dict(_stats(spread, loaded) or {}, label="Gap, busiest to quietest pin",
                                                 unit="A", kind="value")
        # how far the busiest pin sits above the average pin, in %: the same measure as the live pin-balance alert,
        # and it doesn't change with the wattage, so games and power limits compare directly
        with np.errstate(all="ignore"):
            bal = np.where(loaded, (per_row_max / mean_pin - 1) * 100, np.nan)
        st = _stats(bal)
        if st and int(loaded.sum()) >= 5:
            out["metrics"]["conn_pin_balance"] = dict(st, label="Busiest pin above the average pin", unit="%",
                                                      kind="value", seconds=round(float(loaded.sum()) * float(hw.sample_interval_s or 1)))
        per_pin = []
        for c in pins:                          # each pin on its own, for the connector card
            f = c.values[np.isfinite(c.values)]
            mm = re.search(r"(?i)pin\s*#?\s*(\d+)", c.name)
            if f.size:
                per_pin.append({"pin": int(mm.group(1)) if mm else 0, "label": f"Pin {mm.group(1)}" if mm else c.name,
                                "group": c.group, "avg": round(float(np.mean(f)), 2), "max": round(float(np.max(f)), 2)})
        if len(per_pin) >= 2:
            if len({p["label"] for p in per_pin}) < len(per_pin):   # two devices reporting pins: say which is which
                for p in per_pin:
                    p["label"] = f"{p['group'].split(':')[0].strip()[:14]} {p['label'].lower()}".strip()
            per_pin.sort(key=lambda p: (p["group"], p["pin"]))
            out["conn_pins"] = [{k: p[k] for k in ("label", "avg", "max")} for p in per_pin]
    if wv_temp:
        v = np.nanmax(np.vstack([_to_c(c.values, c.unit) for c in wv_temp]), axis=0)
        out["metrics"]["conn_temp"] = dict(_stats(v) or {}, label="Connector temperature (WireView)", unit="°C", kind="value")
    if wv_power:
        tot = [c for c in wv_power if re.search(r"(?i)total", c.name)] or wv_power
        v = tot[0].values
        out["metrics"]["conn_power"] = dict(_stats(v) or {}, label="Connector power (WireView)", unit="W", kind="value")
    # the WireView's own alarms (over-current, imbalance, temperature/power limit) - any 'Yes' is worth knowing
    faults = sorted({re.sub(r"\s*\[.*$", "", c.name) for c in hw.columns
                     if "wireview" in c.group.lower() and re.search(r"(?i)exceeded|imbalance|fault", c.name)
                     and np.nanmax(np.where(np.isfinite(c.values), c.values, 0)) > 0.5})
    if faults:
        out["conn_faults"] = faults

    # CPU: highest core clock per sample (shows how high it boosts) and per-core peaks; Intel names "P-core 0", "E-core 8"
    core_clk = [c for c in hw.columns if re.search(r"^(?:[PE]-)?[Cc]ore \d+ Clock", c.name) and np.isfinite(c.values).any()]
    if core_clk:
        v = np.nanmax(np.vstack([c.values for c in core_clk]), axis=0)
        series["cpu_core_max"] = v
        st = _stats(v)
        if st:
            st.update(label="Fastest CPU core clock", unit="MHz", kind="value", p99=float(np.nanpercentile(v, 99)))
            out["metrics"]["cpu_core_max"] = st
    core_eff = []
    for c in hw.columns:
        m = re.search(r"^(?:[PE]-)?[Cc]ore (\d+) (?:T0 )?Effective Clock", c.name)        # Intel: "P-core 0", "E-core 8"
        if m and np.isfinite(c.values).any():
            core_eff.append((int(m.group(1)), float(np.nanpercentile(c.values, 99)), float(np.nanmean(c.values))))
    if core_eff:
        core_eff.sort()
        out["cpu_cores"] = [{"core": i, "peak": round(p, 0), "avg": round(a, 0)} for i, p, a in core_eff]

    if load_mask is not None:
        out["load_share_pct"] = float(np.mean(load_mask) * 100)
    out["vf"] = vf_samples(series, load_mask)
    res = vf_residency(series, load_mask)
    if res:
        out["vf_residency"] = res
    return out, series


def vf_residency(series, load_mask, step=0.005):
    """Where the GPU actually sat on its V/F curve while busy: share of time at each voltage point (5 mV steps)
    with the clock it ran there. Points under 0.5% of the time are folded into their neighbour."""
    v = series.get("gpu_voltage")
    clk = series.get("gpu_clock") if "gpu_clock" in series else series.get("gpu_eff_clock")
    if v is None or clk is None:
        return None
    m = np.isfinite(v) & np.isfinite(clk) & (v > 0.4) & (clk > 300)
    if load_mask is not None and (m & load_mask).sum() >= 20:
        m &= load_mask
    if m.sum() < 20:
        return None
    vb = np.round(v[m] / step) * step
    c = clk[m]
    pts = []
    for b in np.unique(vb):
        sel = vb == b
        pts.append({"v": round(float(b), 3), "pct": float(sel.mean() * 100), "clk": round(float(np.median(c[sel]))),
                    "clk_min": round(float(np.min(c[sel]))), "clk_max": round(float(np.max(c[sel])))})
    keep = [p for p in pts if p["pct"] >= 0.5]
    if not keep:
        return None
    tot = sum(p["pct"] for p in keep)
    for p in keep:
        p["pct"] = round(p["pct"] / tot * 100, 1)
    return keep


def vf_samples(series, load_mask, max_points=700):
    """(voltage, clock) pairs while the GPU was busy - the V/F curve the card actually ran."""
    clk = series.get("gpu_clock") if "gpu_clock" in series else series.get("gpu_eff_clock")
    v = series.get("gpu_voltage")
    if clk is None or v is None:
        return None
    ok = np.isfinite(clk) & np.isfinite(v) & (v > 0.5)
    if load_mask is not None:
        ok &= load_mask
    idx = np.nonzero(ok)[0]
    if idx.size < 10:
        return None
    if idx.size > max_points:
        idx = idx[np.linspace(0, idx.size - 1, max_points).astype(int)]
    pw = series.get("gpu_power")
    return {"v": [round(float(v[i]), 3) for i in idx], "clk": [round(float(clk[i]), 0) for i in idx],
            "w": [None if pw is None or not np.isfinite(pw[i]) else round(float(pw[i]), 0) for i in idx]}


TIMESERIES_KEYS = ["gpu_clock", "gpu_eff_clock", "gpu_power", "gpu_temp", "gpu_mem_temp", "gpu_hotspot",
                   "gpu_voltage", "gpu_load", "gpu_vram", "gpu_mem_clock", "cpu_temp", "cpu_power", "cpu_usage",
                   "cpu_max_thread", "cpu_eff_clock", "cpu_core_max", "ram_used", "conn_pin_max", "disk_read", "lim_power",
                   "lim_thermal", "lim_rel_volt", "lim_max_volt", "lim_util"]


def whole_session_peaks(sens, whole):
    """Connector numbers take their peaks from the whole recording, not just the counted part: the counted part
    leaves out the first and last minute and a half for the fps numbers, but a pin spiking while a level loads or
    just before you quit still matters. Averages stay on the counted part."""
    wm, sm = (whole or {}).get("metrics") or {}, (sens or {}).get("metrics") or {}
    for k in ("conn_pin_max", "conn_pin_spread", "conn_pin_balance", "conn_temp", "conn_power"):
        if k in wm and k in sm and wm[k].get("max") is not None:
            sm[k]["max"] = max(sm[k].get("max", wm[k]["max"]), wm[k]["max"])
            sm[k]["peak_whole"] = True
    if "conn_pin_max" in sm and "over_rating_s" in (wm.get("conn_pin_max") or {}):
        sm["conn_pin_max"]["over_rating_s"] = wm["conn_pin_max"]["over_rating_s"]
    wp = {p["label"]: p["max"] for p in (whole or {}).get("conn_pins") or []}
    for p in (sens or {}).get("conn_pins") or []:
        if p["label"] in wp:
            p["max"] = max(p["max"], wp[p["label"]])
    if (whole or {}).get("conn_faults"):
        sens["conn_faults"] = sorted(set(sens.get("conn_faults") or []) | set(whole["conn_faults"]))
    return sens


PEAK_KEYS = {"conn_pin_max"}    # long sessions are thinned for the charts: these keep each bucket's peak, not its average
PREC3_KEYS = {"gpu_voltage", "cpu_vcore"}


def timeseries(hw, series, t0, max_points=1500):
    t = hw.times - t0
    n = len(t)
    step = max(1, int(np.ceil(n / max_points)))
    sel = slice(0, n, step)
    out = {"t": [round(float(x), 1) for x in t[sel]]}
    for k in TIMESERIES_KEYS:
        if k in series:
            v = series[k]
            if step > 1:   # average within each bucket so spikes aren't randomly sampled (peak keys keep the peak)
                pad = (-len(v)) % step
                vv = np.concatenate([v, np.full(pad, np.nan)]).reshape(-1, step)
                with np.errstate(all="ignore"):
                    v = np.nanmax(vv, axis=1) if k in PEAK_KEYS else np.nanmean(vv, axis=1)
            dec = 3 if k in PREC3_KEYS else 2
            out[k] = [None if not np.isfinite(x) else round(float(x), dec) for x in v[:len(out["t"])]]
    return out


# ------------------------------------------------------------------ any sensor (custom graphs and alerts)
def catalog(hw):
    """Every sensor in a HWiNFO log: [{i, group, name, unit, occ, min, avg, max}]. 'occ' tells apart sensors with
    the same name (two "GPU Temperature [°C]" columns: occ 0 and 1), which is how the live log is matched."""
    occ, out = {}, []
    for i, c in enumerate(hw.columns):
        n = occ.get(c.name, 0)
        occ[c.name] = n + 1
        v = c.values[np.isfinite(c.values)]
        if not v.size:
            continue
        out.append({"i": i, "group": c.group, "name": c.name, "unit": c.unit, "occ": n,
                    "min": round(float(v.min()), 3), "avg": round(float(v.mean()), 3), "max": round(float(v.max()), 3)})
    return out


def find_ref(hw, ref):
    """Column for {name, group, occ}: by group and name when the group is known, else by name and occurrence."""
    if not isinstance(ref, dict):          # a malformed request: report the sensor as not found instead of failing
        return None
    name, group, want = (ref.get("name") or "").strip(), (ref.get("group") or "").strip(), int(ref.get("occ", 0) or 0)
    same = [c for c in hw.columns if c.name.strip() == name]
    if not same:
        return None
    if group:
        g = [c for c in same if c.group.strip() == group]
        if g:
            return g[min(want, len(g) - 1)] if len(g) > 1 else g[0]
    return same[min(want, len(same) - 1)]


def series_for(hw, refs, t0, max_points=1500):
    """Chart data for chosen sensors, averaged into at most max_points buckets like timeseries()."""
    t = hw.times - t0
    n = len(t)
    step = max(1, int(np.ceil(n / max_points)))
    out = {"t": [round(float(x), 1) for x in t[::step]], "series": []}
    for r in refs:
        c = find_ref(hw, r)
        if c is None:
            out["series"].append({"ref": r, "found": False, "values": []})
            continue
        v = c.values.astype(float)
        if step > 1:
            pad = (-len(v)) % step
            vv = np.concatenate([v, np.full(pad, np.nan)]).reshape(-1, step)
            with np.errstate(all="ignore"):
                v = np.nanmean(vv, axis=1)
        out["series"].append({"ref": r, "found": True, "group": c.group, "name": c.name, "unit": c.unit,
                              "values": [None if not np.isfinite(x) else round(float(x), 3) for x in v[:len(out["t"])]]})
    return out
