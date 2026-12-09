"""Update DLSS from the game page: copies the newest DLSS Super Resolution, Ray Reconstruction and Frame
Generation DLLs from RHI's download cache into a game, backing up each original the way RHI does
(<file>.original next to it), so RHI's own "Restore DLSS/SL" still puts the game back.

What it reads from RHI (%LOCALAPPDATA%\\RHI):
  dlss_manifest.json                  the versions RHI offers, with their download links
  DLSS | DLSS-D | DLSS-G\\<version>\\   RHI's cached DLLs (a missing version is downloaded into the same place,
                                      in RHI's own layout, so RHI can use it too)
  dlss_trusted_paths.json             where RHI found each game's DLSS files
Nothing else of RHI's is written. Streamline is deliberately left alone, and only files the game already has
are replaced: nothing new is added to a game. Which games to update is always the user's choice, one game at a time."""
import hashlib
import json
import logging
import os
import re
import shutil
import tempfile
import threading
import time
import urllib.request
import zipfile

from . import paths, winapi

log = logging.getLogger("gamelogger.dlssupdate")

RHI = os.path.join(os.environ.get("LOCALAPPDATA", ""), "RHI")
SCAN_CACHE = paths.DATA / "dlss_paths.json"
SCAN_BUDGET_S = 8.0

# kind, file in the game, RHI cache folder, manifest key, dlss_trusted_paths key, label
KINDS = (
    ("sr", "nvngx_dlss.dll", "DLSS", "dlss", "DlssPath", "Super Resolution"),
    ("rr", "nvngx_dlssd.dll", "DLSS-D", "dlssd", "DlssdPath", "Ray Reconstruction"),
    ("fg", "nvngx_dlssg.dll", "DLSS-G", "dlssg", "DlssgPath", "Frame Generation"),
)
BY_KIND = {k[0]: k for k in KINDS}
BY_FILE = {k[1]: k for k in KINDS}

_lock = threading.Lock()
_busy = {}          # game key -> what it's doing right now
_last = {}          # game key -> outcome of the last update / restore
_sig_cache = {}     # (path, size, mtime) -> True/False


# ---------------------------------------------------------------- versions
def _vt(v):
    """'310.9.16' / '310.9.16.0' -> (310, 9, 16, 0); None if it isn't a plain version."""
    out = []
    for p in str(v or "").strip().split("."):
        if not p.isdigit():
            return None
        out.append(int(p))
    if not out:
        return None
    return tuple((out + [0, 0, 0, 0])[:4])


def _vs(v):
    t = _vt(v)
    if not t:
        return v
    return ".".join(str(x) for x in (t[:3] if t[3] == 0 else t))


def _manifest():
    try:
        with open(os.path.join(RHI, "dlss_manifest.json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def latest(kind, man=None):
    """(version, download url or None) of the newest release RHI offers for this kind."""
    _k, fname, folder, mkey, _t, _l = BY_KIND[kind]
    best = None
    for e in (man if man is not None else _manifest()).get(mkey) or []:
        t = _vt(e.get("version"))
        if t and (best is None or t > best[0]):
            best = (t, e.get("version"), e.get("url"))
    cdir = os.path.join(RHI, folder)        # fall back to (or top up with) what's already in RHI's cache
    try:
        for d in os.listdir(cdir):
            t = _vt(d)
            if t and os.path.isfile(os.path.join(cdir, d, fname)) and (best is None or t > best[0]):
                best = (t, d, None)
    except OSError:
        pass
    return (best[1], best[2]) if best else (None, None)


def cached_path(kind, version):
    _k, fname, folder, _m, _t, _l = BY_KIND[kind]
    return os.path.join(RHI, folder, version, fname)


# ---------------------------------------------------------------- signatures and downloads
def signed_by_nvidia(path):
    """True if Windows says the DLL has a valid Authenticode signature from NVIDIA."""
    try:
        st = os.stat(path)
    except OSError:
        return False
    ck = (os.path.normcase(path), st.st_size, int(st.st_mtime))
    if ck in _sig_cache:
        return _sig_cache[ck]
    lit = path.replace("'", "''")
    cmd = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; $s = Get-AuthenticodeSignature -LiteralPath '" + lit +
           "'; \"$($s.Status)|$($s.SignerCertificate.Subject)\"")
    rc, out = winapi.run_quiet(["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd], timeout=40,
                               encoding="utf-8")
    line = (out or "").strip().splitlines()[-1] if (out or "").strip() else ""
    status, _, subject = line.partition("|")
    ok = rc == 0 and status.strip() == "Valid" and "NVIDIA" in subject.upper()
    if not ok:
        log.warning("signature check failed for %s: %s", path, line or out)
    _sig_cache[ck] = ok
    return ok


def _download(kind, version, url, progress=None):
    """Fetch one version from RHI's download link into RHI's cache (its own layout). Returns the cached path."""
    _k, fname, _folder, _m, _t, label = BY_KIND[kind]
    dest = cached_path(kind, version)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="gl-dlss-") as tmp:
        zp = os.path.join(tmp, "dl.zip")
        req = urllib.request.Request(url, headers={"User-Agent": "GameLogger"})
        with urllib.request.urlopen(req, timeout=60) as r, open(zp, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            got = 0
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                got += len(chunk)
                if progress:
                    progress(f"Downloading {label} {_vs(version)}" +
                             (f" ({got * 100 // total}%)" if total else f" ({got >> 20} MB)"))
        with zipfile.ZipFile(zp) as z:
            member = next((n for n in z.namelist() if os.path.basename(n).lower() == fname), None)
            if not member:
                raise ValueError(f"RHI's download for {label} {_vs(version)} doesn't contain {fname}")
            out = os.path.join(tmp, fname)
            with z.open(member) as src, open(out, "wb") as dst:
                shutil.copyfileobj(src, dst)
        if not signed_by_nvidia(out):
            raise ValueError(f"The downloaded {label} {_vs(version)} isn't signed by NVIDIA, so it wasn't used")
        part = dest + ".gl-part"
        shutil.copyfile(out, part)
        os.replace(part, dest)
    return dest


# ---------------------------------------------------------------- finding the game's DLSS files
def _norm(p):
    return os.path.normcase(os.path.normpath(p))


def _under(p, root):
    return bool(p and root) and _norm(p).startswith(_norm(root).rstrip("\\/") + os.sep)


def _from_rhi(root):
    try:
        with open(os.path.join(RHI, "dlss_trusted_paths.json"), encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return []
    found = {}
    for entry in (data or {}).values():
        if not isinstance(entry, dict):
            continue
        for kind, _f, _d, _m, tkey, _l in KINDS:
            p = entry.get(tkey)
            if p and _under(p, root) and os.path.isfile(p):
                found[_norm(p)] = (kind, os.path.normpath(p))
    return [{"kind": k, "path": p} for k, p in found.values()]


# folders whose DLSS files aren't the game's own: other tools' own runtime and host folders, and backups / set-aside
# copies (someone's "_Removed" or "backup" folder): Update DLSS must never treat those as the game's files
NOT_GAME_DIRS = re.compile(r"(?i)-runtime$|-host$|backup|removed|\.bak$")    # not "_*": WoW's _retail_


def _game_own(p, root):
    """False for a file inside one of those folders (anywhere below the game folder)."""
    try:
        rel = os.path.relpath(p, root)
    except ValueError:
        return True
    return not any(NOT_GAME_DIRS.search(part) for part in rel.split(os.sep)[:-1])


def _scan(root):
    found, t0 = [], time.time()
    base = root.rstrip("\\/").count(os.sep)
    for d, dirs, files in os.walk(root):
        if time.time() - t0 > SCAN_BUDGET_S:
            log.info("DLSS scan of %s stopped after %.0f s", root, SCAN_BUDGET_S)
            break
        dirs[:] = [x for x in dirs if not NOT_GAME_DIRS.search(x)]
        if d.count(os.sep) - base >= 10:
            dirs[:] = []
        for f in files:
            k = BY_FILE.get(f.lower())
            if k:
                found.append({"kind": k[0], "path": os.path.join(d, f)})
    return found


def _load_scans():
    try:
        return json.loads(SCAN_CACHE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def targets(key, root, rescan=False):
    """([{kind, path}], source) - RHI's record of the game's DLSS files if it has one, otherwise a search of
    the game folder (remembered, so the game page doesn't search every time)."""
    if not root or not os.path.isdir(root):
        return [], None
    rhi = [t for t in _from_rhi(root) if _game_own(t["path"], root)]
    if rhi:
        return rhi, "rhi"
    scans = _load_scans()
    c = scans.get(key)
    if (not rescan and c and _norm(c.get("root") or "") == _norm(root)
            and all(os.path.isfile(t["path"]) for t in c.get("files") or [])):
        return [t for t in c.get("files") or [] if _game_own(t["path"], root)], "scan"
    files = _scan(root)
    scans[key] = {"root": root, "files": files, "at": time.time()}
    try:
        SCAN_CACHE.parent.mkdir(parents=True, exist_ok=True)
        SCAN_CACHE.write_text(json.dumps(scans, indent=1), encoding="utf-8")
    except OSError:
        pass
    return files, "scan"


def game_running(root):
    """True if any running program lives inside the game's folder (its DLLs would be locked)."""
    if not root:
        return False
    try:
        import psutil
    except ImportError:
        return False
    for p in psutil.process_iter(["exe"]):
        try:
            if _under(p.info.get("exe"), root):
                return True
        except Exception:
            continue
    return False


# ---------------------------------------------------------------- status for the game page
_AC = ((r"(?i)^(easyanticheat.*|eac(_.*)?|start_protected_game\.exe)$", "Easy Anti-Cheat"),
       (r"(?i)^(battleye|beservice.*|.*_be\.exe)$", "BattlEye"),
       (r"(?i)^(vanguard|vgc\.exe)$", "Riot Vanguard"),
       (r"(?i)^(.*anti-?cheat.*|xigncode.*|gameguard|nprotect.*|ricochet.*|faceit.*)$", "anti-cheat"))
_ac_cache = {}


def anti_cheat(root):
    """Name of the anti-cheat a game folder ships with (top two folder levels), or None. Cached per folder."""
    if not root or not os.path.isdir(root):
        return None
    if root in _ac_cache:
        return _ac_cache[root]
    found = None
    try:
        names = []
        for e in os.scandir(root):
            names.append(e.name)
            if e.is_dir(follow_symlinks=False):
                try:
                    names += [x.name for x in os.scandir(e.path)][:400]
                except OSError:
                    pass
        found = next((label for rx, label in _AC for n in names if re.match(rx, n)), None)
    except OSError:
        pass
    _ac_cache[root] = found
    return found


def status(key, root, playing_now=False, rescan=False):
    out = {"installed": os.path.isdir(RHI), "known": bool(root and os.path.isdir(root)), "root": root,
           "busy": _busy.get(key), "last": _last.get(key)}
    if not out["installed"] or not out["known"]:
        return out
    out["anti_cheat"] = anti_cheat(root)
    man = _manifest()
    lat = {k: latest(k, man) for k in BY_KIND}
    out["latest"] = {k: _vs(v[0]) if v[0] else None for k, v in lat.items()}
    try:
        out["manifest_at"] = os.path.getmtime(os.path.join(RHI, "dlss_manifest.json"))
    except OSError:
        out["manifest_at"] = None
    tg, src = targets(key, root, rescan=rescan)
    rows = []
    for t in sorted(tg, key=lambda x: ([k[0] for k in KINDS].index(x["kind"]), x["path"].lower())):
        k = BY_KIND[t["kind"]]
        cur = winapi.file_version(t["path"])
        new = lat[t["kind"]][0]
        orig = t["path"] + ".original"
        has_orig = os.path.isfile(orig)
        rows.append({
            "kind": t["kind"], "label": k[5], "path": t["path"],
            "rel": os.path.relpath(t["path"], root),
            "version": _vs(cur) if cur else None, "latest": _vs(new) if new else None,
            "old": bool(new and _vt(cur) and _vt(new) > _vt(cur)) or bool(new and not _vt(cur)),
            "backup": has_orig,
            "backup_empty": bool(has_orig and os.path.getsize(orig) == 0),   # RHI's "added, wasn't there" marker
            "backup_version": (_vs(winapi.file_version(orig)) if has_orig and os.path.getsize(orig) else None),
        })
    out.update(source=src, files=rows, any_old=any(r["old"] for r in rows), any_backup=any(r["backup"] for r in rows),
               running=bool(playing_now or game_running(root)))
    return out


# ---------------------------------------------------------------- actions
def _sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _friendly(e, path):
    if isinstance(e, PermissionError):
        return f"Windows wouldn't let GameLogger change {os.path.basename(path)} (is the game or RHI using it?)"
    return str(e)


def _do_update(key, root):
    changed, failed = [], []
    try:
        if game_running(root):
            raise ValueError("Close the game first: its DLSS files are in use")
        man = _manifest()
        tg, _src = targets(key, root)
        if not tg:
            raise ValueError("No DLSS files found in this game")
        for t in tg:
            kind, path = t["kind"], t["path"]
            label = BY_KIND[kind][5]
            ver, url = latest(kind, man)
            cur = winapi.file_version(path)
            if not ver or (_vt(cur) and _vt(ver) <= _vt(cur)):
                continue
            try:
                src = cached_path(kind, ver)
                if not os.path.isfile(src):
                    if not url:
                        raise ValueError(f"RHI has no download link for {label} {_vs(ver)}")
                    src = _download(kind, ver, url, progress=lambda m: _busy.__setitem__(key, m))
                _busy[key] = f"Checking {label} {_vs(ver)}"
                if not signed_by_nvidia(src):
                    raise ValueError(f"RHI's cached {label} {_vs(ver)} isn't signed by NVIDIA, so it wasn't used")
                _busy[key] = f"Copying {label} {_vs(ver)}"
                orig = path + ".original"
                if not os.path.exists(orig):            # keep the very first original, like RHI does
                    shutil.copy2(path, orig)
                tmp = path + ".gl-new"
                shutil.copyfile(src, tmp)
                if _sha(tmp) != _sha(src):
                    raise ValueError(f"{label} didn't copy correctly")
                os.replace(tmp, path)
                changed.append({"label": label, "rel": os.path.relpath(path, root), "from": _vs(cur) if cur else "?",
                                "to": _vs(ver)})
                log.info("DLSS update: %s %s -> %s", path, cur, ver)
            except Exception as e:
                log.exception("DLSS update failed for %s", path)
                try:
                    if os.path.exists(path + ".gl-new"):
                        os.remove(path + ".gl-new")
                except OSError:
                    pass
                failed.append({"label": label, "rel": os.path.relpath(path, root), "error": _friendly(e, path)})
        if failed:
            msg = "; ".join(f"{f['label']}: {f['error']}" for f in failed)
        elif changed:
            msg = "Updated " + ", ".join(f"{c['label']} to {c['to']}" for c in changed)
        else:
            msg = "Already up to date"
        _last[key] = {"action": "update", "ok": not failed, "at": time.time(), "changed": changed, "failed": failed,
                      "message": msg}
    except Exception as e:
        log.exception("DLSS update failed")
        _last[key] = {"action": "update", "ok": False, "at": time.time(), "changed": changed, "failed": failed,
                      "message": str(e)}
    finally:
        _busy.pop(key, None)


def start_update(key, root):
    """Start updating this game's DLSS files in the background; poll status() for progress."""
    if not os.path.isdir(RHI):
        raise ValueError("RHI isn't installed, so there's no DLSS cache to copy from")
    if not root or not os.path.isdir(root):
        raise ValueError("GameLogger doesn't know where this game is installed yet")
    if game_running(root):
        raise ValueError("Close the game first: its DLSS files are in use")
    from . import features                  # an RHI list in a format we don't know: don't guess, don't copy
    why = features._rhi_ready()
    if why:
        raise ValueError(why)
    with _lock:
        if key in _busy:
            return {"ok": True, "already": True}
        _busy[key] = "Starting"
    threading.Thread(target=_do_update, args=(key, root), daemon=True, name="dlss-update").start()
    return {"ok": True}


def restore(key, root):
    """Put back the .original files (the same backups RHI's Restore DLSS/SL uses)."""
    if not root or not os.path.isdir(root):
        raise ValueError("GameLogger doesn't know where this game is installed yet")
    if game_running(root):
        raise ValueError("Close the game first: its DLSS files are in use")
    with _lock:
        if key in _busy:
            raise ValueError("An update is still running")
        _busy[key] = "Restoring"
    restored, failed = [], []
    try:
        tg, _src = targets(key, root)
        for t in tg:
            path, label = t["path"], BY_KIND[t["kind"]][5]
            orig = path + ".original"
            if not os.path.isfile(orig):
                continue
            try:
                if os.path.getsize(orig) == 0:      # RHI's marker for "there was no file here before"
                    os.remove(path)
                    os.remove(orig)
                    restored.append({"label": label, "rel": os.path.relpath(path, root), "to": "removed"})
                else:
                    v = winapi.file_version(orig)
                    os.replace(orig, path)
                    restored.append({"label": label, "rel": os.path.relpath(path, root), "to": _vs(v) if v else "original"})
            except Exception as e:
                log.exception("DLSS restore failed for %s", path)
                failed.append({"label": label, "error": _friendly(e, path)})
        if failed:
            msg = "; ".join(f"{f['label']}: {f['error']}" for f in failed)
        elif restored:
            msg = "Put back " + ", ".join(f"{r['label']} {r['to']}" for r in restored)
        else:
            msg = "No backups to put back"
        _last[key] = {"action": "restore", "ok": not failed, "at": time.time(), "changed": restored, "failed": failed,
                      "message": msg}
        return _last[key]
    finally:
        _busy.pop(key, None)
