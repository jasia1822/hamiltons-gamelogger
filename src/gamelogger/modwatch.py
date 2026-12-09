"""Mod watch: spots when a game update (or anything else) has removed, replaced or added files in a game's mod
folders, or changed the game's version, so you find out before you launch into a broken mod setup.

READ-ONLY. Watched folders are only listed and their files read to fingerprint them; nothing in a game folder is ever
written, moved or deleted. Fingerprints are size + modified time, plus a SHA-1 of mod binaries up to 64 MB (DLLs, ASI,
ReShade add-ons, paks), so a file replaced by one of the same size is still caught. Logs, caches and crash dumps that
mods write every session are ignored.

Each watched game has data/modwatch/<game>.json: the folders, the baseline ('as you left it') and the last check.
Checks run when the game starts (in the background) and every 30 minutes while no game is running."""
import hashlib
import json
import logging
import os
import re
import threading
import time

from . import paths

log = logging.getLogger("gamelogger.modwatch")

DIR = paths.DATA / "modwatch"
BIN_EXT = {".dll", ".asi", ".exe", ".addon", ".addon32", ".addon64", ".pak", ".utoc", ".ucas", ".sig", ".archive",
           ".xl", ".reds", ".lua", ".tweak", ".fx", ".fxh"}
VOLATILE_EXT = {".log", ".csv", ".dmp", ".tmp", ".bak", ".old", ".keys", ".warmed", ".db", ".db-wal", ".db-shm",
                ".mem", ".sqlite", ".sqlite3", ".lock", ".pdb", ".cache", ".mdmp", ".etl"}
VOLATILE_RE = re.compile(r"(?i)^(scskiller|crash)|[-_.]crash[-_.]|\.stable-settings$|\.bak[-\d]*$")
SKIP_DIRS = {"__pycache__", "logs", "log", "cache", "shadercache", "crashes", "crashreports", "saved", "screenshots"}
MOD_DIR_NAMES = {"~mods", "logicmods", "mods", "red4ext", "ue4ss"}
MOD_REL = [r"r6\scripts", r"r6\tweaks", r"archive\pc\mod", r"bin\x64\plugins", "red4ext", "mods"]
HASH_MAX = 64 * 1024 * 1024
MAX_FILES = 30000
IDLE_EVERY_S = 1800
_lock = threading.Lock()
_state = {"last_idle": 0.0, "notified": {}}


def _slug(key):
    return re.sub(r"[^A-Za-z0-9]+", "_", key).strip("_")[:80] or "game"


def _path(key):
    return DIR / (_slug(key) + ".json")


def load(key):
    try:
        return json.loads(_path(key).read_text(encoding="utf-8"))
    except Exception:
        return None


def _save(d):
    DIR.mkdir(parents=True, exist_ok=True)
    p = _path(d["key"])
    tmp = p.with_name(f"{p.stem}.{os.getpid()}.{threading.get_ident()}.tmp")    # unique: a start-of-game check and a
    tmp.write_text(json.dumps(d, indent=1), encoding="utf-8")                   # dashboard re-check can overlap
    os.replace(tmp, p)


def all_watched():
    out = []
    try:
        for f in DIR.glob("*.json"):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                if d.get("key"):
                    out.append(d)
            except Exception:
                continue
    except OSError:
        pass
    return out


# ------------------------------------------------------------------ game version
def _product_version(path):
    """The exe's ProductVersion string (Cyberpunk shows '2.31' there), or None. Read-only."""
    try:
        import ctypes
        from ctypes import wintypes
        ver = ctypes.WinDLL("version")
        ver.GetFileVersionInfoSizeW.argtypes = (wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD))
        ver.GetFileVersionInfoW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p)
        ver.VerQueryValueW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p),
                                       ctypes.POINTER(wintypes.UINT))
        size = ver.GetFileVersionInfoSizeW(str(path), None)
        if not size:
            return None
        buf = ctypes.create_string_buffer(size)
        if not ver.GetFileVersionInfoW(str(path), 0, size, buf):
            return None
        ptr, ln = ctypes.c_void_p(), wintypes.UINT()
        langs = []
        if ver.VerQueryValueW(buf, "\\VarFileInfo\\Translation", ctypes.byref(ptr), ctypes.byref(ln)) and ln.value >= 4:
            arr = ctypes.cast(ptr, ctypes.POINTER(wintypes.WORD))
            langs = ["%04x%04x" % (arr[i * 2], arr[i * 2 + 1]) for i in range(ln.value // 4)]
        for lang in langs + ["040904b0", "040904e4", "000004b0"]:
            if ver.VerQueryValueW(buf, f"\\StringFileInfo\\{lang}\\ProductVersion", ctypes.byref(ptr), ctypes.byref(ln)) and ln.value:
                v = ctypes.wstring_at(ptr, ln.value).strip("\x00 ").strip()
                if v:
                    return v
    except Exception:
        return None
    return None


def game_version(key, root, exe):
    """{"product": exe ProductVersion, "build": Steam/GOG build id, "exe": [size, mtime]} (whatever is available)."""
    out = {}
    if exe and os.path.isfile(exe):
        pv = _product_version(exe)
        if pv:
            out["product"] = pv
        try:
            st = os.stat(exe)
            out["exe"] = [st.st_size, int(st.st_mtime)]
        except OSError:
            pass
    store_, _, gid = (key or "").partition(":")
    try:
        if store_ == "steam" and root:
            acf = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(root))), f"appmanifest_{gid}.acf")
            with open(acf, encoding="utf-8", errors="replace") as f:
                m = re.search(r'"buildid"\s+"(\d+)"', f.read())
            if m:
                out["build"] = m.group(1)
        elif store_ == "gog" and root:
            with open(os.path.join(root, f"goggame-{gid}.info"), encoding="utf-8", errors="replace") as f:
                b = json.load(f).get("buildId")
            if b:
                out["build"] = str(b)
    except (OSError, ValueError):
        pass
    return out


def _version_label(v):
    if not v:
        return "unknown"
    if v.get("product") and v.get("build"):
        return f"{v['product']} (build {v['build']})"
    return v.get("product") or (f"build {v['build']}" if v.get("build") else "exe dated " +
                                time.strftime("%d %b %Y", time.localtime((v.get("exe") or [0, 0])[1])))


def _version_changed(a, b):
    if not a or not b:
        return False
    for k in ("product", "build"):
        if a.get(k) and b.get(k) and a[k] != b[k]:
            return True
    if not (a.get("product") or a.get("build")) and a.get("exe") and b.get("exe"):
        return a["exe"] != b["exe"]
    return False


# ------------------------------------------------------------------ folders and fingerprints
def _rel(root, p):
    return os.path.relpath(p, root)


def default_folders(root, exe):
    """The exe's folder plus any mod folder found within four levels of the game folder (~mods, LogicMods, Mods,
    red4ext, ue4ss, r6\\scripts, archive\\pc\\mod...). Directory names only are listed to find them."""
    out = []
    if not root or not os.path.isdir(root):
        return out
    root = os.path.abspath(root)
    if exe and os.path.isfile(exe) and os.path.abspath(exe).lower().startswith(root.lower() + os.sep):
        out.append(_rel(root, os.path.dirname(os.path.abspath(exe))))
    for r in MOD_REL:
        if os.path.isdir(os.path.join(root, r)):
            out.append(r)
    base = root.count(os.sep)
    for dirpath, dirnames, _ in os.walk(root):
        depth = dirpath.count(os.sep) - base
        keep = []
        for d in dirnames:
            if d.lower() in MOD_DIR_NAMES:
                out.append(_rel(root, os.path.join(dirpath, d)))
            elif depth < 3 and d.lower() not in SKIP_DIRS and not d.startswith("."):
                keep.append(d)
        dirnames[:] = keep
    # drop folders inside another watched folder
    out = sorted(set(os.path.normpath(x) for x in out if x and not x.startswith("..")), key=len)
    final = []
    for x in out:
        if not any(x.lower().startswith(y.lower() + os.sep) for y in final):
            final.append(x)
    return final


def _volatile(name):
    n = name.lower()
    ext = os.path.splitext(n)[1]
    return ext in VOLATILE_EXT or bool(VOLATILE_RE.search(n))


def _sha1(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def scan(root, folders, previous=None):
    """{rel path: [size, mtime, sha1 or None]} for every non-volatile file in the watched folders. previous: the
    baseline, so an unchanged file (same size and time) isn't hashed again."""
    previous = previous or {}
    files, n = {}, 0
    for fo in folders:
        top = os.path.join(root, fo)
        if not os.path.isdir(top):
            continue
        top_only = os.path.normpath(fo) == "."         # the game folder itself: its own files, not every subfolder
        for dirpath, dirnames, filenames in os.walk(top):
            dirnames[:] = [] if top_only else [d for d in dirnames if d.lower() not in SKIP_DIRS]
            for fn in filenames:
                if _volatile(fn):
                    continue
                full = os.path.join(dirpath, fn)
                try:
                    st = os.stat(full)
                except OSError:
                    continue
                rel = _rel(root, full)
                size, mt = st.st_size, int(st.st_mtime)
                sha = None
                if os.path.splitext(fn)[1].lower() in BIN_EXT and size <= HASH_MAX:
                    old = previous.get(rel)
                    if old and old[0] == size and old[1] == mt and old[2]:
                        sha = old[2]
                    else:
                        try:
                            sha = _sha1(full)
                        except OSError:
                            sha = None
                files[rel] = [size, mt, sha]
                n += 1
                if n >= MAX_FILES:
                    log.warning("mod watch: stopped at %d files in %s", MAX_FILES, root)
                    return files
    return files


def compare(base, now):
    """-> missing, changed, added (lists of rel paths). Changed and added only count mod binaries (DLLs, paks...):
    a config file you tweaked isn't a broken mod, but one that's gone is reported."""
    missing = sorted(r for r in base if r not in now)
    changed, added = [], []
    for r, (size, mt, sha) in now.items():
        old = base.get(r)
        is_bin = os.path.splitext(r)[1].lower() in BIN_EXT
        if old is None:
            if is_bin:
                added.append(r)
            continue
        if not is_bin:
            continue
        if old[2] and sha:
            if old[2] != sha:
                changed.append(r)
        elif old[0] != size or old[1] != mt:
            changed.append(r)
    return missing, sorted(changed), sorted(added)


# ------------------------------------------------------------------ watching a game
def enable(key, name, root, exe, folders=None, auto=False):
    """Start watching: the files as they are now become the baseline."""
    if not root or not os.path.isdir(root):
        raise ValueError("The game's folder wasn't found - play it once with GameLogger running first")
    with _lock:
        d = load(key) or {"key": key}
        d.update(name=name, root=root, exe=exe, on=True, auto=bool(auto))
        if folders is not None:
            d["folders"] = folders
        elif not d.get("folders"):
            d["folders"] = default_folders(root, exe)
        files = scan(root, d["folders"])
        d["baseline"] = {"at": time.time(), "files": files, "version": game_version(key, root, exe)}
        d["last"] = _result(d, files, d["baseline"]["version"])
        _save(d)
    log.info("mod watch on for %s: %d folders, %d files", name, len(d["folders"]), len(files))
    return d


def disable(key):
    with _lock:
        d = load(key)
        if d:
            d["on"] = False
            _save(d)
    return d


def _result(d, files, ver):
    base = d.get("baseline") or {}
    missing, changed, added = compare(base.get("files") or {}, files)
    out = {"at": time.time(), "files": len(files), "missing": missing[:200], "changed": changed[:200],
           "added": added[:200], "n_missing": len(missing), "n_changed": len(changed), "n_added": len(added),
           "version_now": ver, "version_was": base.get("version")}
    vchg = _version_changed(base.get("version"), ver)
    out["version_changed"] = vchg
    out["ok"] = not (missing or changed or added or vchg)
    return out


def check(key):
    """Compare the watched folders with the baseline now. -> the result (also saved as 'last')."""
    with _lock:
        d = load(key)
        if not d or not d.get("on"):
            return None
        root = d.get("root")
        if not root or not os.path.isdir(root):
            d["last"] = {"at": time.time(), "ok": False, "error": "Game folder not found (moved or uninstalled?)"}
        else:
            files = scan(root, d.get("folders") or [], (d.get("baseline") or {}).get("files"))
            d["last"] = _result(d, files, game_version(key, root, d.get("exe")))
        _save(d)
        return d["last"]


def accept(key):
    """'This is how it should be now': the current files and version become the baseline."""
    d = load(key)
    if not d:
        raise ValueError("This game isn't watched")
    return enable(key, d.get("name"), d.get("root"), d.get("exe"), d.get("folders"))


def set_folders(key, folders):
    d = load(key)
    if not d:
        raise ValueError("This game isn't watched")
    root = os.path.abspath(d["root"])
    clean = []
    for f in folders:
        f = os.path.normpath(str(f).strip().strip("\\/"))
        full = os.path.abspath(os.path.join(root, f))
        if not full.lower().startswith(root.lower() + os.sep) and full.lower() != root.lower():
            raise ValueError(f"{f} isn't inside the game folder")
        if not os.path.isdir(full):
            raise ValueError(f"{f} doesn't exist in the game folder")
        clean.append(_rel(root, full))
    return enable(key, d.get("name"), d.get("root"), d.get("exe"), sorted(set(clean)))


def summary_text(name, r):
    parts = []
    if r.get("version_changed"):
        parts.append(f"game updated from {_version_label(r.get('version_was'))} to {_version_label(r.get('version_now'))}")
    if r.get("n_missing"):
        parts.append(f"{r['n_missing']} mod file{'s' if r['n_missing'] != 1 else ''} missing")
    if r.get("n_changed"):
        parts.append(f"{r['n_changed']} replaced")
    if r.get("n_added"):
        parts.append(f"{r['n_added']} new")
    return f"{name}: " + ", ".join(parts) if parts else f"{name}: mods as you left them"


# ------------------------------------------------------------------ when it runs
def _sig(r):
    return json.dumps([r.get("missing"), r.get("changed"), r.get("added"), r.get("version_now") if r.get("version_changed") else None],
                      sort_keys=True)


def _maybe_notify(watcher, d, r, at_launch=False):
    if not r or r.get("ok") or r.get("error") or not watcher.cfg.get("modwatch_notify", True):
        return
    key = d["key"]
    sig = _sig(r)
    last = _state["notified"].get(key)
    today = time.strftime("%Y-%m-%d")
    if last and last[0] == sig and (not at_launch or last[1] == today):
        return                              # same news already given (at launch: once a day)
    _state["notified"][key] = (sig, today)
    msg = summary_text(d.get("name") or key, r)
    msg += (". Check the game page before playing." if not at_launch else ". Quit now if your mods matter for this session.")
    try:
        watcher.notify("GameLogger: mod watch", msg)
    except Exception:
        log.exception("mod watch notification failed")


def on_game_start(watcher, s):
    """Check the game being launched (background thread; only small mod binaries are hashed, and only when their
    size or time changed)."""
    d = load(s.game.key)
    if not d or not d.get("on"):
        return
    changed_paths = {}
    if s.game.root and os.path.isdir(s.game.root) and os.path.abspath(s.game.root) != os.path.abspath(d.get("root") or ""):
        changed_paths["root"] = s.game.root          # the game moved: follow it
    if s.meta.get("exe_path") and not d.get("exe"):
        changed_paths["exe"] = s.meta["exe_path"]

    def run():
        if changed_paths:
            with _lock:
                dd = load(s.game.key) or d
                dd.update(changed_paths)
                _save(dd)
        r = check(s.game.key)
        if r:
            s.meta["modwatch"] = {k: r.get(k) for k in ("ok", "n_missing", "n_changed", "n_added", "version_changed", "error")}
            if not r.get("ok"):
                log.warning("mod watch: %s", summary_text(s.game.name, r))
            _maybe_notify(watcher, load(s.game.key) or d, r, at_launch=True)
    threading.Thread(target=run, name="modwatch-start", daemon=True).start()


def idle_check(watcher, force=False):
    """Every 30 minutes while no game runs: catches a Steam/GOG update that broke mods before you launch."""
    if watcher.session is not None:
        return
    if not force and time.time() - _state["last_idle"] < IDLE_EVERY_S:
        return
    _state["last_idle"] = time.time()

    def run():
        for d in all_watched():
            if not d.get("on") or watcher.session is not None:
                continue
            try:
                r = check(d["key"])
                _maybe_notify(watcher, d, r)
            except Exception:
                log.exception("mod watch check failed for %s", d.get("name"))
    threading.Thread(target=run, name="modwatch-idle", daemon=True).start()


# ------------------------------------------------------------------ for the dashboard
def game_paths(key):
    """(name, root, exe) from the newest session of this game that knows them."""
    from . import store
    try:
        rows = store.list_sessions(key)
    except Exception:
        rows = []
    for s in sorted(rows, key=lambda x: x.get("start_ts") or 0, reverse=True):
        folder = s.get("folder")
        p = (paths.DATA / folder / "session.json") if folder else None
        try:
            m = json.loads(p.read_text(encoding="utf-8")) if p else {}
        except Exception:
            m = {}
        if m.get("root"):
            return m.get("game_name") or s.get("game_name"), m["root"], m.get("exe_path")
    return None, None, None


def info(key):
    d = load(key)
    if not d:
        name, root, exe = game_paths(key)
        sugg = default_folders(root, exe) if root else []
        return {"on": False, "known": bool(root), "root": root, "suggested": sugg}
    out = {k: d.get(k) for k in ("on", "root", "exe", "folders", "auto", "name")}
    b = d.get("baseline") or {}
    out.update(known=True, baseline_at=b.get("at"), baseline_files=len(b.get("files") or {}),
               version=_version_label(b.get("version")), last=d.get("last"))
    r = d.get("last") or {}
    if r.get("version_changed"):
        out["version_now"] = _version_label(r.get("version_now"))
    return out


def auto_enable():
    """First run: watch the games whose folders already hold mods (a ~mods / Mods / red4ext folder, or a mod
    loader GameLogger spotted in a session). Runs once; after that it's your choice per game."""
    flag = DIR / ".auto-done"
    if flag.exists():
        return []
    from . import store
    done = []
    try:
        keys = list(store.games().keys())
    except Exception:
        keys = []
    for key in keys:
        if not key or load(key):
            continue
        name, root, exe = game_paths(key)
        if not root or not os.path.isdir(root):
            continue
        folders = default_folders(root, exe)
        exe_dir = _rel(root, os.path.dirname(os.path.abspath(exe))) if exe else None
        mod_dirs = [f for f in folders if f != exe_dir]
        if not mod_dirs:
            continue
        try:
            enable(key, name, root, exe, folders, auto=True)
            done.append(name)
        except Exception:
            log.exception("mod watch auto-enable failed for %s", name)
    DIR.mkdir(parents=True, exist_ok=True)
    flag.write_text(json.dumps({"at": time.time(), "games": done}), encoding="utf-8")
    if done:
        log.info("mod watch turned on for: %s", ", ".join(done))
    return done
