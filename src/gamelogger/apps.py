"""Where the helper apps are installed on this PC.

Nothing here assumes a fixed path. Each finder tries the app's own uninstall entry, then a running copy,
then the usual install folders. Standard library only (psutil if present), so the Clock sweep engine can
import it too. Every function returns None (or []) when the app isn't there and never raises.
"""
import glob
import os
import re
import subprocess
import time

try:
    import winreg
except ImportError:          # not Windows (tests)
    winreg = None

PF = os.environ.get("ProgramFiles", r"C:\Program Files")
PFX = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
LOCAL = os.environ.get("LOCALAPPDATA", "")
NOWIN = 0x08000000           # CREATE_NO_WINDOW
_UNINST = (r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
           r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall")
_TTL_S = 60
_cache = {}


def _cached(key, fn):
    hit = _cache.get(key)
    now = time.monotonic()
    if hit and now - hit[0] < _TTL_S:
        return hit[1]
    try:
        val = fn()
    except Exception:
        val = None
    _cache[key] = (now, val)
    return val


def forget():
    """Drop cached answers (after Setup or the Install button put something new on the PC)."""
    _cache.clear()


def _reg_value(hive, key, name):
    if winreg is None:
        return None
    try:
        with winreg.OpenKey(hive, key) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def uninstall_entries(name_re):
    """Apps-list entries whose DisplayName matches: [{name, location, icon, uninstall, version}]."""
    out = []
    if winreg is None:
        return out
    rx = re.compile(name_re, re.I)
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for base in _UNINST:
            try:
                root = winreg.OpenKey(hive, base)
            except OSError:
                continue
            with root:
                i = 0
                while True:
                    try:
                        sub = winreg.EnumKey(root, i)
                    except OSError:
                        break
                    i += 1
                    try:
                        with winreg.OpenKey(root, sub) as k:
                            vals = {}
                            for n in ("DisplayName", "InstallLocation", "DisplayIcon", "UninstallString", "DisplayVersion"):
                                try:
                                    vals[n] = winreg.QueryValueEx(k, n)[0]
                                except OSError:
                                    vals[n] = None
                    except OSError:
                        continue
                    if rx.search(vals["DisplayName"] or ""):
                        out.append({"name": vals["DisplayName"], "location": vals["InstallLocation"],
                                    "icon": vals["DisplayIcon"], "uninstall": vals["UninstallString"],
                                    "version": vals["DisplayVersion"], "key": sub})
    return out


def _dir_of(s):
    """Folder from an InstallLocation / DisplayIcon / UninstallString value ('"C:\\x\\a.exe",0' -> C:\\x)."""
    if not s:
        return None
    s = str(s).strip()
    m = re.match(r'^"([^"]+)"', s)
    p = m.group(1) if m else s.split(",")[0].strip()
    if os.path.isdir(p):
        return p
    d = os.path.dirname(p)
    return d if d and os.path.isdir(d) else None


def _running_exe(image):
    try:
        import psutil
    except ImportError:
        return None
    for p in psutil.process_iter(["name", "exe"]):
        try:
            if (p.info.get("name") or "").lower() == image.lower() and p.info.get("exe"):
                return p.info["exe"]
        except Exception:
            continue
    return None


def _find_dir(exe_name, name_re, defaults, override=None):
    def look():
        cands = []
        if override:
            cands.append(override if os.path.isdir(override) else os.path.dirname(override))
        for e in uninstall_entries(name_re):
            for v in (e["location"], e["icon"], e["uninstall"]):
                d = _dir_of(v)
                if d:
                    cands.append(d)
        r = _running_exe(exe_name)
        if r:
            cands.append(os.path.dirname(r))
        cands += defaults
        for d in cands:
            if d and os.path.isfile(os.path.join(d, exe_name)):
                return os.path.normpath(d)
        return None
    return _cached(("dir", exe_name, override), look)


def _version_of(name_re):
    for e in uninstall_entries(name_re):
        if e.get("version"):
            return str(e["version"])
    return None


# ---------------------------------------------------------------- MSI Afterburner + RTSS
AB_RE = r"^MSI Afterburner"
RTSS_RE = r"^RivaTuner Statistics Server"


def afterburner_dir(cfg=None):
    return _find_dir("MSIAfterburner.exe", AB_RE,
                     [os.path.join(PFX, "MSI Afterburner"), os.path.join(PF, "MSI Afterburner")],
                     (cfg or {}).get("afterburner_path"))


def afterburner_exe(cfg=None):
    d = afterburner_dir(cfg)
    return os.path.join(d, "MSIAfterburner.exe") if d else None


def afterburner_version():
    return _version_of(AB_RE)


def hdrscopes_exe(cfg=None):
    """HDRScopes (live HDR scopes, GPL-3.0) where Hamiltons GameLogger Setup puts it: tools\\HDRScopes beside GameLogger."""
    p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "HDRScopes", "HDRScopes.exe")
    return p if os.path.isfile(p) else None


def nvidia_gpus():
    """[{'name': 'NVIDIA GeForce RTX 3080', 'dev': '2206'}] from nvidia-smi, the card in use first; [] without an NVIDIA driver."""
    def look():
        out = []
        r = subprocess.run(["nvidia-smi", "--query-gpu=name,pci.device_id", "--format=csv,noheader"],
                           capture_output=True, text=True, timeout=8, creationflags=NOWIN)
        if r.returncode != 0:
            return []
        for ln in (r.stdout or "").splitlines():
            parts = [p.strip() for p in ln.split(",")]
            if len(parts) >= 2 and parts[0]:
                m = re.match(r"0x([0-9A-Fa-f]{4})10DE", parts[1])
                out.append({"name": parts[0], "dev": m.group(1).upper() if m else None})
        return out
    return _cached("gpus", look) or []


def afterburner_profile_cfg(cfg=None):
    """Afterburner's profile file for the NVIDIA card in use (Profiles\\VEN_10DE&DEV_<id>&...cfg), or None.

    Afterburner keeps one file per card it has ever seen. When the card in use is known, only its own file
    counts: a file left from an older card is never read or written, so its profiles can't be applied by mistake."""
    d = afterburner_dir(cfg)
    if not d:
        return None
    found = glob.glob(os.path.join(d, "Profiles", "VEN_10DE*.cfg"))
    if not found:
        return None
    devs = [g["dev"] for g in nvidia_gpus() if g.get("dev")]
    if devs:
        mine = [f for f in found if ("&DEV_%s&" % devs[0]).lower() in os.path.basename(f).lower()]
        return max(mine, key=os.path.getmtime) if mine else None
    return max(found, key=os.path.getmtime) if len(found) == 1 else None


def rtss_dir():
    return _find_dir("RTSS.exe", RTSS_RE,
                     [os.path.join(PFX, "RivaTuner Statistics Server"), os.path.join(PF, "RivaTuner Statistics Server")])


# ---------------------------------------------------------------- mVolt+
def mvolt_exe(cfg=None):
    """mVolt+.exe, wherever its installer put it (it nests the exe in per-user, per-card folders)."""
    def look():
        r = _running_exe("mVolt+.exe")
        if r:
            return r
        own = (cfg or {}).get("mvolt_path")
        if own and os.path.isfile(own):
            return own
        tools = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "mVolt+")  # from Setup
        for base in (tools, os.path.join(PF, "mVolt+"), os.path.join(PFX, "mVolt+"), os.path.join(LOCAL, "Programs", "mVolt+")):
            if os.path.isdir(base):
                hits = glob.glob(os.path.join(base, "**", "mVolt+.exe"), recursive=True)
                if hits:
                    return max(hits, key=os.path.getmtime)
        return None
    return _cached(("mvolt", (cfg or {}).get("mvolt_path")), look)


# ---------------------------------------------------------------- Steam and 3DMark
def steam_dir():
    v = None
    if winreg is not None:
        v = (_reg_value(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath")
             or _reg_value(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"))
    for d in (v, os.path.join(PFX, "Steam"), os.path.join(PF, "Steam")):
        if d and os.path.isdir(d):
            return os.path.normpath(d)
    return None


def steam_libraries():
    s = steam_dir()
    if not s:
        return []
    libs = [s]
    try:
        with open(os.path.join(s, "steamapps", "libraryfolders.vdf"), encoding="utf-8", errors="replace") as f:
            txt = f.read()
        for m in re.finditer(r'"path"\s+"([^"]+)"', txt):
            p = os.path.normpath(m.group(1).replace("\\\\", "\\"))
            if os.path.isdir(p) and os.path.normcase(p) not in [os.path.normcase(x) for x in libs]:
                libs.append(p)
    except OSError:
        pass
    return libs


def threedmark():
    """{'exe', 'appid', 'folder', 'store', 'demo'} for 3DMark from Steam (paid or free demo) or UL's own installer."""
    def look():
        for lib in steam_libraries():
            for acf in glob.glob(os.path.join(lib, "steamapps", "appmanifest_*.acf")):
                try:
                    with open(acf, encoding="utf-8", errors="replace") as f:
                        t = f.read()
                except OSError:
                    continue
                name = re.search(r'"name"\s+"([^"]+)"', t)
                inst = re.search(r'"installdir"\s+"([^"]+)"', t)
                if not (name and inst and re.match(r"^3DMark(\s+Demo)?\s*$", name.group(1).strip(), re.I)):
                    continue
                folder = os.path.join(lib, "steamapps", "common", inst.group(1))
                exe = os.path.join(folder, "bin", "x64", "3DMark.exe")
                if os.path.isfile(exe):
                    appid = re.search(r'"appid"\s+"(\d+)"', t)
                    return {"exe": exe, "appid": int(appid.group(1)) if appid else None, "folder": folder,
                            "store": "steam", "demo": "demo" in name.group(1).lower()}
        for folder in (os.path.join(PF, "UL", "3DMark"), os.path.join(PFX, "UL", "3DMark")):
            for exe in (os.path.join(folder, "3DMark.exe"), os.path.join(folder, "bin", "x64", "3DMark.exe")):
                if os.path.isfile(exe):
                    return {"exe": exe, "appid": None, "folder": folder, "store": "standalone", "demo": False}
        return None
    return _cached("3dmark", look)
