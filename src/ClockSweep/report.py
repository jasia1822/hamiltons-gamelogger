"""Self-contained HTML report for one sweep (no internet needed) + an index of all sweeps."""
import html
import json
import os
import statistics as st

CSS = """
body{background:#0f1115;color:#e6e8ee;font:15px/1.45 Segoe UI,system-ui,sans-serif;margin:0;padding:24px;max-width:1100px}
h1{font-size:22px;margin:0 0 4px} .sub{color:#9aa3b2;margin-bottom:20px}
.cards{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:22px}
.card{background:#181b22;border:1px solid #262b36;border-radius:10px;padding:12px 16px;min-width:170px}
.card b{display:block;font-size:22px;margin-top:2px} .card span{color:#9aa3b2;font-size:13px}
.good{color:#4ade80}.bad{color:#f87171}.meh{color:#fbbf24}
.verdict{background:#181b22;border-left:4px solid #60a5fa;padding:12px 16px;border-radius:6px;margin-bottom:22px}
table{border-collapse:collapse;width:100%;font-size:13.5px;margin-top:8px}
th,td{padding:7px 8px;border-bottom:1px solid #262b36;text-align:right;white-space:nowrap}
th:first-child,td:first-child{text-align:left} th{color:#9aa3b2;font-weight:600}
tr.best td{background:#13261b} tr.fail td{color:#f87171}
svg text{fill:#9aa3b2;font-size:12px} .chart{background:#181b22;border:1px solid #262b36;border-radius:10px;padding:10px;margin-bottom:22px}
a{color:#60a5fa}
"""


def _fmt(v, d=0, suffix=""):
    if v is None:
        return "-"
    return ("{:,.%df}" % d).format(v) + suffix


def step_stats(step):
    scores = [r["score"] for r in step["runs"] if r.get("score") and not r.get("failed")]
    s = {"n": len(scores)}
    if scores:
        s["mean"] = st.mean(scores)
        s["min"], s["max"] = min(scores), max(scores)
        s["sd"] = st.stdev(scores) if len(scores) > 1 else 0.0
    for k in ("avg_eff_mhz", "avg_power_w", "avg_core_v", "avg_msvdd_w", "tdm_core_mhz", "tdm_xbar_mhz", "tdm_mem_mhz",
              "max_hotspot_c", "max_mem_junction_c", "max_pin_a", "max_conn_c", "power_limited_pct"):
        xs = [r[k] for r in step["runs"] if r.get(k) is not None]
        if xs:
            s[k] = max(xs) if k.startswith("max_") else st.mean(xs)
    s["failed"] = any(r.get("failed") for r in step["runs"]) or bool(step.get("aborted"))
    return s


def analyse(sweep):
    steps = sweep["steps"]
    stats = [step_stats(s) for s in steps]
    base = stats[0] if stats and stats[0].get("mean") else None
    ok = [(i, s) for i, s in enumerate(stats) if s.get("mean") and not s["failed"]]
    best_i = max(ok, key=lambda x: x[1]["mean"])[0] if ok else None
    noise = None
    sds = [s["sd"] for s in stats if s.get("n", 0) > 1]
    if sds:
        noise = st.mean(sds)
    verdict, cls = "Not enough data yet.", "meh"
    if base and best_i is not None:
        gain = (stats[best_i]["mean"] / base["mean"] - 1) * 100
        margin = 2 * (noise or 0)
        if best_i == 0:
            verdict, cls = "Nothing beat your starting setting. Keep what you have.", "meh"
        elif noise is None:
            verdict, cls = (
                "Best setting: %s, %+.2f%% over your starting setting (1 run per step - run 3+ per step to measure noise)."
                % (steps[best_i]["label"], gain),
                "good" if gain > 0 else "meh",
            )
        elif stats[best_i]["mean"] - base["mean"] <= margin:
            verdict, cls = ("Best was %s (%+.2f%%), but that's within run-to-run noise (about +/-%.0f points). "
                            "No real gain - keep your starting setting." % (steps[best_i]["label"], gain, noise or 0)), "meh"
        else:
            verdict, cls = "Best stable setting: %s, %+.2f%% over your starting setting (beats the noise)." % (
                steps[best_i]["label"], gain), "good"
        fails = [steps[i]["label"] for i, s in enumerate(stats) if s["failed"]]
        if fails:
            verdict += " Failed or aborted at: %s." % ", ".join(fails)
    elif any(s["failed"] or any(r.get("failed") for r in st.get("runs") or []) for st, s in zip(steps, stats)):
        verdict, cls = "Sweep did not produce a valid result - check the failed step(s) below.", "bad"
    return stats, base, best_i, noise, verdict, cls


def _chart(steps, stats, base, noise, best_i, w=1040, h=340):
    pts = [(i, s) for i, s in enumerate(stats) if s.get("mean")]
    if not pts:
        return "<p>No scores to chart.</p>"
    allv = [r["score"] for s in steps for r in s["runs"] if r.get("score")]
    lo, hi = min(allv), max(allv)
    pad = max(20, (hi - lo) * 0.15)
    lo, hi = lo - pad, hi + pad
    L, R, T, B = 70, 20, 20, 50
    n = len(steps)
    X = lambda i: L + (w - L - R) * (i + 0.5) / max(n, 1)
    Y = lambda v: T + (h - T - B) * (1 - (v - lo) / (hi - lo))
    o = ['<svg viewBox="0 0 %d %d" width="100%%">' % (w, h)]
    for k in range(5):
        v = lo + (hi - lo) * k / 4
        o.append('<line x1="%d" x2="%d" y1="%.1f" y2="%.1f" stroke="#262b36"/>' % (L, w - R, Y(v), Y(v)))
        o.append('<text x="%d" y="%.1f" text-anchor="end">%s</text>' % (L - 8, Y(v) + 4, _fmt(v)))
    if base:
        b_lo, b_hi = base["mean"] - 2 * (noise or 0), base["mean"] + 2 * (noise or 0)
        o.append('<rect x="%d" width="%d" y="%.1f" height="%.1f" fill="#60a5fa" opacity="0.10"/>' % (
            L, w - L - R, Y(b_hi), max(1, Y(b_lo) - Y(b_hi))))
        o.append('<line x1="%d" x2="%d" y1="%.1f" y2="%.1f" stroke="#60a5fa" stroke-dasharray="5 4"/>' % (
            L, w - R, Y(base["mean"]), Y(base["mean"])))
        o.append('<text x="%d" y="%.1f" style="fill:#60a5fa">start %s (band = noise)</text>' % (L + 6, Y(b_hi) - 6, _fmt(base["mean"])))
    line = " ".join("%.1f,%.1f" % (X(i), Y(s["mean"])) for i, s in pts)
    o.append('<polyline points="%s" fill="none" stroke="#e6e8ee" stroke-width="2"/>' % line)
    for i, step in enumerate(steps):
        for r in step["runs"]:
            if r.get("score"):
                o.append('<circle cx="%.1f" cy="%.1f" r="3" fill="#9aa3b2" opacity="0.7"/>' % (X(i) + 10, Y(r["score"])))
        s = stats[i]
        if s.get("mean"):
            col = "#4ade80" if i == best_i else ("#f87171" if s["failed"] else "#e6e8ee")
            o.append('<line x1="%.1f" x2="%.1f" y1="%.1f" y2="%.1f" stroke="%s"/>' % (X(i), X(i), Y(s["min"]), Y(s["max"]), col))
            o.append('<circle cx="%.1f" cy="%.1f" r="6" fill="%s"><title>%s: %s</title></circle>' % (
                X(i), Y(s["mean"]), col, html.escape(step["label"]), _fmt(s["mean"])))
        elif s["failed"]:
            o.append('<text x="%.1f" y="%.1f" text-anchor="middle" style="fill:#f87171;font-size:16px">x FAIL</text>' % (X(i), T + 14))
        o.append('<text x="%.1f" y="%d" text-anchor="middle">%s</text>' % (X(i), h - B + 20, html.escape(step["label"])))
    o.append('<text x="%d" y="%d" text-anchor="middle">%s</text>' % ((L + w - R) / 2, h - 8, "setting"))
    o.append('<text transform="translate(14,%d) rotate(-90)" text-anchor="middle">score (dots = each run)</text>' % ((T + h - B) / 2))
    o.append("</svg>")
    return "".join(o)


def write(sweep, folder):
    stats, base, best_i, noise, verdict, cls = analyse(sweep)
    steps = sweep["steps"]
    best = stats[best_i] if best_i is not None else None
    gain = (best["mean"] / base["mean"] - 1) * 100 if best and base else None
    cards = [
        ("Sweep", html.escape(sweep["title"]), ""),
        ("Starting score", _fmt(base["mean"]) if base else "-", ""),
        ("Best score", _fmt(best["mean"]) if best else "-", "good" if gain and gain > 0 else ""),
        ("Best setting", html.escape(steps[best_i]["label"]) if best_i is not None else "-", ""),
        ("Gain", ("%+.2f%%" % gain) if gain is not None else "-", "good" if (gain or 0) > 0 else "meh"),
        ("Run-to-run noise", ("+/-%.0f pts" % noise) if noise else "-", ""),
    ]
    rows = []
    for i, (step, s) in enumerate(zip(steps, stats)):
        klass = "best" if i == best_i else ("fail" if s["failed"] else "")
        d = ((s["mean"] / base["mean"] - 1) * 100) if s.get("mean") and base else None
        runs = ", ".join(_fmt(r.get("score")) if not r.get("failed") else "FAIL" for r in step["runs"])
        rows.append("<tr class='%s'><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td>"
                    "<td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (
                        klass, html.escape(step["label"]), _fmt(s.get("mean")), ("%+.2f%%" % d) if d is not None else "-", runs,
                        _fmt(s.get("avg_eff_mhz")), _fmt(s.get("tdm_xbar_mhz")), _fmt(s.get("tdm_mem_mhz")),
                        _fmt(s.get("avg_core_v"), 3), _fmt(s.get("avg_power_w")), _fmt(s.get("max_hotspot_c"), 1),
                        _fmt(s.get("max_pin_a"), 2), html.escape(step.get("note", "") or ("aborted: " + step["aborted"] if step.get("aborted") else ""))))
    page = """<!DOCTYPE html><html><head><meta charset="utf-8"><title>%s</title><style>%s</style></head><body>
<h1>%s</h1><div class="sub">%s &middot; %s &middot; %d run(s) per step &middot; <a href="../index.html">all sweeps</a></div>
<div class="verdict %s">%s</div>
<div class="cards">%s</div>
<div class="chart">%s</div>
<table><tr><th>Setting</th><th>Avg score</th><th>vs start</th><th>Runs</th><th>Core MHz</th><th>XBAR MHz</th><th>VRAM MHz</th>
<th>Core V</th><th>GPU W</th><th>Hotspot C</th><th>Max pin A</th><th>Notes</th></tr>%s</table>
<p class="sub">Core MHz / Core V / GPU W are HWiNFO averages while the GPU was loaded; XBAR and VRAM MHz come from 3DMark's own monitoring.
Green = best stable step. The blue band is your starting score +/- 2x the typical spread between repeat runs: anything inside it is noise.</p>
</body></html>""" % (
        html.escape(sweep["title"]), CSS, html.escape(sweep["title"]), html.escape(sweep["started"]), html.escape(sweep["benchmark"]),
        sweep["runs_per_step"], cls, html.escape(verdict),
        "".join("<div class='card'><span>%s</span><b class='%s'>%s</b></div>" % (a, c, b) for a, b, c in cards),
        _chart(steps, stats, base, noise, best_i), "".join(rows))
    path = os.path.join(folder, "report.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(page)
    write_index(os.path.dirname(folder))
    return path, verdict


def write_index(root):
    items = []
    for d in sorted(os.listdir(root), reverse=True):
        j = os.path.join(root, d, "sweep.json")
        if os.path.exists(j):
            try:
                with open(j, encoding="utf-8") as f:
                    sw = json.load(f)
                _, _, _, _, verdict, cls = analyse(sw)
                items.append("<tr><td><a href='%s/report.html'>%s</a></td><td>%s</td><td style='text-align:left' class='%s'>%s</td></tr>" % (
                    d, html.escape(sw["title"]), html.escape(sw["started"]), cls, html.escape(verdict)))
            except Exception:
                pass
    page = ("<!DOCTYPE html><html><head><meta charset='utf-8'><title>Clock sweeps</title><style>%s</style></head><body>"
            "<h1>Clock sweeps</h1><div class='sub'>Newest first</div><table><tr><th>Sweep</th><th>Started</th>"
            "<th style='text-align:left'>Result</th></tr>%s</table></body></html>") % (CSS, "".join(items))
    with open(os.path.join(root, "index.html"), "w", encoding="utf-8") as f:
        f.write(page)
