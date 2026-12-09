"""Tolerant reader for HWiNFO sensor CSV logs (default 'two header' format, any locale encoding)."""
import csv
import re
from dataclasses import dataclass
from datetime import datetime

import numpy as np

DATE_RE = re.compile(r"^\s*\d{1,4}[./-]\d{1,2}[./-]\d{1,4}\s*$")
TIME_RE = re.compile(r"(\d{1,2}):(\d{1,2}):(\d{1,2})(?:[.,](\d{1,6}))?")
UNIT_RE = re.compile(r"\[([^\]]+)\]\s*$")


@dataclass
class Column:
    label: str      # "group | name" (or just name)
    group: str
    name: str
    unit: str
    values: np.ndarray


@dataclass
class HwLog:
    times: np.ndarray           # epoch seconds
    columns: list
    sample_interval_s: float

    def by_label(self):
        return {c.label: c for c in self.columns}

    def window(self, t0, t1):
        """The samples between two epoch times (same columns)."""
        sel = (self.times >= t0) & (self.times <= t1)
        cols = [Column(c.label, c.group, c.name, c.unit, c.values[sel]) for c in self.columns]
        return HwLog(self.times[sel], cols, self.sample_interval_s)


def _decode(raw: bytes):
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", errors="replace"), "latin-1"


def _date_order(sample, expect_ts=None):
    parts = [int(x) for x in re.split(r"[./-]", sample.strip())]
    if len(str(re.split(r"[./-]", sample.strip())[0])) == 4:
        return "ymd"
    a, b = parts[0], parts[1]
    if a > 12:
        return "dmy"
    if b > 12:
        return "mdy"
    if expect_ts:
        def ts(order):
            d, m = (a, b) if order == "dmy" else (b, a)
            try:
                return datetime(parts[2] if parts[2] > 100 else 2000 + parts[2], m, d).timestamp()
            except ValueError:
                return float("inf")
        return min(("dmy", "mdy"), key=lambda o: abs(ts(o) - expect_ts))
    return "dmy"


def _to_ts(date_s, time_s, order):
    p = [int(x) for x in re.split(r"[./-]", date_s.strip())]
    if order == "ymd":
        y, m, d = p
    elif order == "dmy":
        d, m, y = p
    else:
        m, d, y = p
    if y < 100:
        y += 2000
    tm = TIME_RE.search(time_s or "")
    if not tm:
        return None
    h, mi, s, frac = tm.groups()
    us = int((frac or "0").ljust(6, "0")[:6])
    try:
        return datetime(y, m, d, int(h), int(mi), int(s), us).timestamp()
    except ValueError:
        return None


def _num(v):
    try:
        return float(v)
    except ValueError:
        t = v.strip().lower()
        if t == "yes":
            return 1.0
        if t == "no":
            return 0.0
        try:
            return float(t.replace(",", "."))
        except ValueError:
            return np.nan


def fix_clock_changes(ts, start_ts=None, end_ts=None, pad=60.0):
    """HWiNFO logs local time without an offset, so the night the clocks change a continuous log jumps by an
    hour. Remove each ~1 h jump, keeping whichever side lines up best with the session's real time window."""
    if len(ts) < 3:
        return ts
    d = np.diff(ts)
    med = float(np.median(d[np.isfinite(d)])) if np.isfinite(d).any() else 1.0
    for j in np.nonzero(np.isfinite(d) & (np.abs(np.abs(d) - 3600) < 150))[0]:
        delta = d[j] - med
        a = ts.copy()
        a[j + 1:] -= delta
        b = ts.copy()
        b[:j + 1] += delta
        if start_ts is not None and end_ts is not None:
            def score(x):
                return int(np.sum((x >= start_ts - pad) & (x <= end_ts + pad)))
            ts = a if score(a) >= score(b) else b
        else:
            ts = b      # without a reference, trust the newest rows (closest to 'now')
    return ts


def read_text(path):
    if str(path).endswith(".gz"):
        import gzip
        with gzip.open(path, "rb") as f:
            return _decode(f.read())
    with open(path, "rb") as f:
        return _decode(f.read())


def _first_cells(line):
    """Date and time of a data line without parsing its other few hundred fields."""
    parts = line.split(",", 2)
    return parts[0].strip().strip('"'), (parts[1].strip().strip('"') if len(parts) > 1 else "")


def _values(fields):
    out = []
    for v in fields:
        try:
            out.append(float(v))
        except ValueError:
            out.append(_num(v) if v else np.nan)
    return out


def parse(path, start_ts=None, end_ts=None, pad=5.0):
    """Samples between start_ts and end_ts (epoch, plus pad). Only the rows inside the window are converted, into
    one float matrix, so even a log of several hours stays small in memory."""
    text, _ = read_text(path)
    lines = text.splitlines()
    del text
    first = next((i for i, ln in enumerate(lines) if ln.strip()), None)
    if first is None or len(lines) - first < 2:
        raise ValueError("HWiNFO log is empty")
    header = next(csv.reader([lines[first]]))
    data_at, stamps, tail_at = [], [], []
    for i in range(first + 1, len(lines)):
        ln = lines[i]
        if not ln.strip():
            continue
        d, t = _first_cells(ln)
        if DATE_RE.match(d):
            data_at.append(i)
            stamps.append((d, t))
        else:
            tail_at.append(i)
    groups = None
    for i in reversed(tail_at):
        r = next(csv.reader([lines[i]]))
        if r != header and len(r) >= len(header) - 2:
            groups = r
            break
    if not data_at:
        raise ValueError("HWiNFO log has no samples")
    order = _date_order(stamps[0][0], start_ts)
    ts = np.array([_to_ts(d, t, order) or np.nan for d, t in stamps], dtype=float)
    ts = fix_clock_changes(ts, start_ts, end_ts)
    keep = ~np.isnan(ts)
    if start_ts is not None:
        keep &= ts >= start_ts - pad
    if end_ts is not None:
        keep &= ts <= end_ts + pad
    idx = np.nonzero(keep)[0]
    ts = ts[idx]
    ncol = len(header)
    mat = np.full((len(idx), ncol), np.nan)
    for k, j in enumerate(idx):
        r = next(csv.reader([lines[data_at[j]]]))[:ncol]
        if len(r) > 2:
            mat[k, 2:len(r)] = _values(r[2:])
    del lines
    cols = []
    seen = {}
    for ci, name in enumerate(header):
        if ci < 2:
            continue
        name = name.strip()
        if not name:
            continue
        group = (groups[ci].strip() if groups and ci < len(groups) else "")
        label = f"{group} | {name}" if group else name
        if label in seen:                      # duplicate columns: keep them distinguishable
            seen[label] += 1
            label = f"{label} #{seen[label]}"
        else:
            seen[label] = 1
        um = UNIT_RE.search(name)
        cols.append(Column(label, group, name, um.group(1) if um else "", mat[:, ci]))
    dt = float(np.median(np.diff(ts))) if len(ts) >= 2 else 0.0
    return HwLog(ts, cols, dt)


def slice_file(src, dst, start_ts, end_ts, pad=10.0):
    """Copy just the rows of a (possibly long) HWiNFO log that fall inside a session, keeping header + footer."""
    text, enc = read_text(src)
    lines = text.splitlines()
    if not lines:
        return 0
    data_lines, times, footer = [], [], []
    order = None
    for ln in lines[1:]:
        d, tm = _first_cells(ln)
        if DATE_RE.match(d):
            if order is None:
                order = _date_order(d, start_ts)
            t = _to_ts(d, tm, order)
            data_lines.append(ln)
            times.append(np.nan if t is None else t)
        elif ln.strip():
            footer.append(ln)
    ts = fix_clock_changes(np.array(times, dtype=float), start_ts, end_ts)
    keep = [ln for ln, t in zip(data_lines, ts) if np.isfinite(t) and start_ts - pad <= t <= end_ts + pad]
    out_enc = "utf-8" if enc.startswith("utf-8") else enc
    with open(dst, "w", encoding=out_enc, newline="\r\n", errors="replace") as f:
        f.write(lines[0] + "\n")
        for ln in keep:
            f.write(ln + "\n")
        for ln in footer[-2:]:
            f.write(ln + "\n")
    return len(keep)
