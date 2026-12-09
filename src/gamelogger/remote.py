"""Phone Remote backend: universal game launcher, GPU/gaming quick controls, and PC power actions.

Designed for launching games from any store/launcher (Steam, GOG, Epic, Ubisoft, EA, Xbox, or custom .exe/.bat/.lnk)
directly from the GameLogger phone web app, without elevating launched games when GameLogger runs as Administrator.
"""
import ctypes
from ctypes import wintypes
import json
import logging
import os
import re
import subprocess
import threading
import time
import xml.etree.ElementTree as ET

from . import abswitch, art, detect, fpscap, store, winapi

log = logging.getLogger("gamelogger.remote")

SETTING_KEY = "remote_games"
_launch_lock = threading.Lock()
_last_launch = {}           # {key: timestamp} anti-double-tap cooldown
COOLDOWN_S = 5.0

_SKIP_EXE_RE = re.compile(
    r"(?i)(unins|redist|vcredist|vc_redist|dxsetup|dxwebsetup|quicksfv|crash|report|bugsplat|"
    r"installer|setup|updater|helper|cef|webview|overlay|easyanticheat|eac|battleye|beservice|"
    r"cleanup|touchup|prerequisite|dotnet|physx|openal|crs-handler|crs-uploader|-host\d*$|"
    r"redengineerrorreporter|steam_api|unitycrashhandler|ue4prereq|ueprereq)"
)
_SKIP_DIR_RE = re.compile(
    r"(?i)^(_?commonredist|_?redist|directx|__installer|support|easyanticheat|battleye|"
    r".*-host$|installer|extras|soundtrack|artbook|bonus|\.)"
)


# ------------------------------------------------------------------ persisted overrides & custom games
def _load_prefs():
    raw = store.get_setting(SETTING_KEY, "")
    if not raw:
        return {"custom": [], "overrides": {}}
    try:
        d = json.loads(raw)
        if not isinstance(d, dict):
            return {"custom": [], "overrides": {}}
        custom = d.get("custom") if isinstance(d.get("custom"), list) else []
        overrides = d.get("overrides") if isinstance(d.get("overrides"), dict) else {}
        return {"custom": custom, "overrides": overrides}
    except Exception:
        return {"custom": [], "overrides": {}}


def _save_prefs(prefs):
    store.set_setting(SETTING_KEY, json.dumps(prefs))


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")[:60] or "game"


# ------------------------------------------------------------------ Xbox / MicrosoftGame.Config discovery
def _xbox_package_families():
    """Map Package Name -> PackageFamilyName from the current user's AppModel registry."""
    out = {}
    if not winapi.IS_WINDOWS:
        return out
    try:
        import winreg
        base = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base) as k:
            i = 0
            while True:
                try:
                    sub = winreg.EnumKey(k, i)
                    i += 1
                    # PackageFullName format: Name_Version_Arch_ResourceId_PublisherId
                    parts = sub.split("_")
                    if len(parts) >= 5:
                        pkg_name = parts[0]
                        pub_id = parts[-1]
                        out[pkg_name.lower()] = f"{pkg_name}_{pub_id}"
                except OSError:
                    break
    except Exception:
        pass
    return out


def _xbox_launch_uri(root: str, pkg_map: dict):
    """Parse Content\\MicrosoftGame.Config to get a real Xbox/Store launch URI, or None if not a game."""
    cfg_path = os.path.join(root, "Content", "MicrosoftGame.Config")
    if not os.path.isfile(cfg_path):
        cfg_path = os.path.join(root, "MicrosoftGame.Config")
    if not os.path.isfile(cfg_path):
        return None, None
    try:
        tree = ET.parse(cfg_path)
        xroot = tree.getroot()
        ident = xroot.find(".//Identity")
        pkg_name = (ident.attrib.get("Name") or "").strip() if ident is not None else ""
        shell = xroot.find(".//ShellVisuals")
        disp_name = (shell.attrib.get("DefaultDisplayName") or "").strip() if shell is not None else ""
        exe_el = xroot.find(".//ExecutableList/Executable")
        app_id = (exe_el.attrib.get("Id") or "App").strip() if exe_el is not None else "App"
        if pkg_name:
            fam = pkg_map.get(pkg_name.lower())
            if fam:
                return f"shell:AppsFolder\\{fam}!{app_id}", disp_name or None
        # Fallback: direct exe from ExecutableList
        if exe_el is not None and exe_el.attrib.get("Name"):
            cand = os.path.join(os.path.dirname(cfg_path), exe_el.attrib["Name"])
            if os.path.isfile(cand):
                return cand, disp_name or None
    except Exception:
        pass
    return None, None


# ------------------------------------------------------------------ finding main exe in a game folder
def find_game_exe(root: str, exe_hint: str = "", game_name: str = "") -> str:
    """Pick the most likely launchable game executable inside `root`."""
    if not root or not os.path.isdir(root):
        return ""
    # Cyberpunk 2077: its own exe rather than REDprelauncher or GOG Galaxy (which could update a modded game first)
    cp_direct = os.path.join(root, "bin", "x64", "Cyberpunk2077.exe")
    if os.path.isfile(cp_direct):
        return cp_direct
    if exe_hint:
        direct = os.path.join(root, exe_hint)
        if os.path.isfile(direct) and not _SKIP_EXE_RE.search(os.path.basename(direct)):
            return direct
    candidates = []
    root_norm = os.path.normpath(root)
    base_depth = root_norm.count(os.sep)
    name_tokens = [t for t in re.split(r"[^a-z0-9]+", (game_name or os.path.basename(root_norm)).lower()) if len(t) >= 3]
    for dirpath, dirnames, filenames in os.walk(root_norm):
        depth = dirpath.count(os.sep) - base_depth
        if depth >= 3:
            dirnames[:] = []
        dirnames[:] = [d for d in dirnames if not _SKIP_DIR_RE.match(d)]
        for fn in filenames:
            if not fn.lower().endswith(".exe"):
                continue
            if _SKIP_EXE_RE.search(fn):
                continue
            full = os.path.join(dirpath, fn)
            try:
                sz = os.path.getsize(full)
            except OSError:
                sz = 0
            if sz < 50_000:
                continue
            low = fn.lower()
            score = 0
            # Prefer shallower paths (top-level launcher/exe) unless Shipping binary in Binaries/Win64
            if depth == 0:
                score += 30
            elif depth == 1:
                score += 20
            elif "binaries" in dirpath.lower() and "win64" in dirpath.lower():
                score += 15
            if any(t in low for t in name_tokens):
                score += 40
            if "shipping" in low:
                score += 10
            if "launcher" in low:
                score -= 25
            # Larger executables tend to be the real game binary
            score += min(25, sz / (4 * 1024 * 1024))
            candidates.append((score, full))
    if not candidates:
        return ""
    candidates.sort(key=lambda x: x[0], reverse=True)
    return candidates[0][1]


def _default_launch_target(g: detect.GameRoot, pkg_map: dict):
    """Return (target, args, cwd, label) for an auto-detected store game, or (None, ...) if not launchable."""
    src = (g.source or "").lower()
    if src == "steam" and g.appid:
        return f"steam://rungameid/{g.appid}", "", "", "Steam"
    if src == "epic" and g.appid:
        return f"com.epicgames.launcher://apps/{g.appid}?action=launch&silent=true", "", "", "Epic"
    if src == "ubisoft" and g.appid:
        return f"uplay://launch/{g.appid}/0", "", "", "Ubisoft"
    if src == "xbox":
        uri, _ = _xbox_launch_uri(g.root, pkg_map)
        if not uri:
            return None, "", "", "Xbox"
        return uri, "", "", "Xbox"
    if src == "gog":
        exe = find_game_exe(g.root, g.exe_hint, g.name)
        if exe:
            return exe, "", os.path.dirname(exe), "GOG"
        if g.appid:
            return f"goggalaxy://openGameView/{g.appid}", "", "", "GOG"
        return None, "", "", "GOG"
    # EA / custom folder
    exe = find_game_exe(g.root, g.exe_hint, g.name)
    if exe:
        return exe, "", os.path.dirname(exe), ("EA" if src == "ea" else "PC")
    return None, "", "", src.upper() or "PC"


def _steam_local_art(appid: str):
    """Check Steam's local librarycache if GameLogger hasn't downloaded artwork yet."""
    if not appid or not winapi.IS_WINDOWS:
        return None
    try:
        import winreg
        steam = None
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
                steam = winreg.QueryValueEx(k, "SteamPath")[0]
        except OSError:
            steam = r"C:\Program Files (x86)\Steam"
        cache = os.path.join(os.path.normpath(steam), "appcache", "librarycache")
        for rel in (
            f"{appid}_header.jpg",
            os.path.join(appid, "header.jpg"),
            f"{appid}_library_600x900.jpg",
            os.path.join(appid, "library_600x900.jpg"),
        ):
            fp = os.path.join(cache, rel)
            if os.path.isfile(fp):
                return fp
    except Exception:
        pass
    return None


def _ensure_art_with_steam_cache(key: str, name: str, source: str, appid: str, cfg):
    """Return cached art URLs, copying Steam's local librarycache header immediately if present."""
    urls = art.urls(key)
    if urls.get("header"):
        return urls
    if source == "steam" and appid:
        local_fp = _steam_local_art(appid)
        if local_fp:
            try:
                import shutil
                f = art.files(key)
                art.paths.ART.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(local_fp, f["header"])
                return art.urls(key)
            except Exception:
                pass
    art.ensure(key, name, source, appid or None, cfg)
    return art.urls(key)


def _session_history_stats():
    """Return {game_key: {last_ts, play_s, sessions}} from GameLogger's SQLite store."""
    out = {}
    try:
        for s in store.list_sessions():
            k = s.get("game_key")
            if not k:
                continue
            cur = out.setdefault(k, {"last_ts": 0, "play_s": 0.0, "sessions": 0})
            cur["last_ts"] = max(cur["last_ts"], float(s.get("start_ts") or 0))
            cur["play_s"] += float(s.get("duration_s") or 0)
            cur["sessions"] += 1
    except Exception:
        pass
    return out


# ------------------------------------------------------------------ catalog API
def games_catalog(cfg, watcher=None, include_hidden=False):
    """Build the unified launchable game catalog with artwork, play history, and custom entries."""
    prefs = _load_prefs()
    overrides = prefs["overrides"]
    custom_list = prefs["custom"]
    hist = _session_history_stats()
    pkg_map = _xbox_package_families()

    playing_key = None
    if watcher and getattr(watcher, "session", None):
        playing_key = watcher.session.game.key

    items = []
    seen_keys = set()

    # 1. Auto-detected store & extra_game_dirs games
    try:
        libs = list(watcher.detector.libraries) if (watcher and getattr(watcher, "detector", None)) else detect.scan_libraries(cfg)
    except Exception:
        libs = []

    for g in libs:
        target, args, cwd, src_label = _default_launch_target(g, pkg_map)
        ov = overrides.get(g.key) or {}
        if ov.get("target"):
            target = str(ov["target"]).strip()
            args = str(ov.get("args") or "").strip()
            cwd = str(ov.get("cwd") or "").strip()
        if not target:
            continue
        hidden = bool(ov.get("hidden"))
        if hidden and not include_hidden:
            continue
        name = str(ov.get("name") or g.name).strip()
        # Use local Steam cache right away if available, otherwise fetch in background
        art_urls = _ensure_art_with_steam_cache(g.key, name, g.source, g.appid or "", cfg)
        h = hist.get(g.key) or {}
        items.append({
            "key": g.key,
            "name": name,
            "source": g.source,
            "source_label": src_label,
            "appid": g.appid or "",
            "root": g.root,
            "target": target,
            "args": args,
            "cwd": cwd,
            "has_override": bool(ov.get("target")),
            "pinned": bool(ov.get("pinned")),
            "hidden": hidden,
            "custom": False,
            "playing": g.key == playing_key,
            "art": art_urls,
            "last_ts": h.get("last_ts", 0),
            "play_s": h.get("play_s", 0),
            "sessions": h.get("sessions", 0),
        })
        seen_keys.add(g.key)

    # 2. User-added custom games (.exe / .bat / .lnk / URI)
    for c in custom_list:
        if not isinstance(c, dict) or not c.get("key") or not c.get("target"):
            continue
        k = str(c["key"])
        if k in seen_keys:
            continue
        ov = overrides.get(k) or {}
        hidden = bool(ov.get("hidden"))
        if hidden and not include_hidden:
            continue
        name = str(ov.get("name") or c.get("name") or "Custom Game").strip()
        target = str(ov.get("target") or c["target"]).strip()
        args = str(ov.get("args") if "args" in ov else (c.get("args") or "")).strip()
        cwd = str(ov.get("cwd") if "cwd" in ov else (c.get("cwd") or "")).strip()
        src = str(c.get("source") or "custom").lower()
        src_label = {"steam": "Steam", "gog": "GOG", "epic": "Epic", "xbox": "Xbox", "ea": "EA", "ubisoft": "Ubisoft"}.get(src, "Custom")
        art_urls = art.urls(k)
        if not art_urls.get("header"):
            art.ensure(k, name, "custom", None, cfg)
        h = hist.get(k) or {}
        items.append({
            "key": k,
            "name": name,
            "source": src,
            "source_label": src_label,
            "appid": "",
            "root": os.path.dirname(target) if os.path.isfile(target) else "",
            "target": target,
            "args": args,
            "cwd": cwd,
            "has_override": bool(ov.get("target")),
            "pinned": bool(ov.get("pinned", c.get("pinned", False))),
            "hidden": hidden,
            "custom": True,
            "playing": k == playing_key,
            "art": art_urls,
            "last_ts": h.get("last_ts", 0),
            "play_s": h.get("play_s", 0),
            "sessions": h.get("sessions", 0),
        })
        seen_keys.add(k)

    # Sort: playing now -> pinned -> most recently played -> alphabetical
    items.sort(key=lambda x: (not x["playing"], not x["pinned"], -(x["last_ts"] or 0), x["name"].lower()))
    return items


def add_custom_game(name: str, target: str, args: str = "", cwd: str = "", source: str = "custom", pinned: bool = False, cfg=None):
    name = str(name or "").strip()[:80]
    target = str(target or "").strip().strip('"')
    args = str(args or "").strip()
    cwd = str(cwd or "").strip().strip('"')
    if not name:
        raise ValueError("Give the game a name")
    if not target:
        raise ValueError("Enter a game file path (.exe, .bat, .lnk) or launch URI")
    is_uri = bool(re.match(r"^[a-z][a-z0-9+.\-]*:", target, re.I)) and not re.match(r"^[a-z]:[\\/]", target, re.I)
    if not is_uri and not os.path.exists(target):
        raise ValueError(f"File not found: {target}")
    if not cwd and not is_uri and os.path.isfile(target):
        cwd = os.path.dirname(target)
    key = f"custom:{_slug(name)}"
    prefs = _load_prefs()
    existing_keys = {c.get("key") for c in prefs["custom"] if isinstance(c, dict)}
    base_key = key
    n = 2
    while key in existing_keys:
        key = f"{base_key}-{n}"
        n += 1
    entry = {"key": key, "name": name, "target": target, "args": args, "cwd": cwd, "source": source or "custom", "pinned": bool(pinned)}
    prefs["custom"].append(entry)
    _save_prefs(prefs)
    art.ensure(key, name, "custom", None, cfg)
    return entry


def remove_custom_game(key: str):
    key = str(key or "").strip()
    prefs = _load_prefs()
    before = len(prefs["custom"])
    prefs["custom"] = [c for c in prefs["custom"] if not (isinstance(c, dict) and c.get("key") == key)]
    prefs["overrides"].pop(key, None)
    _save_prefs(prefs)
    return {"removed": before - len(prefs["custom"])}


def update_game_pref(key: str, pinned=None, hidden=None, target=None, args=None, cwd=None, name=None, reset_override=False):
    key = str(key or "").strip()
    if not key:
        raise ValueError("Missing game key")
    prefs = _load_prefs()
    ov = dict(prefs["overrides"].get(key) or {})
    if reset_override:
        ov.pop("target", None)
        ov.pop("args", None)
        ov.pop("cwd", None)
    if pinned is not None:
        ov["pinned"] = bool(pinned)
    if hidden is not None:
        ov["hidden"] = bool(hidden)
    if name is not None:
        nm = str(name).strip()[:80]
        if nm:
            ov["name"] = nm
        else:
            ov.pop("name", None)
    if target is not None:
        t = str(target).strip().strip('"')
        if t:
            is_uri = bool(re.match(r"^[a-z][a-z0-9+.\-]*:", t, re.I)) and not re.match(r"^[a-z]:[\\/]", t, re.I)
            if not is_uri and not os.path.exists(t):
                raise ValueError(f"File not found: {t}")
            ov["target"] = t
        else:
            ov.pop("target", None)
    if args is not None:
        ov["args"] = str(args).strip()
    if cwd is not None:
        ov["cwd"] = str(cwd).strip().strip('"')
    if ov:
        prefs["overrides"][key] = ov
    else:
        prefs["overrides"].pop(key, None)
    _save_prefs(prefs)
    return {"ok": True, "key": key, "override": ov}


# folders at the top of a drive that never hold a loose game (store libraries are found by detect.py instead)
_SCAN_SKIP = {"steamlibrary", "steam", "system volume information", "$recycle.bin", "windowsapps", "xboxgames",
              "windows", "users", "programdata", "program files", "program files (x86)", "recovery", "perflogs",
              "$windows.~bt", "$windows.~ws", "$sysreset", "onedrivetemp", "msocache", "boot", "efi", "intel", "amd",
              "nvidia", "drivers", "temp", "tmp"}


def _fixed_drives():
    """'C:\\', 'D:\\'... for the PC's own fixed disks (not USB sticks, DVD drives or network drives)."""
    out = []
    try:
        k32 = ctypes.windll.kernel32
        mask = k32.GetLogicalDrives()
        for i in range(26):
            if mask & (1 << i):
                root = f"{chr(65 + i)}:\\"
                if k32.GetDriveTypeW(ctypes.c_wchar_p(root)) == 3:      # DRIVE_FIXED
                    out.append(root)
    except Exception:
        log.debug("drive list failed", exc_info=True)
    return out


def scan_bases(cfg):
    """The folders Scan games looks through: Settings' scan_roots, or automatically each drive's Games folder and the
    top of every drive except Windows' own; then the extra game folders."""
    bases = [str(r) for r in (cfg.get("scan_roots") or []) if str(r).strip()]
    if not bases:
        sysd = (os.environ.get("SystemDrive") or "C:").rstrip("\\").upper() + "\\"
        for d in _fixed_drives():
            for name in ("Games", "PC Games"):
                p = os.path.join(d, name)
                if os.path.isdir(p):
                    bases.append(p)
            if d.upper() != sysd:
                bases.append(d)
    bases += [str(x) for x in (cfg.get("extra_game_dirs") or []) if str(x).strip()]
    out, seen = [], set()
    for b in bases:
        n = os.path.normcase(os.path.normpath(b))
        if n not in seen and os.path.isdir(b):
            seen.add(n)
            out.append(b)
    return out


def scan_standalone_games(cfg, watcher=None):
    """Look through scan_bases() for games that aren't in any store's library (one level of folders, three deep for
    the exe). Only lists what it finds: the person ticks which ones to add."""
    existing = games_catalog(cfg, watcher, include_hidden=True)
    known_roots = {os.path.normcase(os.path.normpath(x["root"])) for x in existing if x.get("root")}
    known_targets = {os.path.normcase(os.path.normpath(x["target"])) for x in existing if x.get("target")}
    skip_top = _SCAN_SKIP | {str(x).strip().lower() for x in (cfg.get("scan_skip") or []) if str(x).strip()}
    search_bases = scan_bases(cfg)

    found = []
    seen_exe = set()
    for base in search_bases:
        try:
            entries = sorted(os.listdir(base))
        except OSError:
            continue
        for entry in entries:
            low = entry.lower()
            if low in skip_top or "installer" in low or "insatller" in low or "backup" in low:
                continue
            full = os.path.join(base, entry)
            if not os.path.isdir(full):
                continue
            # If the folder holds just one game folder (e.g. X:\Some Game Folder\Some Game), use its cleaner name
            game_dir = full
            disp_name = entry
            try:
                subs = [s for s in os.listdir(full) if os.path.isdir(os.path.join(full, s)) and not _SKIP_DIR_RE.match(s)]
                top_exes = [f for f in os.listdir(full) if f.lower().endswith(".exe") and not _SKIP_EXE_RE.search(f)]
                if len(subs) == 1 and not top_exes:
                    game_dir = os.path.join(full, subs[0])
                    disp_name = subs[0]
            except OSError:
                pass
            if os.path.normcase(os.path.normpath(game_dir)) in known_roots or os.path.normcase(os.path.normpath(full)) in known_roots:
                continue
            exe = find_game_exe(game_dir, "", disp_name)
            if not exe:
                continue
            norm_exe = os.path.normcase(os.path.normpath(exe))
            if norm_exe in known_targets or norm_exe in seen_exe:
                continue
            seen_exe.add(norm_exe)
            found.append({
                "name": disp_name,
                "target": exe,
                "cwd": os.path.dirname(exe),
                "folder": game_dir,
            })
    return found


# ------------------------------------------------------------------ unelevated launching
def _launch_via_shell_token(cmd_line: str, cwd: str):
    """Launch a process using explorer.exe's medium-integrity user token so games don't run elevated."""
    if not winapi.IS_WINDOWS:
        return False, "not Windows"
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        adv = ctypes.WinDLL("advapi32", use_last_error=True)

        user32.GetShellWindow.restype = wintypes.HWND
        user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
        hwnd = user32.GetShellWindow()
        if not hwnd:
            return False, "no desktop shell window"
        shell_pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(shell_pid))
        if not shell_pid.value:
            return False, "no shell pid"

        PROCESS_QUERY_INFORMATION = 0x0400
        TOKEN_DUPLICATE = 0x0002
        TOKEN_QUERY = 0x0008
        TOKEN_ASSIGN_PRIMARY = 0x0001
        TOKEN_ADJUST_DEFAULT = 0x0080
        TOKEN_ADJUST_SESSIONID = 0x0100
        SecurityImpersonation = 2
        TokenPrimary = 1

        k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.CloseHandle.argtypes = (wintypes.HANDLE,)
        adv.OpenProcessToken.argtypes = (wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE))
        adv.OpenProcessToken.restype = wintypes.BOOL
        adv.DuplicateTokenEx.argtypes = (
            wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.POINTER(wintypes.HANDLE)
        )
        adv.DuplicateTokenEx.restype = wintypes.BOOL

        class STARTUPINFOW(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR), ("lpDesktop", wintypes.LPWSTR),
                ("lpTitle", wintypes.LPWSTR), ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
                ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD), ("dwXCountChars", wintypes.DWORD),
                ("dwYCountChars", wintypes.DWORD), ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD), ("lpReserved2", ctypes.c_void_p),
                ("hStdInput", wintypes.HANDLE), ("hStdOutput", wintypes.HANDLE), ("hStdError", wintypes.HANDLE),
            ]

        class PROCESS_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE),
                ("dwProcessId", wintypes.DWORD), ("dwThreadId", wintypes.DWORD),
            ]

        adv.CreateProcessWithTokenW.argtypes = (
            wintypes.HANDLE, wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD,
            ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(STARTUPINFOW), ctypes.POINTER(PROCESS_INFORMATION)
        )
        adv.CreateProcessWithTokenW.restype = wintypes.BOOL

        hproc = k32.OpenProcess(PROCESS_QUERY_INFORMATION, False, shell_pid.value)
        if not hproc:
            return False, f"OpenProcess failed ({ctypes.get_last_error()})"
        htok = wintypes.HANDLE()
        hdup = wintypes.HANDLE()
        try:
            if not adv.OpenProcessToken(hproc, TOKEN_DUPLICATE | TOKEN_QUERY, ctypes.byref(htok)):
                return False, f"OpenProcessToken failed ({ctypes.get_last_error()})"
            access = TOKEN_QUERY | TOKEN_DUPLICATE | TOKEN_ASSIGN_PRIMARY | TOKEN_ADJUST_DEFAULT | TOKEN_ADJUST_SESSIONID
            if not adv.DuplicateTokenEx(htok, access, None, SecurityImpersonation, TokenPrimary, ctypes.byref(hdup)):
                return False, f"DuplicateTokenEx failed ({ctypes.get_last_error()})"
            si = STARTUPINFOW()
            si.cb = ctypes.sizeof(STARTUPINFOW)
            si.dwFlags = 0x1       # STARTF_USESHOWWINDOW
            si.wShowWindow = 1     # SW_SHOWNORMAL
            pi = PROCESS_INFORMATION()
            buf = ctypes.create_unicode_buffer(cmd_line)
            ok = adv.CreateProcessWithTokenW(
                hdup, 0, None, buf, 0, None, cwd or None, ctypes.byref(si), ctypes.byref(pi)
            )
            if not ok:
                return False, f"CreateProcessWithTokenW failed ({ctypes.get_last_error()})"
            k32.CloseHandle(pi.hThread)
            k32.CloseHandle(pi.hProcess)
            return True, ""
        finally:
            if hdup.value:
                k32.CloseHandle(hdup)
            if htok.value:
                k32.CloseHandle(htok)
            k32.CloseHandle(hproc)
    except Exception as e:
        return False, str(e)


def launch_target(target: str, args: str = "", cwd: str = ""):
    """Launch a URI, .exe, .bat, or .lnk safely (unelevated when GameLogger runs as admin)."""
    if not winapi.IS_WINDOWS:
        return False, "Launching games is Windows-only"
    target = str(target or "").strip().strip('"')
    args = str(args or "").strip()
    cwd = str(cwd or "").strip().strip('"')
    if not target:
        return False, "No launch target configured"
    is_uri = bool(re.match(r"^[a-z][a-z0-9+.\-]*:", target, re.I)) and not re.match(r"^[a-z]:[\\/]", target, re.I)

    # Store URIs (steam://, com.epicgames.launcher://, uplay://, shell:AppsFolder\...) always hand off cleanly via explorer.exe
    if is_uri:
        try:
            subprocess.Popen(["explorer.exe", target], creationflags=winapi.CREATE_NO_WINDOW)
            return True, ""
        except OSError as e:
            return False, str(e)

    if not os.path.exists(target):
        return False, f"File not found: {target}"

    ext = os.path.splitext(target)[1].lower()
    work_dir = cwd if (cwd and os.path.isdir(cwd)) else os.path.dirname(target)

    # When elevated, run as the logged-in desktop user via explorer.exe's token
    if winapi.is_elevated():
        if ext == ".lnk" and not args:
            try:
                subprocess.Popen(["explorer.exe", target], creationflags=winapi.CREATE_NO_WINDOW)
                return True, ""
            except OSError as e:
                return False, str(e)
        if ext in (".bat", ".cmd"):
            comspec = os.environ.get("COMSPEC") or r"C:\Windows\System32\cmd.exe"
            inner = f'"{target}"' + (f" {args}" if args else "")
            cmd = f'"{comspec}" /c "{inner}"'
        else:
            cmd = f'"{target}"{" " + args if args else ""}'
        ok, err = _launch_via_shell_token(cmd, work_dir)
        if ok:
            return True, ""
        log.warning("unelevated token launch fell back (%s)", err)
        if not args:
            try:
                subprocess.Popen(["explorer.exe", target], creationflags=winapi.CREATE_NO_WINDOW)
                return True, ""
            except OSError:
                pass

    # Standard ShellExecute (non-elevated or final fallback)
    try:
        sh = ctypes.WinDLL("shell32", use_last_error=True)
        sh.ShellExecuteW.argtypes = (wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_int)
        sh.ShellExecuteW.restype = ctypes.c_void_p
        r = sh.ShellExecuteW(None, "open", target, args or None, work_dir or None, 1)
        if int(r or 0) > 32:
            return True, ""
        return False, f"ShellExecute failed ({int(r or 0)})"
    except Exception as e:
        return False, str(e)


def launch_game(cfg, key: str, watcher=None):
    key = str(key or "").strip()
    if not key:
        raise ValueError("Missing game key")
    items = games_catalog(cfg, watcher, include_hidden=True)
    game = next((x for x in items if x["key"] == key), None)
    if not game:
        raise KeyError("Game not found")
    with _launch_lock:
        now = time.time()
        if now - _last_launch.get(key, 0) < COOLDOWN_S:
            return {"ok": True, "already_launching": True, "name": game["name"]}
        _last_launch[key] = now
    ok, err = launch_target(game["target"], game.get("args", ""), game.get("cwd", ""))
    if not ok:
        with _launch_lock:
            _last_launch.pop(key, None)
        return {"ok": False, "error": err, "name": game["name"]}
    log.info("Remote launched %s (%s)", game["name"], game["target"])
    return {"ok": True, "name": game["name"], "source": game["source_label"]}


# ------------------------------------------------------------------ GPU / gaming state snapshot
def quick_state(cfg, watcher=None):
    """Lightweight status for the Remote page: live mini telemetry, Afterburner slots, FPS cap, HUD, tools."""
    live = {"active": False, "game": None, "fps": None, "gpu_power": None, "gpu_temp": None, "cpu_temp": None, "pin_max": None,
            "gpu_pwr_cap": None}
    if watcher:
        try:
            lv = watcher.live()
            if lv and lv.get("active"):
                s = lv.get("sensors") or {}
                live.update(
                    active=True,
                    game=lv.get("game"),
                    game_key=lv.get("game_key"),
                    fps=lv.get("fps"),
                    gpu_power=s.get("gpu_power"),
                    gpu_temp=s.get("gpu_temp"),
                    cpu_temp=s.get("cpu_temp"),
                    pin_max=s.get("pin_max"),
                )
            elif getattr(watcher, "overlay", None):
                hw = watcher.overlay._collect_hw_snapshot()
                if isinstance(hw, dict):
                    live.update(
                        gpu_power=hw.get("gpu_power"),
                        gpu_temp=hw.get("gpu_temp"),
                        cpu_temp=hw.get("cpu_temp"),
                        pin_max=hw.get("pin_max"),
                        gpu_pwr_cap=hw.get("gpu_pwr_cap"),
                    )
        except Exception:
            pass
    # the PC's parts and what it has, for the iPad page's labels (cached by overlay.py and features.py)
    pc = {}
    try:
        from . import features, overlay
        pc = dict(overlay.pc_tags(cfg))
        pc["features"] = features.get(cfg)
        pc["pin_alert_a"] = cfg.get("pin_alert_a")
    except Exception:
        log.debug("PC tags for the Remote failed", exc_info=True)

    ab_cur = abswitch.current_slot()
    ab = {
        "running": bool(ab_cur.get("running")),
        "slot": ab_cur.get("slot"),
        "also": ab_cur.get("also") or [],
        "slots": abswitch.slot_labels(),
        "lock": abswitch.lock_state(),
    }

    cap_ok = fpscap.available()
    cap = {
        "available": cap_ok,
        "current_limit": fpscap.get_limit() if cap_ok else None,
        **fpscap.caps(cfg),
    }

    ov = (watcher.overlay.state() if (watcher and getattr(watcher, "overlay", None))
          else {"enabled": bool(cfg.get("overlay_enabled")), "shown": False, "mode": cfg.get("overlay_mode", "hud")})

    return {
        "live": live,
        "afterburner": ab,
        "fpscap": cap,
        "overlay": ov,
        "recording": bool(live["active"]),
        "pc": pc,
    }


# ------------------------------------------------------------------ PC power actions
def power_action(action: str, watcher=None, force: bool = False):
    if not winapi.IS_WINDOWS:
        raise RuntimeError("Power controls are Windows-only")
    action = str(action or "").strip().lower()
    if action not in ("screen_off", "lock", "sleep"):
        raise ValueError("Unknown power action")
    recording = bool(watcher and getattr(watcher, "session", None))
    if action == "sleep" and recording and not force:
        return {"ok": False, "recording": True, "error": "A game is currently being recorded. Close it first (or confirm sleep anyway)."}

    def _run():
        time.sleep(0.5)
        try:
            if action == "screen_off":
                u = ctypes.WinDLL("user32", use_last_error=True)
                u.SendMessageTimeoutW.argtypes = (
                    wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
                    wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t)
                )
                res = ctypes.c_size_t(0)
                # HWND_BROADCAST (0xFFFF), WM_SYSCOMMAND (0x0112), SC_MONITORPOWER (0xF170), 2 = power off
                u.SendMessageTimeoutW(0xFFFF, 0x0112, 0xF170, 2, 0x0002, 1000, ctypes.byref(res))
            elif action == "lock":
                ctypes.WinDLL("user32", use_last_error=True).LockWorkStation()
            elif action == "sleep":
                powr = ctypes.WinDLL("powrprof", use_last_error=True)
                powr.SetSuspendState.argtypes = (wintypes.BOOL, wintypes.BOOL, wintypes.BOOL)
                powr.SetSuspendState.restype = wintypes.BOOL
                powr.SetSuspendState(False, False, False)
        except Exception:
            log.exception("Remote power action %s failed", action)

    threading.Thread(target=_run, name=f"remote-{action}", daemon=True).start()
    labels = {"screen_off": "Turning monitors off", "lock": "Locking PC", "sleep": "Putting PC to sleep"}
    log.info("Remote power action: %s", action)
    return {"ok": True, "action": action, "message": labels[action]}
