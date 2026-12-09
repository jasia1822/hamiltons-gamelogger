"""What this PC has, so the dashboard only shows the parts that apply here.

One look at the PC, two views of it:
  get() / on() / detail()   which parts of the app are shown: the dashboard's feat(), Settings, This PC
  compute() / state()       each feature as ready / install / hidden / off, with the button that sets it up:
                            the home page's Finish setting up list, This PC's buttons, Clock sweep, the help file
Nothing assumes a fixed path: apps.py finds the helper apps wherever they're installed, and hwlimits.py names the
graphics card. NVIDIA-only parts stay hidden on an AMD card (the AMD edition). Everything here reads files and the
registry; no program is started and nothing is written. The answer is kept for a couple of minutes. Settings,
This PC can show or hide any part anyway (config.json 'features'), which wins over what was found.

  afterburner  MSI Afterburner, on an NVIDIA card           per-game profiles, the tray's profile menu
  ab_curves    ...and this card's own Afterburner file      Overclock lab's Curve history, profile auto-tagging
  rtss         RivaTuner Statistics Server is installed     per-game FPS caps
  nvidia       an NVIDIA graphics card                      NVIDIA driver profile reading
  rhi          RHI and its DLSS list, on an RTX card        the game page's DLSS files card
  scskiller    SCSKiller, on an NVIDIA card                 the game page's shader cache card and its notifications
  pins         HWiNFO shows the 12V-2x6 pins' currents      connector cards, alerts, the overlay's pin bar, Health chart
  clocksweep   an NVIDIA card (the engine ships inside)     Clock sweep and Stability tests
  claude       the Claude app is installed                  Ask Claude buttons (Save a help file otherwise)
  tv           a Samsung TV has been set up here            TV controls in the side panel
  phone_app    phone\\GameLogger.apk is there              the Android app on the phone page (Settings, Phone app)
  hdrfix       hdrfix.exe is in tools                       SDR copies of HDR screenshots
"""
import glob
import json
import logging
import os
import re
import threading
import time

from . import apps, hwlimits, paths

log = logging.getLogger("gamelogger.features")

FEATURES = {
    "afterburner": "MSI Afterburner",
    "ab_curves": "Afterburner curve history",
    "rtss": "RivaTuner FPS caps",
    "nvidia": "NVIDIA graphics card",
    "rhi": "DLSS updates (RHI)",
    "scskiller": "SCSKiller shader caches",
    "pins": "12V-2x6 connector (per-pin currents)",
    "clocksweep": "Clock sweep and stability tests",
    "claude": "Ask Claude (the Claude app)",
    "tv": "Samsung TV control",
    "phone_app": "GameLogger app for Android",
    "hdrfix": "SDR copies of HDR screenshots",
}
# the feature (compute()) whose Install / Open button and reason go with each part of the app (This PC)
PART_FEATURE = {"afterburner": "ab_switching", "ab_curves": "ab_tagging", "rtss": "fps_cap", "nvidia": "nv_profile",
                "rhi": "dlss_update", "scskiller": "scskiller", "pins": "connector",
                "clocksweep": "find_limit", "claude": "ask_claude"}
FEATURE_PART = {"ab_switching": "afterburner", "ab_tagging": "afterburner", "fps_cap": "rtss", "nv_profile": "nvidia",
                "dlss_update": "rhi", "scskiller": "scskiller", "connector": "pins",
                "conn_fallback": "pins", "find_limit": "clocksweep", "score_sweep": "clocksweep", "xbar_sys": "clocksweep",
                "ask_claude": "claude"}
MAX_AGE_S = 120
THREEDMARK_STEAM = "steam://install/223850"
AB_PAGE = "https://www.msi.com/Landing/afterburner/graphics-cards"
PIN_RE = re.compile(r"(?i)\bpin\s*#?\s*\d+\b.*\[A\]")
NOT_PIN_RE = re.compile(r"(?i)total|avg|average|sum|imbalance")
_lock = threading.Lock()
_cache = {"t": 0.0, "scan": None}
_pins_live = {"seen": False}


# ---------------------------------------------------------------- the PC itself
def _uninstall_dir(key_name):
    """An installed program's folder from its Windows uninstall entry (both registry views), or None."""
    try:
        import winreg
    except ImportError:
        return None
    for view in (r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
                 r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, view + "\\" + key_name) as k:
                for name in ("InstallLocation", "UninstallString", "DisplayIcon"):
                    try:
                        v = str(winreg.QueryValueEx(k, name)[0] or "").strip().strip('"')
                    except OSError:
                        continue
                    v = v.split('",')[0].split(".exe,")[0].strip('"')
                    d = v if name == "InstallLocation" else os.path.dirname(v)
                    if d and os.path.isdir(d):
                        return d
        except OSError:
            continue
    return None


def afterburner_dir():
    """MSI Afterburner's folder, wherever it was installed, or None if it isn't."""
    return apps.afterburner_dir()


def cpu_name():
    """'AMD Ryzen 7 9800X3D 8-Core Processor' from the registry, or ''."""
    return re.sub(r"\s+", " ", hwlimits.cpu_name() or "").strip()


def ram_installed_gb():
    """The memory fitted (32 GB), not what Windows has left to use after the graphics share (31.2 GB)."""
    try:
        import ctypes
        kb = ctypes.c_ulonglong(0)
        if ctypes.windll.kernel32.GetPhysicallyInstalledSystemMemory(ctypes.byref(kb)) and kb.value:
            return int(round(kb.value / 1024 ** 2))
    except Exception:
        pass
    try:
        import psutil
        return int(round(psutil.virtual_memory().total / 1024 ** 3))
    except Exception:
        return None


def cpu_short(name):
    """'AMD Ryzen 7 9800X3D 8-Core Processor' -> 'Ryzen 7 9800X3D'; '12th Gen Intel(R) Core(TM) i7-12700K' -> 'Core i7-12700K'."""
    s = re.sub(r"\((?:R|TM|tm|r)\)|®|™", "", str(name or ""))
    s = re.sub(r"(?i)\b\d+(?:th|st|nd|rd) Gen\b|\bProcessor\b|\bCPU\b|@.*$|\b\d+-Core\b|\bwith Radeon.*$", "", s)
    s = re.sub(r"(?i)^\s*(AMD|Intel)\s+", "", s)
    return re.sub(r"\s+", " ", s).strip()


def gpu_short(name):
    """'NVIDIA GeForce RTX 5090' -> 'RTX 5090'; 'AMD Radeon RX 7800 XT' -> 'RX 7800 XT'; 'Intel(R) Arc(TM) B580' -> 'Arc B580'."""
    s = re.sub(r"\((?:R|TM)\)|®|™", "", str(name or ""))
    s = re.sub(r"(?i)^\s*(NVIDIA|AMD|ATI|Intel)\s+", "", s)
    s = re.sub(r"(?i)^(GeForce|Radeon)\s+(?=(RTX|GTX|RX|Pro)\b)", "", s)
    s = re.sub(r"(?i)\s+Graphics$", "", s)
    return re.sub(r"\s+", " ", s).strip()


# ---------------------------------------------------------------- connector pins
def _newest_hwinfo_log(cfg):
    dirs = [str(paths.HWINFO_LIVE)] + list((cfg or {}).get("hwinfo_extra_log_dirs") or [])
    files = []
    for d in dirs:
        files += glob.glob(os.path.join(d, "*.CSV")) + glob.glob(os.path.join(d, "*.csv"))
    return max(files, key=os.path.getmtime) if files else None


def has_pins(cfg=None):
    """True when HWiNFO shows per-pin 12V current (WireView, cards that report their pins), False when it doesn't,
    None before HWiNFO has logged anything."""
    p = _newest_hwinfo_log(cfg)
    if not p:
        return None
    try:
        with open(p, "rb") as f:
            head = f.read(200_000).split(b"\n", 1)[0]
        text = head.decode("utf-8", errors="replace")
    except OSError:
        return None
    cols = [c.strip().strip('"') for c in text.split(",")]
    return any(PIN_RE.search(c) and not NOT_PIN_RE.search(c) for c in cols)


def _pins_in_sessions():
    """Any of the newest sessions measured the connector's pins (summary.sensors.conn_pins)."""
    try:
        from . import store
        for s in reversed(store.list_sessions()[-40:]):
            se = (s.get("summary") or {}).get("sensors") or {}
            if se.get("conn_pins") or ((se.get("metrics") or {}).get("conn_pin_max") or {}).get("max") is not None:
                return True
    except Exception:
        log.debug("couldn't read sessions for pins", exc_info=True)
    return False


def note_live_pins(found):
    """The sensor guard saw per-pin currents in HWiNFO's live log (no session needed)."""
    if found and not _pins_live["seen"]:
        _pins_live["seen"] = True
        forget()


# ---------------------------------------------------------------- helper apps
def claude_app():
    """The Claude desktop app is installed (it registers claude:// links)."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "claude"):
            return True
    except Exception:
        return False


def _rhi():
    for e in apps.uninstall_entries(r"^RHI\b"):
        d = apps._dir_of(e.get("location") or e.get("icon") or e.get("uninstall"))
        if d and os.path.isfile(os.path.join(d, "RHI.exe")):
            return os.path.join(d, "RHI.exe")
    p = os.path.join(apps.PF, "RHI", "RHI.exe")
    return p if os.path.isfile(p) else None


def _rhi_ready():
    """'' when RHI's DLSS list is there and in a format Update DLSS understands, otherwise why not.
    An unknown format pauses Update DLSS instead of guessing (a newer RHI may have changed it)."""
    if not os.path.isfile(os.path.join(apps.LOCAL, "RHI", "dlss_manifest.json")):
        return "Open RHI once so it can fetch its DLSS list"
    try:
        from . import dlssupdate
        man = dlssupdate._manifest()
        if man and any(dlssupdate.latest(k, man)[0] for k in dlssupdate.BY_KIND):
            return ""
    except Exception:
        pass
    return ("RHI's DLSS list isn't in a format this GameLogger knows, so Update DLSS is paused to be safe. "
            "Opening RHI may refresh it")


def _scskiller():
    p = os.path.join(apps.LOCAL, "SCSKiller.App", "current", "SCSKiller.exe")
    return p if os.path.isfile(p) else None


def _scskiller_ready():
    """'' when SCSKiller's games list is there and laid out as GameLogger expects, otherwise why not."""
    p = os.path.join(apps.LOCAL, "SCSKiller", "games.json")
    if not os.path.isfile(p):
        return "Open SCSKiller once so it scans your games"
    try:
        with open(p, encoding="utf-8-sig") as f:
            data = json.load(f)
    except Exception:
        return ""                       # caught mid-write: the shader card keeps its last good copy
    games = data.get("Games") if isinstance(data, dict) else None
    if isinstance(games, list) and all(isinstance(g, dict) and isinstance(g.get("Game"), dict) for g in games[:5]):
        return ""
    return ("SCSKiller's games list isn't in a format this GameLogger knows, so the shader card is paused to be safe. "
            "Opening SCSKiller may refresh it")


# ---------------------------------------------------------------- one look at the PC
def _scan(cfg):
    from . import clocksweep, context, fpscap, screenshots
    reg = {}
    try:
        reg = context.gpu_registry()            # the registry, no program started
    except Exception:
        log.debug("graphics card lookup failed", exc_info=True)
    g = hwlimits.gpu_info(reg.get("gpu_name") or None)      # nvidia-smi only if the registry couldn't name it
    smi = os.path.isfile(os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "System32", "nvidia-smi.exe"))
    nvidia = g.get("vendor") == "nvidia" or bool(g.get("series")) or (not g.get("vendor") and smi)
    rtx = bool(g.get("rtx"))
    ab = apps.afterburner_exe(cfg) if nvidia else None
    rtss = apps.rtss_dir()
    if not rtss:
        try:
            rtss = fpscap._dll_path()
        except Exception:
            rtss = None
    pins = has_pins(cfg)                        # True / False / None (HWiNFO hasn't logged anything yet)
    if not pins and (_pins_live["seen"] or _pins_in_sessions()):
        pins = True
    rhi = _rhi() if rtx else None
    scs = _scskiller() if nvidia else None
    s = {
        "g": g, "reg": reg, "nvidia": nvidia, "rtx": rtx,
        "ab": ab, "ab_running": bool(apps._running_exe("MSIAfterburner.exe")) if ab else False,
        "ab_cfg": bool(ab and apps.afterburner_profile_cfg(cfg)),
        "rtss": bool(rtss), "pins": pins,
        "tdm": (apps.threedmark() or {}) if nvidia else {},
        "rhi": rhi, "rhi_why": (_rhi_ready() if rhi else "Needs RHI"),
        "scs": scs, "scs_why": (_scskiller_ready() if scs else "Needs SCSKiller"),
        "mv": apps.mvolt_exe(cfg) if g.get("series") == 50 else None,
        "claude": claude_app(),
        "engine": (clocksweep.DIR / "sweep.py").is_file(),
    }
    try:            # a TV was paired, or its settings were saved here (the phone's IR blaster needs no address)
        from . import store, tv
        s["tv"] = bool(str(tv.load_config().get("ip") or "").strip() or store.get_setting(tv.SETTING_KEY, ""))
    except Exception:
        s["tv"] = False
    s["phone_app"] = (paths.ROOT / "phone" / "GameLogger.apk").is_file()
    try:
        s["hdrfix"] = bool(screenshots.find_hdrfix(cfg))
    except Exception:
        s["hdrfix"] = False
    name = reg.get("gpu_name") or g.get("name") or None
    make = reg.get("gpu_make") or g.get("vendor") or ("nvidia" if smi else None)
    cn = cpu_name()
    s["info"] = {"gpu_name": name, "gpu_short": gpu_short(name), "gpu_make": make, "vram_mb": reg.get("vram_total_mb"),
                 "gpu_series": g.get("series"), "gpu_memory": g.get("memory"),
                 "cpu_name": cn or None, "cpu_short": cpu_short(cn) or None, "ram_gb": ram_installed_gb(),
                 "afterburner_dir": os.path.dirname(ab) if ab else None}
    return s


def _found(s):
    """What was found, for each part of the app (before Settings, This PC)."""
    return {
        "afterburner": bool(s["ab"]),
        "ab_curves": bool(s["ab"] and s["ab_cfg"]),
        "rtss": s["rtss"],
        "nvidia": s["nvidia"],
        "rhi": bool(s["rtx"] and s["rhi"] and not s["rhi_why"]),
        "scskiller": bool(s["nvidia"] and s["scs"] and not s["scs_why"]),
        "pins": bool(s["pins"]),
        "clocksweep": bool(s["nvidia"] and s["engine"]),
        "claude": s["claude"],
        "tv": s["tv"],
        "phone_app": s["phone_app"],
        "hdrfix": s["hdrfix"],
    }


def _f(fid, name, state, why="", action=None, area=None):
    return {"id": fid, "name": name, "state": state, "why": why, "action": action, "area": area}


def _states(s):
    """Each feature as ready / install / hidden, with the button that sets it up (before Settings, This PC)."""
    g, nvidia, rtx, ab, pins, tdm = s["g"], s["nvidia"], s["rtx"], s["ab"], s["pins"], s["tdm"]
    # Afterburner's profile files, its V/F curve and the NVIDIA driver settings that Clock sweep uses only exist for
    # NVIDIA cards: on an AMD card (the AMD edition) those features aren't shown at all
    no_nv = "" if nvidia else "Needs an NVIDIA card (AMD cards are tuned in AMD Software)"
    rhi, scs, mv = s["rhi"], s["scs"], s["mv"]
    rhi_ok, scs_ok = bool(rhi) and not s["rhi_why"], bool(scs) and not s["scs_why"]
    get_ab = {"label": "Get MSI Afterburner", "url": AB_PAGE}       # from MSI: it isn't inside Setup
    return [
        _f("core", "Game logging and the dashboard", "ready", area="core"),
        _f("connector", "12V connector card and pin alerts",
           "ready" if pins else "hidden",
           "" if pins else ("HWiNFO hasn't logged yet" if pins is None else "Your card doesn't report per-pin current"),
           area="connector"),
        _f("ab_tagging", "Afterburner profile on each session",
           ("ready" if ab else "install") if nvidia else "hidden",
           no_nv or ("" if ab else "Needs MSI Afterburner"), None if (ab or not nvidia) else get_ab, area="afterburner"),
        _f("ab_switching", "Switch Afterburner profile per game",
           ("ready" if ab else "install") if nvidia else "hidden",
           no_nv or ("" if ab else "Needs MSI Afterburner"), None if (ab or not nvidia) else get_ab, area="afterburner"),
        _f("fps_cap", "Per-game FPS cap (RTSS)",
           "ready" if s["rtss"] else ("install" if nvidia else "hidden"),
           "" if s["rtss"] else ("Needs RivaTuner Statistics Server (comes with MSI Afterburner)" if nvidia
                                 else "Needs RivaTuner Statistics Server"),
           None if (s["rtss"] or not nvidia) else get_ab, area="afterburner"),
        _f("nv_profile", "NVIDIA driver profile snapshot",
           "ready" if nvidia else "hidden",
           "" if nvidia else "Needs an NVIDIA card", area="dlss"),
        _f("conn_fallback", "Connector emergency fallback",
           ("ready" if ab else "install") if (pins and nvidia) else "hidden",
           "Needs per-pin sensors" if not pins else (no_nv or ("" if ab else "Needs MSI Afterburner")),
           None if (ab or not pins or not nvidia) else get_ab, area="connector"),
        _f("dlss_update", "Update DLSS", ("ready" if rhi_ok else "install") if rtx else "hidden",
           "Needs an RTX card" if not rtx else ("" if rhi_ok else (s["rhi_why"] if rhi else "Needs RHI")),
           None if (not rtx or rhi_ok) else
           ({"label": "Open RHI", "launch": rhi} if rhi else {"label": "Install RHI", "setup": "rhi"}), area="dlss"),
        _f("scskiller", "Shader cache (SCSKiller)", ("ready" if scs_ok else "install") if nvidia else "hidden",
           ("" if scs_ok else (s["scs_why"] if scs else "Needs SCSKiller")) if nvidia else no_nv,
           None if (scs_ok or not nvidia) else
           ({"label": "Open SCSKiller", "launch": scs} if scs else {"label": "Install SCSKiller", "setup": "scskiller"}),
           area="scskiller"),
        _f("find_limit", "Clock sweep: find my core limit", ("ready" if ab else "install") if nvidia else "hidden",
           no_nv or ("" if ab else "Needs MSI Afterburner"), None if (ab or not nvidia) else get_ab, area="sweep"),
        _f("score_sweep", "Clock sweep: scored sweeps",
           "hidden" if not nvidia else ("ready" if tdm.get("exe") and not tdm.get("demo") else "install") if ab else "install",
           no_nv or ("" if (ab and tdm.get("exe") and not tdm.get("demo")) else
                     ("Needs MSI Afterburner" if not ab else "Needs 3DMark Advanced (the paid Steam version) for scores")),
           None if (not nvidia or (ab and tdm.get("exe"))) else
           ({"label": "Get 3DMark on Steam", "url": THREEDMARK_STEAM} if ab else get_ab), area="sweep"),
        _f("xbar_sys", "Clock sweep: XBAR and SYS (mVolt+)", ("ready" if mv else "hidden") if g.get("series") == 50 else "hidden",
           "" if mv else "Advanced: only with mVolt+ on an RTX 50 card", area="sweep"),
        _f("ask_claude", "Ask Claude", "ready" if s["claude"] else "hidden",
           "" if s["claude"] else "The Claude app isn't installed; use Save a help file instead", area="claude"),
    ]


def _fresh(cfg, max_age=MAX_AGE_S):
    with _lock:
        if _cache["scan"] is not None and time.time() - _cache["t"] < max_age:
            return _cache["scan"]
    try:
        s = _scan(cfg or {})
    except Exception:
        log.exception("feature detection failed")
        s = None
    with _lock:
        _cache.update(t=time.time(), scan=s)
    return s


def _overrides(cfg):
    over = (cfg or {}).get("features") or {}
    return {k: v for k, v in over.items() if isinstance(v, bool)} if isinstance(over, dict) else {}


# ---------------------------------------------------------------- shown or hidden (the dashboard, This PC)
def get(cfg=None):
    """{part: True/False} for the dashboard: what was found here, with Settings, This PC's choices on top."""
    s = _fresh(cfg)
    found = _found(s) if s else {k: True for k in FEATURES}     # show everything rather than hide something that works
    over = _overrides(cfg)
    return {k: over[k] if k in over else bool(found.get(k)) for k in FEATURES}


def on(name, cfg=None):
    return get(cfg).get(name, True)


def detail(cfg=None, refresh=False):
    """Settings, This PC: the PC itself, and for each part what was found, what's shown, and how to set it up."""
    if refresh:
        forget()
    s = _fresh(cfg)
    found = _found(s) if s else {k: True for k in FEATURES}
    states = {f["id"]: f for f in _states(s)} if s else {}
    over = _overrides(cfg)
    shown = get(cfg)
    out = []
    for k, lbl in FEATURES.items():
        st = states.get(PART_FEATURE.get(k)) or {}
        out.append({"key": k, "label": lbl, "found": bool(found.get(k)), "override": over.get(k), "shown": shown[k],
                    "state": st.get("state"), "why": st.get("why") or "", "action": st.get("action")})
    return {"pc": (s or {}).get("info") or {}, "features": out}


# ---------------------------------------------------------------- ready / install / hidden / off (the setup lists)
def compute(cfg=None):
    """{features: [{id, name, state, why, action, area}], pc, by_id} for this PC. A feature is 'off' when Settings,
    This PC hides the part of the app it belongs to."""
    s = _fresh(cfg)
    base = _states(s) if s else [_f("core", "Game logging and the dashboard", "ready", area="core")]
    over = _overrides(cfg)
    feats = []
    for f in base:
        f = dict(f)
        part = FEATURE_PART.get(f["id"])
        if part and over.get(part) is False and f["state"] in ("ready", "install"):
            f["state"] = "off"
        feats.append(f)
    s = s or {}
    pc = {"gpu": s.get("g") or {}, "vendor": (s.get("g") or {}).get("vendor"), "pins": s.get("pins"),
          "afterburner": bool(s.get("ab")), "afterburner_running": bool(s.get("ab_running")),
          "threedmark": {"installed": bool((s.get("tdm") or {}).get("exe")), "demo": bool((s.get("tdm") or {}).get("demo"))}}
    return {"features": feats, "pc": pc, "by_id": {f["id"]: f["state"] for f in feats}}


def state(fid, cfg=None):
    return compute(cfg)["by_id"].get(fid, "hidden")


def forget():
    """Look again next time (after Setup or an Install button put something new on the PC)."""
    with _lock:
        _cache.update(t=0.0, scan=None)
    apps.forget()
