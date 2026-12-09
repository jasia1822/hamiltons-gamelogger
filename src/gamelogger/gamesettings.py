"""Each game's graphics settings, read from its own settings files after the game has closed.

GameLogger finds the files once per game (AppData, Documents\\My Games, Saved Games, the install folder), keeps a copy
of their key/value pairs with every session, and lists what changed since the previous session. Files are only
read, never written. Values that change on their own (window position, timestamps, play time, IDs) are ignored."""
import json
import logging
import os
import re
import threading
import time

from . import paths

log = logging.getLogger("gamelogger.gamesettings")
MAP_FILE = "settings_map.json"
MAX_FILE = 512 * 1024
MAX_KEYS = 1500
EXTS = (".ini", ".json", ".cfg", ".xml", ".txt", ".lua", ".conf", ".config")
NAME_RE = re.compile(r"(?i)(gameusersettings|scalability|engine|usersettings|settings|config|options|prefs|video|"
                     r"graphic|display|render|quality)")
BAD_NAME_RE = re.compile(r"(?i)(log|crash|errorreporter|cache|shader|backup|\.bak|telemetry|analytics|achiev|input|keybind|binding|"
                         r"controls|savegame|save\d|steam_autocloud|license|eula|readme|credits|manifest|launcher)")
NOISE_RE = re.compile(r"(?i)(window_?(pos|position|placement|left|top|monitor)?_?[xy]?$|^last|lastconfirmed|timestamp|"
                      r"playtime|played|^time$|date$|count$|guid|uuid|sessionid|recent|history|seed$|crash|"
                      r"telemetry|token|hash|checksum|^version$|buildversion|launch|achiev|progress|savegame|saveslot|"
                      r"username|userid|^user$|email|account|password|steamid|filepath|savepath|installpath|^path$|"
                      r"^dir$|folder$|profileid|machineid|deviceid)")
STOP = {"the", "of", "and", "a", "edition", "remastered", "definitive", "deluxe", "complete", "game", "goty",
        "intergrade", "directors", "cut", "enhanced", "ultimate", "collection"}


def _tokens(s):
    return [w for w in re.findall(r"[a-z0-9]+", (s or "").lower()) if w not in STOP]


def _documents():
    if os.name == "nt":
        try:
            import winreg
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                               r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders")
            v, _ = winreg.QueryValueEx(k, "Personal")
            return os.path.expandvars(v)
        except Exception:
            pass
    return os.path.join(os.path.expanduser("~"), "Documents")


def _roots():
    home = os.path.expanduser("~")
    docs = _documents()
    out = [os.environ.get("LOCALAPPDATA"), os.environ.get("APPDATA"), os.path.join(docs, "My Games"), docs,
           os.path.join(home, "Saved Games"), os.path.join(os.environ.get("LOCALAPPDATA") or "", "..", "LocalLow")]
    seen, res = set(), []
    for r in out:
        if r and os.path.isdir(r):
            r = os.path.normpath(r)
            if r.lower() not in seen:
                seen.add(r.lower())
                res.append(r)
    return res


def _names_for(game_name, exe_path):
    """Words that identify the game's settings folder: its name, the exe's name and an Unreal project name."""
    names = [game_name or ""]
    if exe_path:
        stem = os.path.splitext(os.path.basename(exe_path))[0]
        m = re.match(r"(?i)^(.+?)-win64-(shipping|test)$", stem)
        names.append(m.group(1) if m else stem.rstrip("_"))
        parts = os.path.normpath(exe_path).split(os.sep)
        for i, p in enumerate(parts):                 # <root>/<Project>/Binaries/Win64/x.exe -> Project
            if p.lower() == "binaries" and i > 0:
                names.append(parts[i - 1])
    return [n for n in names if n]


def _dir_score(dirname, names):
    d = _tokens(dirname)
    if not d:
        return 0.0
    dn = "".join(d)
    best = 0.0
    for n in names:
        t = _tokens(n)
        if not t:
            continue
        if dn == "".join(t):
            return 1.0
        common = len(set(d) & set(t))
        if common and (common >= 2 or len(d) == 1 and len(t) == 1):
            best = max(best, common / max(len(d), 1) * min(1.0, common / max(1, min(len(t), 3))))
    return best


def _candidate_dirs(game_name, exe_path, root_dir):
    names = _names_for(game_name, exe_path)
    found = []
    for root in _roots():
        try:
            level1 = [e for e in os.scandir(root) if e.is_dir()]
        except OSError:
            continue
        for e in level1:
            sc = _dir_score(e.name, names)
            if sc >= 0.6:
                found.append((sc, e.path))
            elif root.lower() in (os.environ.get("LOCALAPPDATA", "").lower(), os.environ.get("APPDATA", "").lower()) \
                    or root.lower().endswith("my games"):
                try:                                      # publisher folders: AppData\CD Projekt Red\Cyberpunk 2077
                    for e2 in os.scandir(e.path):
                        if e2.is_dir() and _dir_score(e2.name, names) >= 0.8:
                            found.append((_dir_score(e2.name, names) - 0.05, e2.path))
                except OSError:
                    pass
    if root_dir and os.path.isdir(root_dir):
        found.append((0.5, root_dir))
    found.sort(key=lambda x: -x[0])
    # If an exact folder match exists (e.g. FF7 Remake), drop partial sibling matches (e.g. FF7 Rebirth)
    if found and found[0][0] >= 0.99:
        found = [(sc, p) for sc, p in found if sc >= 0.9 or (root_dir and os.path.normcase(p) == os.path.normcase(root_dir))]
    return [p for _, p in found[:6]]


def _file_score(name):
    n = name.lower()
    if n in ("gameusersettings.ini", "usersettings.json"):
        return 3.0
    if n in ("engine.ini", "scalability.ini"):
        return 1.5
    return 1.0 + (0.5 if re.search(r"(?i)video|graphic|display|render|quality", n) else 0)


def find_files(game_name, exe_path=None, root_dir=None, limit=6):
    files = []
    for d in _candidate_dirs(game_name, exe_path, root_dir):
        walked = 0
        is_install = root_dir and os.path.normcase(d) == os.path.normcase(root_dir)
        for dp, dn, fn in os.walk(d):
            depth = dp[len(d):].count(os.sep)
            if depth >= (2 if is_install else 5):
                dn[:] = []
            dn[:] = [x for x in dn if not re.search(r"(?i)^(logs?|crash|cache|shadercache|backup|screenshots|"
                                                    r"saves?|savegames?|mods?|binaries|content|paks?|movies)$", x)]
            for f in fn:
                walked += 1
                if not f.lower().endswith(EXTS) or not NAME_RE.search(f) or BAD_NAME_RE.search(f):
                    continue
                p = os.path.join(dp, f)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                if 0 < st.st_size <= MAX_FILE:
                    files.append((_file_score(f), st.st_mtime, p))
            if walked > 4000:
                break
    files.sort(key=lambda x: (-x[0], -x[1]))
    out, seen = [], set()
    for _, _, p in files:
        if p.lower() not in seen:
            seen.add(p.lower())
            out.append(p)
        if len(out) >= limit:
            break
    return out


# ------------------------------------------------------------------ parsing
def _flatten(obj, prefix, out):
    if len(out) >= MAX_KEYS:
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            _flatten(v, f"{prefix}{k}/" if not isinstance(v, (str, int, float, bool)) or v is None else f"{prefix}{k}", out)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            if isinstance(v, dict):
                label = next((str(v[k]) for k in ("name", "key", "id", "group_name") if k in v and
                              isinstance(v[k], (str, int))), str(i))
                if "value" in v and isinstance(v["value"], (str, int, float, bool)):
                    out[f"{prefix}{label}"] = v["value"]
                else:
                    _flatten({kk: vv for kk, vv in v.items() if kk not in ("name", "key", "id", "group_name")},
                             f"{prefix}{label}/", out)
            elif isinstance(v, (str, int, float, bool)) and len(obj) <= 8:
                out[f"{prefix.rstrip('/')}[{i}]"] = v
    elif obj is not None:
        out[prefix.rstrip("/")] = obj


def parse_file(path):
    with open(path, "rb") as f:
        raw = f.read(MAX_FILE)
    for enc in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            text = raw.decode(enc)
            if "\x00" not in text[:200]:
                break
        except UnicodeDecodeError:
            continue
    else:
        return {}
    vals = {}
    low = path.lower()
    if low.endswith(".json") or text.lstrip()[:1] in "{[" and not low.endswith((".ini", ".cfg")):
        try:
            _flatten(json.loads(text), "", vals)
        except ValueError:
            vals = {}
    if not vals and low.endswith(".xml"):
        for m in re.finditer(r'<(\w+)\b[^>]*?\b(?:name|key|id)="([^"]{1,80})"[^>]*?\bvalue="([^"]{0,120})"', text):
            vals[f"{m.group(1)}/{m.group(2)}"] = m.group(3)
        for m in re.finditer(r"<(\w+)>([^<>\n]{1,80})</\1>", text):
            vals.setdefault(m.group(1), m.group(2).strip())
    if not vals:
        sect = ""
        for line in text.splitlines():
            s = line.strip()
            if not s or s[0] in ";#/":
                continue
            if s.startswith("[") and s.endswith("]"):
                sect = s[1:-1].strip()
                continue
            m = re.match(r'^([\w.\-/\[\]]{1,80})\s*(?:=|:|\s)\s*"?([^"\r\n]{0,120})"?\s*$', s)
            if m:
                vals[f"{sect}.{m.group(1)}" if sect else m.group(1)] = m.group(2).strip()
            if len(vals) >= MAX_KEYS:
                break
    clean = {}
    for k, v in vals.items():
        last = re.split(r"[./]", str(k))[-1]
        if NOISE_RE.search(last) or isinstance(v, (dict, list)):
            continue
        v = str(v).lower() if isinstance(v, bool) else str(v)
        if len(v) <= 120:
            clean[str(k)[:160]] = v
    return clean


# ------------------------------------------------------------------ per game, per session
def _load_map():
    try:
        with open(paths.DATA / MAP_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_map(m):
    try:
        tmp = paths.DATA / f"{MAP_FILE}.{os.getpid()}.{threading.get_ident()}.tmp"     # unique: two writers can't collide
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(m, f, indent=1)
        os.replace(tmp, paths.DATA / MAP_FILE)
    except OSError:
        pass


def files_for(game_key, game_name, exe_path=None, root_dir=None):
    """The game's settings files, found once and remembered (looked for again if they vanish, or after 30 days)."""
    m = _load_map()
    e = m.get(game_key)
    if e and time.time() - e.get("ts", 0) < 30 * 86400 and e.get("files") and all(os.path.exists(p) for p in e["files"]):
        return e["files"]
    files = find_files(game_name, exe_path, root_dir)
    m[game_key] = {"ts": time.time(), "files": files}
    _save_map(m)
    return files


def snapshot(folder, game_key, game_name, exe_path=None, root_dir=None):
    """Read the game's settings files into <session>/settings.json. Returns the file names, or []."""
    try:
        files = files_for(game_key, game_name, exe_path, root_dir)
    except Exception:
        log.exception("settings file search failed")
        return []
    out = []
    for p in files:
        try:
            vals = parse_file(p)
            if vals:
                out.append({"path": p, "name": os.path.basename(p), "mtime": os.path.getmtime(p), "values": vals})
        except Exception:
            log.warning("couldn't read settings file %s", p, exc_info=True)
    if not out:
        return []
    with open(os.path.join(folder, "settings.json"), "w", encoding="utf-8") as f:
        json.dump({"ts": time.time(), "files": out}, f, separators=(",", ":"))
    return [x["name"] for x in out]


def load(folder):
    try:
        with open(os.path.join(folder, "settings.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def diff(prev, cur, limit=40):
    """What changed between two snapshots -> [{"file", "key", "from", "to", "cat", "name", "from_txt", "to_txt"}].
    cat: 'graphics' (can change performance), 'display' (calibration: brightness, paper white... changes the look,
    not the cost) or 'other' (accessibility, input, audio, gameplay, network IDs: left out of everything that
    measures performance). A file present in only one of them is skipped (it's the search finding a different file,
    not you changing a setting)."""
    if not prev or not cur:
        return []
    pf = {f["path"].lower(): f["values"] for f in prev.get("files", [])}
    out = []
    for f in cur.get("files", []):
        old = pf.get(f["path"].lower())
        if old is None:
            continue
        new = f["values"]
        for k in sorted(set(old) | set(new)):
            a, b = old.get(k), new.get(k)
            if a != b:
                out.append(describe({"file": f["name"], "key": k, "from": a if a is not None else "not set",
                                     "to": b if b is not None else "removed"}))
                if len(out) >= limit * 3:
                    break
    out = _merge_resolution(out)
    # what matters first: graphics, then display calibration, then the rest
    order = {"graphics": 0, "display": 1, "other": 2}
    out.sort(key=lambda c: order.get(c["cat"], 3))
    return out[:limit]


# ------------------------------------------------------------------ what a setting is, in plain words
OTHER_RE = re.compile(r"(?i)(accessib|sticky_?keys|filter_?keys|toggle_?keys|difficult|gameplay|subtitle|caption|"
                      r"language|locali[sz]|audio|volume|sound|music|voice|dialog|speaker|surround|controller|gamepad|"
                      r"\binput|mouse|keyboard|sensitiv|invert|vibrat|haptic|rumble|trigger_?effect|keybind|binding|"
                      r"crosshair|reticle|\bhud\b|\bui_|^ui|tutorial|hint|notif|camera_?shake|head_?bob|aim_?assist|"
                      r"clientid|cachedclient|netdriver|network|server|region|matchmak|crossplay|privacy|consent|"
                      r"analytics|telemetry|newsfeed|marketing|photo_?mode|streamer|spoiler|colou?r_?blind|"
                      r"text_?size|font|chat|social|friend|party|achievement|benchmark_?(results?|history)|"
                      r"lastuser|^slot|^profile$|onboarding|firstrun|first_?launch|eula|introvideo|intro_?movie)")
CALIB_RE = re.compile(r"(?i)(brightness|gamma|paper_?white|nits|contrast|calibrat|luminance|max_?lum|min_?lum|"
                      r"saturation|black_?(level|point)|white_?(level|point)|hdr_?(peak|white|bright))")
GFX_RE = re.compile(r"(?i)(qualit|shadow|textur|reflect|\bssr|ambient|occlusion|\bao\b|ssao|hbao|illumin|\bgi\b|lumen|"
                    r"nanite|ray_?trac|raytrac|path_?trac|\brt_|^rt|dlss|dlaa|\bfsr|xess|\btsr|upscal|super_?res|"
                    r"frame_?gen|framegeneration|dlssg|reflex|low_?latency|resolution|screen_?percent|render_?scale|"
                    r"anti_?alias|antialias|\btaa|msaa|fxaa|smaa|sharpen|vsync|v_?sync|frame_?rate|framerate|fps|"
                    r"foliage|grass|\blod|view_?dist|draw_?dist|distance|effects|\bvfx|particle|post_?process|bloom|"
                    r"depth_?of_?field|\bdof|motion_?blur|volumetric|fog|cloud|water|tessell|anisotrop|filtering|"
                    r"detail|density|crowd|hair|physics|mesh|geometry|contact_?shadow|caustic|subsurface|\bsss|"
                    r"lens_?flare|film_?grain|grain|chromatic|vignette|\bhdr|window_?mode|fullscreen|full_?screen|"
                    r"borderless|preset|scalability|dynamic_?res|\bvrs|variable_?rate|field_?of_?view|\bfov|"
                    r"crowd|npc_?density|traffic|screen_?space|global_?illum|path_?trac|denois|ray_?recon|"
                    r"\bdlss_?d|nvidia|amd_|intel_|graphics|video|render|display_?mode|monitor|refresh|hz$)")
GFX_SECTION_RE = re.compile(r"(?i)(scalabilitygroups|systemsettings|/graphics/|graphics\.|^graphics|/video/|video\.|"
                            r"renderer|rendering|/display/|gfx)")

UE_SG = {"ResolutionQuality": "Render resolution", "ViewDistanceQuality": "View distance",
         "AntiAliasingQuality": "Anti-aliasing", "ShadowQuality": "Shadows", "GlobalIlluminationQuality":
         "Global illumination", "ReflectionQuality": "Reflections", "PostProcessQuality": "Post-processing",
         "TextureQuality": "Textures", "EffectsQuality": "Effects", "FoliageQuality": "Foliage",
         "ShadingQuality": "Shading", "LandscapeQuality": "Landscape"}
FRIENDLY = {"busevsync": "V-Sync", "framerat_limit": "Frame rate limit", "frameratelimit": "Frame rate limit",
            "fullscreenmode": "Window mode", "lastconfirmedfullscreenmode": "Window mode",
            "preferredfullscreenmode": "Window mode", "busedynamicresolution": "Dynamic resolution",
            "busehdrdisplayoutput": "HDR", "hdrdisplayoutputnits": "HDR peak brightness", "hdrmodes": "HDR",
            "windowmode": "Window mode", "dlss": "DLSS", "dlss_framegen": "DLSS frame generation",
            "dlssframegen": "DLSS frame generation", "rayreconstruction": "Ray reconstruction",
            "maxmonitorbrightness": "Peak brightness", "paperwhitelevel": "Paper white", "resolution": "Resolution",
            "screenpercentage": "Render resolution", "r.screenpercentage": "Render resolution",
            "audiofocus": "Audio focus", "gamedifficulty": "Difficulty", "vsync": "V-Sync", "maxfps": "Frame rate limit",
            "fov": "Field of view", "fieldofview": "Field of view"}
UE_LEVELS = {"0": "Low", "1": "Medium", "2": "High", "3": "Epic", "4": "Cinematic"}
UE_WINDOW = {"0": "Fullscreen", "1": "Borderless window", "2": "Windowed"}


def _leaf(k):
    return re.split(r"[./]", k.strip("/"))[-1] or k


def category(key):
    leaf = _leaf(key)
    if OTHER_RE.search(leaf) or OTHER_RE.search(key.split(".")[0]):
        return "other"
    if CALIB_RE.search(leaf):
        return "display"
    if GFX_RE.search(leaf) or leaf.startswith(("sg.", "r.")) or re.match(r"^(sg|r)\.", key.split(".", 1)[-1]):
        return "graphics"
    if GFX_SECTION_RE.search(key):
        return "graphics"
    return "other"


def friendly_name(key):
    leaf = _leaf(key)
    m = re.search(r"(?i)\bsg\.(\w+)$", key)
    if m and m.group(1) in UE_SG:
        return UE_SG[m.group(1)]
    if leaf in UE_SG:
        return UE_SG[leaf]
    low = leaf.lower()
    if low in FRIENDLY:
        return FRIENDLY[low]
    m = re.search(r"(?i)\br\.([\w.]+)$", key)               # an Unreal console variable: r.Lumen.Reflections...
    if m:
        return "r." + m.group(1)
    s = re.sub(r"^(b|sg|r|f|i|n|m_)(?=[A-Z])", "", leaf)
    s = re.sub(r"[_]+", " ", s)
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", s)
    s = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", " ", s).strip()
    words = s.split()
    keep_caps = {"DLSS", "FSR", "XESS", "TAA", "HDR", "RT", "AO", "SSR", "FPS", "FOV", "LOD", "DLAA", "VRS", "GI", "MSAA", "TSR"}
    out = [w if w.upper() in keep_caps and w.isupper() else w.lower() for w in words]
    if out:
        out[0] = out[0] if out[0].isupper() else out[0].capitalize()
    return " ".join(out) or leaf


def friendly_value(key, v):
    if v in (None, "not set", "removed"):
        return "default"
    s = str(v).strip()
    leaf = _leaf(key).lower()
    if re.search(r"(?i)\bsg\.\w+quality$", key) or (leaf.endswith("quality") and "scalabilitygroups" in key.lower()):
        if leaf == "resolutionquality":
            try:
                return f"{float(s):g}%"
            except ValueError:
                return s
        return UE_LEVELS.get(s.split(".")[0], s)
    if "fullscreenmode" in leaf:
        return UE_WINDOW.get(s, s)
    if leaf in ("frameratelimit", "maxfps"):
        try:
            f = float(s)
            return "Unlimited" if f <= 0 else f"{f:g} fps"
        except ValueError:
            return s
    low = s.lower()
    if low in ("true", "1") and (leaf.startswith("b") or "enable" in leaf or leaf in ("vsync",)):
        return "On"
    if low == "true":
        return "On"
    if low in ("false", "none"):
        return "Off"
    if re.fullmatch(r"-?\d+\.\d+", s):
        return f"{float(s):g}"
    if re.fullmatch(r"[A-Z][a-z]+(?:[A-Z][a-z]+)+", s):        # BorderlessWindowed -> Borderless windowed
        w = re.findall(r"[A-Z][a-z]+", s)
        return " ".join([w[0]] + [x.lower() for x in w[1:]])
    return s.replace("_", " ")


def describe(c):
    c["cat"] = category(c["key"])
    c["name"] = friendly_name(c["key"])
    c["from_txt"] = friendly_value(c["key"], c["from"])
    c["to_txt"] = friendly_value(c["key"], c["to"])
    if c["from_txt"] == c["to_txt"]:                 # 'not set' -> default value written out: not a real change
        c["cat"] = "other"
    return c


def _merge_resolution(changes):
    """ResolutionSizeX + ResolutionSizeY in the same file -> one 'Resolution 2560×1440 -> 3840×2160' line."""
    xs = {(c["file"], c["key"][:-1]): c for c in changes if re.search(r"(?i)resolutionsize?x$", c["key"])}
    out, used = [], set()
    for c in changes:
        if re.search(r"(?i)resolutionsize?y$", c["key"]) and (c["file"], c["key"][:-1]) in xs:
            x = xs[(c["file"], c["key"][:-1])]
            used.add(id(x))
            out.append({"file": c["file"], "key": c["key"][:-1], "cat": "graphics", "name": "Resolution",
                        "from": f"{x['from']}x{c['from']}", "to": f"{x['to']}x{c['to']}",
                        "from_txt": "default" if x["from"] == "not set" else f"{x['from']}×{c['from']}",
                        "to_txt": "default" if x["to"] == "removed" else f"{x['to']}×{c['to']}"})
        else:
            out.append(c)
    return [c for c in out if id(c) not in used]


def graphics_only(changes):
    """The changes that can affect performance (old sessions: re-classified on the fly)."""
    out = []
    for c in changes or []:
        if "cat" not in c:
            c = describe(dict(c))
        if c["cat"] == "graphics":
            out.append(c)
    return out


def pretty_key(k):
    """'/graphics/advanced/DLSS_FrameGen' -> 'DLSS FrameGen'; 'ScalabilityGroups.sg.ShadowQuality' -> 'ShadowQuality'"""
    last = re.split(r"[./]", k.strip("/"))[-1] or k
    last = re.sub(r"^(sg|r|b|f|i|n|m_)(?=[A-Z])", "", last)
    return re.sub(r"[_]+", " ", last).strip()


# ------------------------------------------------------------------ before the game starts
def snapshot_start(folder, game_key):
    """Settings as they were when the game started, from the files already found for this game (no search, so it's
    a few small reads while the game loads). Lets a session that changed settings part-way through be told apart."""
    e = _load_map().get(game_key) or {}
    out = []
    for p in e.get("files") or []:
        try:
            vals = parse_file(p)
            if vals:
                out.append({"path": p, "name": os.path.basename(p), "mtime": os.path.getmtime(p), "values": vals})
        except Exception:
            pass
    if not out:
        return False
    with open(os.path.join(folder, "settings_start.json"), "w", encoding="utf-8") as f:
        json.dump({"ts": time.time(), "files": out}, f, separators=(",", ":"))
    return True


def load_start(folder):
    try:
        with open(os.path.join(folder, "settings_start.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


# ------------------------------------------------------------------ the setup, in a few words
UPSCALE_MODES = [("ultra performance", "Ultra Performance"), ("ultraperformance", "Ultra Performance"),
                 ("ultra quality", "Ultra Quality"), ("ultraquality", "Ultra Quality"), ("performance", "Performance"),
                 ("balanced", "Balanced"), ("quality", "Quality"), ("dlaa", "DLAA"), ("native", "Native AA"),
                 ("nativeaa", "Native AA"), ("auto", "Auto")]
UPSCALER_RE = re.compile(r"(?i)(dlss|fsr|xess|tsr|upscal|super_?resolution|supersampling)")
NOT_UPSCALER_RE = re.compile(r"(?i)(frame_?gen|dlssg|framegeneration|ray_?recon|\brr\b|sharp|preset|version|dll|"
                             r"reflex|lowlatency|enabled_?count)")
HDR_RE = re.compile(r"(?i)(^|[^a-z])(b?use)?_?hdr(display(output)?|_?output|_?enabled|_?mode|_?on)?$|^b?hdr")
RT_RE = re.compile(r"(?i)(ray_?trac|raytrac|path_?trac|pathtrac|\brt_?(quality|mode|enabled|on)\b)")
TRUE = {"1", "true", "on", "yes", "enabled"}
FALSE = {"0", "false", "off", "no", "disabled", "none"}


def _res_label(w, h):
    if not w or not h:
        return None
    w, h = int(w), int(h)
    named = {(3840, 2160): "4K", (2560, 1440): "1440p", (1920, 1080): "1080p", (5120, 2880): "5K", (7680, 4320): "8K",
             (1280, 720): "720p"}
    return named.get((w, h), f"{w}×{h}")


def setup(snap, frames_summary=None, display_info=None):
    """The things that decide frame rate, as short labels: resolution, upscaler and its mode, frame generation, HDR,
    ray tracing, and the monitor. Read from the settings files where the game names them plainly, and from what
    was measured (frame generation, the monitor) where it doesn't. Returns {"items": {...}, "label", "key"}."""
    vals = {}
    for f in (snap or {}).get("files") or []:
        for k, v in f["values"].items():
            vals[k] = str(v)
    last = {k: re.split(r"[./]", k.strip("/"))[-1] for k in vals}
    items = {}
    # resolution the game renders at (before upscaling): Unreal's ResolutionSizeX/Y, or Width/Height pairs
    w = h = None
    for k, l in last.items():
        ll = l.lower()
        if re.match(r"(?i)^(resolutionsize|screenresolution|resolution)_?x$", l) or ll in ("resolutionwidth", "screenwidth", "fullscreenwidth", "width"):
            if "desired" not in k.lower() and vals[k].isdigit():
                w = w or vals[k]
        if re.match(r"(?i)^(resolutionsize|screenresolution|resolution)_?y$", l) or ll in ("resolutionheight", "screenheight", "fullscreenheight", "height"):
            if "desired" not in k.lower() and vals[k].isdigit():
                h = h or vals[k]
        if ll in ("resolution", "screenresolution", "fullscreenresolution") and not w:
            m = re.match(r"^\s*(\d{3,5})\s*[x×*, ]\s*(\d{3,5})", vals[k])
            if m:
                w, h = m.group(1), m.group(2)
    fs_mode = next((vals[k].strip() for k, l in last.items() if l.lower() == "fullscreenmode"), None)
    unreal_stub = (w == "1280" and h == "720" and fs_mode == "1"
                   and display_info and (display_info.get("width") or 0) > 1280)
    if w and h and not unreal_stub and 320 <= int(w) <= 16000 and 200 <= int(h) <= 9000:
        items["resolution"] = _res_label(w, h)
    elif display_info and display_info.get("width"):
        items["resolution"] = _res_label(display_info["width"], display_info["height"])
        items["resolution_from"] = "monitor"
    # upscaler and mode, when a setting says it in words
    up = None
    for k, l in last.items():
        if not UPSCALER_RE.search(l) or NOT_UPSCALER_RE.search(l):
            continue
        v = vals[k].strip().lower().replace("_", " ")
        tech = next((t for t in ("DLSS", "FSR", "XeSS", "TSR") if t.lower() in (l + " " + v).lower()), None)
        mode = next((nice for word, nice in UPSCALE_MODES if word in v.replace("-", " ")), None)
        if mode:
            up = f"{tech or 'Upscaler'} {mode}" if mode != "DLAA" else "DLAA"
            break
        if v in TRUE and tech and not up:
            up = f"{tech} on"
        if v in FALSE and tech and not up:
            up = f"{tech} off"
    if up:
        items["upscaler"] = up
    # frame generation: measured beats any setting
    fg = (frames_summary or {}).get("frame_gen")
    if fg and fg.get("factor"):
        items["frame_gen"] = f"FG {fg['factor']:g}x"
    elif frames_summary:
        items["frame_gen"] = "No FG"
    # HDR and ray tracing, when the files say so
    for k, l in last.items():
        v = vals[k].strip().lower()
        ll = l.lower()
        if "hdr" in ll and HDR_RE.search(l) and "nits" not in ll and "calib" not in ll and "hdr10plus" not in ll:
            if v in TRUE or (v not in FALSE and any(w in v for w in ("hdr", "pq", "scrgb", "dolby"))):
                items["hdr"] = "HDR"
                break
            if v in FALSE:
                items.setdefault("hdr", "SDR")
    for k, l in last.items():
        if RT_RE.search(l):
            v = vals[k].strip().lower()
            pt = "path" in l.lower()
            if v in TRUE or (v.isdigit() and int(v) > 0 and not pt and "quality" in l.lower()):
                items["rt"] = "Path tracing" if pt else "Ray tracing"
                if pt:
                    break
            elif v in TRUE and pt:
                items["rt"] = "Path tracing"
                break
    d = display_info or {}
    if d.get("hz"):
        nm = d.get("name") if d.get("name") and not re.search(r"(?i)generic", d.get("name")) else "Monitor"
        items["display"] = f"{nm} {d['hz']:g} Hz"
    order = ("resolution", "upscaler", "frame_gen", "hdr", "rt", "display")
    label = [items[k] for k in order if items.get(k)]
    key = "|".join(str(items.get(k) or "") for k in order)
    return {"items": {k: items[k] for k in order if items.get(k)}, "label": label, "key": key,
            "from_monitor": bool(items.get("resolution_from"))}
