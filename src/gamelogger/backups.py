"""Smart lightweight backups and selective restore.

Only backs up small, high-value files so disk usage stays tiny (a few MB):
  - config        : GameLogger config.json
  - database      : GameLogger SQLite database (gamelogger.db, safe online copy)
  - afterburner   : MSI Afterburner profile .cfg files (VEN_*.cfg)
  - game_settings : Tracked game graphics settings files + ReShade/RenoDX/Luma .ini files
  - saves         : Rolling latest save file per game (1 slot per game, replaced once per day on game exit)
"""
import json
import logging
import os
import re
import shutil
import sqlite3
import threading
import time
from pathlib import Path

from . import apps, gamesettings, hwlimits, paths, store, winapi

log = logging.getLogger("gamelogger.backups")

BACKUP_ROOT = paths.DATA / "backups"
SNAP_ROOT = BACKUP_ROOT / "snapshots"
SAVE_ROOT = BACKUP_ROOT / "saves"
MAX_SNAPSHOTS = 20
MAX_SETTING_FILE = 512 * 1024      # 512 KB per config file
MAX_SAVE_BYTES_PER_GAME = 50 * 1024 * 1024   # 50 MB hard cap per game's rolling save slot
MAX_SAVE_FILES_PER_GAME = 6

_lock = threading.Lock()
_last_auto_day = None


def _slug(s):
    return re.sub(r"[^A-Za-z0-9]+", "-", str(s or "")).strip("-").lower()[:48] or "game"


def _dir_bytes(p: Path):
    total = 0
    if not p.exists():
        return 0
    for root, _, files in os.walk(p):
        for fn in files:
            try:
                total += os.path.getsize(os.path.join(root, fn))
            except OSError:
                pass
    return total


def _afterburner_running():
    if not winapi.IS_WINDOWS:
        return False
    try:
        rc, out = winapi.run_quiet(["tasklist", "/FI", "IMAGENAME eq MSIAfterburner.exe", "/NH"], timeout=4)
        return rc == 0 and "msiafterburner.exe" in (out or "").lower()
    except Exception:
        return False


# ------------------------------------------------------------------ snapshot creation
def create_snapshot(trigger="manual"):
    """Take a compact snapshot of config, DB, Afterburner profiles, and tracked game graphics settings."""
    with _lock:
        SNAP_ROOT.mkdir(parents=True, exist_ok=True)
        now = time.time()
        sid = time.strftime("%Y-%m-%d_%H%M%S", time.localtime(now))
        dest = SNAP_ROOT / sid
        n = 1
        while dest.exists():
            n += 1
            dest = SNAP_ROOT / f"{sid}-{n}"
        dest.mkdir(parents=True, exist_ok=True)

        parts = {}

        # 1. GameLogger config.json
        if paths.CONFIG_PATH.is_file():
            cdir = dest / "config"
            cdir.mkdir(exist_ok=True)
            shutil.copy2(paths.CONFIG_PATH, cdir / "config.json")
            parts["config"] = {
                "label": "GameLogger settings",
                "files": 1,
                "bytes": (cdir / "config.json").stat().st_size,
            }

        # 2. GameLogger database (safe online SQLite backup)
        if paths.DB_PATH.is_file():
            ddir = dest / "database"
            ddir.mkdir(exist_ok=True)
            dst_db = ddir / "gamelogger.db"
            try:
                src_con = sqlite3.connect(str(paths.DB_PATH), timeout=15)
                dst_con = sqlite3.connect(str(dst_db))
                try:
                    src_con.backup(dst_con)
                finally:
                    dst_con.close()
                    src_con.close()
                parts["database"] = {
                    "label": "GameLogger history & profiles DB",
                    "files": 1,
                    "bytes": dst_db.stat().st_size,
                }
            except Exception as e:
                log.warning("DB snapshot failed: %s", e)

        # 3. MSI Afterburner GPU profile .cfg files (NVIDIA cards with Afterburner installed)
        ab_base = apps.afterburner_dir() if hwlimits.gpu_info().get("vendor") == "nvidia" else None
        ab_dir = (Path(ab_base) / "Profiles") if ab_base else None
        if ab_dir and ab_dir.is_dir():
            ab_files = sorted(ab_dir.glob("VEN_*.cfg"))
            if ab_files:
                adir = dest / "afterburner"
                adir.mkdir(exist_ok=True)
                ab_manifest = []
                ab_bytes = 0
                for fp in ab_files:
                    try:
                        shutil.copy2(fp, adir / fp.name)
                        sz = fp.stat().st_size
                        ab_bytes += sz
                        ab_manifest.append({"name": fp.name, "orig": str(fp), "bytes": sz})
                    except OSError:
                        pass
                if ab_manifest:
                    parts["afterburner"] = {
                        "label": "MSI Afterburner profiles",
                        "files": len(ab_manifest),
                        "bytes": ab_bytes,
                        "items": ab_manifest,
                    }

        # 4. Tracked game graphics settings files (from gamesettings' settings_map.json) + ReShade.ini
        gs_items = []
        gs_bytes = 0
        gdir = dest / "game_settings"
        seen_orig = set()
        map_path = paths.DATA / gamesettings.MAP_FILE
        if map_path.is_file():
            try:
                smap = json.loads(map_path.read_text(encoding="utf-8"))
            except Exception:
                smap = {}
            if isinstance(smap, dict):
                for gkey, entry in smap.items():
                    flist = entry.get("files") if isinstance(entry, dict) else entry
                    if not isinstance(flist, list):
                        continue
                    for fpath in flist[:8]:
                        if not isinstance(fpath, str) or fpath.lower() in seen_orig:
                            continue
                        if not os.path.isfile(fpath):
                            continue
                        try:
                            sz = os.path.getsize(fpath)
                            if sz <= 0 or sz > MAX_SETTING_FILE:
                                continue
                            seen_orig.add(fpath.lower())
                            sub = gdir / _slug(gkey)
                            sub.mkdir(parents=True, exist_ok=True)
                            rel_name = f"{len(gs_items):03d}_{os.path.basename(fpath)}"
                            shutil.copy2(fpath, sub / rel_name)
                            gs_bytes += sz
                            gs_items.append({
                                "game_key": gkey,
                                "name": os.path.basename(fpath),
                                "rel": f"{_slug(gkey)}/{rel_name}",
                                "orig": fpath,
                                "bytes": sz,
                            })
                        except OSError:
                            pass
        # Also snapshot ReShade.ini for known games (tiny, holds RenoDX / Luma settings)
        try:
            from . import modwatch
            for gkey, ginfo in (store.games() or {}).items():
                root = None
                sess = store.list_sessions(game_key=gkey)[-1:]          # the newest (the list is oldest first)
                if sess and sess[0].get("folder"):
                    smeta_p = paths.DATA / sess[0]["folder"] / "session.json"
                    if smeta_p.is_file():
                        root = json.loads(smeta_p.read_text(encoding="utf-8")).get("root")
                if not root or not os.path.isdir(root):
                    _nm, root, _ex = modwatch.game_paths(gkey)
                if not root or not os.path.isdir(root):
                    continue
                for subp in ("", r"End\Binaries\Win64", r"bin\x64", r"SB\Binaries\Win64", r"Binaries\Win64"):
                    cand = os.path.join(root, subp, "ReShade.ini") if subp else os.path.join(root, "ReShade.ini")
                    if os.path.isfile(cand) and cand.lower() not in seen_orig:
                        sz = os.path.getsize(cand)
                        if 0 < sz <= MAX_SETTING_FILE:
                            seen_orig.add(cand.lower())
                            sub = gdir / _slug(gkey)
                            sub.mkdir(parents=True, exist_ok=True)
                            rel_name = f"{len(gs_items):03d}_ReShade.ini"
                            shutil.copy2(cand, sub / rel_name)
                            gs_bytes += sz
                            gs_items.append({
                                "game_key": gkey,
                                "game_name": ginfo.get("name"),
                                "name": "ReShade.ini (RenoDX / Luma)",
                                "rel": f"{_slug(gkey)}/{rel_name}",
                                "orig": cand,
                                "bytes": sz,
                            })
        except Exception:
            log.debug("ReShade.ini backup scan skipped", exc_info=True)

        if gs_items:
            parts["game_settings"] = {
                "label": "Game graphics & HDR mod settings",
                "files": len(gs_items),
                "bytes": gs_bytes,
                "items": gs_items,
            }

        total_bytes = sum(p.get("bytes", 0) for p in parts.values())
        manifest = {
            "id": dest.name,
            "ts": now,
            "date": time.strftime("%Y-%m-%d", time.localtime(now)),
            "trigger": trigger,
            "total_bytes": total_bytes,
            "parts": parts,
        }
        (dest / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        _prune_snapshots()
        log.info("backup snapshot created: %s (%d KB, %d parts)", dest.name, total_bytes // 1024, len(parts))
        return manifest


def _prune_snapshots():
    if not SNAP_ROOT.is_dir():
        return
    snaps = sorted([p for p in SNAP_ROOT.iterdir() if p.is_dir() and (p / "manifest.json").is_file()],
                   key=lambda p: p.name, reverse=True)
    for old in snaps[MAX_SNAPSHOTS:]:
        try:
            shutil.rmtree(old, ignore_errors=True)
        except OSError:
            pass


def maybe_daily_snapshot(cfg):
    """Run one lightweight daily snapshot automatically when idle (if enabled)."""
    global _last_auto_day
    if not cfg.get("auto_backups", True):
        return None
    today = time.strftime("%Y-%m-%d", time.localtime())
    if _last_auto_day == today:
        return None
    # Check if we already have a snapshot from today on disk
    for s in list_snapshots():
        if s.get("date") == today and s.get("trigger") in ("auto", "manual"):
            _last_auto_day = today
            return None
    _last_auto_day = today
    return create_snapshot(trigger="auto")


# ------------------------------------------------------------------ rolling daily latest game save
SAVE_EXTS = (".sav", ".save", ".dat", ".bin", ".slot", ".srm", ".esl", ".ess", ".fos", ".json", ".zip")
SAVE_DIR_HINTS = ("save", "saves", "saved", "savegames", "savedgames", "profiles")


def _find_save_dir(game_name, exe_path=None):
    """Find the most likely save-game directory for a game (read-only search)."""
    # 1. Check ClockSweep's stability_games.json first, where it's installed (it already knows exact save folders)
    try:
        from . import clocksweep
        sg_path = clocksweep.DIR / "stability_games.json"
        if sg_path.is_file():
            sg = json.loads(sg_path.read_text(encoding="utf-8"))
            items = sg.get("games") if isinstance(sg, dict) else sg
            for g in (items or []):
                if not isinstance(g, dict):
                    continue
                if (g.get("name") or "").lower() == (game_name or "").lower():
                    sd = os.path.expandvars(os.path.expanduser(str(g.get("save_dir") or "")))
                    if sd and os.path.isdir(sd):
                        return sd
    except Exception:
        pass

    # 2. Search standard Windows save locations matching the game's name tokens
    try:
        cands = list(gamesettings._candidate_dirs(game_name, exe_path, None))
    except Exception:
        cands = []
    # Also check %USERPROFILE%\Saved Games\<Publisher>\<Game> (e.g. CD Projekt Red\Cyberpunk 2077)
    try:
        sg_root = os.path.expanduser(r"~\Saved Games")
        tokens = [t for t in re.split(r"[^a-z0-9]+", (game_name or "").lower()) if len(t) >= 3]
        if tokens and os.path.isdir(sg_root):
            for entry in os.listdir(sg_root):
                p1 = os.path.join(sg_root, entry)
                if not os.path.isdir(p1):
                    continue
                if all(t in entry.lower() for t in tokens) and p1 not in cands:
                    cands.append(p1)
                else:
                    try:
                        for sub in os.listdir(p1):
                            p2 = os.path.join(p1, sub)
                            if os.path.isdir(p2) and all(t in sub.lower() for t in tokens) and p2 not in cands:
                                cands.append(p2)
                    except OSError:
                        pass
    except OSError:
        pass
    best_dir, best_mtime = None, 0.0
    for d in cands[:8]:
        for root, dirs, files in os.walk(d):
            depth = root.count(os.sep) - d.count(os.sep)
            if depth > 4:
                dirs[:] = []
                continue
            rlow = root.lower()
            is_save_dir = any(h in rlow for h in SAVE_DIR_HINTS)
            for fn in files:
                fl = fn.lower()
                if not (is_save_dir or fl.endswith((".sav", ".save", ".slot"))):
                    continue
                if any(bad in fl for bad in ("shader", "cache", "log", "crash", "config", "settings", "ini")):
                    continue
                fp = os.path.join(root, fn)
                try:
                    st = os.stat(fp)
                    if 128 <= st.st_size <= MAX_SAVE_BYTES_PER_GAME and st.st_mtime > best_mtime:
                        best_mtime = st.st_mtime
                        best_dir = root
                except OSError:
                    pass
    return best_dir


def backup_latest_save(game_key, game_name, exe_path=None, force=False):
    """Rolling latest-save backup: keeps ONE latest save slot per game, replaced at most once a day on exit."""
    SAVE_ROOT.mkdir(parents=True, exist_ok=True)
    slug = _slug(game_key or game_name)
    slot_dir = SAVE_ROOT / slug
    meta_path = slot_dir / "meta.json"
    today = time.strftime("%Y-%m-%d", time.localtime())

    if not force and meta_path.is_file():
        try:
            old = json.loads(meta_path.read_text(encoding="utf-8"))
            if old.get("date") == today:
                return {"ok": True, "skipped": "already backed up today"}
        except Exception:
            pass

    src_dir = _find_save_dir(game_name, exe_path)
    if not src_dir or not os.path.isdir(src_dir):
        return {"ok": False, "skipped": "no save folder found"}

    # Collect newest files from src_dir (only within 30 days or top newest)
    files = []
    for fn in os.listdir(src_dir):
        fp = os.path.join(src_dir, fn)
        if not os.path.isfile(fp):
            continue
        fl = fn.lower()
        if fl.endswith((".log", ".tmp", ".bak", ".before-restore")):
            continue
        try:
            st = os.stat(fp)
            if 64 <= st.st_size <= MAX_SAVE_BYTES_PER_GAME:
                files.append((st.st_mtime, st.st_size, fn, fp))
        except OSError:
            pass
    if not files:
        return {"ok": False, "skipped": "no save files found"}

    files.sort(reverse=True)
    picked = []
    total = 0
    newest_mt = files[0][0]
    for mt, sz, fn, fp in files:
        # Keep files modified within 5 minutes of the newest save (captures metadata + save pairs)
        if picked and (newest_mt - mt) > 300:
            break
        if len(picked) >= MAX_SAVE_FILES_PER_GAME or total + sz > MAX_SAVE_BYTES_PER_GAME:
            break
        picked.append((mt, sz, fn, fp))
        total += sz

    tmp_dir = SAVE_ROOT / f".tmp-{slug}"
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir, ignore_errors=True)
    (tmp_dir / "files").mkdir(parents=True, exist_ok=True)
    saved_list = []
    for mt, sz, fn, fp in picked:
        shutil.copy2(fp, tmp_dir / "files" / fn)
        saved_list.append({"name": fn, "bytes": sz, "mtime": mt})

    now = time.time()
    meta = {
        "slug": slug,
        "game_key": game_key,
        "game_name": game_name,
        "date": today,
        "ts": now,
        "source_dir": src_dir,
        "total_bytes": total,
        "files": saved_list,
    }
    (tmp_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    with _lock:
        if slot_dir.exists():
            shutil.rmtree(slot_dir, ignore_errors=True)
        os.replace(str(tmp_dir), str(slot_dir))
    log.info("rolling save backup updated for %s (%d file(s), %d KB)", game_name, len(saved_list), total // 1024)
    return {"ok": True, "save": meta}


# ------------------------------------------------------------------ list & selective restore
def list_snapshots():
    if not SNAP_ROOT.is_dir():
        return []
    out = []
    for p in SNAP_ROOT.iterdir():
        mp = p / "manifest.json"
        if p.is_dir() and mp.is_file():
            try:
                out.append(json.loads(mp.read_text(encoding="utf-8")))
            except Exception:
                pass
    out.sort(key=lambda x: x.get("ts") or 0, reverse=True)
    return out


def list_saves():
    if not SAVE_ROOT.is_dir():
        return []
    out = []
    for p in SAVE_ROOT.iterdir():
        mp = p / "meta.json"
        if p.is_dir() and mp.is_file():
            try:
                out.append(json.loads(mp.read_text(encoding="utf-8")))
            except Exception:
                pass
    out.sort(key=lambda x: x.get("ts") or 0, reverse=True)
    return out


def summary():
    snaps = list_snapshots()
    saves = list_saves()
    total_b = _dir_bytes(BACKUP_ROOT)
    return {
        "snapshots": snaps,
        "saves": saves,
        "total_bytes": total_b,
        "backup_dir": str(BACKUP_ROOT),
        "afterburner_running": _afterburner_running(),
    }


def restore(snapshot_id=None, parts=None, save_slugs=None):
    """Selectively restore chosen parts from a snapshot and/or chosen rolling game saves."""
    parts = [p for p in (parts or []) if p in ("config", "database", "afterburner", "game_settings")]
    save_slugs = [str(s) for s in (save_slugs or []) if s]
    if not parts and not save_slugs:
        raise ValueError("Choose at least one item to restore")

    if "afterburner" in parts and _afterburner_running():
        raise ValueError("Close MSI Afterburner first before restoring its profile file (Afterburner overwrites it when it closes)")

    # Take an automatic pre-restore safety snapshot first!
    try:
        create_snapshot(trigger="pre-restore")
    except Exception:
        log.warning("pre-restore safety snapshot failed", exc_info=True)

    restored = []
    errors = []

    if parts:
        if not snapshot_id:
            raise ValueError("Choose a backup date first")
        clean_id = os.path.basename(str(snapshot_id))
        sdir = SNAP_ROOT / clean_id
        mp = sdir / "manifest.json"
        if not mp.is_file():
            raise KeyError("Backup snapshot not found")
        manifest = json.loads(mp.read_text(encoding="utf-8"))

        if "config" in parts:
            src = sdir / "config" / "config.json"
            if src.is_file():
                shutil.copy2(src, paths.CONFIG_PATH)
                restored.append("GameLogger settings (config.json)")
            else:
                errors.append("No config.json in this backup")

        if "database" in parts:
            src = sdir / "database" / "gamelogger.db"
            if src.is_file():
                src_con = sqlite3.connect(str(src))
                dst_con = sqlite3.connect(str(paths.DB_PATH), timeout=20)
                try:
                    src_con.backup(dst_con)
                finally:
                    dst_con.close()
                    src_con.close()
                restored.append("GameLogger database")
            else:
                errors.append("No database in this backup")

        if "afterburner" in parts:
            ab_part = (manifest.get("parts") or {}).get("afterburner") or {}
            cnt = 0
            for it in ab_part.get("items") or []:
                src = sdir / "afterburner" / it["name"]
                orig = it.get("orig")
                if src.is_file() and orig:
                    try:
                        os.makedirs(os.path.dirname(orig), exist_ok=True)
                        shutil.copy2(src, orig)
                        cnt += 1
                    except Exception as e:
                        errors.append(f"Afterburner {it['name']}: {e}")
            if cnt:
                restored.append(f"MSI Afterburner profiles ({cnt} file{'s' if cnt != 1 else ''})")

        if "game_settings" in parts:
            gs_part = (manifest.get("parts") or {}).get("game_settings") or {}
            cnt = 0
            for it in gs_part.get("items") or []:
                src = sdir / "game_settings" / it["rel"]
                orig = it.get("orig")
                if src.is_file() and orig:
                    try:
                        os.makedirs(os.path.dirname(orig), exist_ok=True)
                        shutil.copy2(src, orig)
                        cnt += 1
                    except Exception as e:
                        errors.append(f"{it.get('name')}: {e}")
            if cnt:
                restored.append(f"Game graphics & HDR settings ({cnt} file{'s' if cnt != 1 else ''})")

    for slug in save_slugs:
        clean_slug = os.path.basename(slug)
        slot_dir = SAVE_ROOT / clean_slug
        mp = slot_dir / "meta.json"
        if not mp.is_file():
            errors.append(f"Save backup '{clean_slug}' not found")
            continue
        meta = json.loads(mp.read_text(encoding="utf-8"))
        dst_dir = meta.get("source_dir")
        if not dst_dir:
            errors.append(f"No restore folder recorded for {meta.get('game_name')}")
            continue
        os.makedirs(dst_dir, exist_ok=True)
        cnt = 0
        for fobj in meta.get("files") or []:
            src = slot_dir / "files" / fobj["name"]
            dst = os.path.join(dst_dir, fobj["name"])
            if src.is_file():
                try:
                    if os.path.isfile(dst):
                        shutil.copy2(dst, dst + ".before-restore")
                    shutil.copy2(src, dst)
                    cnt += 1
                except Exception as e:
                    errors.append(f"{meta.get('game_name')} ({fobj['name']}): {e}")
        if cnt:
            restored.append(f"{meta.get('game_name')} latest save ({cnt} file{'s' if cnt != 1 else ''})")

    return {"ok": bool(restored) and not errors, "restored": restored, "errors": errors}
