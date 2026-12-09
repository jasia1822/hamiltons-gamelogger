"""Local dashboard: static files from dashboard/ plus a JSON API.

Listens on 127.0.0.1 unless 'Phone access' is switched on in Settings. Requests from other devices are
read-only apart from marking benchmark runs and switching profile."""
import csv
import io
import ipaddress
import json
import logging
import math
import mimetypes
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

import numpy as np

from . import (__version__, abhistory, clocksweep, config, control, detect, features, frames, parse_hwinfo, paths, power, presentmon,
               processor, screenshots, sensors, stats, store, trash, winapi)

paths.fix_mimetypes()

log = logging.getLogger("gamelogger.server")
_frames_cache = {}
_frames_lock = threading.Lock()


def clean(o):
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if hasattr(o, "item"):
        return clean(o.item())
    return o


def load_timeseries(s):
    p = paths.DATA / (s.get("folder") or "") / "timeseries.json"
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return None
    return None


_hw_cache, _hw_lock = {}, threading.Lock()


def load_hw_cached(s):
    """The session's full HWiNFO log, parsed (kept for the last two sessions looked at)."""
    folder = paths.DATA / (s.get("folder") or "")
    p = next((folder / n for n in ("hwinfo.csv.gz", "hwinfo.csv") if (folder / n).exists()), None)
    if p is None:
        return None
    key = (str(p), p.stat().st_mtime)
    with _hw_lock:
        if key in _hw_cache:
            return _hw_cache[key]
    hw = parse_hwinfo.parse(str(p), s["start_ts"], s.get("end_ts"))
    with _hw_lock:
        if len(_hw_cache) >= 2:
            _hw_cache.pop(next(iter(_hw_cache)))
        _hw_cache[key] = hw
    return hw


def latest_catalog():
    """Sensors in the newest session log that has one (for picking a sensor in Settings)."""
    for s in reversed(store.list_sessions()):
        try:
            hw = load_hw_cached(s)
        except Exception:
            continue
        if hw is not None and len(hw.times):
            return {"session_id": s["id"], "game": s["game_name"], "start_ts": s["start_ts"], "sensors": sensors.catalog(hw)}
    return {"sensors": []}


def load_frames_cached(s):
    folder = paths.DATA / (s.get("folder") or "")
    npz = folder / "frames.npz"
    if not npz.exists():
        return None
    key = (str(npz), npz.stat().st_mtime)
    with _frames_lock:
        if key in _frames_cache:
            return _frames_cache[key]
    pm = frames.load_npz(str(npz))
    with _frames_lock:
        if len(_frames_cache) >= 3:
            _frames_cache.pop(next(iter(_frames_cache)))
        _frames_cache[key] = pm
    return pm


_net = {"t": 0.0, "v": None}


def network_private():
    """True when the network carrying this PC's LAN address is set to Private in Windows (ignoring WSL, Hyper-V
    and VPN virtual adapters that Windows marks Public). None when it can't tell."""
    if not winapi.IS_WINDOWS:
        return None
    if time.time() - _net["t"] < 60:
        return _net["v"]
    addrs = lan_addresses()
    primary = addrs[0] if addrs else ""
    if primary and re.match(r"^\d+\.\d+\.\d+\.\d+$", primary):
        cmd = (f"$ip='{primary}'; "
               "$idx=(Get-NetIPAddress -IPAddress $ip -AddressFamily IPv4 -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty InterfaceIndex); "
               "if($idx){ (Get-NetConnectionProfile -InterfaceIndex $idx -ErrorAction SilentlyContinue | ForEach-Object { [string]$_.NetworkCategory }) -join ',' } "
               "else { (Get-NetConnectionProfile | Where-Object { $_.InterfaceAlias -notmatch 'vEthernet|WSL|Loopback|Tailscale|WireGuard|VPN|TAP|TUN' } | ForEach-Object { [string]$_.NetworkCategory }) -join ',' }")
    else:
        cmd = "(Get-NetConnectionProfile | Where-Object { $_.InterfaceAlias -notmatch 'vEthernet|WSL|Loopback|Tailscale|WireGuard|VPN|TAP|TUN' } | ForEach-Object { [string]$_.NetworkCategory }) -join ','"
    rc, out = winapi.run_quiet(["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd], timeout=8)
    cats = [c.strip() for c in (out or "").split(",") if c.strip()] if rc == 0 else []
    v = any(c in ("Private", "DomainAuthenticated") for c in cats) if cats else None
    _net.update(t=time.time(), v=v)
    return v


def _ip_rank(ip, first):
    """Order local addresses so home Wi-Fi/Ethernet (192.168.*, 10.*, 172.16-31.*) come before VPN/CGNAT (100.64.*)."""
    parts = [int(x) for x in ip.split(".")] if re.match(r"^\d+\.\d+\.\d+\.\d+$", ip) else [0, 0, 0, 0]
    a, b = parts[0], parts[1]
    is_home = (a == 192 and b == 168) or a == 10 or (a == 172 and 16 <= b <= 31)
    is_cgnat = a == 100 and 64 <= b <= 127
    if ip == first and is_home:
        return (0, ip)
    if a == 192 and b == 168:
        return (1, ip)
    if is_home:
        return (2, ip)
    if ip == first and not is_cgnat:
        return (3, ip)
    if not is_cgnat:
        return (4, ip)
    return (5, ip)


def lan_addresses():
    """This PC's network addresses, home LAN first (VPN, Hyper-V and WSL adapters after)."""
    ips, first = set(), None
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.0.2.1", 9))          # no packet is sent; just picks the outgoing interface
        first = s.getsockname()[0]
        ips.add(first)
        s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    ok = [ip for ip in ips if not ip.startswith("127.") and not ip.startswith("169.254.")]
    return sorted(ok, key=lambda ip: _ip_rank(ip, first))




class App:
    def __init__(self, cfg, watcher=None):
        self.cfg = cfg
        self.watcher = watcher
        stats.MIN_PERF_S = float(cfg.get("min_perf_s", 180) or 0)    # short sessions: left out of typical / best
        self.last_beat = time.time()
        self.handle = None          # ServerHandle, for restarting on host changes
        self.stop_event = None      # read-only viewer: stops its background re-analysis
        self.reprocessing = 0       # read-only viewer: sessions still being brought up to date

    # ------------------------------------------------------------------ data
    def status(self):
        if not self.watcher:
            st = {"state": "viewer", "enabled": control.state().get("enabled", False), "processing": self.reprocessing}
        else:
            st = dict(self.watcher.status)
            st["paused"] = self.watcher.paused
            st["hwinfo_log"] = self.watcher.hw.current_log
            st["hwinfo_running"] = True if self.watcher.hw.current_log else None
        st["active_profile"] = store.get_setting("active_profile", "Default")
        st["version"] = __version__
        st["data_ver"] = store.data_version()
        st["currency"] = power.currency()
        try:            # which parts of the dashboard apply to this PC (kept for a few minutes, so this stays cheap)
            st["features"] = features.get(self.cfg)
        except Exception:
            log.exception("feature check failed")
        return st

    def session(self, sid):
        s = store.get_session(sid)
        if not s:
            return None
        s["timeseries"] = load_timeseries(s) or {}
        s["m"] = stats.km(s)
        sm = s.get("summary") or {}
        s["baseline"] = stats.baseline(s["game_key"], exclude_id=sid, setup_key=(sm.get("setup") or {}).get("key"))
        try:                                      # whole-PC power and running cost, with today's price and estimates
            s["pc_power"] = stats.pc_power(s)
            s["pc_model"] = power.model(sm.get("power"))
        except Exception:
            log.exception("PC power failed")
        try:
            s["cap_power"] = stats.cap_context(s)
        except Exception:
            log.exception("cap power context failed")
        s["profiles"] = [p["name"] for p in store.profiles()]
        s["graph_layout"] = self.cfg.get("graph_layout") or {}
        s["alerts_cfg"] = {
            "connector_alerts": bool(self.cfg.get("connector_alerts", True)),
            "pin_alert_a": self.cfg.get("pin_alert_a", 9.8),
            "conn_temp_alert_c": self.cfg.get("conn_temp_alert_c", 67.0),
            "custom_alerts": [r for r in (self.cfg.get("custom_alerts") or []) if isinstance(r, dict) and r.get("on", True)],
        }
        s["art"] = stats.art.urls(s["game_key"])
        s["screenshots"] = screenshots.list_shots(session_id=sid, limit=100)
        s["has_frames"] = (paths.DATA / (s.get("folder") or "") / "frames.npz").exists()
        s["manual_exclusions"] = list(sm.get("manual_exclusions") or [])
        if s.get("folder") and not s["manual_exclusions"]:
            try:
                s["manual_exclusions"] = list(processor.load_meta(str(paths.DATA / s["folder"])).get("manual_exclusions") or [])
            except Exception:
                pass
        if s.get("folder"):                       # the game's graphics settings as they were after this session
            from . import gamesettings
            gs = gamesettings.load(str(paths.DATA / s["folder"]))
            if gs:
                s["game_settings"] = [{"name": f["name"], "path": f["path"], "values": f["values"]} for f in gs["files"]]
        same = store.list_sessions(s["game_key"])
        ids = [x["id"] for x in same]
        if sid in ids:
            i = ids.index(sid)
            s["prev_id"] = ids[i - 1] if i > 0 else None
            s["next_id"] = ids[i + 1] if i + 1 < len(ids) else None
        return s

    def sessions_for(self, ids):
        """Session dicts for 2-4 ids from the Compare page (benchmark-run suffixes like '#1' are dropped)."""
        out, seen = [], set()
        for raw in ids[:4]:
            sid = raw.partition("#")[0]
            if sid and sid not in seen:
                d = self.session(sid)
                if d:
                    out.append(d)
                    seen.add(sid)
        return out

    def has_logs(self, s):
        f = paths.DATA / (s.get("folder") or "")
        return bool(s.get("folder")) and any((f / n).exists() for n in ("hwinfo.csv.gz", "hwinfo.csv", "frames.npz", "presentmon.csv.gz"))

    def range_stats(self, sid, t0, t1):
        s = store.get_session(sid)
        if not s:
            return None
        out = {"t0": t0, "t1": t1}
        pm = load_frames_cached(s)
        if pm is not None:
            out["frames"] = frames.range_stats(pm, t0, t1, self.cfg)
        ts = load_timeseries(s) or {}
        se = ts.get("sensors") or {}
        if se.get("t"):
            t = np.array(se["t"], dtype=float)
            sel = (t >= t0) & (t <= t1)
            sens = {}
            for k, v in se.items():
                if k == "t":
                    continue
                arr = np.array([np.nan if x is None else x for x in v], dtype=float)[sel]
                arr = arr[np.isfinite(arr)]
                if arr.size:
                    sens[k] = {"avg": float(arr.mean()), "max": float(arr.max()), "min": float(arr.min())}
            out["sensors"] = sens
        return out

    def compare(self, ids):
        res = stats.compare(ids, load_timeseries)
        for it in res["items"]:
            if it.get("segment"):
                s = store.get_session(it["session_id"])
                pm = load_frames_cached(s) if s else None
                if pm is not None:
                    sg = it["segment"]
                    sub = {k: (v[(pm["t"] >= sg["t0"]) & (pm["t"] <= sg["t1"]) & np.isfinite(pm["ft"]) & (pm["ft"] > 0)]
                               if isinstance(v, np.ndarray) and len(v) == len(pm["t"]) else v) for k, v in pm.items()}
                    sub, _ = frames.collapse_frame_gen(sub)
                    ft = sub["ft"][sub["ft"] < frames.STALL_MS]
                    if ft.size > 60:
                        it["pct_curve"] = [[p, round(float(np.percentile(ft, p)), 3)] for p in
                                           (0, 1, 5, 10, 20, 30, 40, 50, 60, 70, 80, 90, 95, 97, 98, 99, 99.5, 99.8, 99.9, 100)]
                        it["hist"] = frames._hist(ft)
        return res

    def settings_payload(self):
        cfg = {k: self.cfg.get(k) for k in config.DEFAULTS}
        try:
            storage = processor.storage_bytes(detail=True)
        except Exception:
            log.exception("storage breakdown failed")
            storage = processor.storage_bytes()
        return {"config": cfg, "defaults": config.DEFAULTS, "storage": storage, "version": __version__,
                "hdr_displays": self._hdr_displays(),
                "lan": {"enabled": self.cfg.get("allow_lan"), "addresses": lan_addresses(),
                        "port": self.cfg.get("dashboard_port"), "apk": (paths.ROOT / "phone" / "GameLogger.apk").is_file(),
                        "private": network_private() if self.cfg.get("allow_lan") else None},
                "this_pc": self._this_pc(),
                "fps_auto": self._fps_auto(),
                "hotkey_error": (self.watcher.status.get("hotkey_error") if self.watcher else None),
                "shot_hotkey_error": (self.watcher.status.get("shot_hotkey_error") if self.watcher else None),
                "compare_hotkey_error": (self.watcher.status.get("compare_hotkey_error") if self.watcher else None),
                "overlay_hotkey_error": (self.watcher.status.get("overlay_hotkey_error") if self.watcher else None),
                "overlay_mode_hotkey_error": (self.watcher.status.get("overlay_mode_hotkey_error") if self.watcher else None),
                "overlay": (self.watcher.overlay.state() if (self.watcher and getattr(self.watcher, "overlay", None)) else None),
                "hdrfix_exe": screenshots.find_hdrfix(self.cfg),
                "hwinfo_exe": self.watcher.hw.exe if self.watcher else None,
                "hwinfo_poll_now": self._hwinfo_poll_now(),
                "presentmon_exe": self.watcher.pm_exe if self.watcher else presentmon.find_exe(self.cfg),
                "running": self.watcher is not None, "data_dir": str(paths.DATA),
                "deleted": trash.listing(), "deleted_keep_days": trash.KEEP_DAYS}

    def _this_pc(self):
        """Settings, This PC: the hardware found and which parts of the app are shown here."""
        try:
            return features.detail(self.cfg)
        except Exception:
            log.exception("This PC details failed")
            return None

    def _fps_auto(self):
        """The cap an FPS cap of 0 means right now: a little under the main screen's refresh rate."""
        try:
            from . import fpscap
            return fpscap.caps(self.cfg)["auto_fps"]
        except Exception:
            log.debug("automatic FPS cap lookup failed", exc_info=True)
            return None

    # nicer names for a few displays Windows only calls "Generic PnP Monitor" (only used for displays seen here)
    KNOWN_DISPLAYS = {"SAM73A5": "Samsung S90C (QCQ90S)", "DELA212": "Alienware AW3423DWF"}

    def _hdr_displays(self):
        from . import hdr
        seen = {}
        for s in store.all_sessions():
            d = (s.get("summary") or {}).get("display") or {}
            pnp = (d.get("pnp") or "").strip().upper()
            nm = (d.get("name") or "").strip()
            if pnp and pnp not in seen:
                seen[pnp] = self.KNOWN_DISPLAYS.get(pnp) or (nm if nm and not re.search(r"(?i)gen[eé]ri", nm) else pnp)
        targets = dict(self.cfg.get("hdr_targets") or {})
        for k in list(targets):
            ku = str(k).strip().upper()
            if ku and ku not in seen:
                seen[ku] = self.KNOWN_DISPLAYS.get(ku, ku)
        out = []
        for pnp, label in seen.items():
            tgt, _ = hdr.resolve_target({"pnp": pnp, "name": label}, self.cfg)
            out.append({"key": pnp, "label": label, "target": tgt})
        return out

    def _hwinfo_poll_now(self):
        try:
            from . import hwinfo
            h = self.watcher.hw if self.watcher else hwinfo.HWiNFO(self.cfg)
            return h.read_poll_ms() or 2000           # no INI entry: HWiNFO's default
        except Exception:
            return None

    def apply_settings(self, changes, reload_all=False):
        """reload_all: config.json was replaced (a backup restored), so every setting that now differs is re-applied,
        not just the ones in `changes`."""
        before = dict(self.cfg)
        try:                # start from what's on disk, so a long-open window can't undo changes saved elsewhere
            with config._lock:
                self.cfg.update(config.load())
        except Exception:
            pass
        config.update(self.cfg, changes)
        changed = [k for k in (config.DEFAULTS if reload_all else changes) if before.get(k) != self.cfg.get(k)]
        if "min_perf_s" in changed:
            stats.MIN_PERF_S = int(self.cfg.get("min_perf_s", 180) or 0)
        if self.watcher:
            self.watcher.reload_config(changed)
        if "allow_lan" in changed or ("dashboard_port" in changed and self.cfg.get("allow_lan")):
            self._apply_lan()
        return changed

    def _apply_lan(self):
        on = self.cfg.get("allow_lan")
        if winapi.IS_WINDOWS and winapi.is_admin():
            name = "GameLogger dashboard (phone access)"
            winapi.run_quiet(["netsh", "advfirewall", "firewall", "delete", "rule", f"name={name}"])
            if on:
                winapi.run_quiet(["netsh", "advfirewall", "firewall", "add", "rule", f"name={name}", "dir=in",
                                  "action=allow", "protocol=TCP", f"localport={self.cfg.get('dashboard_port', 8765)}",
                                  "profile=private", "enable=yes"])
        if self.handle and self.watcher:      # the read-only viewer always stays on this PC only
            threading.Timer(0.8, self.handle.restart, args=("0.0.0.0" if on else "127.0.0.1",)).start()

    def libraries(self):
        det = detect.Detector(self.cfg)
        return [{"name": g.name, "source": g.source, "root": g.root, "key": g.key} for g in
                sorted(det.libraries, key=lambda g: g.name.lower())]

    def game_extras(self, key):
        """The game page's setup cards: Afterburner, FPS cap, SCSKiller, DLSS, Mod watch, NVIDIA profile, RenoDX/Luma."""
        from . import abswitch, features, fpscap, hdrmod, modwatch, nvprofile, scskiller
        out = {"key": key}
        name, root, exe = modwatch.game_paths(key)
        name = (store.games().get(key) or {}).get("name") or name
        playing_now = bool(self.watcher and self.watcher.session and self.watcher.session.game.key == key)
        try:
            cur = abswitch.current_slot()
            out["ab"] = {**abswitch.choice(key), "slots": abswitch.slot_labels(), "running": bool(cur.get("running")),
                         "current": cur.get("slot"), "lock": abswitch.lock_state(),
                         "emergency": {k: self.cfg.get(k) for k in ("conn_emergency", "conn_emergency_a",
                                                                    "conn_emergency_s", "conn_emergency_slot")},
                         "playing": playing_now}
        except Exception as e:
            log.exception("Afterburner card failed")
            out["ab"] = {"error": str(e)}
        try:
            out["fpscap"] = fpscap.info(key, self.cfg, playing_now=playing_now)
        except Exception as e:
            log.exception("FPS cap card failed")
            out["fpscap"] = {"error": str(e)}
        try:
            out["scskiller"] = scskiller.status(key, name, root, cfg=self.cfg, playing_now=playing_now)
        except Exception as e:
            log.exception("SCSKiller card failed")
            out["scskiller"] = {"error": str(e)}
        try:
            out["modwatch"] = modwatch.info(key)
        except Exception as e:
            log.exception("mod watch card failed")
            out["modwatch"] = {"error": str(e)}
        try:
            out["dlss"] = self.dlss_status(key)
        except Exception as e:
            log.exception("DLSS card failed")
            out["dlss"] = {"error": str(e)}
        if features.on("nvidia", self.cfg):
            try:
                out["nvprofile"] = nvprofile.read_profile(exe)
            except Exception as e:
                log.exception("NVIDIA profile card failed")
                out["nvprofile"] = {"available": False, "error": str(e)}
        else:
            out["nvprofile"] = {"available": False, "hidden": True}
        try:
            hm = hdrmod.scan(root or self._dlss_root(key))
            # Include the game's most recent measured HDR peak, to compare a mod's target with what was actually shown
            recent_sess = store.list_sessions(game_key=key)[-5:][::-1]      # the newest five, newest first (oldest-first list)
            for rs in recent_sess:
                hs = (rs.get("summary") or {}).get("hdr")
                if hs and hs.get("status") not in (None, "sdr") and (hs.get("peak_max_nits") is not None or hs.get("peak_nits") is not None):
                    hm["last_measured"] = {"p999": hs.get("peak_max_nits") or hs.get("peak_nits"),
                                           "peak": hs.get("abs_peak_nits"), "avg": hs.get("avg_nits"),
                                           "display": ((rs.get("summary") or {}).get("display") or {}).get("name"),
                                           "ts": rs.get("start_ts")}
                    break
            out["hdrmod"] = hm
        except Exception as e:
            log.exception("HDR mod card failed")
            out["hdrmod"] = {"found": False, "error": str(e)}
        return out

    def _dlss_root(self, key):
        from . import modwatch
        _name, root, _exe = modwatch.game_paths(key)
        if not root:
            try:
                root = next((g.root for g in detect.Detector(self.cfg).libraries if g.key == key), None)
            except Exception:
                root = None
        return root

    def dlss_status(self, key, rescan=False):
        from . import dlssupdate
        playing_now = bool(self.watcher and self.watcher.session and self.watcher.session.game.key == key)
        return dlssupdate.status(key, self._dlss_root(key), playing_now=playing_now, rescan=rescan)

    def dlss_action(self, key, action):
        """PC only: Update DLSS (newest SR / RR / FG from RHI's cache) or put the .original files back."""
        from . import dlssupdate
        root = self._dlss_root(key)
        try:
            if action == "update":
                r = dlssupdate.start_update(key, root)
            elif action == "restore":
                r = dlssupdate.restore(key, root)
            elif action == "rescan":
                r = {"ok": True}
                return {**r, "dlss": self.dlss_status(key, rescan=True)}
            else:
                return {"error": "Unknown action"}
        except ValueError as e:
            return {"error": str(e)}
        return {**r, "dlss": self.dlss_status(key)}

    def scskiller_status(self, key):
        from . import modwatch, scskiller
        name, root, _exe = modwatch.game_paths(key)
        name = (store.games().get(key) or {}).get("name") or name
        playing_now = bool(self.watcher and self.watcher.session and self.watcher.session.game.key == key)
        return scskiller.status(key, name, root, cfg=self.cfg, playing_now=playing_now)

    def scskiller_compile(self, key):
        from . import modwatch, scskiller
        name, root, _exe = modwatch.game_paths(key)
        name = (store.games().get(key) or {}).get("name") or name
        try:
            r = scskiller.compile_game(key, name, root, cfg=self.cfg, watcher=self.watcher)
        except ValueError as e:
            return {"error": str(e)}
        return {**r, "scskiller": self.scskiller_status(key)}

    def scskiller_stop(self, key=None, game_id=None):
        from . import scskiller
        try:
            r = scskiller.stop_compile(game_id)
        except ValueError as e:
            return {"error": str(e)}
        if key:
            r["scskiller"] = self.scskiller_status(key)
        return r

    def modwatch_action(self, b):
        from . import modwatch
        key, act = str(b.get("key") or ""), b.get("action")
        try:
            if act == "on":
                d = modwatch.load(key)
                if d and d.get("root"):
                    modwatch.enable(key, d.get("name"), d["root"], d.get("exe"), d.get("folders"))
                else:
                    name, root, exe = modwatch.game_paths(key)
                    name = (store.games().get(key) or {}).get("name") or name
                    modwatch.enable(key, name, root, exe)
            elif act == "off":
                modwatch.disable(key)
            elif act == "check":
                modwatch.check(key)
            elif act == "accept":
                modwatch.accept(key)
            elif act == "folders":
                modwatch.set_folders(key, list(b.get("folders") or []))
            else:
                return {"error": "Unknown action"}
        except ValueError as e:
            return {"error": str(e)}
        return {"ok": True, "modwatch": modwatch.info(key)}

    def hide_game(self, key, delete_sessions):
        rows = store.list_sessions(key)
        name = rows[-1]["game_name"] if rows else (store.games().get(key) or {}).get("name")
        orig = (rows[-1].get("summary") or {}) if rows else {}
        excl = list(self.cfg.get("exclude_game_names", []))
        names = {name}
        meta_names = set()
        for s in rows:
            try:
                meta_names.add(processor.load_meta(str(paths.DATA / s["folder"])).get("game_name"))
            except Exception:
                pass
        names |= {n for n in meta_names if n}
        for n in names:
            if n and n not in excl:
                excl.append(n)
        changes = {"exclude_game_names": excl}
        if key.startswith("exe:"):
            inc = dict(self.cfg.get("include_exes", {}))
            inc.pop(key[4:], None)
            changes["include_exes"] = inc
        self.apply_settings(changes)
        if delete_sessions:
            for s in rows:
                try:
                    self.delete_session(s["id"])
                except trash.TrashError as e:
                    log.warning("could not delete %s: %s", s["id"], e)
        _ = orig
        return {"hidden": sorted(names), "deleted": len(rows) if delete_sessions else 0}

    def delete_session(self, sid):
        """Moves the session to Recently deleted (Settings), where it can be restored for trash.KEEP_DAYS days."""
        s = store.get_session(sid)
        if not s:
            return None
        with _hw_lock:                            # forget anything parsed from its logs
            for k in [k for k in _hw_cache if s["id"] in k[0]]:
                _hw_cache.pop(k, None)
        with _frames_lock:
            for k in [k for k in _frames_cache if s["id"] in k[0]]:
                _frames_cache.pop(k, None)
        return trash.delete(sid, self.watcher)

    def export_csv(self):
        buf = io.StringIO()
        w = csv.writer(buf)
        cols = ["avg_fps", "p1_fps", "p01_fps", "score", "grade", "hitches_pm", "big_hitches", "smooth_pct", "limiter",
                "gpu_power", "gpu_clock_load", "gpu_voltage_load", "gpu_temp_max", "gpu_mem_temp_max", "cpu_temp_max",
                "pin_max", "whea", "driver_resets", "crash"]
        w.writerow(["id", "game", "start", "minutes", "profile", "excluded", "notes"] + cols)
        for s in store.list_sessions():
            m = stats.km(s)
            w.writerow([s["id"], s["game_name"], time.strftime("%Y-%m-%d %H:%M", time.localtime(s["start_ts"])),
                        round((s["duration_s"] or 0) / 60, 1), s["profile"], int(bool(s["excluded"])), s.get("notes") or ""] +
                       [("" if m.get(c) is None else (round(m[c], 3) if isinstance(m[c], float) else m[c])) for c in cols])
        return buf.getvalue().encode("utf-8-sig")


def _launchers(app):
    """Side-panel shortcuts: the helper apps found on this PC (RHI, SCSKiller, Afterburner, and
    HDRScopes, which Setup puts in tools), plus any added in config.json. Found fresh each time, so an app that
    moves itself when it updates never goes grey."""
    try:
        own = list(config.load().get("launchers") or [])
    except Exception:
        own = list(app.cfg.get("launchers") or [])
    from . import apps, features
    auto = []
    for name, finder in (("RHI", features._rhi),
                         ("SCSKiller", features._scskiller), ("MSI Afterburner", apps.afterburner_exe),
                         ("HDRScopes", apps.hdrscopes_exe)):
        try:
            p = finder()
        except Exception:
            p = None
        if p and not any((x.get("name") or "").lower() == name.lower() for x in own):
            auto.append({"name": name, "path": p})
    return auto + own


def _launcher_path(x):
    """Full path of a side-panel shortcut's program, or '' if it isn't there."""
    path = os.path.expandvars(os.path.expanduser(str((x or {}).get("path") or "").strip().strip('"')))
    return path if path and os.path.isfile(path) else ""


LAN_POST_OK = {"/api/segment", "/api/active_profile", "/api/heartbeat", "/api/sweep/stop", "/api/sweep/continue",
               "/api/screenshots/capture", "/api/comparisons/capture", "/api/comparisons/cancel", "/api/overlay"}

LAN_REMOTE_POST_OK = {
    "/api/remote/launch", "/api/remote/game/add", "/api/remote/game/remove", "/api/remote/game/pref",
    "/api/remote/audio/device", "/api/remote/audio/master", "/api/remote/audio/app",
    "/api/remote/ab", "/api/remote/fpscap", "/api/remote/tool", "/api/remote/power",
    "/api/remote/tv/config", "/api/remote/tv/pair", "/api/remote/tv/power",
    "/api/remote/tv/hdmi", "/api/remote/tv/key", "/api/remote/tv/launch",
    "/api/remote/tv/wait-launch", "/api/remote/tv/wake-display", "/api/remote/tv/cancel",
}


def make_handler(app: App):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            log.debug(fmt, *args)

        # -------------------------------------------------------------- helpers
        def _local(self):
            try:
                return ipaddress.ip_address(self.client_address[0]).is_loopback
            except ValueError:
                return False

        def _host_ok(self):
            host = (self.headers.get("Host") or "").split(":")[0].strip("[]").lower()
            if host in ("127.0.0.1", "localhost", "::1"):
                return True
            if app.cfg.get("allow_lan"):
                try:
                    ipaddress.ip_address(host)
                    return True
                except ValueError:
                    return host == socket.gethostname().lower()
            return False

        def _send(self, code, body, ctype, extra=None):
            try:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store" if ctype.startswith("application/json") else "no-cache")
                self.send_header("X-Content-Type-Options", "nosniff")
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                log.debug("client disconnected during %s %s", self.command, self.path)

        def _json(self, obj, code=200):
            body = json.dumps(clean(obj), allow_nan=False, separators=(",", ":")).encode("utf-8")
            self._send(code, body, "application/json; charset=utf-8")

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n < 0 or n > 2_000_000:
                raise ValueError("invalid request size")
            return json.loads(self.rfile.read(n) or b"{}")

        # -------------------------------------------------------------- GET
        def do_GET(self):
            if not self._host_ok():
                return self._send(403, b"forbidden", "text/plain")
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            p = u.path
            try:
                if p == "/api/status":
                    return self._json({**app.status(), "local": self._local()})
                if p == "/api/deleted":                # Settings, Recently deleted
                    return self._json({"sessions": trash.listing(), "keep_days": trash.KEEP_DAYS, "local": self._local()})
                if p == "/api/overview":
                    return self._json(stats.overview())
                if p == "/api/games":
                    return self._json({"games": stats.games_list()})
                if p == "/api/game":
                    d = stats.game_detail(q.get("key", ""))
                    return self._json(d) if d else self._json({"error": "Game not found"}, 404)
                if p == "/api/game/extras":           # game page: Afterburner profile, SCSKiller, mod watch
                    return self._json(app.game_extras(q.get("key", "")))
                if p == "/api/scskiller/status":       # lightweight poll while SCSKiller is compiling
                    return self._json(app.scskiller_status(q.get("key", "")))
                if p == "/api/dlss/status":            # game page DLSS card (polled while an update runs)
                    return self._json(app.dlss_status(q.get("key", "")))
                if p == "/api/sessions":
                    return self._json({"sessions": stats.sessions_list(q.get("game"), q.get("profile"), q.get("q"),
                                                                       int(q.get("limit", 500)))})
                if p == "/api/session":
                    d = app.session(q.get("id", ""))
                    return self._json(d) if d else self._json({"error": "Session not found"}, 404)
                if p == "/api/session/brief":         # text for the "Ask Claude" button (whole session or dragged stretch)
                    d = app.session(q.get("id", ""))
                    if not d:
                        return self._json({"error": "Session not found"}, 404)
                    from . import brief
                    stretch, rdata = None, None
                    if q.get("t0") is not None and q.get("t1") is not None:
                        t0, t1 = float(q["t0"]), float(q["t1"])
                        if t1 > t0:
                            stretch = (t0, t1)
                            rdata = app.range_stats(d["id"], t0, t1)
                    text, info = brief.build(d, q.get("attached") or None, stretch=stretch, range_data=rdata)
                    return self._json({"text": text, **info, "can_attach": self._local(), "has_logs": app.has_logs(d)})
                if p == "/api/compare/brief":          # "Ask Claude" on the Compare page
                    ss = app.sessions_for([x for x in q.get("ids", "").split(",") if x])
                    if len(ss) < 2:
                        return self._json({"error": "Pick two sessions to compare"}, 400)
                    from . import brief
                    text, info = brief.build_compare(ss, q.get("attached") or None)
                    return self._json({"text": text, **info, "can_attach": self._local(), "has_logs": all(app.has_logs(s) for s in ss)})
                if p == "/api/compare/logs.zip":
                    ss = app.sessions_for([x for x in q.get("ids", "").split(",") if x])
                    if len(ss) < 2:
                        return self._json({"error": "Pick two sessions to compare"}, 400)
                    from . import brief, export
                    try:
                        z = export.zip_many(ss, brief.build_compare(ss, "zip")[0])
                    except FileNotFoundError as e:
                        return self._json({"error": str(e)}, 404)
                    return self._stream(z, os.path.basename(z), "application/zip")
                if p == "/api/session/logs.zip":     # the full logs, for attaching in the Claude phone app
                    d = app.session(q.get("id", ""))
                    if not d:
                        return self._json({"error": "Session not found"}, 404)
                    from . import brief, export
                    stretch, rdata = None, None
                    if q.get("t0") is not None and q.get("t1") is not None:
                        t0, t1 = float(q["t0"]), float(q["t1"])
                        if t1 > t0:
                            stretch = (t0, t1)
                            rdata = app.range_stats(d["id"], t0, t1)
                    try:
                        z = export.zip_path(d, brief.build(d, "zip", stretch=stretch, range_data=rdata)[0])
                    except FileNotFoundError as e:
                        return self._json({"error": str(e)}, 404)
                    return self._stream(z, f"gamelogger-{d['id']}.zip", "application/zip")
                if p == "/api/session/sensors":        # every sensor in the session's HWiNFO log
                    s = store.get_session(q.get("id", ""))
                    hw = load_hw_cached(s) if s else None
                    if hw is None:
                        return self._json({"error": "This session's HWiNFO log has been removed (retention) or was never recorded."}, 404)
                    return self._json({"sensors": sensors.catalog(hw)})
                if p == "/api/session/sensor":         # chart data for chosen sensors
                    s = store.get_session(q.get("id", ""))
                    hw = load_hw_cached(s) if s else None
                    if hw is None:
                        return self._json({"error": "No HWiNFO log for this session"}, 404)
                    refs = json.loads(q.get("refs") or "[]")[:8]
                    return self._json(sensors.series_for(hw, refs, s["start_ts"]))
                if p == "/api/sensors":                # sensors to pick from in Settings (newest session's log)
                    return self._json(latest_catalog())
                if p == "/api/session/range":
                    d = app.range_stats(q.get("id", ""), float(q.get("t0", 0)), float(q.get("t1", 0)))
                    return self._json(d or {"error": "not available"})
                if p == "/api/compare":
                    return self._json(app.compare([x for x in q.get("ids", "").split(",") if x]))
                if p == "/api/efficiency":
                    return self._json(stats.efficiency(q.get("game") or None))
                if p == "/api/lab":
                    return self._json(stats.lab())
                if p == "/api/abhistory":              # Overclock lab > Curve history
                    return self._json({**abhistory.view(), "local": self._local()})
                if p == "/api/lab/vf":
                    names = [unquote(x) for x in q.get("profiles", "").split("|") if x]
                    return self._json({"profiles": stats.vf_points(names, load_timeseries),
                                       "crashes": stats.vf_crashes(names), "all_crashes": len(stats.vf_crashes())})
                if p == "/api/calendar":
                    return self._json(stats.calendar())
                if p == "/api/playtime":              # the summary beside the play-time calendar
                    try:
                        d = stats.playtime(q.get("day") or None, int(q.get("days", 30) or 0))
                    except ValueError:
                        d = None
                    return self._json(d) if d else self._json({"error": "Not a date"}, 400)
                if p == "/api/milestones":
                    return self._json(stats.milestones_view())
                if p == "/api/health":
                    return self._json(stats.health())
                if p == "/api/alarms":                 # Alarms page: every alarm sounded, newest first
                    from . import alarmlog
                    items, total = alarmlog.listing(int(q.get("limit", 1000)))
                    return self._json({"alarms": items, "total": total, "local": self._local()})
                if p == "/api/sweep":                  # Clock sweep tab
                    return self._json({**clocksweep.overview(), "local": self._local()})
                if p == "/api/sweep/detail":
                    return self._json(clocksweep.detail(q.get("id", "")))
                if p == "/api/sweep/sync":
                    return self._json(clocksweep.sync_status())
                if p == "/api/stability":              # stability tests: games, calibrations and results
                    return self._json(clocksweep.stability_overview())
                if p == "/api/stability/detail":
                    return self._json(clocksweep.stability_detail(q.get("id", "")))
                if p == "/api/stability/telemetry":
                    return self._json(clocksweep.stability_telemetry(q.get("id", "")))
                if p == "/api/stability/brief":        # "Ask Claude" about a stability test
                    r = clocksweep.stability_brief(q.get("id", ""), q.get("attached") or None)
                    return self._json({**r, "can_attach": self._local()})
                if p == "/api/stability/logs.zip":     # its files, for attaching in the Claude phone app
                    from . import export
                    info = clocksweep.stability_export(q.get("id", ""), export.EXPORTS, zip_it=True)
                    return self._stream(info["zip"], os.path.basename(info["zip"]), "application/zip")
                if p == "/api/sweep/best":            # best scores per benchmark, with the settings they ran on
                    return self._json({"boards": clocksweep.best(int(q.get("top", 3)))})
                if p == "/api/sweep/report":
                    rp = clocksweep.report_path(q.get("id", ""))
                    if not rp:
                        return self._send(404, b"not found", "text/plain")
                    return self._send(200, rp.read_bytes(), "text/html; charset=utf-8")
                if p == "/api/live":
                    return self._json(app.watcher.live() if app.watcher else {"active": False, "state": "viewer"})
                if p == "/api/settings":
                    return self._json(app.settings_payload())
                if p == "/api/hdr/probe":
                    if not self._local():
                        return self._json({"error": "Only allowed from the PC itself"}, 403)
                    from . import hdr
                    return self._json(hdr.probe(q.get("device") or None))
                if p == "/api/screenshots":
                    inc_cmp = q.get("include_compare") == "1"
                    shots = screenshots.list_shots(q.get("game") or None, q.get("session") or None,
                                                   int(q.get("limit", 500)), include_compare=inc_cmp)
                    all_shots = screenshots.list_shots(limit=2000, include_compare=inc_cmp) if (q.get("game") or q.get("session")) else shots
                    by_game = {}
                    for sh in all_shots:
                        gk = sh.get("game_key") or "desktop"
                        g = by_game.setdefault(gk, {"key": gk, "name": sh.get("game_name") or "Desktop", "count": 0})
                        g["count"] += 1
                    games_out = sorted(by_game.values(), key=lambda x: (-x["count"], x["name"].lower()))
                    cmps = screenshots.list_comparisons(q.get("game") or None, limit=300)
                    all_cmps = screenshots.list_comparisons(limit=500) if q.get("game") else cmps
                    cmp_games = {}
                    for cm in all_cmps:
                        gk = cm.get("game_key") or "desktop"
                        g = cmp_games.setdefault(gk, {"key": gk, "name": cm.get("game_name") or "Desktop", "count": 0})
                        g["count"] += 1
                    cmp_games_out = sorted(cmp_games.values(), key=lambda x: (-x["count"], x["name"].lower()))
                    return self._json({
                        "screenshots": shots, "games": games_out, "total": len(all_shots),
                        "hdr_count": sum(1 for x in all_shots if x.get("hdr")),
                        "hotkey": app.cfg.get("screenshot_hotkey") or "",
                        "hotkey_error": (app.watcher.status.get("shot_hotkey_error") if app.watcher else None),
                        "comparisons": cmps, "comparisons_total": len(all_cmps),
                        "comparison_games": cmp_games_out,
                        "compare_pending": screenshots.get_pending_compare(),
                        "compare_hotkey": app.cfg.get("compare_hotkey") or "",
                        "compare_hotkey_error": (app.watcher.status.get("compare_hotkey_error") if app.watcher else None),
                        "hdrfix_ok": bool(screenshots.find_hdrfix(app.cfg)),
                        "local": self._local(),
                    })
                if p == "/api/comparisons":
                    cmps = screenshots.list_comparisons(q.get("game") or None, int(q.get("limit", 300)))
                    return self._json({
                        "comparisons": cmps,
                        "pending": screenshots.get_pending_compare(),
                        "hotkey": app.cfg.get("compare_hotkey") or "",
                        "hotkey_error": (app.watcher.status.get("compare_hotkey_error") if app.watcher else None),
                        "local": self._local(),
                    })
                if p == "/api/comparisons/split.jpg":
                    cid = q.get("id", "")
                    sp = float(q.get("split", 0.5))
                    lbl = q.get("labels", "1") != "0"
                    li = int(q.get("left", 0) or 0)
                    ri = int(q.get("right", 1) or 1)
                    data = screenshots.render_split_sdr(cid, split=sp, labels=lbl, left_idx=li, right_idx=ri)
                    cmp_obj = screenshots.get_comparison(cid) or {}
                    slug = screenshots._slug(cmp_obj.get("title") or cmp_obj.get("game_name") or "comparison")
                    hdrs = {"Cache-Control": "no-cache"}
                    if q.get("download") == "1":
                        hdrs["Content-Disposition"] = f'attachment; filename="{slug}-compare.jpg"'
                    return self._send(200, data, "image/jpeg", hdrs)
                if p == "/api/backups":
                    from . import backups
                    return self._json({**backups.summary(), "local": self._local()})
                if p == "/api/overlay":
                    st = app.watcher.overlay.state() if (app.watcher and getattr(app.watcher, "overlay", None)) else {"enabled": bool(app.cfg.get("overlay_enabled")), "shown": False, "mode": app.cfg.get("overlay_mode", "hud"), "theme": app.cfg.get("overlay_theme", "obsidian")}
                    return self._json(st)
                if p == "/api/overlay/preview.png":
                    from . import overlay
                    pcfg = dict(app.cfg)
                    if q.get("mode") in overlay.MODES:
                        pcfg["overlay_mode"] = q["mode"]
                    if q.get("theme") in overlay.THEMES:
                        pcfg["overlay_theme"] = q["theme"]
                    if q.get("opacity"):
                        pcfg["overlay_opacity"] = float(q["opacity"])
                    if q.get("brightness"):
                        pcfg["overlay_brightness"] = float(q["brightness"])
                    for bk in ("graph", "pins", "cpu", "hdr", "power"):
                        if bk in q:
                            pcfg[f"overlay_show_{bk}"] = q[bk] not in ("0", "false", "False")
                    live_hw = app.watcher.overlay._collect_hw_snapshot() if (app.watcher and getattr(app.watcher, "overlay", None)) else None
                    png = overlay.render_preview_png(pcfg, live_hw=live_hw)
                    return self._send(200, png, "image/png", {"Cache-Control": "no-store"})
                if p == "/api/screenshot":
                    sh = screenshots.get_shot(q.get("id", ""))
                    return self._json(sh) if sh else self._json({"error": "Screenshot not found"}, 404)
                if p.startswith("/screenshots/"):
                    parts = [x for x in unquote(p[13:]).split("/") if x]
                    if len(parts) != 2:
                        return self._send(404, b"not found", "text/plain")
                    sid, fname = parts
                    fp = screenshots.file_path(sid, fname)
                    if q.get("download") == "1":
                        meta = screenshots.get_shot(sid) or {"id": sid}
                        dl = screenshots.download_filename(meta, fname)
                        ctype = mimetypes.guess_type(str(fp))[0] or "application/octet-stream"
                        return self._stream(str(fp), dl, ctype)
                    with open(fp, "rb") as f:
                        data = f.read()
                    ctype = mimetypes.guess_type(str(fp))[0] or "application/octet-stream"
                    return self._send(200, data, ctype, {"Cache-Control": "no-cache"})
                if p == "/api/features":             # what this PC can use: ready / install / hidden / off
                    from . import features
                    v = features.compute(app.cfg)
                    return self._json(dict(v, local=self._local(), power_set=bool(app.cfg.get("power_set_by_user"))))
                if p == "/api/helpfile.zip":          # Save a help file, from a phone: build it and download it
                    from . import helpfile
                    hp = helpfile.build(app.cfg, dest_dir=str(paths.DATA / "help"), run_doctor=False)
                    return self._stream(hp, os.path.basename(hp), "application/zip")
                if p == "/api/launchers":            # shortcuts at the bottom of the left panel
                    return self._json({"local": self._local(), "launchers": [
                        {"i": i, "name": x.get("name", ""), "ok": bool(_launcher_path(x))}
                        for i, x in enumerate(_launchers(app))]})
                if p == "/api/remote/games":
                    from . import remote
                    allowed = self._local() or bool(app.cfg.get("allow_lan_remote", False))
                    return self._json({
                        "local": self._local(),
                        "allowed": allowed,
                        "games": remote.games_catalog(app.cfg, app.watcher, include_hidden=q.get("all") == "1"),
                    })
                if p == "/api/remote/scan":
                    from . import remote
                    return self._json({"found": remote.scan_standalone_games(app.cfg, app.watcher)})
                if p == "/api/remote/audio":
                    from . import audio
                    return self._json(audio.state())
                if p == "/api/remote/tv":
                    from . import tv
                    return self._json(tv.status(app.cfg, check_tv=(q.get("probe") != "0")))
                if p == "/api/remote/tv/discover":
                    from . import tv
                    return self._json({"tvs": tv.discover()})
                if p == "/api/phone":                # the phone page: is the Android app in this build?
                    return self._json({"apk": (paths.ROOT / "phone" / "GameLogger.apk").is_file()})
                if p == "/api/phone/app.apk":        # the GameLogger app for Android (phone\GameLogger.apk)
                    apk = paths.ROOT / "phone" / "GameLogger.apk"
                    if not apk.is_file():
                        return self._send(404, b"This GameLogger has no Android app", "text/plain")
                    return self._stream(str(apk), "GameLogger.apk", "application/vnd.android.package-archive")
                if p == "/api/remote/quick":
                    from . import remote
                    allowed = self._local() or bool(app.cfg.get("allow_lan_remote", False))
                    return self._json({
                        **remote.quick_state(app.cfg, app.watcher),
                        "local": self._local(),
                        "allowed": allowed,
                        "launchers": [
                            {"i": i, "name": x.get("name", ""), "ok": bool(_launcher_path(x))}
                            for i, x in enumerate(_launchers(app))
                        ],
                    })
                if p == "/api/libraries":
                    return self._json({"games": app.libraries()})
                if p == "/api/export.csv":
                    return self._send(200, app.export_csv(), "text/csv; charset=utf-8",
                                      {"Content-Disposition": 'attachment; filename="gamelogger-sessions.csv"'})
                if p.startswith("/art/"):
                    return self._file(paths.ART, p[5:], cache=True)
                if p.startswith("/assets/"):
                    return self._file(paths.ASSETS, p[8:], cache=True)
                if p == "/phone":                    # what the QR code in Settings, Phone app opens
                    return self._file(paths.DASHBOARD, "phone.html")
                if p == "/manifest.webmanifest":
                    return self._manifest()
                return self._file(paths.DASHBOARD, "index.html" if p in ("", "/") else p.lstrip("/"))
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                log.debug("client disconnected during GET %s", p)
            except KeyError as e:
                return self._json({"error": str(e)}, 404)
            except ValueError as e:
                return self._json({"error": str(e)}, 400)
            except Exception as e:
                log.exception("GET %s failed", p)
                return self._json({"error": str(e)}, 500)

        do_HEAD = do_GET

        # -------------------------------------------------------------- POST
        def do_POST(self):
            u = urlparse(self.path)
            p = u.path
            if not self._host_ok():
                return self._json({"error": "forbidden"}, 403)
            origin = self.headers.get("Origin")
            if origin:
                uo = urlparse(origin)
                host = (self.headers.get("Host") or "").lower()
                if uo.scheme not in ("http", "https") or uo.netloc.lower() != host:
                    return self._json({"error": "forbidden"}, 403)
            if not self._local():
                if p in LAN_REMOTE_POST_OK:
                    if not app.cfg.get("allow_lan_remote", False):
                        return self._json({"error": "Phone remote controls are turned off in Settings"}, 403)
                elif p not in LAN_POST_OK:
                    return self._json({"error": "Only allowed from the PC itself"}, 403)
            try:
                b = self._body()
                if p == "/api/alarms/test":            # Alarms page: play the alarm so you can hear it
                    from . import guard
                    kind = "whea" if b.get("kind") == "whea" else "connector"
                    threading.Thread(target=guard._beep_alarm, args=(kind,), daemon=True).start()
                    return self._json({"ok": True, "seconds": guard.ALARM_S})
                if p == "/api/compare/export":
                    ss = app.sessions_for(list(b.get("ids") or []))
                    if len(ss) < 2:
                        return self._json({"error": "Pick two sessions to compare"}, 400)
                    from urllib.parse import quote
                    from . import brief, export
                    folder = str(export.EXPORTS / ("compare-" + "-".join(s["id"][:15] for s in ss)))
                    text = brief.build_compare(ss, "folder", len("&folder=") + len(quote(folder, safe="")) + 30)[0]
                    try:
                        info = export.export_many(ss, text)
                    except FileNotFoundError as e:
                        return self._json({"error": str(e)}, 404)
                    link = "claude://cowork/new?q=" + quote(text, safe="") + "&folder=" + quote(info["folder"], safe="")
                    return self._json({**info, "text": text, "link": link, "presentmon": None})
                if p == "/api/session/export":       # full logs to a folder, attached in the Claude desktop app by link
                    d = app.session(b.get("id", ""))
                    if not d:
                        return self._json({"error": "Session not found"}, 404)
                    from urllib.parse import quote
                    from . import brief, export
                    stretch, rdata = None, None
                    if b.get("t0") is not None and b.get("t1") is not None:
                        t0, t1 = float(b["t0"]), float(b["t1"])
                        if t1 > t0:
                            stretch = (t0, t1)
                            rdata = app.range_stats(d["id"], t0, t1)
                    folder = str(export.EXPORTS / d["id"])
                    extra = len("&folder=") + len(quote(folder, safe="")) + 30
                    text = brief.build(d, "folder", extra, stretch=stretch, range_data=rdata)[0]
                    try:
                        info = export.export(d, text)
                    except FileNotFoundError as e:
                        return self._json({"error": str(e)}, 404)
                    link = ("claude://cowork/new?q=" + quote(text, safe="") + "&folder=" + quote(info["folder"], safe=""))
                    return self._json({**info, "text": text, "link": link})
                if p == "/api/session/segment":      # save or remove a benchmark run from a dragged telemetry stretch
                    action = b.get("action", "add")
                    if action == "remove":
                        segs = processor.remove_segment(b["id"], b["index"], app.cfg)
                    else:
                        segs = processor.add_segment(b["id"], b["t0"], b["t1"], b.get("name"), app.cfg)
                    return self._json({"ok": True, "segments": segs})
                if p == "/api/session/exclude":      # exclude or restore a dragged stretch from session averages
                    action = b.get("action", "add")
                    if action == "remove":
                        ex = processor.remove_manual_exclusion(b["id"], b["index"], app.cfg)
                    else:
                        ex = processor.add_manual_exclusion(b["id"], b["t0"], b["t1"], app.cfg)
                    return self._json({"ok": True, "manual_exclusions": ex})
                if p == "/api/heartbeat":
                    app.last_beat = time.time()
                    return self._json({"ok": True})
                if p == "/api/session":
                    sid = b.pop("id")
                    if "count_warmup" in b:
                        store.set_summary_flag(sid, "warmup_counted", True if b.pop("count_warmup") else None)
                    if "excluded" in b:
                        b["excluded"] = 1 if b["excluded"] else 0
                    if "profile" in b:
                        cur = store.get_session(sid)
                        if cur and cur["profile"] != b["profile"]:
                            b["profile_source"] = "manual"
                    store.update_session(sid, **b)
                    return self._json({"ok": True})
                if p == "/api/session/delete":        # to Recently deleted, not gone for good
                    e = app.delete_session(b["id"])
                    if e is None:
                        return self._json({"error": "Session not found"}, 404)
                    return self._json({"ok": True, "deleted": e, "keep_days": trash.KEEP_DAYS})
                if p == "/api/deleted/restore":
                    return self._json({"ok": True, **trash.restore(b["id"])})
                if p == "/api/deleted/purge":         # delete permanently
                    trash.purge(b["id"])
                    return self._json({"ok": True})
                if p == "/api/game/rename":
                    store.rename_game(b["key"], b["name"])
                    return self._json({"ok": True})
                if p == "/api/game/hide":
                    return self._json({"ok": True, **app.hide_game(b["key"], bool(b.get("delete_sessions")))})
                if p == "/api/abauto":                 # PC only: per-game Afterburner profile on/off and slot
                    from . import abswitch
                    try:
                        c = abswitch.set_choice(str(b["key"]), bool(b.get("on")), b.get("slot"))
                    except ValueError as e:
                        return self._json({"error": str(e)}, 400)
                    return self._json({"ok": True, "choice": c})
                if p == "/api/abauto/apply":           # PC only: apply a saved slot now
                    from . import abswitch
                    if abswitch.lock_state() and not b.get("force"):
                        return self._json({"error": "The connector emergency lock is on: clear it first"}, 409)
                    r = abswitch.apply(int(b.get("slot") or 0), why="from the dashboard", reapply=bool(b.get("reapply")))
                    return self._json(r, 200 if r.get("ok") else 500)
                if p == "/api/abauto/unlock":          # PC only: clear the connector emergency lock
                    from . import abswitch
                    abswitch.clear_lock()
                    return self._json({"ok": True})
                if p == "/api/modwatch":               # PC only: mod watch on/off, check, accept, folders
                    r = app.modwatch_action(b)
                    return self._json(r, 400 if r.get("error") else 200)
                if p == "/api/scskiller/compile":      # PC only: start compiling this game's shaders in SCSKiller
                    r = app.scskiller_compile(str(b.get("key") or ""))
                    return self._json(r, 400 if r.get("error") else 200)
                if p == "/api/scskiller/stop":         # PC only: gracefully stop a GameLogger-started compile
                    r = app.scskiller_stop(b.get("key"), b.get("id"))
                    return self._json(r, 400 if r.get("error") else 200)
                if p == "/api/dlss":                   # PC only: update DLSS from RHI's cache / restore / rescan
                    r = app.dlss_action(str(b.get("key") or ""), b.get("action"))
                    return self._json(r, 400 if r.get("error") else 200)
                if p == "/api/profile":
                    store.add_profile(b.get("name", ""), b.get("description", ""))
                    return self._json({"ok": True})
                if p == "/api/profile/rename":
                    store.rename_profile(b["old"], b["new"], b.get("description"))
                    return self._json({"ok": True})
                if p == "/api/abhistory/note":         # Curve history: a note on one version
                    return self._json(abhistory.set_note(str(b.get("id") or ""), b.get("note")))
                if p == "/api/abhistory/label":        # Curve history: what a slot is for
                    return self._json(abhistory.set_label(b.get("slot"), b.get("label")))
                if p == "/api/abhistory/open":         # Curve history: the folder of kept profile-file copies
                    abhistory.RAW.mkdir(parents=True, exist_ok=True)
                    subprocess.Popen(["explorer.exe", str(abhistory.RAW)])
                    return self._json({"ok": True})
                if p == "/api/profile/delete":
                    store.delete_profile(b["name"])
                    return self._json({"ok": True})
                if p == "/api/profile/crashes":
                    ids = [str(x) for x in (b.get("ids") or []) if x]
                    ignored = bool(b.get("ignored", True))
                    n = sum(1 for sid in ids if store.set_summary_flag(sid, "crash_ignored", True if ignored else None))
                    return self._json({"ok": True, "updated": n})
                if p == "/api/active_profile":
                    names = [x["name"] for x in store.profiles()]
                    if b.get("name") not in names:
                        return self._json({"error": "Unknown profile"}, 400)
                    store.set_setting("active_profile", b["name"])
                    return self._json({"ok": True, "recording": bool(app.watcher and app.watcher.session)})
                if p == "/api/segment":
                    if not app.watcher:
                        return self._json({"ok": False, "error": "GameLogger is off"})
                    return self._json(app.watcher.toggle_segment(b.get("action", "toggle"), b.get("name")))
                if p == "/api/screenshots/capture":
                    delay = float(b.get("delay_s") or 0.0)
                    src = "phone" if not self._local() else str(b.get("source") or "dashboard")
                    r = app.watcher.take_screenshot(delay_s=delay, source=src) if app.watcher else screenshots.capture(None, app.cfg, delay_s=delay, source=src)
                    return self._json(r, 200 if r.get("ok") else 500)
                if p == "/api/screenshots/reconvert":
                    sh = screenshots.reconvert(b.get("id", ""), b, app.cfg)
                    return self._json({"ok": True, "shot": sh})
                if p == "/api/screenshots/copy":
                    screenshots.copy_sdr_to_clipboard(b.get("id", ""))
                    return self._json({"ok": True})
                if p == "/api/screenshots/open-hdr":
                    screenshots.open_hdr_file(b.get("id", ""))
                    return self._json({"ok": True})
                if p == "/api/screenshots/update":
                    sh = screenshots.update_shot(b.get("id", ""), note=b.get("note"))
                    return self._json({"ok": True, "shot": sh})
                if p == "/api/screenshots/delete":
                    screenshots.delete_shot(b.get("id", ""))
                    return self._json({"ok": True})
                if p == "/api/screenshots/open-folder":
                    target = paths.SCREENSHOTS
                    if b.get("id"):
                        target = screenshots._shot_dir(b["id"])
                    target.mkdir(parents=True, exist_ok=True)
                    if winapi.IS_WINDOWS:
                        subprocess.Popen(["explorer.exe", str(target)])
                    return self._json({"ok": True})
                if p == "/api/comparisons/capture":
                    delay = float(b.get("delay_s") or 0.0)
                    src = "phone" if not self._local() else str(b.get("source") or "dashboard")
                    r = (app.watcher.take_comparison_shot(delay_s=delay, source=src) if app.watcher
                         else screenshots.capture_compare(None, app.cfg, delay_s=delay, source=src))
                    return self._json(r, 200 if r.get("ok") else 500)
                if p == "/api/comparisons/cancel":
                    del_file = bool(b.get("delete_shot", True))
                    r = (app.watcher.cancel_comparison_pending(delete_shot_file=del_file) if app.watcher
                         else screenshots.cancel_pending_compare(delete_shot_file=del_file))
                    return self._json(r)
                if p == "/api/comparisons/create":
                    c = screenshots.create_comparison(
                        b.get("before_id", ""), b.get("after_id", ""),
                        title=b.get("title", ""),
                        before_label=b.get("before_label", "Before"),
                        after_label=b.get("after_label", "After"),
                        note=b.get("note", ""),
                        source="manual",
                        shot_ids=b.get("shot_ids"),
                        labels=b.get("labels"),
                    )
                    return self._json({"ok": True, "comparison": c})
                if p == "/api/comparisons/update":
                    c = screenshots.update_comparison(
                        b.get("id", ""),
                        title=b.get("title") if "title" in b else None,
                        before_label=b.get("before_label") if "before_label" in b else None,
                        after_label=b.get("after_label") if "after_label" in b else None,
                        note=b.get("note") if "note" in b else None,
                        swap=bool(b.get("swap", False)),
                        labels=b.get("labels") if "labels" in b else None,
                        add_shot_id=b.get("add_shot_id"),
                        add_label=b.get("add_label"),
                        remove_index=b.get("remove_index") if "remove_index" in b else None,
                    )
                    return self._json({"ok": True, "comparison": c})
                if p == "/api/comparisons/delete":
                    screenshots.delete_comparison(b.get("id", ""), delete_shots=bool(b.get("delete_shots", True)))
                    return self._json({"ok": True})
                if p == "/api/comparisons/copy-split":
                    screenshots.copy_split_to_clipboard(
                        b.get("id", ""),
                        split=float(b.get("split", 0.5)),
                        labels=bool(b.get("labels", True)),
                        left_idx=int(b.get("left", 0) or 0),
                        right_idx=int(b.get("right", 1) or 1),
                    )
                    return self._json({"ok": True})
                if p == "/api/fpscap":
                    from . import fpscap
                    act = b.get("action") or "set"
                    if act == "apply":
                        fps = int(b.get("fps") or 0)
                        applied = fpscap.set_limit(fps, save_backup=True)
                        return self._json({"ok": True, "fps": applied})
                    if act == "restore":
                        return self._json({"ok": True, "restored": fpscap.restore(), "limit": fpscap.get_limit()})
                    ch = fpscap.set_choice(b.get("key", ""), bool(b.get("on", False)), b.get("mode", "auto"), b.get("custom_fps", 120))
                    return self._json({"ok": True, "choice": ch})
                if p == "/api/backups/create":
                    from . import backups
                    m = backups.create_snapshot(trigger="manual")
                    return self._json({"ok": True, "snapshot": m})
                if p == "/api/backups/restore":
                    from . import backups
                    res = backups.restore(b.get("snapshot_id"), b.get("parts"), b.get("save_slugs"))
                    if "config" in (b.get("parts") or []):
                        app.apply_settings({}, reload_all=True)
                    return self._json(res)
                if p == "/api/backups/open-folder":
                    from . import backups
                    backups.BACKUP_ROOT.mkdir(parents=True, exist_ok=True)
                    if winapi.IS_WINDOWS:
                        subprocess.Popen(["explorer.exe", str(backups.BACKUP_ROOT)])
                    return self._json({"ok": True})
                if p == "/api/overlay":
                    ov = app.watcher.overlay if (app.watcher and getattr(app.watcher, "overlay", None)) else None
                    act = b.get("action")
                    if ov:
                        if act == "toggle":
                            return self._json(ov.toggle_visible())
                        if act == "cycle":
                            return self._json(ov.cycle_mode())
                        st = ov.set_state(
                            enabled=b.get("enabled") if "enabled" in b else None,
                            mode=b.get("mode") if "mode" in b else None,
                            always_show=b.get("always_show") if "always_show" in b else None,
                        )
                        # Persist enabled/mode/always_show when changed from PC
                        if self._local():
                            save_ch = {}
                            for ck, bk in (("overlay_enabled", "enabled"), ("overlay_mode", "mode"), ("overlay_always_show", "always_show")):
                                if bk in b:
                                    save_ch[ck] = b[bk]
                            if save_ch:
                                app.apply_settings(save_ch)
                        return self._json(st)
                    return self._json({"ok": False, "error": "GameLogger is off"}, 400)
                if p == "/api/settings":
                    changed = app.apply_settings(b)
                    return self._json({"ok": True, "changed": changed})
                if p == "/api/reprocess":
                    def run():
                        if app.watcher:
                            cur_sid = getattr(app.watcher.session, "id", None)
                            for d in sorted(os.listdir(paths.SESSIONS)):
                                if d == cur_sid:
                                    continue
                                full = os.path.join(paths.SESSIONS, d)
                                try:
                                    with open(os.path.join(full, "session.json"), encoding="utf-8") as mf:
                                        if json.load(mf).get("status") == "recording":
                                            continue
                                except Exception:
                                    pass
                                app.watcher.queue.put(full)
                        else:
                            processor.reprocess_all(app.cfg)
                    threading.Thread(target=run, daemon=True).start()
                    return self._json({"ok": True})
                if p == "/api/open-folder":
                    target = paths.DATA
                    if b.get("session"):
                        s = store.get_session(b["session"])
                        if s and s.get("folder"):
                            target = paths.DATA / s["folder"]
                    if winapi.IS_WINDOWS:
                        subprocess.Popen(["explorer.exe", str(target)])
                    return self._json({"ok": True})
                if p == "/api/launch":                 # open a side-panel shortcut (PC only: not in LAN_POST_OK)
                    items = _launchers(app)
                    i = int(b.get("i", -1))
                    if not 0 <= i < len(items):
                        return self._json({"error": "Unknown shortcut"}, 404)
                    exe = _launcher_path(items[i])
                    if not exe:
                        return self._json({"error": f"{items[i].get('name')}: program not found. Set its path under "
                                                    "\"launchers\" in config.json"}, 404)
                    ok, err = winapi.shell_open(exe, os.path.dirname(exe), 1)
                    if not ok:
                        return self._json({"error": f"Couldn't open {items[i].get('name')}: {err}"}, 500)
                    log.info("opened %s (%s)", items[i].get("name"), exe)
                    return self._json({"ok": True})
                if p == "/api/helpfile":              # Save a help file (PC only): to the Desktop, then show it
                    from . import helpfile
                    hp = helpfile.build(app.cfg)
                    winapi.shell_open("explorer.exe", "", 1, args='/select,"%s"' % hp)
                    return self._json({"ok": True, "path": hp, "name": os.path.basename(hp)})
                if p == "/api/features/action":       # a feature's Install / Open button (PC only: not in LAN_POST_OK)
                    from . import features
                    fid = str(b.get("id") or "")
                    f = next((x for x in features.compute(app.cfg)["features"] if x["id"] == fid), None)
                    act = (f or {}).get("action") or {}
                    if act.get("launch"):
                        ok, err = winapi.shell_open(act["launch"], os.path.dirname(act["launch"]), 1)
                        features.forget()
                        return self._json({"ok": ok, "error": err})
                    if act.get("url"):
                        ok, err = winapi.shell_open(act["url"], "", 1)
                        return self._json({"ok": ok, "error": err})
                    if act.get("setup"):
                        setup = paths.ROOT / "setup" / "GameLogger Setup.exe"
                        if not setup.is_file():
                            return self._json({"ok": False, "error": "Setup's copy isn't on this PC. Run Hamiltons GameLogger Setup.exe "
                                                                    "once more (it keeps a copy here), then press this button again."})
                        # a copy kept from an older version (Update.exe doesn't replace it) would put that older
                        # GameLogger back while adding the extra, so it's only used when it's this version or newer
                        kept = [int(x) for x in re.findall(r"\d+", winapi.file_version(str(setup)) or "")[:3]]
                        mine = [int(x) for x in re.findall(r"\d+", __version__)[:3]]
                        if len(kept) < 3 or kept < mine:
                            return self._json({"ok": False, "error": "The copy of Setup kept on this PC is from an older "
                                                                    "GameLogger. Run the newest Hamiltons GameLogger Setup.exe once (it keeps "
                                                                    "a copy here), then press this button again."})
                        ok, err = winapi.shell_open(str(setup), str(setup.parent), 1,
                                                    args="/COMPONENTS=%s /ADDONLY" % act["setup"])
                        features.forget()
                        return self._json({"ok": ok, "error": err})
                    return self._json({"ok": False, "error": "Nothing to do for that feature"}, 400)
                if p == "/api/sweep/start":           # PC only (not in LAN_POST_OK)
                    from . import features
                    if features.state("find_limit", app.cfg) == "hidden" and b.get("kind") not in ("restore", "restore_backup"):
                        return self._json({"error": "Clock sweep needs an NVIDIA graphics card"}, 400)
                    if app.watcher and (app.watcher.session or app.watcher.status.get("state") in ("recording", "finishing", "stopping")):
                        return self._json({"error": "Wait for the current game session to finish before starting a sweep"}, 400)
                    return self._json(clocksweep.start(b))
                if p == "/api/sweep/sync":            # V-Sync/G-SYNC benchmark mode (PC only)
                    return self._json(clocksweep.sync_set(bool(b.get("bench"))))
                if p == "/api/sweep/stop":
                    return self._json(clocksweep.stop())
                if p == "/api/sweep/continue":
                    return self._json(clocksweep.cont())
                if p == "/api/sweep/settings":        # PC only
                    return self._json(clocksweep.update_settings(b))
                if p == "/api/sweep/delete":          # PC only
                    return self._json(clocksweep.delete_sweep(b.get("id", "")))
                if p == "/api/sweep/cal/delete":      # PC only
                    return self._json(clocksweep.delete_calibration(b.get("name", "")))
                if p == "/api/stability/game":        # PC only: edit / add a stability test
                    return self._json(clocksweep.stability_game(b))
                if p == "/api/stability/game/delete":  # PC only
                    return self._json(clocksweep.stability_game_delete(b.get("id", "")))
                if p == "/api/stability/delete":      # PC only: delete a stability test's results
                    return self._json(clocksweep.stability_delete(b.get("id", "")))
                if p == "/api/stability/plan":        # PC only: save / delete a saved plan
                    return self._json(clocksweep.stability_plan(b))
                if p == "/api/stability/push":        # PC only: phone alert settings / send a test
                    return self._json(clocksweep.stability_push(b))
                if p == "/api/stability/export":      # PC only: files for Claude, attached by link
                    from urllib.parse import quote
                    from . import export
                    info = clocksweep.stability_export(b.get("id", ""), export.EXPORTS)
                    link = "claude://cowork/new?q=" + quote(info["text"], safe="") + "&folder=" + quote(info["folder"], safe="")
                    return self._json({**info, "link": link, "presentmon": "raw"})
                if p == "/api/sweep/note":            # PC only
                    return self._json(clocksweep.set_note(b.get("file", ""), b.get("note", "")))
                if p == "/api/control/off":
                    if app.watcher:
                        threading.Timer(0.3, app.watcher.turn_off).start()
                        return self._json({"ok": True, "saving": bool(app.watcher.session)})
                    return self._json({"ok": True, "already_off": True})
                if p == "/api/remote/launch":
                    from . import remote
                    r = remote.launch_game(app.cfg, b.get("key", ""), app.watcher)
                    return self._json(r, 200 if r.get("ok") else 500)
                if p == "/api/remote/game/add":
                    from . import remote
                    entry = remote.add_custom_game(
                        b.get("name", ""), b.get("target", ""),
                        args=b.get("args", ""), cwd=b.get("cwd", ""),
                        source=b.get("source", "custom"), pinned=bool(b.get("pinned", False)),
                        cfg=app.cfg,
                    )
                    return self._json({"ok": True, "game": entry})
                if p == "/api/remote/game/remove":
                    from . import remote
                    return self._json({"ok": True, **remote.remove_custom_game(b.get("key", ""))})
                if p == "/api/remote/game/pref":
                    from . import remote
                    r = remote.update_game_pref(
                        b.get("key", ""),
                        pinned=b.get("pinned") if "pinned" in b else None,
                        hidden=b.get("hidden") if "hidden" in b else None,
                        target=b.get("target") if "target" in b else None,
                        args=b.get("args") if "args" in b else None,
                        cwd=b.get("cwd") if "cwd" in b else None,
                        name=b.get("name") if "name" in b else None,
                        reset_override=bool(b.get("reset_override", False)),
                    )
                    return self._json(r)
                if p == "/api/remote/audio/device":
                    from . import audio
                    return self._json(audio.set_default_device(b.get("id", "")))
                if p == "/api/remote/audio/master":
                    from . import audio
                    m = audio.set_master(
                        volume=b.get("volume") if "volume" in b else None,
                        mute=b.get("mute") if "mute" in b else None,
                    )
                    return self._json({"ok": True, "master": m})
                if p == "/api/remote/audio/app":
                    from . import audio
                    return self._json(audio.set_app(
                        b.get("id", ""),
                        volume=b.get("volume") if "volume" in b else None,
                        mute=b.get("mute") if "mute" in b else None,
                    ))
                if p == "/api/remote/ab":
                    from . import abswitch
                    if abswitch.lock_state() and not b.get("force"):
                        return self._json({"error": "Connector emergency lock is on — clear it on the PC first"}, 409)
                    r = abswitch.apply(int(b.get("slot") or 0), why="from phone remote", reapply=bool(b.get("reapply")))
                    return self._json(r, 200 if r.get("ok") else 500)
                if p == "/api/remote/fpscap":
                    from . import fpscap
                    if b.get("restore"):
                        return self._json({"ok": True, "restored": fpscap.restore(), "limit": fpscap.get_limit()})
                    applied = fpscap.set_limit(int(b.get("fps") or 0), save_backup=True)
                    return self._json({"ok": True, "fps": applied})
                if p == "/api/remote/tool":
                    from . import remote
                    items = _launchers(app)
                    i = int(b.get("i", -1))
                    if not 0 <= i < len(items):
                        return self._json({"error": "Unknown tool"}, 404)
                    exe = _launcher_path(items[i])
                    if not exe:
                        return self._json({"error": f"{items[i].get('name')}: program not found"}, 404)
                    ok, err = remote.launch_target(exe, "", os.path.dirname(exe))
                    if not ok:
                        return self._json({"error": f"Couldn't open {items[i].get('name')}: {err}"}, 500)
                    return self._json({"ok": True, "name": items[i].get("name")})
                if p == "/api/remote/power":
                    from . import remote
                    r = remote.power_action(b.get("action", ""), app.watcher, force=bool(b.get("force", False)))
                    return self._json(r, 200 if r.get("ok") else 409)
                if p == "/api/remote/tv/config":
                    from . import tv
                    saved = tv.save_config(b)
                    return self._json({"ok": True, "tv": tv._public_cfg(saved)})
                if p == "/api/remote/tv/pair":
                    from . import tv
                    return self._json(tv.pair_tv(b.get("ip", "")))
                if p == "/api/remote/tv/power":
                    from . import tv
                    return self._json(tv.power_on() if b.get("on", True) else tv.power_off())
                if p == "/api/remote/tv/hdmi":
                    from . import tv
                    return self._json(tv.switch_hdmi(b.get("port")))
                if p == "/api/remote/tv/key":
                    from . import tv
                    return self._json(tv.send_keys(b.get("keys") or b.get("key")))
                if p == "/api/remote/tv/launch":
                    from . import tv
                    return self._json(tv.prepare_and_launch(app.cfg, b.get("key", ""), app.watcher))
                if p == "/api/remote/tv/wait-launch":
                    from . import tv
                    return self._json(tv.wait_signal_and_launch(
                        app.cfg, b.get("key", ""), app.watcher,
                        hdmi_port=b.get("hdmi_port"), switch_audio=b.get("switch_audio"),
                        power_fix=b.get("power_fix"),
                    ))
                if p == "/api/remote/tv/wake-display":
                    from . import tv
                    tv._nudge_pc_display_awake()
                    return self._json({"ok": True})
                if p == "/api/remote/tv/cancel":
                    from . import tv
                    return self._json(tv.cancel_job())
                return self._json({"error": "Unknown endpoint"}, 404)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                log.debug("client disconnected during POST %s", p)
            except (ValueError, KeyError) as e:
                return self._json({"error": str(e)}, 400)
            except Exception as e:
                log.exception("POST %s failed", p)
                return self._json({"error": str(e)}, 500)

        # -------------------------------------------------------------- files
        def _stream(self, path, name, ctype):
            try:
                size = os.path.getsize(path)
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(size))
                self.send_header("Content-Disposition", f'attachment; filename="{name}"')
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                if self.command != "HEAD":
                    with open(path, "rb") as f:
                        shutil.copyfileobj(f, self.wfile, 1 << 20)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                log.debug("client disconnected during stream %s", name)

        def _file(self, base, rel, cache=False):
            rel = unquote(rel)
            full = os.path.normpath(os.path.join(str(base), rel))
            if not full.startswith(os.path.normpath(str(base)) + os.sep) or not os.path.isfile(full):
                return self._send(404, b"not found", "text/plain")
            with open(full, "rb") as f:
                data = f.read()
            ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype.endswith("javascript") or ctype.endswith("json"):
                ctype += "; charset=utf-8"
            self._send(200, data, ctype, {"Cache-Control": "max-age=86400"} if cache else None)

        def _manifest(self):
            m = {"name": "GameLogger", "short_name": "GameLogger", "start_url": "/#/live", "display": "standalone",
                 "background_color": "#12161b", "theme_color": "#12161b",
                 "icons": [{"src": "/assets/icon-192.png", "sizes": "192x192", "type": "image/png"},
                           {"src": "/assets/icon-512.png", "sizes": "512x512", "type": "image/png"}]}
            self._send(200, json.dumps(m).encode(), "application/manifest+json")

    return H


class Server(ThreadingHTTPServer):
    """On Windows SO_REUSEADDR lets a second server bind a port that's already in use (and steal requests),
    so reuse is only switched on elsewhere."""
    daemon_threads = True
    allow_reuse_address = not winapi.IS_WINDOWS


class ServerHandle:
    def __init__(self, app, host, port):
        self.app, self.port = app, port
        self.httpd = None
        self.lock = threading.Lock()
        self.start(host)

    def start(self, host):
        self.httpd = Server((host, self.port), make_handler(self.app))
        self.httpd.daemon_threads = True
        threading.Thread(target=self.httpd.serve_forever, name="dashboard", daemon=True).start()
        log.info("dashboard on http://%s:%d", host, self.port)

    def restart(self, host):
        with self.lock:
            old = self.httpd
            old.shutdown()
            old.server_close()
            for _ in range(20):
                try:
                    self.start(host)
                    return
                except OSError:
                    time.sleep(0.25)
            log.error("could not restart the dashboard on %s", host)

    def stop(self):
        if getattr(self.app, "stop_event", None):
            self.app.stop_event.set()
        with self.lock:
            if self.httpd:
                self.httpd.shutdown()
                self.httpd.server_close()


def serve(cfg, watcher=None, lan=None):
    """lan=False keeps this server on the PC only, whatever the setting says (the read-only viewer). The setting
    itself is left alone: the viewer edits the same config.json the logger uses."""
    store.init()
    try:
        trash.purge_expired()
    except Exception:
        log.exception("tidying Recently deleted failed")
    mimetypes.add_type("text/javascript", ".js")
    mimetypes.add_type("application/manifest+json", ".webmanifest")
    mimetypes.add_type("image/svg+xml", ".svg")
    app = App(cfg, watcher)
    host = "0.0.0.0" if (cfg.get("allow_lan") if lan is None else lan) else cfg.get("dashboard_host", "127.0.0.1")
    handle = ServerHandle(app, host, int(cfg.get("dashboard_port", 8765)))
    app.handle = handle
    if watcher is None:
        # read-only viewer (GameLogger off): bring sessions analysed by an older version up to date in the background,
        # so fixes show up without switching GameLogger on first. The logger does the same when it starts.
        app.stop_event = threading.Event()

        def refresh():
            time.sleep(2)
            try:
                app.reprocessing = len(processor.needs_reprocess())
                if app.reprocessing:
                    processor.reprocess_outdated(cfg, app.stop_event)
            except Exception:
                log.exception("background re-analysis failed")
            finally:
                app.reprocessing = 0
        threading.Thread(target=refresh, name="reprocess", daemon=True).start()
    return handle
