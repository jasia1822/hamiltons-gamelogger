"""HWiNFO log reading (the log GameLogger keeps running) + nvidia-smi, and a safety watchdog."""
import collections
import csv
import glob
import io
import math
import os
import re
import subprocess
import threading
import time

NOWIN = 0x08000000  # CREATE_NO_WINDOW: no console flash for tasklist/taskkill/nvidia-smi

LOG_DIRS = [
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "hwinfo_live"),  # GameLogger's own
    os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "HWiNFO64"),
]
PIN_RE = re.compile(r"^Pin \d+ Current \[A\]$")
WHEA_RE = re.compile(r"(?i)^total errors\s*\[")


def _size(p):
    try:
        with open(p, "rb") as f:
            f.seek(0, 2)
            return f.tell()
    except OSError:
        return -1


def find_active_log(wait_s=4.5):
    cands = []
    for d in LOG_DIRS:
        cands += glob.glob(os.path.join(d, "*.CSV")) + glob.glob(os.path.join(d, "*.csv"))
    cands = sorted(set(cands), key=os.path.getmtime, reverse=True)[:5]
    if not cands:
        return None
    sizes = {f: _size(f) for f in cands}
    time.sleep(wait_s)
    for f in cands:
        if _size(f) > sizes[f] >= 0:
            return f
    return None


def _num(s):
    s = (s or "").strip()
    if s == "Yes":
        return 1.0
    if s == "No":
        return 0.0
    try:
        v = float(s)
        return v if math.isfinite(v) else None
    except ValueError:
        return None


class HwLog:
    """Reads the header of a live HWiNFO CSV, maps the columns we care about, and reads rows by byte offset."""

    def __init__(self, path):
        self.path = path
        with open(path, "rb") as f:
            head = f.read(65536)
        self.enc = "utf-16" if head[:2] in (b"\xff\xfe", b"\xfe\xff") else "cp1252"
        first = head.split(b"\n", 1)[0].decode(self.enc, "replace").strip("\r\ufeff")
        self.header = next(csv.reader([first]))
        self.idx = self._map(self.header)

    @staticmethod
    def _map(h):
        def all_named(prefix):
            return [i for i, n in enumerate(h) if n.startswith(prefix)]

        # Anchor on an NVIDIA-only sensor first so RTX 50 cards (which have no GPU Hot Spot sensor) on a PC with
        # an AMD/Intel iGPU never pick the integrated graphics' sensors instead of the discrete GPU.
        anchor = (next((i for i, n in enumerate(h) if n.startswith("Performance Limit - Power")), None)
                  or next((i for i, n in enumerate(h) if n.startswith("GPU Memory Junction Temperature")), None)
                  or next((i for i, n in enumerate(h) if n.startswith("GPU Hot Spot Temperature")), None))

        def gpu(prefix):
            c = all_named(prefix)
            if not c:
                return None
            return min(c, key=lambda i: abs(i - anchor)) if anchor is not None else c[0]

        gpu_temp_idx = gpu("GPU Temperature [")
        all_gpu_temps = all_named("GPU Temperature [")
        hotspot = gpu("GPU Hot Spot Temperature")
        if hotspot is not None and gpu_temp_idx is not None and len(all_gpu_temps) > 1:
            if min(all_gpu_temps, key=lambda t: abs(t - hotspot)) != gpu_temp_idx:
                hotspot = None

        def first_pat(*pats):
            for p in pats:
                rx = re.compile(p, re.I)
                idx = next((i for i, n in enumerate(h) if rx.search(n.strip())), None)
                if idx is not None:
                    return idx
            return None

        wh = [i for i, n in enumerate(h) if WHEA_RE.match(n.strip())]
        m = {
            "gpu_power": gpu("GPU Power [W]"),
            "gpu_eff_mhz": gpu("GPU Effective Clock"),
            "gpu_clock_mhz": gpu("GPU Clock [MHz]"),
            "gpu_volt": gpu("GPU Core Voltage"),
            "msvdd_power": gpu("GPU MSVDD Power"),
            "msvdd_volt": gpu("GPU MSVDD Voltage"),
            "hotspot": hotspot,
            "mem_junction": gpu("GPU Memory Junction Temperature"),
            "gpu_temp": gpu("GPU Temperature ["),
            "gpu_load": gpu("GPU Core Load"),
            "power_limited": gpu("Performance Limit - Power"),
            "lim_thermal": gpu("Performance Limit - Thermal"),
            "lim_rel_volt": gpu("Performance Limit - Reliability Voltage"),
            "lim_max_volt": gpu("Performance Limit - Max Operating Voltage"),
            "lim_util": gpu("Performance Limit - Utilization"),
            "cpu_temp": first_pat(r"^CPU \(Tctl/Tdie\)", r"^CPU Package\s*\[°?[CF]\]", r"^Core Max\s*\[°?[CF]\]"),
            "cpu_power": first_pat(r"^CPU Package Power\s*\[W\]"),
            "whea": wh[-1] if wh else None,                                     # WHEA group sits at the end of the log
        }
        pins = [i for i, n in enumerate(h) if PIN_RE.match(n)]
        m["pins"] = pins
        conn_t = []
        if pins:
            first_v = next((i for i, n in enumerate(h) if n.startswith("Pin 1 Voltage")), pins[0])
            conn_t = [i for i in range(max(0, first_v - 8), first_v) if re.search(r"°?\s*[CF]\]\s*$", h[i], re.I)]
            last_pin_power = max((i for i, n in enumerate(h) if re.match(r"^Pin \d+ Power \[W\]$", n)), default=None)
            if last_pin_power is not None and last_pin_power + 1 < len(h) and h[last_pin_power + 1].startswith("Total Power"):
                m["conn_power"] = last_pin_power + 1
        m["conn_temps"] = conn_t
        return m

    def size(self):
        return _size(self.path)

    def _line_end_offset(self):
        s = self.size()
        if s <= 0:
            return 0
        nl = b"\n\x00" if self.enc == "utf-16" else b"\n"
        try:
            with open(self.path, "rb") as f:
                back = min(s, 8192)
                f.seek(s - back)
                chunk = f.read(back)
            idx = chunk.rfind(nl)
            if idx >= 0:
                return (s - back) + idx + len(nl)
        except OSError:
            pass
        return s

    def read_new_rows(self, offset):
        """Read all complete CSV rows written since byte offset; return (rows, new_offset, grew)."""
        size = self.size()
        if size < 0:
            return [], offset, False
        if size < offset:
            offset = 0
        if size == offset:
            return [], offset, False
        nl = b"\n\x00" if self.enc == "utf-16" else b"\n"
        with open(self.path, "rb") as f:
            f.seek(offset)
            data = f.read(size - offset)
        last = data.rfind(nl)
        if last < 0:
            return [], offset, False
        new_off = offset + last + len(nl)
        chunk = data[:last + len(nl)]
        text = chunk.decode("utf-16-le" if self.enc == "utf-16" and offset > 0 else self.enc, "replace")
        lines = [ln.strip("\r") for ln in text.split("\n") if ln.strip() and ln[:1].isdigit()]
        n = len(self.header)
        out = []
        for r in csv.reader(io.StringIO("\n".join(lines))):
            if len(r) >= n - 2:
                out.append(r)
        return out, new_off, True

    def rows_between(self, start, end=None):
        with open(self.path, "rb") as f:
            f.seek(start)
            data = f.read((end - start) if end else -1)
        text = data.decode("utf-16-le" if self.enc == "utf-16" and start > 0 else self.enc, "replace")
        lines = text.split("\n")
        if start > 0:
            lines = lines[1:]                      # first piece may be a partial line
        lines = [ln.strip("\r") for ln in lines if ln.strip() and ln[:1].isdigit()]
        n = len(self.header)
        out = []
        for r in csv.reader(io.StringIO("\n".join(lines))):
            if len(r) >= n - 2:
                out.append(r)
        return out

    def _is_f(self, idx):
        return idx is not None and idx < len(self.header) and bool(re.search(r"°?\s*F\]\s*$", self.header[idx], re.I))

    def values(self, row):
        g = lambda i: _num(row[i]) if i is not None and i < len(row) else None
        v = {k: g(i) for k, i in self.idx.items() if isinstance(i, int)}
        for tk in ("hotspot", "mem_junction", "gpu_temp", "cpu_temp"):
            if v.get(tk) is not None:
                if self._is_f(self.idx.get(tk)):
                    v[tk] = (v[tk] - 32.0) * (5.0 / 9.0)
                if not (-20 < v[tk] < 140):
                    v[tk] = None
        pins = [g(i) for i in self.idx["pins"]]
        pins = [p for p in pins if p is not None and 0 <= p < 30]
        v["pin_vals"] = pins
        v["pin_max"] = max(pins) if pins else None
        temps = []
        for i in self.idx["conn_temps"]:
            t = g(i)
            if t is None:
                continue
            if self._is_f(i):
                t = (t - 32.0) * (5.0 / 9.0)
            if -20 < t < 140:
                temps.append(t)
        v["conn_temp"] = max(temps) if temps else None
        return v

    def summarise(self, rows, load_power=None):
        vals = [self.values(r) for r in rows]
        if load_power is None:
            pwrs = [v["gpu_power"] for v in vals if v.get("gpu_power") is not None]
            peak = max(pwrs) if pwrs else 0.0
            load_power = max(40.0, peak * 0.55)
        loaded = [v for v in vals if (v.get("gpu_power") or 0) >= load_power] or vals

        def avg(k):
            xs = [v[k] for v in loaded if v.get(k) is not None]
            return round(sum(xs) / len(xs), 3) if xs else None

        def mx(k):
            xs = [v[k] for v in vals if v.get(k) is not None]
            return round(max(xs), 2) if xs else None

        pl = avg("power_limited")
        return {
            "samples": len(loaded),
            "avg_power_w": avg("gpu_power"), "avg_eff_mhz": avg("gpu_eff_mhz"), "avg_core_v": avg("gpu_volt"),
            "avg_msvdd_w": avg("msvdd_power"), "avg_msvdd_v": avg("msvdd_volt"),
            "max_hotspot_c": mx("hotspot"), "max_mem_junction_c": mx("mem_junction"), "max_gpu_temp_c": mx("gpu_temp"),
            "max_pin_a": mx("pin_max"), "max_conn_c": mx("conn_temp"), "max_conn_w": mx("conn_power"),
            "power_limited_pct": round(pl * 100, 1) if pl is not None else None,
        }


class Watchdog(threading.Thread):
    """Checks every new HWiNFO row as it arrives; sets .tripped if a safety limit is crossed, pins go unbalanced, or logging stalls."""

    def __init__(self, hw, limits, every_s=2.0, on_sample=None, stale_s=15.0, balance_pct=15.0, balance_s=60.0):
        super().__init__(daemon=True)
        self.hw, self.limits, self.every, self.on_sample = hw, limits, every_s, on_sample
        self.stale_s = stale_s
        self.balance_pct, self.balance_s = balance_pct, balance_s
        self.tripped = None
        self.stop_ev = threading.Event()
        self.last = {}
        start_off = hw._line_end_offset()
        self._off = start_off
        self.log_segments = [(hw.path, start_off)]
        self._last_growth = time.time()
        self._consec = {}
        self._bal = collections.deque()

    def _check_balance(self, pins, now):
        if not self.balance_pct or len(pins) < 2:
            return
        avg = sum(pins) / len(pins)
        if avg < 3.0:
            return
        if self._bal and now - self._bal[-1][0] > 10.0:
            self._bal.clear()
        self._bal.append((now, (max(pins) / avg - 1.0) * 100.0, (1.0 - min(pins) / avg) * 100.0))
        while self._bal and self._bal[0][0] < now - self.balance_s:
            self._bal.popleft()
        if len(self._bal) < 5 or (self._bal[-1][0] - self._bal[0][0]) < self.balance_s * 0.8:
            return
        above = sum(x[1] for x in self._bal) / len(self._bal)
        below = sum(x[2] for x in self._bal) / len(self._bal)
        if above > self.balance_pct or below > self.balance_pct:
            side, val = ("above", above) if above >= below else ("below", below)
            self.tripped = "12V pin balance %.1f%% %s average over %ds (limit %g%%) - check the 12V-2x6 connector" % (
                val, side, int(self.balance_s), self.balance_pct)

    def _check_row(self, r):
        v = self.hw.values(r)
        self.last = v
        if self.on_sample:
            try:
                self.on_sample(v)
            except Exception:
                pass
        if self.tripped:
            return
        L = self.limits
        checks = (("pin_max", "pin_a", 1.0, "12V pin current %.2f A"),
                  ("conn_temp", "connector_c", 3.0, "connector temperature %.1f C"),
                  ("hotspot", "hotspot_c", 3.0, "GPU hotspot %.1f C"),
                  ("mem_junction", "mem_junction_c", 3.0, "VRAM junction %.1f C"),
                  ("gpu_temp", "gpu_c", 3.0, "GPU temperature %.1f C"))
        for key, lim, jump, msg in checks:
            val, mx = v.get(key), L.get(lim)
            if val is not None and mx and val > mx:
                c = self._consec.get(key, 0) + 1
                self._consec[key] = c
                if val >= mx + jump or c >= 2:
                    self.tripped = (msg % val) + " over the %s limit" % mx
                    return
            else:
                self._consec[key] = 0
        self._check_balance(v.get("pin_vals") or [], time.time())

    def run(self):
        while not self.stop_ev.is_set():
            try:
                rows, new_off, grew = self.hw.read_new_rows(self._off)
                self._off = new_off
                if grew:
                    self._last_growth = time.time()
                    for r in rows:
                        self._check_row(r)
                elif not self.tripped and (self.hw.size() < 0 or time.time() - self._last_growth > self.stale_s):
                    alt = find_active_log(wait_s=0.5)
                    if alt and alt != self.hw.path:
                        self.hw = HwLog(alt)
                        self._off = 0
                        self.log_segments.append((alt, 0))
                        self._last_growth = time.time()
                        rows, new_off, grew = self.hw.read_new_rows(self._off)
                        self._off = new_off
                        for r in rows:
                            self._check_row(r)
                    elif time.time() - self._last_growth > self.stale_s:
                        self.tripped = "HWiNFO telemetry stopped updating (>%ds) - safety stop" % int(self.stale_s)
            except Exception:
                pass
            self.stop_ev.wait(self.every)

    def stop(self):
        self.stop_ev.set()


def nvsmi():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=temperature.gpu,power.draw,power.limit,clocks.gr",
                              "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10, creationflags=NOWIN).stdout
        t, p, lim, clk = [x.strip() for x in out.strip().splitlines()[0].split(",")]
        return {"temp": float(t), "power": float(p), "power_limit": float(lim), "clock": float(clk)}
    except Exception:
        return None


def cool_down(min_s, target_c, max_s, log=print, should_stop=lambda: False, on_tick=None):
    t0 = time.time()
    last_smi = 0.0
    smi = None
    while time.time() - t0 < min_s:
        if should_stop():
            return None
        now = time.time()
        if on_tick and now - last_smi >= 3.0:
            smi = nvsmi()
            last_smi = now
            try:
                on_tick(round(now - t0), min_s, target_c, smi)
            except Exception:
                pass
        time.sleep(1)
    while time.time() - t0 < max_s:
        if should_stop():
            return None
        s = nvsmi()
        if on_tick:
            try:
                on_tick(round(time.time() - t0), min_s, target_c, s)
            except Exception:
                pass
        if s is None or s["temp"] <= target_c:
            return s
        time.sleep(3)
    log("  (GPU still above %d C after %d s cooldown - carrying on)" % (target_c, max_s))
    return nvsmi()
