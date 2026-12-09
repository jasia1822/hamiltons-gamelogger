"""Reader for PresentMon console CSV (v2 default columns, with fallbacks for v1 names). Two passes so long
captures don't need all rows in memory: pass 1 finds the game's main swap chain, pass 2 extracts it."""
import csv
from array import array
from collections import Counter

import numpy as np

COLS = {
    "t": ["cpustarttime", "timeinseconds", "timeinms", "cpustartqpctime"],
    "ft": ["msbetweenpresents"],
    "disp": ["msbetweendisplaychange"],
    "gpu_busy": ["msgpubusy", "msgpuactive"],
    "gpu_wait": ["msgpuwait"],
    "cpu_busy": ["mscpubusy"],
    "cpu_wait": ["mscpuwait"],
    "gpu_time": ["msgputime"],
    "pc_latency": ["mspclatency"],
    "input_latency": ["msallinputtophotonlatency"],
    "click_latency": ["msclicktophotonlatency"],
    "display_latency": ["msuntildisplayed"],         # Present() call -> on screen
    "display_latency_v2": ["displaylatency"],        # frame start -> on screen (PresentMon 2 metric name; already includes CPU busy)
    "displayed_time": ["displayedtime"],
    "dropped": ["dropped"],
}
TEXT_COLS = {"mode": ["presentmode"], "runtime": ["presentruntime"], "tearing": ["allowstearing"],
             "sync": ["syncinterval"], "frame_type": ["frametype"]}


# present mode per frame, as a small number (stored with the frames, so the dashboard can say when Windows composited)
MODE_CODES = {"hardware: independent flip": 0, "hardware composed: independent flip": 0, "hardware: legacy flip": 3,
              "hardware: legacy copy to front buffer": 3, "composed: flip": 1, "composed: composition atlas": 1,
              "composed: copy with gpu gdi": 2, "composed: copy with cpu gdi": 2}
MODE_NAMES = {0: "Independent flip", 1: "Composed flip", 2: "Composed copy", 3: "Legacy flip", 4: "Other"}


def _mode(v):
    return MODE_CODES.get(v.strip().lower(), 4) if v else np.nan


def _f(v):
    try:
        return float(v)
    except (ValueError, TypeError):
        return np.nan


def _is_header(row):
    return any(h.strip().lstrip("\ufeff").strip().lower() == "msbetweenpresents" for h in row)


def _rows_after_header(f):
    """csv rows after the header line (status text PresentMon may print first is skipped). -> (header, reader)"""
    rd = csv.reader(f)
    for row in rd:
        if row and _is_header(row):
            return row, rd
    raise ValueError("Not a PresentMon CSV (no MsBetweenPresents column)")


def parse(path, pids=None, names=None):
    pids = {int(p) for p in (pids or [])}
    names = {n.lower() for n in (names or [])}
    with open(path, newline="", encoding="utf-8-sig", errors="replace") as f:
        header, rd = _rows_after_header(f)
        low = {h.strip().lstrip("\ufeff").strip().lower(): i for i, h in enumerate(header)}
        i_app, i_pid, i_sc = low.get("application"), low.get("processid"), low.get("swapchainaddress")
        i_ft = next((low[c] for c in COLS["ft"] if c in low), None)
        if i_ft is None or i_pid is None:
            raise ValueError("Not a PresentMon CSV (no MsBetweenPresents / ProcessID column)")
        req_idx = max(i for i in (i_ft, i_pid, i_app, i_sc) if i is not None)
        counts = Counter()
        apps = {}
        for r in rd:
            if len(r) <= req_idx:
                continue
            app = r[i_app] if i_app is not None else ""
            try:
                pid = int(r[i_pid])
            except ValueError:
                continue
            if names and app.lower() not in names and pid not in pids:
                continue
            key = (pid, r[i_sc] if i_sc is not None else "")
            counts[key] += 1
            apps[pid] = app
    if not counts:
        return None
    # prefer processes we saw during the session, then most frames
    best = max(counts, key=lambda k: (k[0] in pids, counts[k]))
    pid, sc = best
    pid_s = str(pid)
    idx = {k: next((low[c] for c in v if c in low), None) for k, v in COLS.items()}
    tidx = {k: next((low[c] for c in v if c in low), None) for k, v in TEXT_COLS.items()}
    arrs = {k: array("d") for k, i in idx.items() if i is not None}
    i_mode = tidx.get("mode")
    if i_mode is not None:
        arrs["mode_code"] = array("d")
    text = {k: Counter() for k, i in tidx.items() if i is not None}
    req2 = max(i for i in (i_ft, i_pid, i_sc) if i is not None)
    with open(path, newline="", encoding="utf-8-sig", errors="replace") as f:
        _, rd = _rows_after_header(f)
        for r in rd:
            if len(r) <= req2 or r[i_pid].strip() != pid_s or (i_sc is not None and r[i_sc] != sc):
                continue
            for k, a in arrs.items():
                if k == "mode_code":
                    a.append(_mode(r[i_mode]) if i_mode < len(r) else np.nan)
                else:
                    a.append(_f(r[idx[k]]) if idx[k] < len(r) else np.nan)
            for k, c in text.items():
                if tidx[k] < len(r):
                    c[r[tidx[k]]] += 1
    out = {k: np.frombuffer(a, dtype=float).copy() for k, a in arrs.items()}
    out["meta"] = {
        "application": apps.get(pid, ""),
        "pid": pid,
        "time_column": next((c for c in COLS["t"] if c in low), None),
        "text": {k: c.most_common(3) for k, c in text.items()},
        "other_processes": sorted({(apps.get(k[0], "?"), n) for k, n in counts.items() if k != best},
                                  key=lambda x: -x[1])[:8],
    }
    return out
