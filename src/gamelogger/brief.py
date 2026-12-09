"""A plain-text briefing of one session for asking Claude about it.

The dashboard's "Ask Claude" button opens the Claude app with this text in the message box
(claude://claude.ai/new?q=...). The app accepts about 14,000 characters, so everything here is
compact: the headline numbers, what the analysis found, the setup, a sensor summary and a timeline
that is thinned out until it fits."""
from datetime import datetime
from urllib.parse import quote

import numpy as np

from . import power, store
from .context import driver_label

MAX_TEXT = 12500       # the Claude app truncates the prefilled prompt at roughly 14,000 characters
MAX_URL = 30000         # Windows command lines (how claude:// links reach the app) stop at 32,767

INTRO = ("I'm sharing one gaming session recorded by GameLogger, my own logger. It records HWiNFO (sensors, polled "
         "every second or so) and PresentMon (every frame) for each game I play, and analyses them. Read it like an "
         "experienced PC tuner: give me a short take on how the session went, what held it back and anything worth "
         "changing (settings, overclock, Windows), then I'll ask questions. Times are minutes:seconds from the "
         "start of the session.")

SENSOR_ROWS = ["gpu_clock", "gpu_eff_clock", "gpu_mem_clock", "gpu_voltage", "gpu_power", "gpu_power_pct", "gpu_load",
               "gpu_temp", "gpu_hotspot", "gpu_mem_temp", "gpu_vram", "gpu_fan", "lim_power", "lim_rel_volt", "lim_max_volt",
               "lim_thermal", "cpu_eff_clock", "cpu_core_max", "cpu_power", "cpu_usage", "cpu_max_thread", "cpu_temp",
               "ram_used", "ram_load", "disk_read", "gpu_16pin_v", "conn_pin_max", "conn_pin_spread", "conn_pin_balance", "conn_temp"]


def _f(v, d=0):
    if v is None:
        return "n/a"
    try:
        v = float(v)
    except (TypeError, ValueError):
        return str(v)
    if not np.isfinite(v):
        return "n/a"
    return f"{v:,.{d}f}"


def _clock(s):
    s = max(0, int(round(s or 0)))
    return f"{s // 60}:{s % 60:02d}"


def _dur(s):
    s = int(s or 0)
    return f"{s // 3600} h {s % 3600 // 60} min" if s >= 3600 else f"{s // 60} min {s % 60} s"


def _pct_change(a, b):
    try:
        return f"{(float(a) / float(b) - 1) * 100:+.1f}%"
    except (TypeError, ValueError, ZeroDivisionError):
        return "n/a"


def _head(s):
    sm = s.get("summary") or {}
    f = sm.get("frames") or {}
    m = s.get("m") or {}
    b = s.get("baseline") or {}
    L = [f"# {s['game_name']}, {datetime.fromtimestamp(s['start_ts']).strftime('%a %d %b %Y, %H:%M')}",
         f"Length {_dur(s.get('duration_s'))}. Overclock profile: {s.get('profile') or 'Default'}."]
    prof = next((p for p in store.profiles() if p["name"] == s.get("profile")), None)
    if prof and prof.get("description"):
        L[-1] += f" (Profile notes: {prof['description']})"
    if s.get("notes"):
        L.append(f"My notes on this session: {s['notes']}")
    if s.get("excluded"):
        L.append("I marked this session as left out of averages.")
    if sm.get("warmup"):
        w = sm["warmup"]
        L.append(f"First session after the {w['what']} changed ({w['from']} to {w['to']}), so shader caches were rebuilding.")
    if sm.get("headline"):
        L.append(f"GameLogger's summary: {sm['headline']}")
    L.append("")
    L.append("## Frame rate and smoothness (counted part only)")
    win = sm.get("window") or {}
    if win:
        L.append(f"Counted {_clock(win.get('t0'))} to {_clock(win.get('t1'))} of {_clock(win.get('duration'))} "
                 "(menus and loading at the start and end are left out)." +
                 (f" Also left out {_clock(f.get('excluded_s'))} that wasn't gameplay: " +
                  ", ".join(f"{e['why'].replace('_', ' ')} {_clock(e['t0'])}-{_clock(e['t1'])}" for e in f.get("excluded") or []) + "."
                  if f.get("excluded") else ""))
    rows = [("Average fps", m.get("avg_fps"), b.get("avg_fps"), 0), ("1% low fps", m.get("p1_fps"), b.get("p1_fps"), 0),
            ("0.1% low fps", m.get("p01_fps"), b.get("p01_fps"), 0), ("Smoothness score /100", m.get("score"), b.get("score"), 1),
            ("Hitches per minute", m.get("hitches_pm"), b.get("hitches_pm"), 1)]
    for name, v, base, d in rows:
        L.append(f"- {name}: {_f(v, d)}" + (f" (my usual in this game: {_f(base, d)}, {_pct_change(v, base)})" if base else ""))
    L.append(f"- Grade: {f.get('grade') or 'n/a'}. Points lost: " +
             (", ".join(f"{p['text']} (-{p['penalty']:.0f})" for p in f.get("score_parts") or [] if p.get("penalty")) or "none"))
    L.append(f"- Frame time: average {_f(f.get('ft_avg_ms'), 2)} ms, 99th percentile {_f(f.get('ft_p99_ms'), 2)} ms, "
             f"worst {_f(f.get('ft_max_ms'), 1)} ms; {f.get('big_hitches', 0)} frames of 50 ms or more; "
             f"{_f(f.get('smooth_pct'), 1)}% of frames evenly paced.")
    lim = {"gpu": "the GPU", "cpu": "the CPU", "fps_cap": "a frame-rate cap", "mixed": "a mix of CPU and GPU"}.get(f.get("limiter"), f.get("limiter"))
    L.append(f"- Limited by: {lim or 'n/a'} (GPU busy on {_f(f.get('gpu_bound_pct'), 0)}% of frames; GPU busy "
             f"{_f(f.get('gpu_busy_ms'), 2)} ms and CPU busy {_f(f.get('cpu_busy_ms'), 2)} ms per frame on average).")
    cp = s.get("cap_power")
    if cp:
        L.append(f"- Held the {cp['cap']} fps cap on {cp['gpu_power']} W of GPU power (GPU busy {_f(cp.get('gpu_busy_pct'))}% of each "
                 f"frame, {_f(cp.get('j_per_frame'), 2)} J per frame)." +
                 (f" Across my {cp['group_sessions']} sessions at this cap the median is {cp['median_w']} W; the lowest-power "
                  f"profile here is {cp['best_profile']} at {cp['best_w']} W." if cp.get("group_sessions", 0) > 1 else ""))
    fg = f.get("frame_gen")
    if fg:
        L.append(f"- Frame generation on: {_f(fg.get('factor'))}x, about {_f(fg.get('render_fps'))} fps actually rendered.")
    lat = f.get("latency")
    if lat:
        L.append(f"- Display latency (frame start to on screen = PresentMon MsCPUBusy + MsUntilDisplayed, rendered frames only): "
                 f"{_f(lat.get('render_ms'))} ms typical, {_f(lat.get('render_p95_ms'))} ms 95th percentile "
                 f"(waiting for display {_f(lat.get('display_wait_ms'))} ms).")
    ip = f.get("input")
    if ip and ip.get("input_ms") is not None:
        L.append(f"- Input to photon (PresentMon, mouse and keyboard only, a best case): {_f(ip['input_ms'], 1)} ms typical, "
                 f"{_f(ip.get('input_p95_ms'), 1)} ms 95th percentile" + (f"; click to photon {_f(ip['click_ms'], 1)} ms" if ip.get("click_ms") else "") + ".")
    elif ip and ip.get("note") == "controller":
        L.append("- Input to photon: not measured. PresentMon only sees mouse and keyboard, and there was almost none while I played (controller).")
    pr = f.get("present")
    if pr:
        L.append("- Present mode: " + ", ".join(f"{k} {v:.1f}%" for k, v in pr["shares"].items()) +
                 f". API {f.get('present_runtime') or 'n/a'}, tearing allowed: {f.get('tearing')}.")
    d = sm.get("display")
    if d and d.get("hz"):
        L.append(f"- Display: {d.get('name') or 'monitor'} {d.get('width')}x{d.get('height')} at {_f(d.get('hz'))} Hz.")
    su = sm.get("setup") or {}
    if su.get("label"):
        L.append("- Setup (from the game's settings files and what was measured): " + ", ".join(su["label"]) +
                 (". My usual numbers above are from sessions with this same setup." if b.get("like_for_like") else "."))
    pc = s.get("pc_power")
    if pc:
        pp = pc["play"]
        ms_txt = f"{pp['measured_share']:.0f}%" if pp.get("measured_share") is not None else "n/a"
        L.append(f"- Whole PC from the wall (estimate): {_f(pp['wall_w'])} W while playing, {ms_txt} of it "
                 f"measured (GPU, CPU, RAM) and the rest estimated; {power.money_small(pp['pence_per_hour'])} an hour at "
                 f"{power.money_small(pp['price'])} per kWh. This session: {pc['kwh']:.2f} kWh, {power.money(pc['pence'])}. Breakdown: " +
                 ", ".join(f"{x['name']} {_f(x['w'])} W" for x in pp["parts"]) + ".")
    vp = sm.get("vs_prev")
    if vp:
        parts = []
        if vp.get("avg_fps") is not None:
            parts.append(f"average {vp['avg_fps']:+.1f}%")
        if vp.get("p1_low_fps") is not None:
            parts.append(f"1% low {vp['p1_low_fps']:+.1f}%")
        if vp.get("score") is not None:
            parts.append(f"smoothness {vp['score']:+.1f} points")
        if parts:
            L.append(f"- Since my previous session of this game ({datetime.fromtimestamp(vp['start_ts']).strftime('%d %b')}, "
                     f"profile {vp.get('profile')}): {', '.join(parts)}.")
    for r in sm.get("records") or []:
        L.append(f"- Personal best {r['label']}: {_f(r['value'], 1)} (previous {_f(r['previous'], 1)}).")
    segs = sm.get("segments") or []
    for sg in segs:
        sf = sg.get("frames") or {}
        L.append(f"- Benchmark run '{sg.get('name')}' {_clock(sg.get('t0'))}-{_clock(sg.get('t1'))}: average "
                 f"{_f(sf.get('avg_fps'))} fps, 1% low {_f(sf.get('p1_low_fps'))}, smoothness {_f(sf.get('score'), 1)}.")
    return L


def _analysis(s):
    sm = s.get("summary") or {}
    f = sm.get("frames") or {}
    L = []
    st = f.get("stutter")
    if st and st.get("events"):
        sh = st.get("shares") or {}
        L += ["", "## What was behind the stutter",
              f"{st['events']} stutter moments. Started on the CPU side {sh.get('cpu', 0):.0f}%, GPU side {sh.get('gpu', 0):.0f}%, "
              f"CPU waiting {sh.get('wait', 0):.0f}%, unclear {sh.get('unclear', 0):.0f}%. With heavy disk reads "
              f"{sh.get('disk', 0):.0f}%, with a VRAM jump {sh.get('vram', 0):.0f}%, with a burst of driver (DPC/interrupt) "
              f"time {sh.get('driver', 0):.0f}%. Overall: {st.get('main')}.",
              "Worst moments (time, frame ms, normal ms, side, disk/VRAM): " +
              "; ".join(f"{_clock(w['t'])} {w['ms']:.0f}/{w['normal_ms']:.0f} {w['kind']}{' disk' if w.get('disk') else ''}"
                        f"{' vram' if w.get('vram') else ''}{' driver' if w.get('driver') else ''}" for w in (st.get("worst") or [])[:10])]
    kn = sm.get("kernel")
    if kn:
        L.append(f"Driver time (DPCs + interrupts, sampled 4 times a second per CPU core): whole CPU {kn['dpc_pct'] + kn['isr_pct']:.2f}% "
                 f"on average; busiest core averaged {kn['core_avg']:.1f}%, 99th percentile {kn['core_p99']:.0f}%, peak {kn['core_max']:.0f}%. "
                 f"{kn['bursts']} bursts over {kn['threshold']:.0f}% of a quarter second ({kn['bursts_per_min']:.2f}/min)" +
                 (f", {kn['burst_core_share']}% of them on core {kn['burst_core']}" if kn.get("burst_core") is not None else "") + ".")
    hd = sm.get("hdr")
    if hd and hd.get("status") and hd["status"] != "sdr":
        L.append(f"HDR brightness (sampled every 5 s from Windows): recommendation '{hd.get('slider_action') or hd.get('verdict')}', "
                 f"single-pixel peak {_f(hd.get('abs_peak_nits'))} nits, 0.1% area max {_f(hd.get('peak_max_nits'))} nits "
                 f"(typical 0.1% {_f(hd.get('peak_nits'))}) vs {_f(hd.get('target_nits'))}-nit target, whole-screen avg {_f(hd.get('avg_nits'))} nits "
                 f"(max {_f(hd.get('avg_max_nits'))}), black floor {hd.get('black_floor')} (~{_f(hd.get('black_nits'), 2)} nits in dark scenes), "
                 f"wide gamut {_f(hd.get('wide_gamut_pct'), 1)}%.")
    cv = sm.get("crash_vf")
    if cv:
        L.append(f"At the crash ({cv['kind']}, {_clock(cv.get('t'))}): GPU {_f(cv.get('clk'))} MHz at {_f(cv.get('v'), 3)} V, "
                 f"{_f(cv.get('w'))} W, load {_f(cv.get('load'))}% in the last sample {cv.get('secs_before')} s before; highest point in the "
                 f"20 s before: {_f(cv.get('peak_clk'))} MHz at {_f(cv.get('peak_v'), 3)} V.")
    al = sm.get("alerts") or []
    if al:
        L.append("Live alerts while I played: " + "; ".join(f"{_clock(a.get('t'))} {a.get('msg') or a.get('where')}" for a in al[:10]))
    from .gamesettings import graphics_only
    mid = graphics_only(sm.get("settings_mid"))
    if mid:
        L.append("Graphics settings I changed during the session: " + ", ".join(
            f"{c['name']} ({c['key']}) {c['from_txt']} -> {c['to_txt']}" for c in mid[:10]))
    pl = (f.get("rhythm") or {}).get("poll")
    if pl:
        L.append(f"Hitch timing vs HWiNFO's {pl['period']:.1f} s sensor polling: " +
                 ("hitches kept time with the polling" if pl.get("beat") else "possibly linked" if pl.get("p", 1) < 0.05
                  else "no link") + f" ({pl.get('events')} stutter moments, p={float(pl.get('p') or 1):.3f}).")
    ins = s.get("insights") or []
    if ins:
        L += ["", "## GameLogger's findings"]
        L += [f"- [{i['level']}] {i['title']}" + (f": {i['detail']}" if i.get("detail") else "") for i in ins]
    ev = (sm.get("events") or {}).get("events") or []
    if ev:
        L += ["", "## Windows event log during the session"]
        L += [f"- {e.get('kind')} ({e.get('source')}): {' '.join((e.get('message') or '').split())[:220]}" for e in ev[:8]]
    ch = [c for c in (sm.get("settings_changes") or []) if c.get("cat", "graphics") in ("graphics", "display")]
    if ch:
        L += ["", "## Game settings changed since the previous session"]
        L += [f"- {c.get('name') or c['key']} ({c['key']}): {c.get('from_txt', c['from'])} -> {c.get('to_txt', c['to'])}"
              + (" [brightness/calibration only]" if c.get("cat") == "display" else "") for c in ch[:20]]
    hg = [h for h in sm.get("hogs") or [] if h.get("pct", 0) >= 0.3]
    if hg:
        L += ["", "## Other programs' CPU use while I played (share of the whole CPU)",
              ", ".join(f"{h['name']}{' (' + h['what'] + ')' if h.get('what') else ''} {h['pct']:.1f}%" for h in hg[:8])]
    return L


def _setup(s):
    sm = s.get("summary") or {}
    c = s.get("context") or {}
    fp = sm.get("fingerprint") or {}
    L = ["", "## Setup"]
    bits = [("GPU", c.get("gpu_name")), (driver_label(c), c.get("driver")),
            ("Power limit", f"{_f(c.get('power_limit_w'))} W (default {_f(c.get('power_default_w'))} W, max {_f(c.get('power_max_w'))} W)"
             if c.get("power_limit_w") else None),
            ("Resizable BAR", c.get("rebar")), ("PCIe", f"Gen {c.get('pcie_gen_now')} x{c.get('pcie_width_now')}" if c.get("pcie_gen_now") else None),
            ("Game version", c.get("game_exe_version")),
            ("Upscaler DLLs", ", ".join(f"{k} {v}" for k, v in (c.get("upscaler_dlls") or {}).items()) or None),
            ("Mods spotted", ", ".join(c.get("mods_detected") or []) or None),
            ("Measured", f"memory clock {_f(fp.get('mem_clock'))} MHz, top voltage {_f(fp.get('v_max'), 3)} V at "
                         f"{_f(fp.get('clk_at_vmax'))} MHz, fastest CPU core {_f(fp.get('cpu_boost'))} MHz" if fp else None),
            ("Game process", (sm.get("frames") or {}).get("process"))]
    L += [f"- {k}: {v}" for k, v in bits if v not in (None, "", [])]
    gs = s.get("game_settings") or []
    if gs:
        vals = []
        for fl in gs:
            vals += [f"{k}={v}" for k, v in fl["values"].items()]
        txt = "; ".join(vals)
        L.append(f"- Graphics settings from the game's files ({', '.join(fl['name'] for fl in gs)}): " +
                 (txt[:1800] + " ..." if len(txt) > 1800 else txt))
    return L


def _sensors(s):
    sm = s.get("summary") or {}
    mets = (sm.get("sensors") or {}).get("metrics") or {}
    L = ["", "## Sensors over the counted part (average while busy / min / max)"]
    for k in SENSOR_ROWS:
        m = mets.get(k)
        if not m:
            continue
        unit = m.get("unit") or ""
        if m.get("kind") == "flag" or k.startswith("lim_"):
            L.append(f"- {m.get('label', k)}: {_f(m.get('pct', m.get('avg')), 1)}% of the time")
            continue
        d = 3 if unit == "V" else 2 if unit == "A" else 1 if unit in ("°C", "%") else 0
        L.append(f"- {m.get('label', k)}: {_f(m.get('load_avg', m.get('avg')), d)} / {_f(m.get('min'), d)} / {_f(m.get('max'), d)} {unit}")
    pins = (sm.get("sensors") or {}).get("conn_pins") or []
    if len(pins) >= 2:
        L.append("- 12V-2x6 pins, average / peak A: " + ", ".join(f"{p.get('label')} {_f(p.get('avg'), 2)}/{_f(p.get('max'), 2)}" for p in pins))
    vr = (sm.get("sensors") or {}).get("vf_residency") or []
    if vr:
        L.append("- Time at each GPU voltage: " + ", ".join(f"{p['v']:.3f} V {p['pct']:.0f}% (~{_f(p.get('clk'))} MHz)"
                                                           for p in vr if p["pct"] >= 2))
    return L


def _bucket(t, vals, edges, how):
    out = []
    for a, b in zip(edges[:-1], edges[1:]):
        sel = (t >= a) & (t < b)
        v = vals[sel]
        v = v[np.isfinite(v)]
        out.append(None if not v.size else float(how(v)))
    return out


def _timeline(s, step, t_bounds=None):
    ts = s.get("timeseries") or {}
    fr, se = ts.get("frames") or {}, ts.get("sensors") or {}
    if not fr.get("t") and not se.get("t"):
        return []
    dur = float(ts.get("duration") or s.get("duration_s") or 0)
    t_lo, t_hi = (max(0.0, float(t_bounds[0])), min(dur or float(t_bounds[1]), float(t_bounds[1]))) if t_bounds else (0.0, dur)
    if t_hi <= t_lo:
        return []
    edges = np.arange(t_lo, t_hi + step, step)
    if edges.size < 2:
        return []
    arr = lambda d, k: np.array([np.nan if x is None else x for x in d.get(k) or []], dtype=float)   # noqa: E731
    cols = []
    if fr.get("t"):
        ft = arr(fr, "t")
        cols += [("fps", _bucket(ft, arr(fr, "fps"), edges, np.mean), 0),
                 ("worst ms", _bucket(ft, arr(fr, "ft_max"), edges, np.max), 0)]
        if fr.get("hitches"):
            cols.append(("hitches", _bucket(ft, arr(fr, "hitches"), edges, np.sum), 0))
    if se.get("t"):
        st = arr(se, "t")
        for k, name, how, d in [("gpu_clock", "GPU MHz", np.mean, 0), ("gpu_power", "GPU W", np.mean, 0),
                                ("gpu_temp", "GPU °C", np.max, 0), ("gpu_mem_temp", "mem °C", np.max, 0),
                                ("cpu_max_thread", "top thread %", np.mean, 0), ("gpu_vram", "VRAM MB", np.max, 0),
                                ("disk_read", "disk MB/s", np.max, 0), ("lim_power", "power-limited %", np.mean, 0)]:
            if se.get(k):
                v = arr(se, k) * (100 if k == "lim_power" and np.nanmax(arr(se, k)) <= 1 else 1)
                cols.append((name, _bucket(st, v, edges, how), d))
    f = ((s.get("summary") or {}).get("frames") or {})
    win = (s.get("summary") or {}).get("window") or {}
    excl = [(e["t0"], e["t1"], e["why"].replace("_", " ")) for e in f.get("excluded") or []]

    def note(a, b):
        n = []
        if win and (b <= win.get("t0", 0) or a >= win.get("t1", 1e9)):
            n.append("not counted")
        n += [w for x0, x1, w in excl if a < x1 and b > x0]
        return ", ".join(n)
    span_note = f", {_clock(t_lo)} to {_clock(t_hi)}" if t_bounds else ""
    L = ["", f"## Timeline ({int(step)} s steps{span_note}; fps is the average, the rest are averages or peaks in each step)",
         "| time | " + " | ".join(c[0] for c in cols) + " | note |", "|" + "---|" * (len(cols) + 2)]
    for i in range(len(edges) - 1):
        L.append(f"| {_clock(edges[i])} | " + " | ".join(_f(c[1][i], c[2]) for c in cols) + f" | {note(edges[i], edges[i + 1])} |")
    return L


ATTACHED = {
    "folder": ("The folder attached to this message has the full logs: hwinfo.csv (HWiNFO's own log, every sensor at every "
               "poll), presentmon.csv (one row per frame) and README.txt describing them, plus this summary as summary.md. "
               "Use the logs to check or dig into anything the summary below doesn't cover."),
    "zip": ("I've attached a zip with the full logs: hwinfo.csv (HWiNFO's own log, every sensor at every poll), "
            "presentmon.csv (one row per frame), README.txt describing them, and this summary as summary.md. Use the logs to "
            "check or dig into anything the summary below doesn't cover."),
}

STRETCH_INTRO = ("I'm sharing a specific stretch ({start} to {end}, {dur}) from one gaming session recorded by GameLogger "
                 "(HWiNFO sensors plus PresentMon, every frame). Focus your diagnosis on what happened during this stretch "
                 "compared to the rest of the session: why frame rate, lows, pacing, clocks, power or temperatures behaved "
                 "this way here, and what's worth changing. Times are minutes:seconds from the start of the session.")


def _stretch_block(s, t0, t1, rdata):
    m = s.get("m") or {}
    fr = (rdata or {}).get("frames") or {}
    se = (rdata or {}).get("sensors") or {}
    L = [f"## Selected stretch: {_clock(t0)} to {_clock(t1)} ({_dur(t1 - t0)})"]
    if fr:
        rows = [("Average fps", fr.get("avg_fps"), m.get("avg_fps"), 0),
                ("1% low fps", fr.get("p1_low_fps"), m.get("p1_fps"), 0),
                ("0.1% low fps", fr.get("p01_low_fps"), m.get("p01_fps"), 0),
                ("Smoothness /100", fr.get("score"), m.get("score"), 1),
                ("Hitches per minute", fr.get("hitches_per_min"), m.get("hitches_pm"), 1)]
        for name, v, whole, d in rows:
            L.append(f"- {name}: {_f(v, d)}" + (f" (whole session: {_f(whole, d)}, {_pct_change(v, whole)})" if whole else ""))
        L.append(f"- Frame time: average {_f(fr.get('ft_avg_ms'), 2)} ms, 99th pct {_f(fr.get('ft_p99_ms'), 2)} ms, "
                 f"worst {_f(fr.get('ft_max_ms'), 1)} ms; {fr.get('big_hitches', 0)} frames >= 50 ms; "
                 f"{_f(fr.get('smooth_pct'), 1)}% evenly paced.")
        if fr.get("limiter"):
            L.append(f"- Limited by: {fr['limiter']}" + (f" (GPU busy {_f(fr.get('gpu_bound_pct'), 0)}% of frames)" if fr.get("gpu_bound_pct") is not None else ""))
    else:
        L.append("- Per-frame data isn't available for this stretch.")
    if se:
        labels = [("gpu_clock", "GPU clock", "MHz", 0), ("gpu_eff_clock", "GPU effective clock", "MHz", 0),
                  ("gpu_voltage", "GPU voltage", "V", 3), ("gpu_power", "GPU power", "W", 0),
                  ("gpu_load", "GPU load", "%", 0), ("gpu_temp", "GPU core temp", "°C", 1),
                  ("gpu_mem_temp", "GPU mem temp", "°C", 1), ("cpu_temp", "CPU temp", "°C", 1),
                  ("cpu_usage", "CPU usage", "%", 0), ("cpu_max_thread", "Busiest CPU thread", "%", 0),
                  ("disk_read", "Disk reads", "MB/s", 0), ("conn_pin_max", "Highest 12V pin", "A", 2)]
        sb = []
        for k, name, unit, d in labels:
            if k in se:
                x = se[k]
                sb.append(f"- {name}: avg {_f(x.get('avg'), d)} / min {_f(x.get('min'), d)} / max {_f(x.get('max'), d)} {unit}")
        if sb:
            L += ["", "### Sensors during this stretch"] + sb
    return L + [""]


def build(s, attached=None, extra=0, stretch=None, range_data=None):
    """Return (text, info) with the briefing for the session dict the dashboard's /api/session returns.
    attached: "folder" or "zip" when the full logs go along with it. extra: characters the link needs besides q.
    stretch: optional (t0, t1) seconds from session start to focus the briefing on a dragged stretch."""
    if stretch:
        t0, t1 = float(stretch[0]), float(stretch[1])
        intro = STRETCH_INTRO.format(start=_clock(t0), end=_clock(t1), dur=_dur(t1 - t0))
        core = _stretch_block(s, t0, t1, range_data) + _head(s) + _analysis(s) + _setup(s) + _sensors(s)
    else:
        intro = INTRO
        core = _head(s) + _analysis(s) + _setup(s) + _sensors(s)
    text = intro + ("\n\n" + ATTACHED[attached] if attached in ATTACHED else "") + "\n\n" + "\n".join(core)
    if len(text) > MAX_TEXT:                         # findings or settings ran long: keep the start
        text = text[:MAX_TEXT - 40] + "\n[cut short to fit]"
    dur = float(stretch[1] - stretch[0]) if stretch else float(s.get("duration_s") or 0)
    steps = (1, 2, 5, 10, 15, 20, 30, 45, 60, 120) if stretch else (15, 20, 30, 45, 60, 90, 120, 180, 300, 600)
    used_step, timeline = None, ""
    for step in steps:
        if dur / step > 160:
            continue
        tl = "\n".join(_timeline(s, step, t_bounds=stretch))
        candidate = text + "\n" + tl if tl else text
        if len(candidate) <= MAX_TEXT and len(quote(candidate, safe="")) + 40 + extra <= MAX_URL:
            used_step, timeline = step, tl
            break
    full = text + ("\n" + timeline if timeline else "")
    while len(quote(full, safe="")) + 40 + extra > MAX_URL and len(full) > 2000:   # very dense text: trim until the link fits
        full = full[:int(len(full) * 0.9)] + "\n[cut short to fit]"
    return full, {"chars": len(full), "timeline_step_s": used_step, "has_timeline": bool(timeline)}


# ------------------------------------------------------------------ comparing sessions
COMPARE_INTRO = ("I'm sharing {n} gaming sessions recorded by GameLogger, my own logger (HWiNFO sensors plus PresentMon, "
                 "every frame), to compare against each other. Read them like an experienced PC tuner: tell me which ran "
                 "better and by how much, whether the difference is real or within normal run-to-run variation, what "
                 "caused it (overclock profile, settings, driver, game version, temperatures, power limits, background "
                 "load, where in the game I was), and what I should take from it. Then I'll ask questions. Session A is "
                 "the reference. Times are minutes:seconds from the start of each session.")
ATTACHED_MANY = {
    "folder": ("The attached folder has each session's full logs in its own subfolder (A-..., B-...): hwinfo.csv (every "
               "sensor at every poll) and presentmon.csv (one row per frame), plus README.txt and this text as summary.md. "
               "Use them to check or dig into anything below."),
    "zip": ("The attached zip has each session's full logs in its own folder (A-..., B-...): hwinfo.csv (every sensor at "
            "every poll) and presentmon.csv (one row per frame), plus README.txt and this text as summary.md. Use them to "
            "check or dig into anything below."),
}
COMPARE_ROWS = [("Average fps", "avg_fps", 0, True), ("1% low fps", "p1_fps", 0, True), ("0.1% low fps", "p01_fps", 0, True),
                ("Smoothness /100", "score", 1, True), ("Hitches per minute", "hitches_pm", 1, False),
                ("GPU clock under load MHz", "gpu_clock_load", 0, True), ("GPU power W", "gpu_power", 0, None),
                ("GPU temp peak °C", "gpu_temp_max", 0, False), ("GPU memory peak °C", "gpu_mem_temp_max", 0, False),
                ("CPU temp peak °C", "cpu_temp_max", 0, False), ("Display latency ms", "latency_ms", 0, False),
                ("GPU busy % of each frame", "gpu_busy_pct", 0, False), ("GPU energy per frame J", "j_per_frame", 2, False),
                ("Whole PC from the wall W (estimate)", "pc_w", 0, False), ("Running cost an hour (hundredths of your currency)", "pence_ph", 1, False),
                ("Driver bursts per minute", "dpc_bursts_pm", 2, False)]


def _counted_minutes(s):
    w = (s.get("summary") or {}).get("window") or {}
    f = (s.get("summary") or {}).get("frames") or {}
    if not w:
        return None
    return max(0.0, (w.get("t1", 0) - w.get("t0", 0) - (f.get("excluded_s") or 0)) / 60)


def _compare_table(ss):
    L = ["## Side by side (counted part of each session)",
         "| | " + " | ".join(f"{'ABCD'[i]}" for i in range(len(ss))) + " |", "|---|" + "---|" * len(ss)]
    L.append("| Game | " + " | ".join(s["game_name"] for s in ss) + " |")
    L.append("| When | " + " | ".join(datetime.fromtimestamp(s["start_ts"]).strftime("%a %d %b %H:%M") for s in ss) + " |")
    L.append("| Profile | " + " | ".join(s.get("profile") or "Default" for s in ss) + " |")
    L.append("| Counted minutes | " + " | ".join(_f(_counted_minutes(s), 1) for s in ss) + " |")
    L.append("| Setup | " + " | ".join(", ".join(((s.get("summary") or {}).get("setup") or {}).get("label") or []) or "n/a" for s in ss) + " |")
    ref = ss[0].get("m") or {}
    for name, key, d, hb in COMPARE_ROWS:
        vals = [(s.get("m") or {}).get(key) for s in ss]
        if all(v is None for v in vals):
            continue
        cells = []
        for i, v in enumerate(vals):
            c = _f(v, d)
            if i and v is not None and ref.get(key):
                c += f" ({_pct_change(v, ref[key])})"
            cells.append(c)
        L.append(f"| {name} | " + " | ".join(cells) + " |")
    return L


def _differences(ss):
    """Setup and graphics-setting differences between the sessions (relative to A)."""
    L = []
    a = ss[0]
    keys = [(driver_label(a.get("context")), lambda s: (s.get("context") or {}).get("driver")),
            ("Game version", lambda s: (s.get("context") or {}).get("game_exe_version")),
            ("Power limit W", lambda s: (s.get("context") or {}).get("power_limit_w")),
            ("Upscaler DLLs", lambda s: ", ".join(f"{k} {v}" for k, v in ((s.get("context") or {}).get("upscaler_dlls") or {}).items())),
            ("Mods", lambda s: ", ".join((s.get("context") or {}).get("mods_detected") or [])),
            ("Frame generation", lambda s: f"{((s.get('summary') or {}).get('frames') or {}).get('frame_gen', {}).get('factor', 1)}x"
             if ((s.get("summary") or {}).get("frames") or {}).get("frame_gen") else "off"),
            ("Display", lambda s: (lambda d: f"{d.get('name') or ''} {d.get('hz')} Hz".strip() if d and d.get("hz") else None)((s.get("summary") or {}).get("display"))),
            ("Measured GPU top voltage / clock", lambda s: (lambda fp: f"{_f(fp.get('v_max'), 3)} V / {_f(fp.get('clk_at_vmax'))} MHz" if fp else None)((s.get("summary") or {}).get("fingerprint"))),
            ("Measured memory clock MHz", lambda s: ((s.get("summary") or {}).get("fingerprint") or {}).get("mem_clock"))]
    for name, get in keys:
        vals = [get(s) for s in ss]
        if len({str(v) for v in vals}) > 1:
            L.append(f"- {name}: " + "; ".join(f"{'ABCD'[i]} {v if v not in (None, '') else 'n/a'}" for i, v in enumerate(vals)))
    # the games' own settings files (same game only)
    if len({s["game_key"] for s in ss}) == 1:
        def flat(s):
            out = {}
            for fl in s.get("game_settings") or []:
                out.update(fl["values"])
            return out
        fa = flat(a)
        diffs = []
        for i, s in enumerate(ss[1:], start=1):
            fb = flat(s)
            if not fa or not fb:
                continue
            for k in sorted(set(fa) | set(fb)):
                if fa.get(k) != fb.get(k):
                    diffs.append(f"{k}: A {fa.get(k, 'not set')} vs {'ABCD'[i]} {fb.get(k, 'not set')}")
        if diffs:
            L.append("- Graphics settings that differ: " + "; ".join(diffs[:40]) + (" ..." if len(diffs) > 40 else ""))
        elif all(flat(s) for s in ss):
            L.append("- Graphics settings files: identical.")
    return ["", "## What differs between them"] + (L or ["- Nothing in the setup GameLogger records differs."])


def _session_block(s, i, budget):
    """One session's details for a comparison, trimmed to about budget characters."""
    sm = s.get("summary") or {}
    head = _head(s)
    head[0] = f"# Session {'ABCD'[i]}: " + head[0][2:]
    ins = [f"- [{x['level']}] {x['title']}" for x in s.get("insights") or []]
    st = (sm.get("frames") or {}).get("stutter")
    stl = []
    if st and st.get("events"):
        sh = st.get("shares") or {}
        stl = [f"Stutter moments: {st['events']}; CPU side {sh.get('cpu', 0):.0f}%, GPU side {sh.get('gpu', 0):.0f}%, waiting "
               f"{sh.get('wait', 0):.0f}%; with disk reads {sh.get('disk', 0):.0f}%, with VRAM jumps {sh.get('vram', 0):.0f}%."]
    hg = [h for h in sm.get("hogs") or [] if h.get("pct", 0) >= 0.5]
    hgl = ["Background CPU use: " + ", ".join(f"{h['name']} {h['pct']:.1f}%" for h in hg[:5])] if hg else []
    parts = [head, stl + ["", "Findings:"] + ins + hgl, _sensors(s)]
    text = "\n".join(head)
    for extra in parts[1:]:
        cand = text + "\n" + "\n".join(extra)
        if len(cand) <= budget:
            text = cand
    if len(text) > budget:
        text = text[:max(0, budget - 20)] + "\n[cut short to fit]"
    return text


def build_compare(ss, attached=None, extra=0):
    """Return (text, info) comparing 2-4 sessions (dicts from /api/session). The first one is the reference."""
    top = [COMPARE_INTRO.format(n=len(ss))]
    if attached in ATTACHED_MANY:
        top.append(ATTACHED_MANY[attached])
    core = "\n\n".join(top) + "\n\n" + "\n".join(_compare_table(ss) + _differences(ss))
    room = MAX_TEXT - len(core) - 100
    budget = max(800, room // len(ss))
    blocks = [_session_block(s, i, budget) for i, s in enumerate(ss)]
    text = core + "\n\n" + "\n\n".join(blocks)
    while len(quote(text, safe="")) + 40 + extra > MAX_URL and len(text) > 2000 and budget > 100:
        next_budget = int(budget * 0.85)
        if next_budget >= budget:
            break
        budget = next_budget
        blocks = [_session_block(s, i, budget) for i, s in enumerate(ss)]
        text = core + "\n\n" + "\n\n".join(blocks)
    # timelines too, as fine as the space left allows
    per = (MAX_TEXT - len(text) - 50) // len(ss)
    tls = []
    for i, s in enumerate(ss):
        dur = float(s.get("duration_s") or 0)
        for step in (30, 45, 60, 90, 120, 180, 300, 600):
            if dur / step > 120:
                continue
            tl = _timeline(s, step)
            if tl:
                tl[1] = tl[1].replace("## Timeline", f"## Session {'ABCD'[i]} timeline")
                t = "\n".join(tl[1:])
                if len(t) <= per:
                    tls.append(t)
                    break
    if tls:
        cand = text + "\n" + "\n".join(tls)
        if len(quote(cand, safe="")) + 40 + extra <= MAX_URL:
            text = cand
    if len(text) > MAX_TEXT:
        text = text[:MAX_TEXT - 40] + "\n[cut short to fit]"
    return text, {"chars": len(text), "sessions": len(ss)}
