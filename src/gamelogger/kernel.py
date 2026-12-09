"""Time each CPU core spends running drivers (DPCs and interrupts), sampled four times a second while a game runs.

A driver that hogs a core for a few milliseconds (network, audio, USB, storage, the GPU driver itself) holds up the
game's threads on that core and shows as a stutter. Windows keeps a running total of DPC and interrupt time per core;
reading it is one cheap system call, so the sampler costs well under 0.1% of one core. It is not LatencyMon: it sees
how much driver time each quarter second had, not which driver or the length of each call, but a burst big enough to
cause a stutter shows up clearly.

Samples go to <session>/kernel.csv as the game runs (a few hundred KB for a long session), so they survive a crash.
The processor turns them into summary['kernel'] and a chart, and marks stutters that line up with a driver burst."""
import logging
import os
import threading
import time

import numpy as np

log = logging.getLogger("gamelogger.kernel")
HZ = 4.0
FLUSH_S = 30.0


def _split(t):
    """(DPC time, interrupt time, total time) for one core's cpu_times. On Windows psutil's 'system' already
    includes the DPC and interrupt time (it's kernel time minus idle), so the total is user + system + idle.
    On Linux (tests) softirq and irq stand in for them and are separate from system."""
    dpc = getattr(t, "dpc", None)
    if dpc is not None:
        return float(dpc), float(getattr(t, "interrupt", 0.0)), float(t.user + t.system + t.idle)
    tot = sum(getattr(t, f) for f in t._fields if f not in ("guest", "guest_nice"))
    return float(getattr(t, "softirq", 0.0)), float(getattr(t, "irq", 0.0)), float(tot)


class Sampler(threading.Thread):
    def __init__(self, path, start_ts):
        super().__init__(name="kernel", daemon=True)
        self.path, self.start_ts = path, start_ts
        self.stop_event = threading.Event()
        self.ok = False

    def run(self):
        try:
            import psutil
        except ImportError:
            return
        try:
            prev = [_split(t) for t in psutil.cpu_times(percpu=True)]
            f = open(self.path, "w", encoding="ascii", buffering=1 << 16)
        except Exception:
            log.warning("driver time sampling is not available", exc_info=True)
            return
        self.ok = True
        f.write(f"# cores={len(prev)} hz={HZ:g}\nt,dpc,isr,core,core_id\n")
        last_flush = time.time()
        try:
            while not self.stop_event.wait(1.0 / HZ):
                try:
                    cur = [_split(t) for t in psutil.cpu_times(percpu=True)]
                except Exception:
                    continue
                if len(cur) != len(prev):
                    prev = cur
                    continue
                dpc = isr = span = 0.0
                best, best_i = 0.0, 0
                for i, (a, b) in enumerate(zip(prev, cur)):
                    dd, di, dt = b[0] - a[0], b[1] - a[1], b[2] - a[2]
                    if dt <= 0:
                        continue
                    dpc += dd
                    isr += di
                    span += dt
                    share = (dd + di) / dt
                    if share > best:
                        best, best_i = share, i
                prev = cur
                if span <= 0:
                    continue
                now = time.time()
                f.write(f"{now - self.start_ts:.2f},{dpc / span * 100:.2f},{isr / span * 100:.2f},{best * 100:.1f},{best_i}\n")
                if now - last_flush > FLUSH_S:
                    f.flush()
                    last_flush = now
        finally:
            try:
                f.close()
            except Exception:
                pass

    def stop(self):
        self.stop_event.set()
        self.join(timeout=3)


# ------------------------------------------------------------------ after the session
def load(folder):
    """kernel.csv (or the .gz kept after processing) -> dict of arrays, or None."""
    import gzip
    p = os.path.join(folder, "kernel.csv")
    opener = open
    if not os.path.exists(p):
        p += ".gz"
        opener = gzip.open
        if not os.path.exists(p):
            return None
    cores = None
    rows = []
    try:
        with opener(p, "rt", encoding="ascii", errors="replace") as f:
            for ln in f:
                if ln.startswith("#"):
                    for part in ln[1:].split():
                        if part.startswith("cores="):
                            cores = int(part[6:])
                    continue
                if not ln[:1].isdigit():
                    continue
                bits = ln.strip().split(",")
                if len(bits) >= 5:
                    try:
                        rows.append([float(x) for x in bits[:5]])
                    except ValueError:
                        pass
    except OSError:
        return None
    if len(rows) < 20:
        return None
    a = np.array(rows, dtype=float)
    return {"t": a[:, 0], "dpc": a[:, 1], "isr": a[:, 2], "core": a[:, 3], "core_id": a[:, 4].astype(int), "cores": cores}


def threshold(core):
    """Busiest-core driver share that counts as a burst: well above this session's normal, and at least 12%
    (30 ms of a quarter second)."""
    v = core[np.isfinite(core)]
    if not v.size:
        return 12.0
    return float(max(12.0, 2.5 * np.percentile(v, 95)))


def analyse(k, w0, w1):
    """Summary of driver time over the counted part of the session."""
    if not k:
        return None
    m = (k["t"] >= w0) & (k["t"] <= w1)
    if m.sum() < 20:
        m = np.ones_like(k["t"], dtype=bool)
    t, dpc, isr, core, cid = k["t"][m], k["dpc"][m], k["isr"][m], k["core"][m], k["core_id"][m]
    thr = threshold(core)
    burst = core >= thr
    starts = burst & ~np.r_[False, burst[:-1]]
    mins = max(1e-6, (t[-1] - t[0]) / 60.0)
    who = np.bincount(cid[burst]) if burst.any() else np.zeros(1, dtype=int)
    worst = np.argsort(core)[::-1][:8]
    return {
        "samples": int(m.sum()), "hz": HZ, "cores": k.get("cores"),
        "dpc_pct": round(float(np.mean(dpc)), 3), "isr_pct": round(float(np.mean(isr)), 3),
        "core_avg": round(float(np.mean(core)), 2), "core_p99": round(float(np.percentile(core, 99)), 1),
        "core_max": round(float(np.max(core)), 1), "threshold": round(thr, 1),
        "bursts": int(starts.sum()), "bursts_per_min": round(float(starts.sum() / mins), 2),
        "burst_core": int(np.argmax(who)) if burst.any() else None,
        "burst_core_share": round(float(who.max() / max(1, burst.sum()) * 100)) if burst.any() else None,
        "worst": [{"t": round(float(t[i]), 1), "pct": round(float(core[i]), 1), "core": int(cid[i])}
                  for i in sorted(worst, key=lambda i: t[i]) if core[i] >= thr],
    }


def timeseries(k, max_points=1500):
    """Chart data: whole-CPU driver time and the busiest core's, averaged into at most max_points buckets
    (the busiest core keeps its peak in each bucket, so a burst never disappears from the chart)."""
    if not k:
        return None
    n = k["t"].size
    step = max(1, int(np.ceil(n / max_points)))
    pad = (-n) % step

    def agg(v, fn):
        vv = np.concatenate([v, np.full(pad, np.nan)]).reshape(-1, step)
        with np.errstate(all="ignore"):
            return fn(vv, axis=1)
    tt = k["t"][::step]
    tot = agg(k["dpc"] + k["isr"], np.nanmean)
    core = agg(k["core"], np.nanmax)
    r = lambda v, d: [None if not np.isfinite(x) else round(float(x), d) for x in v]     # noqa: E731
    return {"t": r(tt, 1), "total": r(tot, 2), "core": r(core, 1)}
