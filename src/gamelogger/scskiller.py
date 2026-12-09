"""SCSKiller's verdict on each game's shader cache, plus on-demand shader compiling from the game page.

SCSKiller keeps its own view of every game in %LOCALAPPDATA%\\SCSKiller\\games.json (Status + StatusReason,
the driver it last compiled for, and how the last session went); per-game working files are in games\\<store>_<id>\\.
Its game ids are 'steam:2909400' / 'gog:1423049311', the same keys GameLogger uses, so most games match directly;
games added by hand ('manual:...') match on install folder or name. Compiling uses SCSKiller's own CLI
(cli\\scskiller.exe compile <id>), which follows SCSKiller's saved settings."""
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time

log = logging.getLogger("gamelogger.scskiller")

ROOT = os.path.join(os.environ.get("LOCALAPPDATA", ""), "SCSKiller")
GAMES_JSON = os.path.join(ROOT, "games.json")
_cache = {"mtime": None, "data": None}
_notified = {}                       # game key -> day we last notified (once a day per game is plenty)
_job_lock = threading.Lock()
_job = None                          # active compile started by GameLogger
_last = {}                           # game id (lower) -> last finished compile outcome
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_CHATTER_RE = re.compile(r"^(?:Steam:|Steam's folder:|Checking each game:)", re.I)

# level: good / warning / info / muted (how the game page colours it)
STATUS = {
    "Warmed": ("good", "Shaders compiled"),
    "Stale": ("warning", "Needs compiling again"),
    "NeedsRecording": ("info", "Needs a recording first"),
    "Unsupported": ("muted", "Not needed for this game"),
}


def _find_cli(cfg=None):
    """Locate SCSKiller's CLI executable (cli\\scskiller.exe)."""
    candidates = []
    for item in (cfg or {}).get("launchers") or []:
        if isinstance(item, dict) and re.search(r"scskiller", item.get("name") or "", re.I):
            p = item.get("path") or ""
            if p:
                candidates.append(os.path.join(os.path.dirname(p), "cli", "scskiller.exe"))
    local = os.environ.get("LOCALAPPDATA", "")
    if local:
        candidates.append(os.path.join(local, "SCSKiller.App", "current", "cli", "scskiller.exe"))
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return shutil.which("scskiller")


def _send_ctrl_c(pid):
    """Ask a hidden-console child process to stop cleanly via CTRL_C_EVENT so SCSKiller flushes its shader cache."""
    if sys.platform != "win32":
        return False
    helper = (
        "import ctypes, time\n"
        "k = ctypes.windll.kernel32\n"
        "k.FreeConsole()\n"
        f"ok1 = k.AttachConsole({int(pid)})\n"
        "k.SetConsoleCtrlHandler(None, True)\n"
        "ok2 = k.GenerateConsoleCtrlEvent(0, 0) if ok1 else 0\n"
        "time.sleep(0.1)\n"
        "raise SystemExit(0 if (ok1 and ok2) else 1)\n"
    )
    try:
        r = subprocess.run([sys.executable, "-c", helper], capture_output=True, timeout=5,
                           creationflags=0x08000000)
        return r.returncode == 0
    except Exception as e:
        log.warning("couldn't send Ctrl+C to SCSKiller CLI (pid %s): %s", pid, e)
        return False


def _active_job():
    """Return the active job dict if its process is still running, else None."""
    global _job
    if _job and _job["proc"].poll() is None:
        return _job
    return None


def _watch_job(job, watcher=None):
    """Stream progress lines from cli\\scskiller.exe until it exits, then refresh status and notify."""
    global _job
    proc = job["proc"]
    gid = job["id"]
    name = job["name"]
    buf = b""
    try:
        fd = proc.stdout.fileno()
        while True:
            chunk = os.read(fd, 4096)
            if not chunk:
                break
            buf += chunk
            parts = re.split(rb"[\r\n]+", buf)
            buf = parts.pop()
            for raw in parts:
                line = _ANSI_RE.sub("", raw.decode("utf-8", errors="replace")).strip()
                if not line:
                    continue
                with _job_lock:
                    job["tail"].append(line)
                    if len(job["tail"]) > 25:
                        del job["tail"][:-25]
                    if not _CHATTER_RE.match(line):
                        job["progress"] = line
    except Exception as e:
        log.debug("SCSKiller CLI stdout reader ended: %s", e)
    finally:
        if buf:
            line = _ANSI_RE.sub("", buf.decode("utf-8", errors="replace")).strip()
            if line:
                with _job_lock:
                    job["tail"].append(line)
                    if not _CHATTER_RE.match(line):
                        job["progress"] = line
        try:
            proc.stdout.close()
        except Exception:
            pass
        rc = proc.wait()
        _cache["mtime"] = None
        with _job_lock:
            stopped = bool(job["stopping"])
            tail = list(job["tail"])
            prog = job["progress"]
            if stopped:
                outcome = {"ok": True, "stopped": True, "message": "Stopped — shaders compiled so far were saved.", "at": time.time()}
            elif rc == 0:
                outcome = {"ok": True, "stopped": False, "message": prog or "Shaders compiled.", "at": time.time()}
            else:
                err = next((l for l in reversed(tail) if l.lower().startswith("error:")), None)
                if not err:
                    err = next((l for l in reversed(tail) if not _CHATTER_RE.match(l)), None)
                outcome = {"ok": False, "stopped": False, "message": err or f"SCSKiller exited with code {rc}.", "at": time.time()}
            _last[gid.lower()] = outcome
            if _job is job:
                _job = None
        log.info("SCSKiller compile finished for %s (%s): rc=%s stopped=%s msg=%s", name, gid, rc, stopped, outcome["message"])
        if watcher and not stopped:
            try:
                if outcome["ok"]:
                    watcher.notify(f"GameLogger: {name} shaders compiled", "SCSKiller finished compiling shaders for this game.")
                else:
                    watcher.notify(f"GameLogger: {name} shader compile failed", outcome["message"])
            except Exception:
                pass


def compile_game(game_key, name=None, root=None, cfg=None, watcher=None):
    """Start compiling a game's shaders in SCSKiller via its CLI."""
    global _job
    cli = _find_cli(cfg)
    if not cli:
        raise ValueError("SCSKiller's CLI (cli\\scskiller.exe) wasn't found.")
    if not os.path.isfile(GAMES_JSON):
        raise ValueError("SCSKiller isn't installed on this PC.")
    _cache["mtime"] = None
    data = _load()
    it = _find(data, game_key, name, root) if data else None
    if not it:
        raise ValueError("SCSKiller doesn't list this game.")
    g = it.get("Game") or {}
    gid = g.get("Id")
    gname = g.get("Name") or name or gid
    st = it.get("Status") or "Unknown"
    if st == "NeedsRecording":
        raise ValueError("This game needs a short recording in SCSKiller first.")
    if st == "Unsupported":
        raise ValueError("SCSKiller says this game doesn't need shader compiling.")
    playing_here = bool(watcher and watcher.session and watcher.session.game.key == game_key)
    if it.get("Playing") or playing_here:
        raise ValueError("Close the game before compiling its shaders.")

    with _job_lock:
        cur = _active_job()
        if cur:
            if cur["id"].lower() == (gid or "").lower():
                return {"ok": True, "already": True, "id": gid, "name": gname}
            raise ValueError(f"Already compiling {cur['name']}. Wait for it to finish or stop it first.")
        if _compiling(gid):
            raise ValueError("SCSKiller is already compiling this game.")

        si = subprocess.STARTUPINFO() if sys.platform == "win32" else None
        if si is not None:
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = 0  # SW_HIDE
        flags = (subprocess.CREATE_NEW_CONSOLE | 0x00000020) if sys.platform == "win32" else 0
        try:
            proc = subprocess.Popen(
                [cli, "compile", gid],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                cwd=os.path.dirname(cli), startupinfo=si, creationflags=flags,
            )
        except OSError as e:
            raise ValueError(f"Couldn't start SCSKiller: {e}") from e

        job = {
            "id": gid,
            "name": gname,
            "proc": proc,
            "started_at": time.time(),
            "progress": "Starting compile…",
            "stopping": False,
            "tail": [],
        }
        _job = job
        _last.pop((gid or "").lower(), None)

    log.info("started SCSKiller compile for %s (%s) via %s (pid %s)", gname, gid, cli, proc.pid)
    threading.Thread(target=_watch_job, args=(job, watcher), daemon=True, name="scskiller-compile").start()
    return {"ok": True, "id": gid, "name": gname}


def stop_compile(game_id=None):
    """Gracefully stop an active GameLogger-started SCSKiller compile so compiled shaders are saved."""
    with _job_lock:
        cur = _active_job()
        if not cur:
            raise ValueError("No compile started from GameLogger is running.")
        if game_id and cur["id"].lower() != str(game_id).lower():
            raise ValueError(f"Currently compiling {cur['name']}, not that game.")
        if cur["stopping"]:
            return {"ok": True, "stopping": True, "id": cur["id"]}
        cur["stopping"] = True
        cur["progress"] = "Stopping (saving compiled shaders)…"
        pid = cur["proc"].pid
        gid = cur["id"]
    sent = _send_ctrl_c(pid)
    if not sent:
        try:
            cur["proc"].terminate()
        except Exception:
            pass
    log.info("requested graceful stop of SCSKiller compile %s (pid %s, ctrl_c=%s)", gid, pid, sent)
    return {"ok": True, "stopping": True, "id": gid}


def _norm(s):
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def _load():
    try:
        mt = os.path.getmtime(GAMES_JSON)
    except OSError:
        return None
    if _cache["mtime"] == mt:
        return _cache["data"]
    try:
        with open(GAMES_JSON, encoding="utf-8-sig") as f:
            data = json.load(f)
    except Exception as e:                  # caught mid-write: keep the last good copy
        log.debug("SCSKiller games.json not readable yet: %s", e)
        return _cache["data"]
    _cache.update(mtime=mt, data=data)
    return data


def _driver(d):
    """'10de:2b85:f3181569:32.0.16.2101' -> '621.01' (NVIDIA's version from the Windows driver version)."""
    m = re.search(r"(\d+)\.(\d+)\.(\d+)\.(\d+)$", str(d or ""))
    if not m:
        return None
    tail = m.group(3)[-1] + m.group(4).zfill(4)
    return f"{tail[:3]}.{tail[3:]}"


def _find(data, game_key, name=None, root=None):
    games = (data or {}).get("Games") or []
    by_id = {((it.get("Game") or {}).get("Id") or "").lower(): it for it in games}
    it = by_id.get((game_key or "").lower())
    if it:
        return it
    r = os.path.normcase(os.path.abspath(root)) if root else None
    for it in games:
        g = it.get("Game") or {}
        inst = g.get("InstallDir")
        if r and inst and (os.path.normcase(os.path.abspath(inst)) == r or r.startswith(os.path.normcase(os.path.abspath(inst)) + os.sep)):
            return it
    n = _norm(name)
    if n:
        for it in games:
            if _norm((it.get("Game") or {}).get("Name")) == n:
                return it
    return None


def _compiling(game_id):
    """True while SCSKiller's compile process works on this game (its staging folder is named after the pid)."""
    folder = os.path.join(ROOT, "games", (game_id or "").replace(":", "_"), "work")
    try:
        stages = [d for d in os.listdir(folder) if d.startswith("stage-")]
    except OSError:
        return False
    if not stages:
        return False
    try:
        import psutil
        pids = {p.pid for p in psutil.process_iter(["name"]) if (p.info.get("name") or "").lower().startswith("scskiller_warm")}
    except Exception:
        return False
    for st in stages:
        m = re.match(r"stage-(\d+)-", st)
        if m and int(m.group(1)) in pids:
            return True
    return False


def _dur(s):
    """'00:04:21.9481087' -> seconds."""
    m = re.match(r"(?:(\d+)\.)?(\d+):(\d+):(\d+(?:\.\d+)?)", str(s or ""))
    if not m:
        return None
    d, h, mi, se = m.groups()
    return int(d or 0) * 86400 + int(h) * 3600 + int(mi) * 60 + float(se)


def status(game_key, name=None, root=None, cfg=None, playing_now=False):
    """What SCSKiller says about this game, or {"found": False} / {"installed": False}."""
    if not os.path.isfile(GAMES_JSON):
        return {"installed": False}
    data = _load()
    if not data:
        return {"installed": True, "found": False, "error": "SCSKiller's game list couldn't be read"}
    it = _find(data, game_key, name, root)
    if not it:
        return {"installed": True, "found": False}
    g = it.get("Game") or {}
    gid = g.get("Id")
    st = it.get("Status") or "Unknown"
    level, title = STATUS.get(st, ("info", st))
    warmed_at = it.get("WarmedAt")
    if st == "Ready":
        level, title = ("warning", "Not compiled yet") if not warmed_at else ("good", "Ready")
    cur_drv = _driver(data.get("Driver"))
    warmed_drv = it.get("WarmedDriverVersion")
    drv_changed = bool(warmed_at and cur_drv and warmed_drv and cur_drv != warmed_drv)
    if drv_changed and level == "good":     # SCSKiller hasn't looked since the driver changed
        level, title = "warning", "Needs compiling again"
    cli_found = bool(_find_cli(cfg))
    out = {"installed": True, "found": True, "id": gid, "name": g.get("Name"), "status": st,
           "level": level, "title": title, "reason": it.get("StatusReason") or "",
           "needs_rebuild": level == "warning", "warmed_at": warmed_at, "warmed_driver": warmed_drv,
           "driver_now": cur_drv, "driver_changed": drv_changed, "anticheat": it.get("AntiCheat"),
           "shaders": it.get("ShaderCount"), "cache_bytes": it.get("CacheOnDisk"),
           "warm_s": _dur(it.get("LastWarmTime") or it.get("EstimatedWarmTime")),
           "last_failed": it.get("LastWarmFailed"), "playing": bool(it.get("Playing") or playing_now),
           "compiling": _compiling(gid), "cli_found": cli_found,
           "can_compile": bool(cli_found and st not in ("NeedsRecording", "Unsupported")),
           "as_of": _cache["mtime"]}
    with _job_lock:
        cur = _active_job()
        if cur:
            if (cur["id"] or "").lower() == (gid or "").lower():
                out["compiling"] = True
                out["compile_ours"] = True
                out["compile_stopping"] = bool(cur["stopping"])
                out["compile_progress"] = cur["progress"]
                out["compile_elapsed_s"] = round(time.time() - cur["started_at"], 1)
            else:
                out["compile_other"] = {"id": cur["id"], "name": cur["name"]}
        last = _last.get((gid or "").lower())
        if last and not out["compiling"] and (time.time() - last.get("at", 0)) < 21600:
            out["compile_last"] = dict(last)
    ls = it.get("LastSession") or {}
    if ls.get("Requests"):
        out["last_session"] = {"requests": ls.get("Requests"), "hits": (ls.get("CacheHits") or 0) + (ls.get("FromGameLibrary") or 0),
                               "compiles": ls.get("Compiles"), "worst_ms": ls.get("WorstCompileMs"),
                               "length_s": _dur(ls.get("Duration"))}
    try:
        import psutil
        out["running"] = any((p.info.get("name") or "").lower() == "scskiller.exe" for p in psutil.process_iter(["name"]))
    except Exception:
        out["running"] = None
    return out


def on_game_start(watcher, s):
    """A notification when the game you've just started still needs its shaders compiled in SCSKiller."""
    if not watcher.cfg.get("scskiller_notify", True):
        return
    day = time.strftime("%Y-%m-%d")
    if _notified.get(s.game.key) == day:
        return
    try:
        st = status(s.game.key, s.game.name, s.game.root)
    except Exception:
        log.exception("SCSKiller status failed")
        return
    s.meta["scskiller"] = {k: st.get(k) for k in ("status", "title", "reason", "needs_rebuild", "warmed_driver", "driver_now")
                           if st.get("found")}
    if st.get("found") and st.get("needs_rebuild") and not st.get("compiling"):
        _notified[s.game.key] = day
        why = st.get("reason") or "SCSKiller says its shader cache needs compiling"
        if st.get("driver_changed"):
            why = f"compiled for driver {st['warmed_driver']}, you're on {st['driver_now']}"
        watcher.notify(f"GameLogger: {s.game.name} shaders need rebuilding",
                       f"SCSKiller: {st['title'].lower()} ({why}). Expect shader stutter until it's compiled again.")
