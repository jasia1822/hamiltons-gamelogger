"""Sensor guard: watches HWiNFO's readings while GameLogger is on and alerts straight away when something crosses a
line: a single 12V-2x6 pin carrying more current than your limit, one pin running well above or below the average
pin for a sustained stretch (the sign of a pin losing contact), the WireView reading hotter than yours, Windows
logging a WHEA hardware error, or any sensor you've set your own limit on (Settings, Alerts).

It tails the HWiNFO log GameLogger already keeps (a few hundred bytes a second, so it costs nothing while you play).
When something crosses its limit it:
  - plays a distinctive alarm on the PC speaker channel (heard over a fullscreen game, where Windows may hold back
    notifications),
  - shows a Windows notification with the reading,
  - records it on the session being recorded (shown on the session page and sent to Claude with it).
An alert re-arms once the reading has moved back a little past the limit, and the same alert won't repeat for a
minute, so a reading hovering at the line doesn't nag. WHEA alerts fire once for each new error HWiNFO counts."""
import collections
import csv
import logging
import os
import re
import threading
import time

from . import alarmlog, sensors
from .live import Tail

log = logging.getLogger("gamelogger.guard")

TEMP_RE = re.compile(r"(?i)^(temperature in|temperature out|ext\s*\d+)\s*\[°?\s*[cf]\]$")
WHEA_RE = re.compile(r"(?i)^total errors\s*\[")
REPEAT_S = 60
PIN_HYST, TEMP_HYST = 0.3, 2.0
# Pin balance: how far the busiest pin sits above the average pin, averaged over a window. At idle the pins carry a
# fraction of an amp and the ratio is noise, so only readings where the average pin carries at least BAL_MIN_AVG_A
# (about 215 W through the connector) count. A gap in loaded readings longer than BAL_GAP_S starts the window again.
BAL_MIN_AVG_A, BAL_HYST_PCT, BAL_GAP_S = 3.0, 2.0, 10.0
EM_GAP_S = 5.0          # emergency: readings further apart than this restart the count (HWiNFO polls every <= 3 s)
EM_REPEAT_S = 300.0     # emergency: at most once every five minutes
UNIT_HYST = {"°C": 1.0, "V": 0.005, "A": 0.2, "W": 5.0, "%": 1.0, "MHz": 15.0, "RPM": 50.0, "MB": 64.0, "GB": 0.1}


def _unit(name):
    m = re.search(r"\[([^\]]*)\]\s*$", name)
    return m.group(1).strip() if m else ""


def _hyst(limit, unit):
    return max(abs(limit) * 0.015, UNIT_HYST.get(unit, 0.0))


ALARM_S = 5.0                                   # how long an alarm sounds for
_alarm_lock = threading.Lock()


def _beep_alarm(kind="connector"):
    """Sounds for about ALARM_S seconds. If an alarm is already sounding, a second one doesn't pile on top of it."""
    try:
        import winsound
    except ImportError:
        return
    if not _alarm_lock.acquire(blocking=False):
        return
    try:
        end = time.monotonic() + ALARM_S
        while time.monotonic() < end - 0.3:
            if kind == "whea":                  # a hardware error: long low tones
                winsound.Beep(880, 450)
                winsound.Beep(587, 600)
                time.sleep(0.15)
            else:                               # falling pairs: not like the benchmark beeps
                winsound.Beep(1760, 160)
                winsound.Beep(1175, 220)
                time.sleep(0.12)
    except Exception:
        pass
    finally:
        _alarm_lock.release()


def _log_alarm(ev, session):
    try:
        rec = dict(ev, source="sensor")
        if session is not None:
            rec["session"] = session.id
            rec["game"] = session.meta.get("game_name")
        alarmlog.add(rec)
    except Exception:
        log.exception("could not add the alarm to the alarm log")


class ConnectorGuard(threading.Thread):
    """(The name is historical: it guards every sensor with a limit now.)"""
    def __init__(self, watcher):
        super().__init__(name="sensor-guard", daemon=True)
        self.w = watcher
        self.stop_event = threading.Event()
        self.path = None
        self.tail = None
        self.pin_idx, self.temp_idx = [], []
        self.whea_idx, self.whea_base = None, None
        self.header = []
        self.rule_idx = {}                      # rule id -> column index in the current log
        self.rule_sig = None
        self.since = {}                         # rule id -> when its condition started holding
        self.armed = {}                         # alert key -> True when it may fire
        self.last_fired = {}
        self.recent = []                        # last alerts, for the dashboard
        self.bal = collections.deque()          # (seconds, % busiest above avg, its pin, % quietest below avg, its pin)
        self.t_prev, self.t_wrap = None, 0.0    # HWiNFO row clock, unwrapped past midnight
        self.em_since, self.em_last_t, self.em_peak, self.em_pin, self.em_fired = None, None, 0.0, None, 0.0
        self._live_lock = threading.Lock()
        self._live = {}
        self._hud_idx = {}

    def live_snapshot(self):
        with self._live_lock:
            return dict(self._live)

    # ------------------------------------------------------------------ settings
    def limits(self):
        c = self.w.cfg
        if not c.get("connector_alerts", True):
            return None, None
        pin = float(c.get("pin_alert_a", 9.8) or 0) or None
        temp = float(c.get("conn_temp_alert_c", 67) or 0) or None
        return pin, temp

    def balance_limit(self):
        """(percent, seconds): alert when any pin averages more than percent above or below the average pin for
        seconds. None when connector alerts or this check are off (a percent of 0 switches it off)."""
        c = self.w.cfg
        if not c.get("connector_alerts", True):
            return None
        pct = float(c.get("pin_balance_alert_pct", 15) or 0)
        if pct <= 0:
            return None
        return pct, max(5.0, float(c.get("pin_balance_alert_s", 60) or 60))

    # ------------------------------------------------------------------ log reading
    def rules(self):
        """Your own sensor limits that are switched on."""
        return [r for r in (self.w.cfg.get("custom_alerts") or []) if isinstance(r, dict) and r.get("on", True)]

    def _map_rules(self):
        """Find each rule's column by sensor name and which one of that name it is (the live log has no group row,
        so 'the second "GPU Temperature [°C]"' is how two sensors of the same name are told apart)."""
        rules = self.rules()
        sig = tuple((r.get("id"), r.get("name"), r.get("occ", 0)) for r in rules)
        if sig == self.rule_sig:
            return
        self.rule_sig, self.rule_idx = sig, {}
        pos = {}
        for i, n in enumerate(self.header):
            pos.setdefault(n.strip(), []).append(i)
        for r in rules:
            cols = pos.get(r["name"].strip()) or []
            occ = int(r.get("occ", 0) or 0)
            if cols:
                self.rule_idx[r["id"]] = cols[min(occ, len(cols) - 1)]
        if rules:
            log.info("sensor guard: %d of %d custom alerts found in the log", len(self.rule_idx), len(rules))

    def _open(self, path):
        self.bal.clear()
        self.t_prev, self.t_wrap = None, 0.0
        self.path, self.tail, self.pin_idx, self.temp_idx = None, None, [], []
        self.whea_idx, self.whea_base, self.header, self.rule_sig = None, None, [], None
        enc = "utf-8"
        try:
            with open(path, "rb") as f:
                head = f.read(65536)
            first_raw = head.split(b"\n", 1)[0]
            try:
                first_raw.decode("utf-8")
            except UnicodeDecodeError:
                enc = "cp1252"
            first = first_raw.rstrip(b"\r").decode(enc, errors="replace").lstrip("\ufeff")
            size = os.path.getsize(path)
        except OSError:
            return
        if not first.strip():
            return
        header = self.header = next(csv.reader([first]))
        self.pin_idx = [(i, re.search(r"(?i)pin\s*#?\s*(\d+)", n).group(1) if re.search(r"(?i)pin\s*#?\s*(\d+)", n) else n)
                        for i, n in enumerate(header)
                        if re.search(r"\[A\]\s*$", n) and sensors.PIN_RE.search(n) and not sensors.NOT_PIN_RE.search(n)]
        self.temp_idx = [(i, re.sub(r"\s*\[.*$", "", n).strip()) for i, n in enumerate(header) if TEMP_RE.match(n.strip())]
        wh = [i for i, n in enumerate(header) if WHEA_RE.match(n.strip())]
        self.whea_idx = wh[-1] if wh else None          # the WHEA group sits at the end of the log
        self.tail = Tail(path, enc)
        self.tail.offset = size                 # only new rows from here on
        self.path = path
        self._map_rules()
        self._map_hud_cols(header)
        log.info("sensor guard watching %d pins, %d WireView temperatures%s in %s", len(self.pin_idx),
                 len(self.temp_idx), ", the WHEA error counter" if self.whea_idx is not None else "", path)
        if self.pin_idx:
            try:            # the dashboard shows the connector cards once HWiNFO reports the pins
                from . import features
                features.note_live_pins(True)
            except Exception:
                log.debug("couldn't note the connector pins", exc_info=True)

    def _map_hud_cols(self, header):
        """Map key GPU/CPU/RAM sensor columns once per HWiNFO log so the in-game overlay stays zero-cost."""
        pats = {        # NVIDIA names first, then what HWiNFO calls the same reading on AMD and Intel cards
            "gpu_power": (r"^gpu power \[w\]$", r"^gpu board power \[w\]$", r"^total board power.*\[w\]$",
                          r"^gpu ppt \[w\]$", r"^gpu asic power \[w\]$", r"^total graphics power \[w\]$"),
            "gpu_clock": (r"^gpu clock \[mhz\]$", r"^gpu effective clock \[mhz\]$"),
            "gpu_volt": (r"^gpu core voltage \[v\]$", r"^gpu core voltage \(vddcr_gfx\) \[v\]$"),
            "gpu_temp": (r"^gpu temperature \[°?[cf]\]$",),
            "gpu_hotspot": (r"^gpu hot ?spot temperature \[°?[cf]\]$",),
            "gpu_mem_temp": (r"^gpu memory junction temperature \[°?[cf]\]$", r"^gpu memory temperature \[°?[cf]\]$"),
            "gpu_load": (r"^gpu core load \[%\]$", r"^gpu d3d usage \[%\]$", r"^gpu utilization \[%\]$"),
            "gpu_vram": (r"^gpu memory allocated \[mb\]$", r"^gpu d3d memory dedicated \[mb\]$", r"^gpu memory usage \[mb\]$"),
            "gpu_fan": (r"^gpu fan1 \[rpm\]$", r"^gpu fan \[rpm\]$"),
            "gpu_pwr_cap": (r"^gpu power limit \(max\) \[w\]$", r"^gpu power limit \(rated\) \[w\]$", r"^gpu ppt limit \[w\]$"),
            "gpu_pwr_lim": (r"^performance limit - power \[yes/no\]$",),
            "cpu_temp": (r"^cpu \(tctl/tdie\) \[°?[cf]\]$", r"^cpu package \[°?[cf]\]$", r"^core max \[°?[cf]\]$"),
            "cpu_power": (r"^cpu package power \[w\]$",),
            "cpu_usage": (r"^total cpu usage \[%\]$",),
            "ram_used": (r"^physical memory used \[mb\]$",),
        }
        cands = {}
        for k, ps in pats.items():
            for pat in ps:
                hits = [i for i, n in enumerate(header) if re.search(pat, n.strip(), re.I)]
                if hits:
                    cands[k] = hits
                    break
        self._hud_cands = cands
        self._hud_idx = {}

    def _rows(self):
        path = self.w.hw.current_log
        if not path:
            return []
        if path != self.path:
            self._open(path)
        if not self.tail:
            return []
        out = []
        for ln in self.tail.read(2_000_000):
            r = next(csv.reader([ln]), None)
            if r and len(r) > 2 and r[0][:1].isdigit():
                out.append(r)
        return out

    # ------------------------------------------------------------------ checks
    def _row_time(self, row):
        """Seconds on HWiNFO's own clock for this row (its Time column, e.g. 22:8:21.427), carried past midnight.
        Returns None if the column can't be read."""
        try:
            h, m, s = row[1].split(":")
            t = int(h) * 3600 + int(m) * 60 + float(s.replace(",", "."))
        except (ValueError, IndexError):
            return None
        if self.t_prev is not None and t + self.t_wrap < self.t_prev - 43200:
            self.t_wrap += 86400
        t += self.t_wrap
        self.t_prev = t
        return t

    def _balance(self, row_t, vals, lim):
        """vals: [(amps, pin)] for every pin in this row. Keeps a rolling window of how far the busiest pin sits
        above the average pin and how far the quietest sits below it, and alerts when either one's mean stays past the
        limit for the whole window. Above catches current piling onto one pin; below catches a pin losing contact
        (its current spreads over the other five, so the busiest pin barely moves until the pin has nearly gone)."""
        pct_lim, win = lim
        if row_t is None or len(vals) < 2:
            return
        avg = sum(v for v, _ in vals) / len(vals)
        if avg < BAL_MIN_AVG_A:
            return                              # too little current for the balance to mean anything
        (top, p_top), (low, p_low) = max(vals), min(vals)
        if self.bal and (row_t < self.bal[-1][0] - 10 or row_t - self.bal[-1][0] > BAL_GAP_S):
            self.bal.clear()                    # load stopped or clock jumped: start the window again
        self.bal.append((row_t, (top / avg - 1) * 100, p_top, (1 - low / avg) * 100, p_low))
        while self.bal and self.bal[0][0] < row_t - win:
            self.bal.popleft()
        if len(self.bal) < 5 or self.bal[-1][0] - self.bal[0][0] < win * 0.8:
            return                              # not a full window of loaded readings yet
        n = len(self.bal)
        for side, vi, pi in (("above", 1, 2), ("below", 3, 4)):
            mean = sum(x[vi] for x in self.bal) / n
            key = "balance_" + side
            if mean < pct_lim - BAL_HYST_PCT:
                self.armed[key] = True
                continue
            if mean <= pct_lim or not self.armed.get(key, True):
                continue
            now = time.time()
            if now - self.last_fired.get(key, 0) < REPEAT_S:
                continue
            self.armed[key], self.last_fired[key] = False, now
            pin = collections.Counter(x[pi] for x in self.bal).most_common(1)[0][0]
            where = f"Pin {pin}" if str(pin).isdigit() else str(pin)
            self._fire("balance", mean, pct_lim, where, "%", for_s=int(win), side=side)

    def _emergency(self, row_t, vals):
        """Backup to the WireView's own over-current shutdown: when the busiest pin stays at or over
        conn_emergency_a on every HWiNFO reading for conn_emergency_s seconds, switch Afterburner to the emergency
        profile. A gap in the readings longer than EM_GAP_S starts the count again, so it never fires on guesswork."""
        if row_t is None:
            return
        c = self.w.cfg
        lim = float(c.get("conn_emergency_a", 10.0) or 10.0)
        hold = float(c.get("conn_emergency_s", 10) or 10)
        v, p = max(vals)
        joined = self.em_last_t is not None and 0 <= row_t - self.em_last_t <= EM_GAP_S
        self.em_last_t = row_t
        if v < lim:
            self.em_since, self.em_peak = None, 0.0
            return
        if self.em_since is None or not joined:
            self.em_since, self.em_peak, self.em_pin = row_t, v, p
            return
        if v > self.em_peak:
            self.em_peak, self.em_pin = v, p
        if row_t - self.em_since < hold or time.time() - self.em_fired < EM_REPEAT_S:
            return
        self.em_fired = time.time()
        held = row_t - self.em_since
        self.em_since = None
        threading.Thread(target=self._fire_emergency, args=(self.em_peak, self.em_pin, lim, held),
                         name="conn-emergency", daemon=True).start()

    def _fire_emergency(self, peak, pin, lim, held):
        from . import abswitch
        slot = self.w.cfg.get("conn_emergency_slot")
        if slot not in (1, 2, 3, 4, 5):                 # never a default slot: only the one the user chose
            log.warning("connector emergency fired with no profile chosen - alarm only, no switch")
            threading.Thread(target=_beep_alarm, daemon=True).start()
            return
        slot = int(slot)
        where = f"Pin {pin}" if str(pin).isdigit() else str(pin)
        log.critical("CONNECTOR EMERGENCY: %s over %.1f A for %.0f s (peak %.2f A) - switching to Profile %d",
                     where, lim, held, peak, slot)
        threading.Thread(target=_beep_alarm, daemon=True).start()
        r = abswitch.apply(slot, why="connector emergency")
        ok = bool(r.get("ok"))
        try:
            abswitch.set_lock({"slot": slot, "was": r.get("was"), "pin": where, "amps": round(peak, 2), "limit": lim,
                               "held_s": round(held), "switched": ok, "error": r.get("error"),
                               "game": getattr(getattr(self.w.session, "game", None), "name", None)})
        except Exception:
            log.exception("could not save the emergency lock")
        if ok:
            msg = (f"{where} carried {lim:g} A or more for {held:.0f} s (peak {peak:.2f} A). Switched MSI Afterburner to "
                   f"Profile {slot} as a backup to the WireView shutdown. Quit the game and check the 12V-2x6 cable. "
                   "Automatic profile switching is paused until you clear this on the game page.")
        else:
            msg = (f"{where} carried {lim:g} A or more for {held:.0f} s (peak {peak:.2f} A), but switching Afterburner to "
                   f"Profile {slot} failed: {r.get('error')}. Quit the game now and check the 12V-2x6 cable.")
        try:
            self.w.notify("GameLogger: 12V connector EMERGENCY", msg)
        except Exception:
            log.exception("emergency notification failed")
        ev = {"ts": time.time(), "kind": "emergency", "value": round(peak, 2), "limit": lim, "where": where, "unit": "A",
              "for_s": round(held), "slot": slot, "switched": ok, "msg": f"Connector emergency: {msg}"}
        s = self.w.session
        if s is not None:
            ev["t"] = round(ev["ts"] - s.meta["start_ts"], 1)
            s.meta.setdefault("conn_alerts", []).append(ev)
        self.recent = (self.recent + [ev])[-20:]
        self.w.status["conn_alert"] = ev
        self.w.status["alert"] = ev
        _log_alarm(ev, s)

    def _check(self, row, pin_lim, temp_lim, bal_lim=None):
        def num(i):
            try:
                raw = row[i].strip()
            except IndexError:
                return None
            low = raw.lower()
            if low == "yes":
                return 1.0
            if low == "no":
                return 0.0
            try:
                return float(raw.replace(",", "."))
            except ValueError:
                return None
        # the fallback only acts once the user has switched it on AND picked their own profile
        em_on = bool(self.w.cfg.get("conn_emergency", False)) and self.w.cfg.get("conn_emergency_slot") in (1, 2, 3, 4, 5)
        pin_vals = [(num(i), p) for i, p in self.pin_idx] if self.pin_idx else []
        pin_vals_ok = [(v, p) for v, p in pin_vals if v is not None]
        if (pin_lim or bal_lim or em_on) and self.pin_idx:
            vals = pin_vals_ok
            row_t = self._row_time(row) if vals else None
            if vals and pin_lim:
                v, p = max(vals)
                self._edge("pin", v, pin_lim, PIN_HYST, f"Pin {p}" if str(p).isdigit() else str(p), "A")
            if vals and em_on:
                self._emergency(row_t, vals)
            if bal_lim and len(vals) == len(self.pin_idx):
                if row_t is not None:
                    self._balance(row_t, vals, bal_lim)
        def temp_c(i):
            v = num(i)
            if v is None:
                return None
            if i < len(self.header) and sensors._is_f(_unit(self.header[i])):
                v = (v - 32.0) * (5.0 / 9.0)
            return v
        temp_vals_ok = [(v, n) for v, n in ((temp_c(i), n) for i, n in self.temp_idx) if v is not None and -20 < v < 200] if self.temp_idx else []
        if temp_lim and temp_vals_ok:
            v, n = max(temp_vals_ok)
            self._edge("temp", v, temp_lim, TEMP_HYST, f"WireView {n}", "°C")
        # Update live telemetry snapshot for the in-game overlay (tiny in-memory dict)
        try:
            snap = {}
            cands = getattr(self, "_hud_cands", {})
            if "gpu_power" in cands and "gpu_power" not in self._hud_idx:
                p_vals = [(num(i) or -1.0, i) for i in cands["gpu_power"]]
                self._hud_idx["gpu_power"] = max(p_vals)[1]
            anchor = self._hud_idx.get("gpu_power")
            for k, cs in cands.items():
                if k not in self._hud_idx:
                    if k.startswith("gpu_") and anchor is not None and len(cs) > 1:
                        self._hud_idx[k] = min(cs, key=lambda i: abs(i - anchor))
                    else:
                        self._hud_idx[k] = cs[0]
                idx_k = self._hud_idx[k]
                if k == "gpu_pwr_lim":
                    raw_s = row[idx_k].strip().lower() if idx_k < len(row) else ""
                    if raw_s in ("yes", "1", "true", "on"):
                        snap[k] = True
                    elif raw_s in ("no", "0", "false", "off"):
                        snap[k] = False
                    continue
                v = temp_c(idx_k) if k in ("gpu_temp", "gpu_hotspot", "gpu_mem_temp", "cpu_temp") else num(idx_k)
                if v is not None:
                    snap[k] = v
            if pin_vals_ok:
                snap["pins"] = [(p, round(v, 2)) for v, p in pin_vals_ok]
                snap["pin_max"] = round(max(v for v, _ in pin_vals_ok), 2)
                avg_p = sum(v for v, _ in pin_vals_ok) / len(pin_vals_ok)
                if avg_p >= 1.5 and len(pin_vals_ok) >= 2:
                    top_d = (max(v for v, _ in pin_vals_ok) / avg_p - 1.0) * 100.0
                    low_d = (1.0 - min(v for v, _ in pin_vals_ok) / avg_p) * 100.0
                    snap["pin_bal"] = round(max(top_d, low_d), 1)
            if temp_vals_ok:
                snap["conn_temp"] = round(max(v for v, _ in temp_vals_ok), 1)
            if snap:
                snap["ts"] = time.time()
                with self._live_lock:
                    self._live = snap
        except Exception:
            pass
        if self.w.cfg.get("whea_alerts", True) and self.whea_idx is not None:
            v = num(self.whea_idx)
            if v is not None:
                if self.whea_base is None or v < self.whea_base:
                    self.whea_base = v
                elif v > self.whea_base:
                    new = int(round(v - self.whea_base))
                    self.whea_base = v
                    self._fire_whea(new, int(v))
        if self.rule_idx:
            now = time.time()
            for r in self.rules():
                i = self.rule_idx.get(r["id"])
                if i is None:
                    continue
                v = num(i)
                if v is None:
                    continue
                self._rule(r, v, now)

    def _rule(self, r, v, now):
        key, lim, unit = "rule:" + r["id"], float(r["value"]), r.get("unit") or _unit(r["name"])
        over = v > lim if r.get("op", ">") == ">" else v < lim
        back = (v < lim - _hyst(lim, unit)) if r.get("op", ">") == ">" else (v > lim + _hyst(lim, unit))
        if back:
            self.armed[key] = True
            self.since.pop(key, None)
            return
        if not over:
            self.since.pop(key, None)
            return
        start = self.since.setdefault(key, now)
        if now - start < float(r.get("for_s", 0) or 0) or not self.armed.get(key, True):
            return
        if now - self.last_fired.get(key, 0) < REPEAT_S:
            return
        self.armed[key], self.last_fired[key] = False, now
        name = re.sub(r"\s*\[[^\]]*\]\s*$", "", r["name"]).strip()
        d = 3 if unit == "V" else (2 if abs(v) < 20 else (1 if abs(v) < 200 else 0))
        word = "above" if r.get("op", ">") == ">" else "below"
        held = f" for {int(r['for_s'])} s" if r.get("for_s") else ""
        msg = f"{name} {word} {lim:g} {unit}{held}: reading {v:.{d}f} {unit}."
        ev = {"ts": now, "kind": "custom", "rule": r["id"], "sensor": name, "group": r.get("group", ""),
              "value": round(v, d), "limit": lim, "op": r.get("op", ">"), "unit": unit, "where": name}
        self._fire_any(f"GameLogger: {name} {word} your limit", msg, ev, "custom")

    def _fire_whea(self, new, total):
        now = time.time()
        msg = (f"Windows logged {new} new WHEA hardware error{'s' if new != 1 else ''} ({total} since HWiNFO started). "
               "An unstable overclock or undervolt is the usual cause.")
        ev = {"ts": now, "kind": "whea", "value": new, "total": total, "where": "WHEA", "unit": "", "limit": 0}
        self._fire_any("GameLogger: WHEA hardware error", msg, ev, "whea")

    def _fire_any(self, title, msg, ev, sound):
        log.warning("SENSOR ALERT: %s: %s", title, msg)
        threading.Thread(target=_beep_alarm, args=(sound,), daemon=True).start()
        try:
            self.w.notify(title, msg)
        except Exception:
            log.exception("alert notification failed")
        ev["msg"] = msg
        s = self.w.session
        if s is not None:
            ev["t"] = round(ev["ts"] - s.meta["start_ts"], 1)
            s.meta.setdefault("alerts", []).append(ev)
        self.recent = (self.recent + [ev])[-20:]
        self.w.status["alert"] = ev
        _log_alarm(ev, s)

    def _edge(self, key, value, limit, hyst, where, unit):
        if value < limit - hyst:
            self.armed[key] = True
            return
        if value <= limit or not self.armed.get(key, True):
            return
        now = time.time()
        if now - self.last_fired.get(key, 0) < REPEAT_S:
            return
        self.armed[key], self.last_fired[key] = False, now
        self._fire(key, value, limit, where, unit)

    def _fire(self, key, value, limit, where, unit, for_s=None, side=None):
        d = 2 if unit == "A" else 1
        what = {"pin": "12V pin current", "balance": "12V pin balance"}.get(key, "Connector temperature")
        if key == "balance":
            why = ("A pin may be losing contact." if side == "below" else
                   "Current is piling onto one pin; another may be losing contact.")
            msg = (f"{where} has averaged {value:.{d}f}% {side} the average pin for the last {for_s} s "
                   f"(your limit is {limit:g}%). {why}")
        else:
            msg = f"{where} at {value:.{d}f} {unit} (your limit is {limit:g} {unit})."
        log.warning("CONNECTOR ALERT: %s: %s", what, msg)
        threading.Thread(target=_beep_alarm, daemon=True).start()
        try:
            self.w.notify(f"GameLogger: {what} over your limit", msg + " Check the 12V-2x6 cable.")
        except Exception:
            log.exception("connector alert notification failed")
        ev = {"ts": time.time(), "kind": key, "value": round(value, d), "limit": limit, "where": where, "unit": unit}
        if for_s:
            ev["for_s"] = for_s
        if side:
            ev["side"] = side
        s = self.w.session
        if s is not None:
            ev["t"] = round(ev["ts"] - s.meta["start_ts"], 1)
            s.meta.setdefault("conn_alerts", []).append(ev)
        self.recent = (self.recent + [ev])[-20:]
        self.w.status["conn_alert"] = ev
        self.w.status["alert"] = dict(ev, msg=f"{what}: {msg}")
        _log_alarm(dict(ev, msg=f"{what}: {msg}"), s)

    # ------------------------------------------------------------------ loop
    def run(self):
        while not self.stop_event.is_set():
            try:
                pin_lim, temp_lim = self.limits()
                bal_lim = self.balance_limit()
                if (pin_lim or temp_lim or bal_lim or self.w.cfg.get("whea_alerts", True) or self.rules()
                        or self.w.cfg.get("conn_emergency", False) or self.w.cfg.get("overlay_enabled", False)
                        or self.w.cfg.get("overlay_always_show", False)):
                    if self.tail is not None:
                        self._map_rules()           # picks up alerts added in Settings without a restart
                    for row in self._rows():
                        self._check(row, pin_lim, temp_lim, bal_lim)
            except Exception:
                log.exception("connector guard failed")
                self.stop_event.wait(10)
            self.stop_event.wait(1.0)

    def stop(self):
        self.stop_event.set()
