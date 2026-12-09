"""Find installed games (Steam on every drive, Epic, GOG, Ubisoft, EA, Xbox, Battle.net, Riot, Rockstar, Amazon, custom
folders) and match running processes to them."""
import fnmatch
import glob
import json
import logging
import os
import re
import string
import time
from dataclasses import dataclass, field

from .winapi import IS_WINDOWS

log = logging.getLogger("gamelogger.detect")

if IS_WINDOWS:
    import winreg


def norm(p: str) -> str:
    return os.path.normpath(p).lower()


@dataclass
class GameRoot:
    name: str
    root: str            # install folder
    source: str          # steam / epic / gog / ...
    key: str = ""        # stable id used in the database
    exe_hint: str = ""   # main exe if the store tells us
    appid: str = ""

    def __post_init__(self):
        self.root = os.path.normpath(self.root)
        if not self.key:
            slug = re.sub(r"[^a-z0-9]+", "-", self.name.lower()).strip("-")
            self.key = f"{self.source}:{self.appid or slug}"


@dataclass
class ProcInfo:
    pid: int
    name: str
    exe: str
    create_time: float
    rss: int = 0


@dataclass
class GameMatch:
    game: GameRoot
    procs: list = field(default_factory=list)


# ---------------------------------------------------------------- registry helpers
def _reg_value(hive, path, name):
    try:
        with winreg.OpenKey(hive, path) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def _reg_subkeys(hive, path):
    out = []
    try:
        with winreg.OpenKey(hive, path) as k:
            i = 0
            while True:
                try:
                    out.append(winreg.EnumKey(k, i))
                    i += 1
                except OSError:
                    break
    except OSError:
        pass
    return out


def fixed_drives():
    """Letters of the PC's own drives (internal and USB disks), never network drives, so nothing waits on a
    disconnected share."""
    if not IS_WINDOWS:
        return []
    import ctypes
    k32 = ctypes.windll.kernel32
    mask = k32.GetLogicalDrives()
    out = []
    for i, letter in enumerate(string.ascii_uppercase):
        if mask & (1 << i) and letter not in "AB" and k32.GetDriveTypeW(f"{letter}:\\") in (2, 3):   # removable, fixed
            out.append(letter)
    return out


# where people put Steam libraries, checked on every drive in case Steam's own list is out of date
STEAM_GUESSES = ("SteamLibrary", "Steam", r"Games\Steam", r"Games\SteamLibrary", r"Program Files (x86)\Steam",
                 r"Program Files\Steam", "Steam Library", r"Games\Steam Library")


def steam_libraries():
    """Every Steam library folder: Steam's own list plus any found on the drives."""
    steam = None
    if IS_WINDOWS:
        steam = _reg_value(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath") or \
            _reg_value(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath")
    if not steam:
        steam = r"C:\Program Files (x86)\Steam"
    steam = os.path.normpath(steam)
    libs = {norm(steam): steam}
    vdf = os.path.join(steam, "steamapps", "libraryfolders.vdf")
    if os.path.exists(vdf):
        try:
            txt = open(vdf, encoding="utf-8", errors="replace").read()
            for m in re.finditer(r'"path"\s+"([^"]+)"', txt):
                p = os.path.normpath(m.group(1).replace("\\\\", "\\"))
                libs.setdefault(norm(p), p)
        except OSError:
            pass
    for letter in fixed_drives():
        for guess in STEAM_GUESSES:
            p = f"{letter}:\\{guess}"
            if os.path.isdir(os.path.join(p, "steamapps")):
                libs.setdefault(norm(p), p)
    return [p for p in libs.values() if os.path.isdir(os.path.join(p, "steamapps"))]


# ---------------------------------------------------------------- stores
def _steam_library(lib):
    games = []
    for acf in glob.glob(os.path.join(lib, "steamapps", "appmanifest_*.acf")):
        try:
            t = open(acf, encoding="utf-8", errors="replace").read()
            name = re.search(r'"name"\s+"([^"]+)"', t)
            inst = re.search(r'"installdir"\s+"([^"]+)"', t)
            appid = re.search(r'"appid"\s+"(\d+)"', t)
            if name and inst:
                root = os.path.join(lib, "steamapps", "common", inst.group(1))
                if os.path.isdir(root):
                    games.append(GameRoot(name.group(1), root, "steam", appid=appid.group(1) if appid else ""))
        except OSError:
            continue
    return games


def _steam():
    games = []
    for lib in steam_libraries():
        games += _steam_library(lib)
    return games


def _epic():
    games = []
    base = os.path.join(os.environ.get("PROGRAMDATA", r"C:\ProgramData"),
                        "Epic", "EpicGamesLauncher", "Data", "Manifests")
    for item in glob.glob(os.path.join(base, "*.item")):
        try:
            d = json.load(open(item, encoding="utf-8", errors="replace"))
            root = d.get("InstallLocation")
            if root and os.path.isdir(root):
                games.append(GameRoot(d.get("DisplayName") or os.path.basename(root), root, "epic",
                                      exe_hint=os.path.basename(d.get("LaunchExecutable", "")),
                                      appid=d.get("AppName", "")))
        except Exception:
            continue
    return games


def _gog():
    games = []
    if not IS_WINDOWS:
        return games
    base = r"SOFTWARE\WOW6432Node\GOG.com\Games"
    for sub in _reg_subkeys(winreg.HKEY_LOCAL_MACHINE, base):
        p = base + "\\" + sub
        root = _reg_value(winreg.HKEY_LOCAL_MACHINE, p, "path")
        name = _reg_value(winreg.HKEY_LOCAL_MACHINE, p, "gameName") or sub
        exe = _reg_value(winreg.HKEY_LOCAL_MACHINE, p, "exe") or ""
        if root and os.path.isdir(root):
            games.append(GameRoot(name, root, "gog", exe_hint=os.path.basename(exe), appid=sub))
    return games


def _ubisoft():
    games = []
    if not IS_WINDOWS:
        return games
    base = r"SOFTWARE\WOW6432Node\Ubisoft\Launcher\Installs"
    for sub in _reg_subkeys(winreg.HKEY_LOCAL_MACHINE, base):
        root = _reg_value(winreg.HKEY_LOCAL_MACHINE, base + "\\" + sub, "InstallDir")
        if root and os.path.isdir(root):
            games.append(GameRoot(os.path.basename(os.path.normpath(root)), root, "ubisoft", appid=sub))
    return games


def _folder_of_games(folder, source):
    out = []
    if os.path.isdir(folder):
        for d in os.listdir(folder):
            full = os.path.join(folder, d)
            if os.path.isdir(full):
                out.append(GameRoot(d, full, source))
    return out


def _ea_xbox():
    games = []
    for pf in (os.environ.get("ProgramFiles", r"C:\Program Files"),
               os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")):
        games += _folder_of_games(os.path.join(pf, "EA Games"), "ea")
    games += _folder_of_games(os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "ModifiableWindowsApps"), "xbox")
    for letter in fixed_drives():
        for folder, source in (("XboxGames", "xbox"), ("EA Games", "ea"), (r"Amazon Games\Library", "amazon"),
                               ("Riot Games", "riot")):
            p = f"{letter}:\\{folder}"
            if os.path.isdir(p):
                games += [g for g in _folder_of_games(p, source) if not LAUNCHER_RE.search(g.name)]
    return games


# Battle.net, Riot, Rockstar and EA games list themselves in Windows' installed apps; their launchers do too
GAME_PUBLISHERS = (("blizzard", "battlenet"), ("riot games", "riot"), ("rockstar games", "rockstar"),
                   ("electronic arts", "ea"), ("wargaming", "wargaming"))
LAUNCHER_RE = re.compile(r"(?i)battle\.net|riot client|riot vanguard|vanguard|launcher|social club|^ea app|^ea$|^origin|ea desktop|"
                         r"uplay|ubisoft connect|gog galaxy|redistributable|redist|anti-?cheat|battleye|punkbuster|directx|"
                         r"game ?center|update|helper|service|^steam$|^common$|^metadata$|^gamesaves?$|^\.gamingroot$")
CONTAINER_NAMES = {"riot games", "ea games", "rockstar games", "battle.net", "program files", "program files (x86)", "games",
                   "steam", "steamlibrary", "epic games", "gog games", "ubisoft", "xboxgames", "amazon games", "library"}


def _installed_apps():
    games = []
    if not IS_WINDOWS:
        return games
    seen = set()
    for hive, base in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                       (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
                       (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall")):
        for sub in _reg_subkeys(hive, base):
            p = base + "\\" + sub
            pub = str(_reg_value(hive, p, "Publisher") or "").lower()
            src = next((s for k, s in GAME_PUBLISHERS if pub.startswith(k)), None)
            if not src:
                continue
            name = str(_reg_value(hive, p, "DisplayName") or "").strip()
            root = str(_reg_value(hive, p, "InstallLocation") or "").strip().strip('"')
            if not name or not root or LAUNCHER_RE.search(name) or not os.path.isdir(root):
                continue
            if os.path.basename(os.path.normpath(root)).lower() in CONTAINER_NAMES or norm(root) in seen:
                continue
            seen.add(norm(root))
            games.append(GameRoot(name, root, src, appid=re.sub(r"[^A-Za-z0-9._-]+", "", sub)[:60]))
    return games


def _rockstar():
    """Rockstar Games Launcher games also record their folder under the Rockstar Games key."""
    games = []
    if not IS_WINDOWS:
        return games
    base = r"SOFTWARE\WOW6432Node\Rockstar Games"
    for sub in _reg_subkeys(winreg.HKEY_LOCAL_MACHINE, base):
        root = _reg_value(winreg.HKEY_LOCAL_MACHINE, base + "\\" + sub, "InstallFolder")
        if root and os.path.isdir(root) and not LAUNCHER_RE.search(sub):
            games.append(GameRoot(sub, root, "rockstar"))
    return games


# folders that are never a game on their own when you add a folder of games yourself
NOT_GAME_DIRS = re.compile(r"(?i)^(\$recycle\.bin|system volume information|windowsapps|steamapps|steam|steamlibrary|"
                           r"steam library|_commonredist|redist|directx|downloads?|temp|tmp|shadercache|\..*)$")


def _custom_folder(folder):
    """A folder you added: each sub-folder is a game, except Steam libraries (their games are read from Steam's
    manifests) and folders that clearly aren't games."""
    folder = os.path.normpath(os.path.expandvars(str(folder).strip().strip('"')))
    if not os.path.isdir(folder):
        return []
    if os.path.isdir(os.path.join(folder, "steamapps")):
        return _steam_library(folder)
    out = []
    for g in _folder_of_games(folder, "custom"):
        if NOT_GAME_DIRS.match(os.path.basename(g.root)):
            if os.path.isdir(os.path.join(g.root, "steamapps")):
                out += _steam_library(g.root)
            continue
        out.append(g)
    return out


def scan_libraries(cfg):
    found = []
    for fn in (_steam, _epic, _gog, _ubisoft, _installed_apps, _rockstar, _ea_xbox):     # most exact first
        try:
            found += fn()
        except Exception as e:
            log.warning("library scan %s failed: %s", fn.__name__, e)
    for folder in cfg.get("extra_game_dirs", []):
        try:
            found += _custom_folder(folder)
        except Exception as e:
            log.warning("custom game folder %s failed: %s", folder, e)
    excl = [p.lower() for p in cfg.get("exclude_game_names", [])]
    out, seen, names = [], set(), set()
    for g in found:
        r = norm(g.root)
        if r in seen or len(r) < 6 or os.path.dirname(r) == r:   # never treat a drive root as a game
            continue
        if any(fnmatch.fnmatch(g.name.lower(), p) for p in excl):
            continue
        nk = (g.source, re.sub(r"[^a-z0-9]+", "", g.name.lower()))
        if g.source != "custom" and nk in names and any(r.startswith(norm(o.root) + os.sep) or norm(o.root).startswith(r + os.sep)
                                                        for o in out if (o.source, re.sub(r"[^a-z0-9]+", "", o.name.lower())) == nk):
            continue                        # the same game found twice by the same store (its folder and a sub-folder)
        seen.add(r)
        names.add(nk)
        out.append(g)
    out.sort(key=lambda g: len(g.root), reverse=True)   # longest path wins when folders are nested
    return out


class Detector:
    def __init__(self, cfg):
        self.cfg = cfg
        self.excl = [p.lower() for p in cfg.get("exclude_exe_patterns", [])]
        self.include = {k.lower(): v for k, v in cfg.get("include_exes", {}).items()}
        self.libraries = []
        self._roots = []
        self._exe_index = None           # built lazily when a process hides its path (kernel anti-cheat)
        self._scanned_at = 0
        self.rescan()

    def rescan(self):
        before = [r for r, _ in self._roots]
        self.libraries = scan_libraries(self.cfg)
        self._roots = [(norm(g.root) + os.sep, g) for g in self.libraries]
        if [r for r, _ in self._roots] != before:
            self._exe_index = None
        self._scanned_at = time.time()
        log.info("game libraries: %d games found", len(self.libraries))

    def _build_exe_index(self):
        """Map unambiguous .exe names to their GameRoot for anti-cheat games where psutil can't read p.exe()."""
        idx = {}
        dups = set()
        def add(name, g):
            n = (name or "").lower().strip()
            if not n or not n.endswith(".exe") or self.excluded(n) or n in dups:
                return
            if n in idx and idx[n].key != g.key:
                del idx[n]
                dups.add(n)
            else:
                idx[n] = g
        for g in self.libraries:
            if g.exe_hint:
                add(g.exe_hint, g)
            try:
                for fn in candidate_exes(g.root, self, limit=25, max_depth=4) or []:
                    add(fn, g)
            except OSError:
                continue
        self._exe_index = idx
        return idx

    def excluded(self, name: str) -> bool:
        n = name.lower()
        if n in self.include:
            return False
        return any(fnmatch.fnmatch(n, p) for p in self.excl)

    def game_for(self, name, exe):
        n = (name or "").lower()
        if n in self.include:
            disp = self.include[n]
            return GameRoot(disp, os.path.dirname(exe) if exe else "", "custom", key=f"exe:{n}")
        if self.excluded(n):
            return None
        if not exe:
            if not n.endswith(".exe"):
                return None
            idx = self._exe_index if self._exe_index is not None else self._build_exe_index()
            return idx.get(n)
        e = norm(exe)
        for root, g in self._roots:
            if e.startswith(root):
                return g
        return None

    def match(self, procs, rescan=True):
        """procs: iterable of ProcInfo -> {game_key: GameMatch}. Libraries are re-read every 10 minutes, but never
        while a game is being recorded (rescan=False): no disk scans while you play."""
        if rescan and time.time() - self._scanned_at > 600:
            self.rescan()
        out = {}
        for p in procs:
            g = self.game_for(p.name, p.exe)
            if g:
                out.setdefault(g.key, GameMatch(g)).procs.append(p)
        return out


def snapshot_processes():
    """Name, path and start time of every process. Memory use is only looked up for a game's own processes
    (main_process), which keeps this light enough to run every few seconds while you play."""
    import psutil
    procs = []
    for p in psutil.process_iter(["pid", "name", "exe", "create_time"]):
        info = p.info
        procs.append(ProcInfo(info["pid"], info.get("name") or "", info.get("exe") or "",
                              info.get("create_time") or 0, -1))
    return procs


def main_process(procs):
    """The game process using the most memory (the game itself rather than a helper next to it)."""
    for p in procs:
        if p.rss < 0:
            try:
                import psutil
                p.rss = psutil.Process(p.pid).memory_info().rss
            except Exception:
                p.rss = 0
    return max(procs, key=lambda p: p.rss)


def candidate_exes(root, detector, limit=40, max_depth=6):
    """All exe names inside a game folder (used as PresentMon targets). Returns None if there are too many."""
    names = set()
    root = os.path.normpath(root)
    base_depth = root.count(os.sep)
    for dirpath, dirnames, filenames in os.walk(root):
        if dirpath.count(os.sep) - base_depth >= max_depth:
            dirnames[:] = []
        dirnames[:] = [d for d in dirnames if not re.match(r"(?i)^(_?commonredist|redist|directx|__installer|support|easyanticheat|battleye|\.)", d)]
        for f in filenames:
            if f.lower().endswith(".exe") and not detector.excluded(f):
                names.add(f)
                if len(names) > limit:
                    return None
    return sorted(names)
