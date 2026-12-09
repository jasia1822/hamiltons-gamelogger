"""Live view of the session in progress: tails PresentMon's CSV and HWiNFO's log once a second."""
import bisect
import csv
import io
import logging
import math
import os
import re
import statistics
import threading
import time
from collections import deque

import numpy as np

from . import frames, parse_hwinfo, sensors

log = logging.getLogger("gamelogger.live")

HW_KEYS = {
    "gpu_clock": [r"^GPU Clock \[", r"^GPU Effective Clock"],     # GPU Clock = the number MSI Afterburner shows
    "gpu_power": [r"^GPU Power \[W\]", r"^Total Board Power", r"^GPU ASIC Power", r"^GPU PPT \[W\]", r"^Total Graphics Power"],
    "gpu_temp": [r"^GPU Temperature"],
    "gpu_mem_temp": [r"^GPU Memory Junction Temperature", r"^GPU Memory Temperature"],
    "gpu_load": [r"^GPU Core Load", r"^GPU Utilization", r"^GPU D3D Usage"],
    "gpu_voltage": [r"^GPU Core Voltage"],
    "gpu_vram": [r"^GPU Memory Allocated", r"^GPU D3D Memory Dedicated", r"^GPU Memory Usage \[MB\]"],
    "cpu_temp": [r"^CPU \(Tctl/Tdie\)", r"^CPU Package \[", r"^CPU Die \(average\)"],
    "cpu_usage": [r"^Total CPU Usage"],
    "cpu_power": [r"^CPU Package Power", r"^CPU PPT \[W\]"],
}
GPU_KEYS = {"gpu_clock", "gpu_temp", "gpu_mem_temp", "gpu_load", "gpu_voltage", "gpu_vram"}


class Tail:
    """Incrementally read complete lines from a growing file."""

    def __init__(self, path, encoding="utf-8"):
        self.path, self.encoding = path, encoding
        self.offset, self.rest = 0, b""

    def read(self, max_bytes=8_000_000):
        try:
            with open(self.path, "rb") as f:
                f.seek(self.offset)
                data = f.read(max_bytes)
        except OSError:
            return []
        if not data:
            return []
        self.offset += len(data)
        data = self.rest + data
        lines = data.split(b"\n")
        self.rest = lines.pop()
        return [ln.rstrip(b"\r").decode(self.encoding, errors="replace") for ln in lines if ln.strip()]


class LiveMonitor(threading.Thread):
    def __init__(self, session, hw_log_getter, cfg):
        super().__init__(name="live", daemon=True)
        self.session, self.hw_log_getter, self.cfg = session, hw_log_getter, cfg
        self.stop_event = threading.Event()
        self.lock = threading.Lock()
        self.pm_tail = None
        self.pm_cols = None
        self.stream_counts = {}
        self.main_key = None
        self.frames = deque(maxlen=60000)          # (t, ft, gpu_busy) of the main stream
        self.t = 0.0
        self.hist = np.zeros(20001, dtype=np.int64)   # 0.05 ms bins up to 1000 ms
        self.count = 0
        self.sum_ft = 0.0
        self.hitches = 0
        self.big = 0
        self.on_pace = 0
        self.recent = deque(maxlen=61)
        self.fg_raw = deque(maxlen=240)            # raw present times, to spot frame generation
        self.fg_short = deque(maxlen=240)
        self.fg_typ = None
        self.fg_k = 2
        self.fg_n = 0                              # presents seen, for re-checking frame generation every 60
        self.fg_active = False
        self.prev_hitch = self.prev_big = False
        self.hw_tail = None
        self.hw_path = None
        self.hw_header = None
        self.hw_idx = {}
        self.hw_cands = {}
        self.hw_order = None
        self.hw_rows = deque(maxlen=600)          # (ts, {key: value})

    # ------------------------------------------------------------------ PresentMon
    def _pm_tick(self):
        path = os.path.join(self.session.folder, "presentmon.csv")
        if self.pm_tail is None:
            if not os.path.exists(path):
                return
            self.pm_tail = Tail(path)
        lines = self.pm_tail.read()
        if not lines:
            return
        if self.pm_cols is None:
            at = next((i for i, ln in enumerate(lines) if "msbetweenpresents" in ln.lower()), None)
            if at is None:
                return                                  # no header yet: everything before it isn't frame data
            header = next(csv.reader([lines[at].lstrip("\ufeff")]))
            low = {h.strip().lower(): i for i, h in enumerate(header)}
            self.pm_cols = {
                "pid": low.get("processid"), "sc": low.get("swapchainaddress"),
                "ft": low.get("msbetweenpresents"), "gb": low.get("msgpubusy"),
                "pclat": low.get("mspclatency"),
                "cpub": low.get("mscpubusy"),
                "disp": next((low[x] for x in ("msuntildisplayed", "displaylatency") if x in low), None),
                "lat_fb": next((low[x] for x in ("msclicktophotonlatency", "msallinputtophotonlatency") if x in low), None),
            }
            lines = lines[at + 1:]
            if self.pm_cols["ft"] is None or self.pm_cols["pid"] is None:
                self.pm_cols = None
                return
        c = self.pm_cols
        rows = csv.reader(io.StringIO("\n".join(lines)))
        pids = set(self.session.meta.get("pids") or [])
        new = []
        for r in rows:
            try:
                key = (r[c["pid"]], r[c["sc"]] if c["sc"] is not None else "")
                ft = float(r[c["ft"]])
            except (IndexError, ValueError, TypeError):
                continue
            self.stream_counts[key] = self.stream_counts.get(key, 0) + 1
            gb = None
            if c["gb"] is not None:
                try:
                    gb = float(r[c["gb"]])
                except (ValueError, IndexError):
                    gb = None
            lat = None
            # Prefer real PresentMon MsPCLatency (NVIDIA Reflex / Intel PC Latency), fall back to CPUBusy + UntilDisplayed
            if c.get("pclat") is not None:
                try:
                    lv = float(r[c["pclat"]])
                    if 0.5 <= lv <= 500.0:
                        lat = lv
                except (ValueError, IndexError):
                    pass
            if lat is None and c.get("disp") is not None:
                try:
                    dv = float(r[c["disp"]])
                    cb = float(r[c["cpub"]]) if c.get("cpub") is not None else 0.0
                    lv = dv + (cb if 0.0 <= cb <= 250.0 else 0.0)
                    if 0.5 <= lv <= 500.0:
                        lat = lv
                except (ValueError, IndexError):
                    pass
            if lat is None and c.get("lat_fb") is not None:
                try:
                    lv = float(r[c["lat_fb"]])
                    if 0.5 <= lv <= 500.0:
                        lat = lv
                except (ValueError, IndexError):
                    pass
            new.append((key, ft, gb, lat))
        if not self.stream_counts:
            return
        best = max(self.stream_counts, key=lambda k: (int(k[0]) in pids if k[0].isdigit() else False, self.stream_counts[k]))
        if best != self.main_key:
            if self.main_key is not None:          # the game's own swap chain overtook a launcher/splash one
                with self.lock:
                    self.frames.clear()
                    self.recent.clear()
                    self.fg_raw.clear()
                    self.fg_short.clear()
                    self.fg_typ, self.fg_active, self.prev_hitch, self.prev_big = None, False, False, False
                    self.hist[:] = 0
                    self.t = self.sum_ft = 0.0
                    self.count = self.hitches = self.big = self.on_pace = 0
                    self._lat_sum = 0.0
                    self._lat_cnt = 0
                    if getattr(self, "_lat_buf", None) is not None:
                        self._lat_buf.clear()
            self.main_key = best
        factor, min_ms = self.cfg.get("stutter_factor", 2.0), self.cfg.get("stutter_min_ms", 4.0)
        counting = time.time() >= self.count_from()     # the first minute and a half (menus, loading) isn't counted
        with self.lock:
            for key, ft, gb, lat in new:
                if key != self.main_key or not (ft > 0):
                    continue
                if lat is not None:
                    self._lat_buf = (getattr(self, "_lat_buf", None) or deque(maxlen=120))
                    self._lat_buf.append(lat)
                    if counting:
                        self._lat_sum = getattr(self, "_lat_sum", 0.0) + lat
                        self._lat_cnt = getattr(self, "_lat_cnt", 0) + 1
                raw = ft
                ft = self._frame_gen(raw)
                self.t += raw / 1000.0
                self.frames.append((self.t, ft, gb))
                if ft >= frames.STALL_MS or len(self.fg_raw) < 120:   # first ~second: let frame-gen detection settle
                    continue
                is_hitch, on_pace = False, True
                if len(self.recent) >= 15:
                    med = statistics.median(self.recent)
                    is_hitch = ft > med * factor and ft - med > min_ms
                    on_pace = abs(ft - med) <= 0.10 * med
                self.recent.append(ft)
                if counting:
                    self.count += 1
                    self.sum_ft += ft
                    self.hist[min(20000, int(ft * 20))] += 1
                    self.on_pace += on_pace
                    if is_hitch and not self.prev_hitch:      # one stutter can span several frames: count it once
                        self.hitches += 1
                    if ft >= 50 and not self.prev_big:
                        self.big += 1
                self.prev_hitch, self.prev_big = is_hitch, ft >= 50

    def count_from(self):
        return (self.session.meta.get("start_ts") or 0) + max(0.0, float(self.cfg.get("trim_start_s", 90) or 0))

    def _frame_gen(self, ft):
        """Same as frames.collapse_frame_gen, live: with frame generation on, each present is averaged with its
        partners (the last k presents) so lows, hitches and pacing follow the real rendered frames."""
        self.fg_raw.append(ft)
        self.fg_n += 1
        # every 60 presents (counted: the buffer's length sticks at 240 once full, and 240 % 60 == 0 re-ran this
        # on every single frame while gaming)
        if self.fg_n % 60 == 0 or self.fg_typ is None:
            self.fg_typ = float(np.percentile(self.fg_raw, 90))
            raw = np.fromiter(self.fg_raw, float)
            longs = int(np.sum(raw > frames.FG_LONG * self.fg_typ))
            self.fg_k = int(min(4, max(2, round(len(raw) / max(1, longs)))))
        self.fg_short.append(ft < frames.FG_SHORT * self.fg_typ)
        self.fg_active = len(self.fg_short) >= 120 and sum(self.fg_short) / len(self.fg_short) >= frames.FG_MIN_SHARE
        if not self.fg_active:
            return ft
        k = min(self.fg_k, len(self.fg_raw))
        return sum(self.fg_raw[-i] for i in range(1, k + 1)) / k

    def _pct(self, p):
        if self.count == 0:
            return None
        cum = np.cumsum(self.hist)
        idx = int(np.searchsorted(cum, self.count * p / 100.0))
        return (idx + 0.5) / 20.0

    # ------------------------------------------------------------------ HWiNFO
    def _hw_tick(self):
        path = self.hw_log_getter()
        if not path:
            return
        if path != self.hw_path:
            self.hw_path, self.hw_tail, self.hw_header, self.hw_idx, self.hw_cands = None, None, None, {}, {}
            try:
                size = os.path.getsize(path)
                with open(path, "rb") as f:
                    first_raw = f.read(65536).split(b"\n", 1)[0]
                    f.seek(max(0, size - 131072))
                    tail = f.read()
            except OSError:
                return
            if not first_raw.strip():
                return
            enc = "utf-8"
            try:
                first_raw.decode("utf-8")
            except UnicodeDecodeError:
                enc = "cp1252"
            first = first_raw.rstrip(b"\r").decode(enc, errors="replace").lstrip("\ufeff")
            self._hw_header(first)
            self.hw_tail = Tail(path, enc)
            self.hw_path = path
            recent = tail.split(b"\n")[1:-1]
            for ln in recent[-120:]:
                self._hw_row(ln.rstrip(b"\r").decode(enc, errors="replace"))
            self.hw_tail.offset = size
            return
        if not self.hw_tail:
            return
        for ln in self.hw_tail.read():
            self._hw_row(ln)

    def _hw_header(self, line):
        self.hw_header = next(csv.reader([line]))
        for key, pats in HW_KEYS.items():
            for pat in pats:
                idx = [i for i, n in enumerate(self.hw_header) if re.search(pat, n.strip(), re.I)]
                if idx:
                    self.hw_cands[key] = idx
                    break
        self.pin_idx = [i for i, n in enumerate(self.hw_header)
                        if re.search(r"\[A\]\s*$", n) and sensors.PIN_RE.search(n) and not sensors.NOT_PIN_RE.search(n)]

    def _hw_row(self, line):
        if not self.hw_header:
            return
        r = next(csv.reader([line]))
        if not r or not parse_hwinfo.DATE_RE.match(r[0]):
            return
        if self.hw_order is None:
            self.hw_order = parse_hwinfo._date_order(r[0], time.time())
        ts = parse_hwinfo._to_ts(r[0], r[1] if len(r) > 1 else "", self.hw_order) or time.time()

        def num(i):
            try:
                return float(r[i])
            except (ValueError, IndexError):
                return None
        # duplicate sensor names (dGPU vs iGPU): the busiest 'GPU Power' column marks the dGPU block
        if "gpu_power" in self.hw_cands and "gpu_power" not in self.hw_idx:
            vals = [(num(i) or -1, i) for i in self.hw_cands["gpu_power"]]
            self.hw_idx["gpu_power"] = max(vals)[1]
        anchor = self.hw_idx.get("gpu_power")
        vals = {}
        for key, cands in self.hw_cands.items():
            if key not in self.hw_idx:
                if key in GPU_KEYS and anchor is not None and len(cands) > 1:
                    self.hw_idx[key] = min(cands, key=lambda i: abs(i - anchor))
                else:
                    self.hw_idx[key] = cands[0]
            v = num(self.hw_idx[key])
            if v is not None:
                vals[key] = v
        pins = [num(i) for i in getattr(self, "pin_idx", [])]
        pins = [p for p in pins if p is not None]
        if pins:
            vals["pin_max"] = max(pins)
        with self.lock:
            self.hw_rows.append((ts, vals))

    # ------------------------------------------------------------------ loop + snapshot
    def run(self):
        while not self.stop_event.is_set():
            try:
                self._pm_tick()
            except Exception:
                log.exception("live PresentMon tail failed")
            try:
                self._hw_tick()
            except Exception:
                log.exception("live HWiNFO tail failed")
            self.stop_event.wait(1.0)

    def stop(self):
        self.stop_event.set()

    def snapshot(self):
        with self.lock:
            fr = list(self.frames)
            hw = list(self.hw_rows)
            count, sum_ft, hitches, big, on_pace = self.count, self.sum_ft, self.hitches, self.big, self.on_pace
            p99 = self._pct(99) if count else None
            p999 = self._pct(99.9) if count else None
            fg_active = bool(self.fg_active)
            lat_vals = list(getattr(self, "_lat_buf", ()) or ())
            lat_sum = getattr(self, "_lat_sum", 0.0)
            lat_cnt = getattr(self, "_lat_cnt", 0)
        pc_lat_now = round(sum(lat_vals) / len(lat_vals), 1) if lat_vals else None
        pc_lat_avg = round(lat_sum / lat_cnt, 1) if lat_cnt >= 10 else pc_lat_now
        if fr:      # nothing below looks further back than 2 minutes: skip the rest of the buffer (up to 60 000 frames)
            fr = fr[bisect.bisect_left(fr, fr[-1][0] - 120.0, key=lambda x: x[0]):]
        now_t = fr[-1][0] if fr else 0.0
        fps_series = []
        if fr:
            buckets = {}
            for t, ft, _ in fr:
                b = int((now_t - t) * 2)
                if b >= 240 or ft >= frames.STALL_MS:
                    continue
                c, s = buckets.get(b, (0, 0.0))
                buckets[b] = (c + 1, s + ft)
            fps_series = [[-b / 2, round(c / (s / 1000.0), 1)] for b, (c, s) in sorted(buckets.items(), reverse=True) if s > 0 and c >= 3]
        last1 = [ft for t, ft, _ in fr if t >= now_t - 1.0]
        trace = [round(ft, 2) for t, ft, _ in fr if t >= now_t - 15][-2500:]
        gb_recent = [(gb, ft) for t, ft, gb in fr if t >= now_t - 5 and gb is not None]
        stats_now = None
        if count:
            active = sum_ft / 1000.0
            avg = count / active if active > 0 else None
            res = {"avg_fps": avg, "p1_low_fps": 1000 / p99 if p99 else None, "p01_low_fps": 1000 / p999 if p999 else None,
                   "hitches": hitches, "hitches_per_min": hitches / (active / 60) if active > 0 else 0, "big_hitches": big,
                   "pace10_pct": on_pace / count * 100, "active_s": active, "frames": count}
            sc = frames.score(res) if res["p1_low_fps"] else None
            if sc:
                res.update(score=sc["score"], grade=sc["grade"])
            stats_now = {k: (None if isinstance(v, float) and not math.isfinite(v) else v) for k, v in res.items()}
            stats_now["frame_gen"] = fg_active
        sensors_now = hw[-1][1] if hw else {}
        keys = ("gpu_clock", "gpu_power", "gpu_temp", "gpu_mem_temp", "cpu_temp", "gpu_load", "cpu_usage", "pin_max")
        hw_recent = [x for x in hw if x[0] >= time.time() - 180]
        sensor_series = {"t": [round(ts - time.time(), 1) for ts, _ in hw_recent]}
        for k in keys:
            if any(k in v for _, v in hw_recent):
                sensor_series[k] = [v.get(k) for _, v in hw_recent]
        return {
            "counting_in": max(0.0, round(self.count_from() - time.time(), 1)),
            "fps_now": round(len(last1) / (sum(last1) / 1000.0), 1) if last1 and sum(last1) > 0 else None,
            "gpu_busy_now": round(sum(g for g, _ in gb_recent) / sum(f for _, f in gb_recent) * 100, 1) if gb_recent else None,
            "pc_latency_now": pc_lat_now,
            "pc_latency_avg": pc_lat_avg,
            "fps_series": fps_series, "ft_trace": trace, "stats": stats_now, "sensors": sensors_now,
            "sensor_series": sensor_series, "hwinfo_live": bool(hw), "frames_live": bool(fr),
        }
