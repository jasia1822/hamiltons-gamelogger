"""What the frame numbers should and shouldn't count, and what's behind the stutter.

- find_exclusions: stretches that aren't gameplay (alt-tab, locked 30/60 fps cutscenes, uncapped menus, pause and
                   map screens held at the cap with the GPU nearly idle).
- stutter_causes:  for every stutter moment, did the CPU or the GPU take the extra time, and did it come with disk
                   reads (streaming) or a jump in VRAM?
- latency:         display latency, from the moment the game starts a frame to it being on screen.
- input_to_photon: PresentMon's mouse/keyboard input-to-photon, only when it means something.
- present_modes:   how the frames reached the screen (independent flip vs Windows compositing).

Everything works on 'counted' frames only; times are seconds since the session started."""
import numpy as np

CUTSCENE_LOCKS = (30.0, 60.0)
PAUSE_SHARE = 0.25          # 'paused': GPU busy below a quarter of its usual time per frame...
PAUSE_MIN_BUCKETS = 15      # ... for 15 two-second buckets (30 s) in a row...
PAUSE_MIN_TYPICAL_MS = 2.0  # ... in a game where the GPU normally works at least 2 ms a frame
MODE_NAMES = {0: "Independent flip", 1: "Composed flip", 2: "Composed copy", 3: "Legacy flip", 4: "Other"}


# ------------------------------------------------------------------ gameplay-only
def _runs(mask, min_len):
    """[(i0, i1)] of True runs at least min_len long (i1 exclusive)."""
    if not mask.size:
        return []
    d = np.diff(np.r_[0, mask.astype(np.int8), 0])
    starts, ends = np.nonzero(d == 1)[0], np.nonzero(d == -1)[0]
    return [(int(a), int(b)) for a, b in zip(starts, ends) if b - a >= min_len]


def find_exclusions(pm, meta, window, cfg):
    """Stretches inside the counted window that aren't gameplay. Conservative on purpose: when in doubt, it counts.
    Manual exclusions saved by the user on the session page are always honoured.
    -> [{"t0", "t1", "why"}] (seconds since session start)"""
    out = []
    w0, w1 = window
    for e in meta.get("manual_exclusions") or []:
        try:
            a, b = float(e["t0"]), float(e["t1"])
        except (KeyError, TypeError, ValueError):
            continue
        if b > a + 0.5:
            out.append({"t0": round(a, 1), "t1": round(b, 1), "why": "manual"})
    if not cfg.get("gameplay_only", True):
        out.sort(key=lambda x: x["t0"])
        return out
    for a, b in meta.get("background") or []:            # the game wasn't the active window (alt-tab, overlay)
        a, b = max(a, w0), min(b, w1)
        if b - a >= 4:
            out.append({"t0": round(a, 1), "t1": round(b, 1), "why": "alt_tab"})
    t, ft = pm.get("t"), pm.get("ft")
    if t is None or ft is None or len(ft) < 600:
        out.sort(key=lambda x: x["t0"])
        return out
    ok = np.isfinite(ft) & (ft > 0) & (ft < 1000) & (t >= w0) & (t <= w1)
    gb = pm.get("gpu_busy")
    gb = gb[ok] if isinstance(gb, np.ndarray) and len(gb) == len(ok) else None
    t, ft = t[ok], ft[ok]
    if t.size < 600:
        out.sort(key=lambda x: x["t0"])
        return out
    # 2-second buckets: frames per second and how evenly they came
    b = np.floor((t - t[0]) / 2.0).astype(int)
    nb = int(b.max()) + 1
    cnt = np.bincount(b, minlength=nb)
    tot = np.bincount(b, weights=ft, minlength=nb)
    with np.errstate(divide="ignore", invalid="ignore"):
        fps = np.where(tot > 0, cnt / (tot / 1000.0), np.nan)
    good = np.isfinite(fps) & (cnt >= 10)
    if good.sum() < 20:
        out.sort(key=lambda x: x["t0"])
        return out
    typical = float(np.median(fps[good]))
    upper = float(np.percentile(fps[good], 75))      # gameplay pace even if cutscenes take up half the session
    t_b = t[0] + np.arange(nb) * 2.0
    # locked 30 / 60 fps for 10 s or more while the game normally runs much faster: a cutscene
    for lock in CUTSCENE_LOCKS:
        if upper < lock * 1.45:
            continue
        m = good & (np.abs(fps - lock) <= 1.2)
        for i0, i1 in _runs(m, 5):
            out.append({"t0": round(float(t_b[i0]), 1), "t1": round(float(t_b[i1 - 1] + 2.0), 1),
                        "why": f"cutscene_{int(lock)}"})
    # far faster than the game normally runs, for 10 s or more: an uncapped menu or loading screen
    hi = max(2.5 * typical, 300.0)
    for i0, i1 in _runs(good & (fps >= hi), 5):
        out.append({"t0": round(float(t_b[i0]), 1), "t1": round(float(t_b[i1 - 1] + 2.0), 1), "why": "menu"})
    # the GPU nearly idle for 30 s or more while frames keep coming at the usual pace: a pause, map or menu screen
    # held at your frame cap. It would count as perfectly smooth play and pull the power to hold the cap down.
    if gb is not None and np.isfinite(gb).sum() > 0.5 * gb.size:
        fin = np.isfinite(gb)
        gcnt = np.bincount(b[fin], minlength=nb)
        gsum = np.bincount(b[fin], weights=gb[fin], minlength=nb)
        with np.errstate(divide="ignore", invalid="ignore"):
            gbb = np.where(gcnt >= 10, gsum / gcnt, np.nan)
        gok = good & np.isfinite(gbb)
        if gok.sum() >= 20:
            typ_gb = float(np.median(gbb[gok]))
            if typ_gb >= PAUSE_MIN_TYPICAL_MS:
                idle = gok & (gbb < PAUSE_SHARE * typ_gb) & (fps >= 0.5 * typical)
                for i0, i1 in _runs(idle, PAUSE_MIN_BUCKETS):
                    out.append({"t0": round(float(t_b[i0]), 1), "t1": round(float(t_b[i1 - 1] + 2.0), 1), "why": "paused"})
    out.sort(key=lambda x: x["t0"])
    return out


WHY_TEXT = {"alt_tab": "Not the active window (alt-tab or overlay)", "cutscene_30": "Locked at 30 fps (cutscene)",
            "cutscene_60": "Locked at 60 fps (cutscene)", "menu": "Very high frame rate (menu or loading screen)",
            "paused": "GPU nearly idle (paused, map or menu screen)", "manual": "Excluded by you"}


# ------------------------------------------------------------------ stutter causes
def _rmed(x, n=61):
    from .frames import rolling_median
    v = np.where(np.isfinite(x), x, np.nanmedian(x) if np.isfinite(x).any() else 0.0)
    return rolling_median(v, n)


def stutter_causes(t, ft, local, hitch, cols, hw=None):
    """cols: per-frame arrays for the counted frames (cpu_busy, gpu_busy, cpu_wait, may be missing).
    hw: {"t": sample times (s since start), "disk_read": MB/s, "gpu_vram": MB} from HWiNFO, or None; may also hold
    "kernel": {"t", "core", "thr"} - the busiest core's driver time four times a second (kernel.py)."""
    starts = np.nonzero(hitch & ~np.r_[False, hitch[:-1]])[0]
    if starts.size < 3:
        return None
    # the worst frame of each stutter moment
    ends = np.r_[starts[1:], ft.size]
    idx = np.array([s + int(np.argmax(ft[s:min(e, s + 8)])) for s, e in zip(starts, ends)])
    d_ft = ft[idx] - local[idx]
    comp = {}
    for k in ("cpu_busy", "gpu_busy", "cpu_wait"):
        v = cols.get(k)
        if v is not None and np.isfinite(v).sum() > 0.5 * v.size:
            comp[k] = (v[idx] - _rmed(v)[idx])
    kind = np.full(idx.size, "unclear", dtype=object)
    if "cpu_busy" in comp and "gpu_busy" in comp:
        dc, dg = comp["cpu_busy"], comp["gpu_busy"]
        dw = comp.get("cpu_wait", np.zeros_like(dc))
        kind[(dc >= 0.5 * d_ft) & (dc >= dg)] = "cpu"
        kind[(kind == "unclear") & (dg >= 0.5 * d_ft)] = "gpu"
        kind[(kind == "unclear") & (dw >= 0.5 * d_ft)] = "wait"
    out = {"events": int(idx.size), "classified": "cpu_busy" in comp and "gpu_busy" in comp,
           "cpu": int((kind == "cpu").sum()), "gpu": int((kind == "gpu").sum()),
           "wait": int((kind == "wait").sum()), "unclear": int((kind == "unclear").sum())}
    disk_hit = np.zeros(idx.size, dtype=bool)
    vram_hit = np.zeros(idx.size, dtype=bool)
    if hw and hw.get("t") is not None and len(hw["t"]) >= 10:
        st = np.asarray(hw["t"], dtype=float)
        j = np.clip(np.searchsorted(st, t[idx], side="left"), 0, st.size - 1)   # the sample covering the hitch
        dr = hw.get("disk_read")
        if dr is not None and np.isfinite(dr).sum() >= 10:
            dr = np.nan_to_num(np.asarray(dr, dtype=float))
            thr = max(40.0, 4.0 * float(np.median(dr)))
            near = np.maximum(dr[j], dr[np.clip(j + 1, 0, dr.size - 1)])
            disk_hit = near >= thr
            out["disk_threshold"] = round(thr)
        vr = hw.get("gpu_vram")
        if vr is not None and np.isfinite(vr).sum() >= 10:
            vr = np.asarray(vr, dtype=float)
            noise = float(np.nanmedian(np.abs(np.diff(vr)))) if vr.size > 2 else 0.0
            jump = vr[np.clip(j + 1, 0, vr.size - 1)] - vr[np.clip(j - 2, 0, vr.size - 1)]
            vram_hit = np.nan_to_num(jump) >= max(512.0, 8 * noise)
    drv_hit = np.zeros(idx.size, dtype=bool)
    kd = (hw or {}).get("kernel")
    if kd and kd.get("t") is not None and len(kd["t"]) >= 20:
        kt, kc = np.asarray(kd["t"], dtype=float), np.asarray(kd["core"], dtype=float)
        j = np.clip(np.searchsorted(kt, t[idx], side="left"), 0, kt.size - 1)   # the quarter second holding the hitch
        near = np.maximum(kc[j], kc[np.clip(j - 1, 0, kc.size - 1)])
        drv_hit = (near >= kd["thr"]) & (np.abs(kt[j] - t[idx]) < 1.0)
        out["driver_threshold"] = round(float(kd["thr"]), 1)
    out["with_disk"] = int(disk_hit.sum())
    out["with_vram"] = int(vram_hit.sum())
    out["with_driver"] = int(drv_hit.sum())
    worst = idx[np.argsort(ft[idx])[::-1][:12]]
    pos = {int(v): i for i, v in enumerate(idx)}
    out["worst"] = [{"t": round(float(t[i]), 2), "ms": round(float(ft[i]), 1), "normal_ms": round(float(local[i]), 1),
                     "kind": str(kind[pos[int(i)]]), "disk": bool(disk_hit[pos[int(i)]]),
                     "vram": bool(vram_hit[pos[int(i)]]), "driver": bool(drv_hit[pos[int(i)]])}
                    for i in sorted(worst, key=lambda i: t[i])]
    n = idx.size
    shares = {"disk": out["with_disk"] / n, "cpu": out["cpu"] / n, "gpu": out["gpu"] / n, "wait": out["wait"] / n,
              "vram": out["with_vram"] / n, "driver": out["with_driver"] / n}
    if shares["driver"] >= 0.35 and shares["driver"] >= shares["disk"]:
        main = "driver"
    elif shares["disk"] >= 0.4:
        main = "streaming"
    elif out["classified"] and shares["cpu"] >= 0.55:
        main = "cpu"
    elif out["classified"] and shares["gpu"] >= 0.55:
        main = "gpu"
    elif out["classified"] and shares["wait"] >= 0.5:
        main = "wait"
    else:
        main = "mixed"
    out["main"] = main
    out["shares"] = {k: round(v * 100, 1) for k, v in shares.items()}
    return out


# ------------------------------------------------------------------ latency
def _real_frames(raw_ft, sel):
    """With frame generation, the presents that follow a full frame interval are the rendered ones."""
    v = raw_ft[sel & np.isfinite(raw_ft)]
    typ = float(np.percentile(v, 90)) if v.size else 0.0
    return np.isfinite(raw_ft) & (raw_ft >= 0.6 * typ)


def latency(raw_ft, cpu_busy, until_displayed, sel, fg_on, display_latency_v2=None):
    """Display latency (PresentMon's own name for it): from the CPU starting a frame to the frame on screen.
    PresentMon's CPU start + MsCPUBusy lands exactly on the Present() call, and MsUntilDisplayed runs from Present() to
    the screen, so their sum covers the whole frame with nothing counted twice (checked on real captures). Newer
    PresentMon builds can write DisplayLatency instead, which is that sum already. With frame generation only the
    rendered frames count, since those are the ones your input goes into.
    Not included: the mouse/controller and Windows before the game reads input, and the monitor's own processing and
    pixel response. A game that sleeps at the start of a frame (Reflex, an in-game frame cap) shows the sleep as CPU
    busy time, so with those the figure is on the high side."""
    if until_displayed is not None and cpu_busy is not None and np.isfinite(until_displayed[sel]).any():
        total, wait = cpu_busy + until_displayed, until_displayed
    elif display_latency_v2 is not None and np.isfinite(display_latency_v2[sel]).any():
        total, wait = display_latency_v2, (display_latency_v2 - cpu_busy) if cpu_busy is not None else display_latency_v2 * np.nan
    else:
        return None
    m = sel & np.isfinite(total) & (total > 0)
    if fg_on:
        m &= _real_frames(raw_ft, m)
    if m.sum() < 200:
        return None
    lat = total[m]
    until_displayed = wait
    w = until_displayed[m]
    w = w[np.isfinite(w)]
    trimmed = lat[lat <= np.percentile(lat, 99.5)]           # the average the NVIDIA overlay shows, minus one-off spikes
    return {"render_ms": round(float(np.median(lat)), 1), "render_p95_ms": round(float(np.percentile(lat, 95)), 1),
            "render_avg_ms": round(float(np.mean(trimmed if trimmed.size else lat)), 1),
            "display_wait_ms": round(float(np.median(w)), 1) if w.size else None}


INPUT_MIN_SHARE = 5.0      # % of counted frames with mouse/keyboard input before input-to-photon means anything
INPUT_CONTROLLER = 2.0     # below this, you were almost certainly on a controller


def input_to_photon(pm, sel, raw_ft, fg_on):
    """PresentMon's input-to-photon latency, only where it means something.
    PresentMon sees mouse and keyboard input only (Windows raw input), never controllers. It ties each input to the
    next frame presented after it and times it to that frame reaching the screen, assuming the game read the input
    straight away. So: report it only when you were playing on mouse and keyboard (input on a decent share of
    frames), and with frame generation only on rendered frames (a generated frame can't contain new input)."""
    a = pm.get("input_latency")
    if a is None:
        return None
    counted = int(sel.sum())
    if not counted:
        return None
    has = sel & np.isfinite(a) & (a > 0)
    share = float(has.sum() / counted * 100)
    out = {"frames_with_input_pct": round(share, 2), "inputs": int(has.sum())}
    if share < INPUT_CONTROLLER:
        out["note"] = "controller"
    real = _real_frames(raw_ft, sel) if fg_on else np.ones_like(sel)
    m = has & real
    if share >= INPUT_MIN_SHARE and m.sum() >= 100:
        v = a[m]
        out.update(input_ms=round(float(np.median(v)), 1), input_p95_ms=round(float(np.percentile(v, 95)), 1))
    c = pm.get("click_latency")
    if c is not None and share >= INPUT_MIN_SHARE:
        mc = sel & np.isfinite(c) & (c > 0) & real
        if mc.sum() >= 30:
            out.update(click_ms=round(float(np.median(c[mc])), 1), clicks=int(mc.sum()))
    return out


# ------------------------------------------------------------------ present modes
def present_modes(codes, sel, t_all):
    """Share of counted frames in each present mode, and the stretches Windows composited (for the timeline)."""
    if codes is None:
        return None, []
    c = codes[sel]
    c = c[np.isfinite(c)].astype(int)
    if not c.size:
        return None, []
    cnt = np.bincount(c, minlength=5)
    shares = {MODE_NAMES[i]: round(float(cnt[i] / c.size * 100), 2) for i in range(5) if cnt[i]}
    comp = np.isfinite(codes) & np.isin(codes, (1, 2))
    runs = []
    if comp.any():
        for i0, i1 in _runs(comp, 30):
            runs.append([round(float(t_all[i0]), 1), round(float(t_all[i1 - 1]), 1)])
            if len(runs) >= 100:
                break
    return {"shares": shares, "composed_pct": round(float((cnt[1] + cnt[2]) / c.size * 100), 2)}, runs


def modes_from_counts(text):
    """Older sessions only have per-session counts of each present mode (no per-frame codes)."""
    from .parse_presentmon import MODE_CODES
    rows = (text or {}).get("mode") or []
    tot = sum(n for _, n in rows)
    if not tot:
        return None
    sh = {}
    for name, n in rows:
        code = MODE_CODES.get(str(name).strip().lower(), 4)
        sh[MODE_NAMES[code]] = sh.get(MODE_NAMES[code], 0) + n / tot * 100
    return {"shares": {k: round(v, 2) for k, v in sh.items()},
            "composed_pct": round(sh.get("Composed flip", 0) + sh.get("Composed copy", 0), 2)}
