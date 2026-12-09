"""Settings. config.json in the GameLogger folder overrides these defaults (created on first run).
Most of these can be changed from the dashboard's Settings page instead of editing the file."""
import copy
import json
import math
import os
import shutil
import threading
import time

from . import paths

DEFAULTS = {
    # --- HWiNFO (free version, controlled with its logging hotkey) ---
    "hwinfo_path": "",                       # blank = auto-detect
    "hwinfo_hotkey": "CTRL+ALT+SHIFT+F9",    # must match HWiNFO > Configure Sensors > General > Sensor Logging hotkey
    "hwinfo_launch_if_not_running": True,    # GameLogger opens HWiNFO itself (logs then land in data/hwinfo_live)
    "close_hwinfo_when_off": True,           # turning GameLogger off also closes HWiNFO
    "hwinfo_minimise": True,                 # minimise HWiNFO's sensors window after GameLogger opens it
    "hwinfo_poll_ms": 0,                     # HWiNFO's polling period in ms (300-3000); 0 = leave HWiNFO's own setting
    # the 12V-2x6 connector checks only do anything when HWiNFO shows per-pin currents (a WireView Pro II, or a card
    # that reports its own pins); on other PCs they stay out of the way
    "connector_alerts": True,                # alarm + notification when the 12V-2x6 connector goes over these
    "pin_alert_a": 9.8,                      # any single pin above this many amps
    "conn_temp_alert_c": 67.0,               # any WireView temperature above this
    "pin_balance_alert_pct": 15.0,           # any pin averaging this % above or below the average pin (0 = off) ...
    "pin_balance_alert_s": 60,               # ... for this many seconds, while the card draws over ~215 W
    "conn_emergency": False,                 # off until you pick your own profile: a pin over the limit below...
    "conn_emergency_a": 10.0,                # ... (amps) on every HWiNFO reading for ...
    "conn_emergency_s": 10,                  # ... this many seconds switches Afterburner to ...
    "conn_emergency_slot": None,             # ... this saved profile of yours (none until you choose one)
    "scskiller_notify": True,                # a notification when a game you start needs its shaders rebuilt in SCSKiller
    "modwatch_notify": True,                 # a notification when a watched game's mod files or version changed
    "min_perf_s": 180,                       # sessions with less gameplay than this aren't used for typical/best numbers
    "whea_alerts": True,                     # alarm the moment Windows logs a WHEA hardware error (HWiNFO's counter)
    "dpc_sampling": True,                    # driver (DPC/interrupt) time per CPU core while you play: tiny cost
    "hdr_sampling": False,                   # off by default: keeping Windows DXGI FP16 capture open costs ~3-4% GPU FPS at 4K HDR
    "hdr_targets": {},                       # per-display peak brightness targets in nits (PnP ID or name), Settings
    "hdr_target_default": 0,                 # peak target (nits) for any other HDR display; 0 = what Windows reports for it
    "custom_alerts": [],                     # your own limits on any HWiNFO sensor (Settings, Alerts)
    "hwinfo_extra_log_dirs": [],
    "hwinfo_rotate_idle_minutes": 60,        # while no game runs, start a fresh log this often so files stay small

    # --- PresentMon ---
    "use_presentmon": True,
    "presentmon_path": "",                   # blank = newest PresentMon*.exe in tools/

    # --- Game detection ---
    "poll_interval_s": 3,
    "start_debounce_s": 8,
    "end_grace_s": 12,
    "min_session_minutes": 2,
    "extra_game_dirs": [],
    # Remote's "Scan games" (games outside the stores): the folders whose sub-folders it looks through, as well as
    # extra_game_dirs. Empty = automatic: each drive's Games folder and the top of every drive except Windows' own.
    "scan_roots": [],
    "scan_skip": [],                         # folder names it passes over (Windows' own folders are always skipped)
    "include_exes": {},
    "exclude_exe_patterns": [
        "*crash*", "*report*", "unins*", "*setup*", "*redist*", "vc_redist*", "dxsetup*", "dotnet*",
        "*launcher*", "*updater*", "*installer*", "*helper*", "*cef*", "*webview*", "*overlay*",
        "easyanticheat*", "eac*", "start_protected_game.exe", "battleye*", "beservice*", "*_be.exe",
        "*service*", "*touchup*", "*config*", "*settings*", "*prereq*", "*uninstall*", "*bugsplat*",
        "werfault.exe", "*sentry*", "*diagnostic*", "*benchmarktool*", "*vrserver*", "*vrmonitor*",
        "*vrcompositor*", "*vrdashboard*", "*vrwebhelper*", "*vrstartup*",
        "riotclient*", "leagueclient*", "battle.net*", "*socialclub*", "rockstarservice*", "eadesktop*", "ealauncher*",
        "eabackgroundservice*", "origin.exe", "originwebhelper*", "galaxyclient*", "upc.exe", "uplaywebcore*",
        "epicgameslauncher*", "steamwebhelper.exe", "*crashpad*", "*crashhandler*", "unitycrashhandler*",
    ],
    "exclude_game_names": [
        "Steamworks Common Redistributables", "SteamVR", "Proton*", "Steam Linux Runtime*",
        "Wallpaper Engine*", "Lossless Scaling*", "OBS Studio*", "Soundpad*", "Voicemeeter*", "Bongo Cat*",
        "Desktop Mate*", "VTube Studio*", "Steam Link*", "Spacewar", "Rainmeter*", "fpsVR*", "OpenVR*",
    ],

    # --- Benchmark runs ---
    "benchmark_hotkey": "CTRL+ALT+SHIFT+B",  # press in-game to start/stop a marked run (beeps to confirm)
    "benchmark_beeps": True,

    # --- HDR & SDR Screenshots ---
    "screenshot_hotkey": "CTRL+ALT+SHIFT+S", # press in-game to snap a screenshot (HDR or SDR)
    "compare_hotkey": "CTRL+ALT+SHIFT+C",    # press once for Before, change a setting, press again for After
    "screenshot_beeps": True,                # short shutter chime to confirm capture
    "screenshot_tone_map": "hable",          # hdrfix tone-map for SDR sharing: hable, aces, uncharted2, reinhard, reinhard-rgb, linear
    "screenshot_exposure": 0.0,              # hdrfix exposure offset in stops (-4.0 to +4.0)
    "screenshot_color_map": "clip",          # hdrfix gamut mapping: clip, desaturate, darken
    "screenshot_keep_hdr": True,             # keep HDR master (.jxr + browser HDR PNG) alongside the SDR copy
    "hdrfix_path": "",                       # blank = tools/hdrfix.exe

    # --- Power and running cost (whole PC, from the wall). Setup asks nothing: these defaults, Settings changes them. ---
    "currency": "GBP",                       # GBP, EUR, USD... Every amount is kept in hundredths (pence, cents)
    "electricity_p_per_kwh": 26.3,           # price per kWh in pence or cents (UK price cap, Oct-Dec 2026)
    "psu_watts": 750,                        # the power supply's rating (750 W is a typical gaming PSU)
    "psu_grade": "gold",                     # bronze / gold / platinum / titanium (efficiency curve at 230 V)
    "pc_case_fans": 4,                       # case and radiator fans
    "pc_fan_w": 2.0,                         # one fan at full speed (2,000 RPM); scaled by the speed HWiNFO reports
    "pc_pump_w": 0.0,                        # liquid cooler (AIO) pump; 0 with an air cooler
    "pc_board_w": 15.0,                      # motherboard and chipset
    "pc_other_w": 8.0,                       # keyboard, mouse, headset, USB devices and RGB lighting
    "pc_ram_sticks": 0,                      # 0 = count them from HWiNFO (DDR5 reports each stick) or assume 2
    "power_set_by_user": False,              # True once any of the above is set in Settings (Setup asks nothing)

    # --- Analysis ---
    "trim_start_s": 90,                      # the first and last seconds of a session (menus, loading, quitting)
    "trim_end_s": 90,                        # are left out of its numbers; charts still show them, shaded
    "gameplay_only": True,                   # also leave out alt-tabbed time, locked-fps cutscenes and menus mid-session
    "stutter_factor": 2.0,
    "stutter_min_ms": 4.0,
    "on_pace_tolerance": 0.20,
    "gpu_load_threshold": 70,
    "detect_afterburner_profile": True,      # tag sessions with the MSI Afterburner profile that's applied (abprofile.py)
    "afterburner_check_s": 30,
    "auto_correct_profile": True,            # re-tag a session when its clocks/voltages clearly match another profile

    # --- Dashboard / app ---
    "dashboard_host": "127.0.0.1",
    "dashboard_port": 8765,
    "panel_port": 8766,
    "allow_lan": False,                      # let other devices (your phone) open the dashboard
    "allow_lan_remote": False,               # let phone launch games, adjust audio/volume, GPU profile, and PC power
    "dashboard_window": "app",               # "app" = its own window (Chrome/Edge app mode), "browser" = normal tab
    "app_browser": "auto",                   # auto / chrome / edge
    "notify_on_session": True,
    "fetch_art": True,                       # download game artwork from Steam for the dashboard
    "keep_raw_logs": True,
    "presentmon_csv_days": 14,               # PresentMon's own full CSV (for Ask Claude); 0 = don't keep it
    "raw_retention_days": 120,               # per-frame data older than this is removed (summaries stay forever)
    "graph_layout": {},                      # session graphs: order, hidden ones, and your own HWiNFO sensor graphs

    # --- Per-game FPS cap defaults (RivaTuner; off per game until enabled on the Game page) ---
    "fps_cap_tv": 0,                         # cap when the game is on a TV; 0 = a little under its refresh rate
    "fps_cap_monitor": 0,                    # cap when the game is on a monitor; 0 = a little under its refresh rate
    "fps_cap_tv_pnps": [],                   # display PnP IDs to treat as a TV (TVs are also recognised by name)

    # --- Lightweight backups ---
    "auto_backups": True,                    # one lightweight daily snapshot (config, DB, Afterburner, game settings)
    "backup_latest_saves": True,             # keep 1 rolling latest-save copy per game, replaced at most once a day

    # --- In-Game Overlay (zero-injection click-through HUD) ---
    "overlay_enabled": False,                # show GameLogger's HUD over games (toggle anytime with overlay_hotkey)
    "overlay_always_show": False,            # preview the overlay on Desktop even when no game is running
    "overlay_mode": "hud",                   # bar | hud | full
    "overlay_theme": "obsidian",             # obsidian | stealth | emerald | amber
    "overlay_position": "top-left",          # top-left | top-right | top-center | bottom-right | bottom-left
    "overlay_scale": "auto",                 # legacy fallback; TV/Monitor sliders below take priority
    "overlay_scale_tv": 2.0,                 # HUD size multiplier on a TV across the room, 0.75–3.5
    "overlay_scale_monitor": 1.0,            # HUD size multiplier on a desk monitor, 0.75–3.5
    "overlay_opacity": 0.84,                 # card opacity (0.35–1.0)
    "overlay_brightness": 0.88,              # OLED-friendly text dimming (0.45–1.0)
    "overlay_hotkey": "CTRL+ALT+SHIFT+O",    # show/hide overlay in-game (safe on all keyboards, won't hijack Num Lock)
    "overlay_mode_hotkey": "CTRL+ALT+SHIFT+M", # cycle Bar -> HUD -> Full -> Hidden in-game
    "overlay_show_graph": True,
    "overlay_show_pins": True,
    "overlay_show_cpu": True,
    "overlay_show_hdr": True,
    "overlay_show_power": True,

    # --- Side-panel shortcuts (bottom of the dashboard's left panel; open from the PC only) ---
    "launchers": [],                         # extra shortcuts [{"name": ..., "path": ...}]; found helper apps are added by themselves

    # --- What the app shows. Parts that need a program or device this PC doesn't have stay hidden (features.py);
    # Settings, This PC can show or hide any of them anyway: {"afterburner": true, "tv": false, ...}
    "features": {},
}

PSU_GRADES = ("bronze", "gold", "platinum", "titanium")


def clean_hdr_targets(v):
    """Per-display HDR peak brightness targets in nits: {pnp_or_name: nits}."""
    if not isinstance(v, dict):
        raise ValueError("hdr_targets must be an object")
    out = {}
    for k, val in list(v.items())[:24]:
        key = str(k).strip().upper()[:40]
        if not key:
            continue
        out[key] = int(round(_num(val, 100, 10000, f"HDR target for {key}")))
    return out


def clean_features(v):
    """Settings, This PC: parts of the app shown or hidden whatever this PC has -> {name: True/False}.
    Anything not listed is decided by what GameLogger finds on the PC (features.py)."""
    if not isinstance(v, dict):
        raise ValueError("features must be an object")
    from . import features
    out = {}
    for k, val in v.items():
        k = str(k).strip()
        if k not in features.FEATURES:
            continue
        if isinstance(val, str):
            val = val.strip().lower()
            if val in ("1", "true", "yes", "on", "show"):
                val = True
            elif val in ("0", "false", "no", "off", "hide"):
                val = False
            else:               # "", "auto" or anything else: leave it to what's found on the PC
                continue
        if val is None:
            continue
        out[k] = bool(val)
    return out


def clean_launchers(v):
    """Side-panel shortcuts: a list of {name, path}, max 12."""
    if not isinstance(v, list):
        raise ValueError("launchers must be a list")
    out = []
    for x in v[:12]:
        if isinstance(x, dict) and str(x.get("name", "")).strip():
            out.append({"name": str(x["name"]).strip()[:40], "path": str(x.get("path", "")).strip()})
    return out


def _num(v, lo, hi, name):
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number")
    if not (lo <= x <= hi):
        raise ValueError(f"{name} must be between {lo:g} and {hi:g}")
    return x


def _sensor_ref(x):
    return {"name": str(x.get("name", ""))[:160], "group": str(x.get("group", ""))[:200], "occ": int(x.get("occ", 0) or 0)}


def clean_alerts(v):
    """Your own sensor alerts: [{id, name, group, occ, unit, op ('>' or '<'), value, for_s, on}]"""
    if not isinstance(v, list):
        raise ValueError("custom_alerts must be a list")
    out = []
    for i, r in enumerate(v[:40]):
        if not isinstance(r, dict) or not r.get("name"):
            raise ValueError("each alert needs a sensor")
        op = r.get("op", ">")
        if op not in (">", "<"):
            raise ValueError("an alert is either above or below a value")
        out.append({"id": str(r.get("id") or f"a{i}")[:24], **_sensor_ref(r), "unit": str(r.get("unit", ""))[:12],
                    "op": op, "value": _num(r.get("value"), -1e6, 1e7, "the limit"),
                    "for_s": int(_num(r.get("for_s", 0) or 0, 0, 3600, "how long")), "on": bool(r.get("on", True))})
    return out


def clean_layout(v):
    """Graph layout: {"order": [lane ids], "hidden": [lane ids], "custom": [{id, title, unit, sensors: [...]}]}"""
    if not isinstance(v, dict):
        raise ValueError("graph_layout must be an object")
    ids = lambda xs: [str(x)[:40] for x in (xs or [])][:80]        # noqa: E731
    custom = []
    for i, c in enumerate((v.get("custom") or [])[:30]):
        if not isinstance(c, dict):
            continue
        sens = [_sensor_ref(x) for x in (c.get("sensors") or [])[:8] if isinstance(x, dict) and x.get("name")]
        if sens:
            custom.append({"id": str(c.get("id") or f"c{i}")[:40], "title": str(c.get("title") or sens[0]["name"])[:80],
                           "unit": str(c.get("unit", ""))[:12], "sensors": sens})
    return {"order": ids(v.get("order")), "hidden": ids(v.get("hidden")), "custom": custom}

# the 2.5 edition's feature switches -> the parts of the app they hid (features.py keys)
_OFF_TO_PART = {"connector": "pins", "ab_tagging": "afterburner", "ab_switching": "afterburner", "fps_cap": "rtss",
                "nv_profile": "nvidia", "dlss_update": "rhi", "scskiller": "scskiller", "find_limit": "clocksweep",
                "ask_claude": "claude"}


def _features_from_off(off, features):
    """A part is hidden only when every 2.5 switch that covered it was off; choices already made in This PC win."""
    out = dict(features) if isinstance(features, dict) else {}
    off = set(off) if isinstance(off, (list, tuple, set)) else set()
    for part in set(_OFF_TO_PART.values()):
        ids = [i for i, p in _OFF_TO_PART.items() if p == part]
        if part not in out and all(i in off for i in ids):
            out[part] = False
    return out


_lock = threading.Lock()


def load():
    cfg = copy.deepcopy(DEFAULTS)
    if paths.CONFIG_PATH.exists():
        try:
            user = json.loads(paths.CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(user, dict):
                cfg.update({k: v for k, v in user.items() if not k.startswith("_")})
                if "power_set_by_user" not in user:     # an older edition's setup asked these questions
                    cfg["power_set_by_user"] = "electricity_p_per_kwh" in user
                if "features_off" in cfg:               # 2.5 switched parts off by its own names: now Settings, This PC
                    cfg["features"] = _features_from_off(cfg.pop("features_off"), cfg.get("features"))
        except Exception as e:  # a broken config shouldn't stop logging
            print(f"[config] could not read config.json ({e}); using defaults")
            _keep_broken()
    else:
        save(cfg)
    return cfg


def _keep_broken():
    """Keep a copy of an unreadable config.json (a hand edit gone wrong): the next save from the dashboard writes
    the defaults over it, and your launchers, alerts and other settings would be gone for good."""
    try:
        st = paths.CONFIG_PATH.stat()
        dst = paths.CONFIG_PATH.with_name(time.strftime("config.broken-%Y%m%d-%H%M%S.json", time.localtime(st.st_mtime)))
        if not dst.exists():
            shutil.copy2(paths.CONFIG_PATH, dst)
            print(f"[config] kept a copy of the unreadable file as {dst.name}")
    except OSError:
        pass


def save(cfg):
    out = {"_help": "GameLogger settings. Easiest to change from the dashboard's Settings page."}
    out.update({k: v for k, v in cfg.items() if not k.startswith("_")})
    with _lock:
        paths.DATA.mkdir(parents=True, exist_ok=True)
        tmp = paths.CONFIG_PATH.with_name(f"config.{os.getpid()}.tmp")    # per process: the panel saves too
        tmp.write_text(json.dumps(out, indent=2), encoding="utf-8")
        try:
            for i in range(40):
                try:
                    tmp.replace(paths.CONFIG_PATH)
                    break
                except PermissionError:      # another reader (tray, panel) has config.json open for a moment
                    if i == 39:
                        raise
                    time.sleep(0.05)
        except OSError:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise


def update(cfg, changes):
    """Apply validated changes to the live cfg dict (shared by all threads) and persist."""
    staged = {}
    for k, v in changes.items():
        if k not in DEFAULTS:
            raise ValueError(f"unknown setting {k}")
        d = DEFAULTS[k]
        if k == "custom_alerts":
            staged[k] = clean_alerts(v)
            continue
        if k == "graph_layout":
            staged[k] = clean_layout(v)
            continue
        if k == "launchers":
            staged[k] = clean_launchers(v)
            continue
        if k == "hdr_targets":
            staged[k] = clean_hdr_targets(v)
            continue
        if k == "features":
            staged[k] = clean_features(v)
            continue
        if k == "psu_grade":
            v = str(v).strip().lower()
            if v not in PSU_GRADES:
                raise ValueError("PSU rating must be bronze, gold, platinum or titanium")
        if k == "currency":
            v = str(v).strip().upper()
            if not (len(v) == 3 and v.isalpha()):
                raise ValueError("Currency must be a three-letter code such as GBP, EUR or USD")
            staged[k] = v
            continue
        if k == "screenshot_tone_map":
            v = str(v).strip().lower()
            if v not in ("hable", "aces", "uncharted2", "reinhard", "reinhard-rgb", "linear"):
                raise ValueError("Tone-map must be hable, aces, uncharted2, reinhard, reinhard-rgb or linear")
            staged[k] = v
            continue
        if k == "screenshot_color_map":
            v = str(v).strip().lower()
            if v not in ("clip", "desaturate", "darken"):
                raise ValueError("Colour map must be clip, desaturate or darken")
            staged[k] = v
            continue
        if k == "screenshot_exposure":
            staged[k] = round(_num(v, -4.0, 4.0, "Screenshot exposure"), 2)
            continue
        if isinstance(d, bool):         # "true"/"false" from setup's command line count as words, not as text
            v = v.strip().lower() in ("1", "true", "yes", "on") if isinstance(v, str) else bool(v)
        elif isinstance(d, int) and not isinstance(d, bool):
            x = float(v)
            if not math.isfinite(x):
                raise ValueError(f"{k} must be finite")
            v = int(x)
        elif isinstance(d, float):
            v = float(v)
            if not math.isfinite(v) or v < 0:
                raise ValueError(f"{k} must be a non-negative finite number")
        elif isinstance(d, list):
            if not isinstance(v, list):
                raise ValueError(f"{k} must be a list")
            v = [str(x) for x in v]
        elif isinstance(d, dict):
            if not isinstance(v, dict):
                raise ValueError(f"{k} must be an object")
        elif isinstance(d, str):
            v = str(v)
        if k == "conn_emergency_slot":          # default is None (no profile chosen); None clears the choice
            v = None if v in (None, "", 0, "0") else int(float(v))
            if v is not None and v not in (1, 2, 3, 4, 5):
                raise ValueError("The emergency profile must be Afterburner Profile 1 to 5")
        if k == "conn_emergency_a" and not 5.0 <= v <= 20.0:
            raise ValueError("The emergency pin current must be between 5 and 20 A")
        if k == "conn_emergency_s" and not 2 <= v <= 120:
            raise ValueError("The emergency time must be between 2 and 120 seconds")
        if k == "overlay_mode":
            v = str(v).strip().lower()
            if v not in ("bar", "hud", "full"):
                raise ValueError("Overlay mode must be bar, hud or full")
            staged[k] = v
            continue
        if k == "overlay_theme":
            v = str(v).strip().lower()
            if v not in ("obsidian", "stealth", "emerald", "amber"):
                raise ValueError("Overlay theme must be obsidian, stealth, emerald or amber")
            staged[k] = v
            continue
        if k == "overlay_position":
            v = str(v).strip().lower()
            if v not in ("top-right", "top-left", "top-center", "bottom-right", "bottom-left"):
                raise ValueError("Invalid overlay position")
            staged[k] = v
            continue
        if k == "overlay_scale":
            v = str(v).strip().lower()
            if v not in ("auto", "small", "normal", "large", "tv", "xlarge"):
                raise ValueError("Overlay scale must be auto, small, normal, large, tv or xlarge")
            staged[k] = v
            continue
        if k in ("overlay_scale_tv", "overlay_scale_monitor"):
            staged[k] = round(_num(v, 0.75, 3.5, "Overlay size"), 2)
            continue
        if k == "overlay_opacity":
            staged[k] = round(_num(v, 0.35, 1.0, "Overlay opacity"), 2)
            continue
        if k == "overlay_brightness":
            staged[k] = round(_num(v, 0.45, 1.0, "Overlay brightness"), 2)
            continue
        if k in ("fps_cap_tv", "fps_cap_monitor"):
            x = int(round(_num(v, 0, 360, "FPS cap")))
            if 0 < x < 30:
                raise ValueError("FPS cap must be 0 (a little under the display's refresh rate) or between 30 and 360")
            staged[k] = x
            continue
        if k == "pc_ram_sticks":
            staged[k] = int(round(_num(v, 0, 16, "RAM sticks")))
            continue
        if k == "hdr_target_default":
            x = int(round(_num(v, 0, 10000, "HDR peak target")))
            if 0 < x < 100:
                raise ValueError("The HDR peak target must be 0 (what Windows reports) or between 100 and 10000 nits")
            staged[k] = x
            continue
        if k in ("hwinfo_hotkey", "benchmark_hotkey", "screenshot_hotkey", "compare_hotkey", "overlay_hotkey", "overlay_mode_hotkey"):
            from . import winapi
            v = v.replace(" ", "").upper()
            if v or k == "hwinfo_hotkey":       # an empty hotkey switches it off
                winapi.check_hotkey(v)
        staged[k] = v
    # the home page's optional "Power and running cost" item goes once any of these is set by hand
    if "power_set_by_user" not in changes and any(k in POWER_KEYS for k in changes):
        staged["power_set_by_user"] = True
    with _lock:
        cfg.update(staged)
    save(cfg)
    return cfg


POWER_KEYS = ("currency", "electricity_p_per_kwh", "psu_watts", "psu_grade", "pc_case_fans", "pc_fan_w", "pc_pump_w",
              "pc_board_w", "pc_other_w", "pc_ram_sticks")
