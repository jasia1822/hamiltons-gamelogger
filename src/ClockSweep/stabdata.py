"""Stability tests: the list of games/benchmarks you can test with, and the saved results.

Shared by the engine (stability.py) and GameLogger's Clock sweep tab, so it only does file work - no input, no
game control. Files:
  stability_games.json      the tests and what was taught for each one
  stability\\<id>\\test.json  one folder per stability test
  stability_running.json    exists only while a test runs; if it's still there with no engine running, the PC (or
                            GameLogger) went down mid-test - post_mortem() records that and says what Windows logged.
"""
import fnmatch
import json
import os
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
GAMES_FILE = os.path.join(HERE, "stability_games.json")
ROOT = os.path.join(HERE, "stability")
MARKER = os.path.join(HERE, "stability_running.json")
def _documents_dir():
    """The real Documents folder (OneDrive moves it on many Windows 11 PCs)."""
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(520)
        if ctypes.windll.shell32.SHGetFolderPathW(0, 0x05, 0, 0, buf) == 0 and buf.value:
            return buf.value
    except Exception:
        pass
    return os.path.join(os.path.expanduser("~"), "Documents")


SAVE_BACKUPS = os.path.join(HERE, "save-backups")
DOCS = _documents_dir()
NOWIN = 0x08000000
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")

TYPES = {
    "cmd_bench": "Benchmark started from the command line, relaunched each run",
    "taught_bench": "Benchmark started from the game's menus (taught once), relaunched each run",
    "roam": "No benchmark: loads your save, then walks about and turns the camera",
}


def _cyberpunk_exe():
    """Cyberpunk 2077's exe if it's installed (Steam libraries or GOG), else None."""
    try:
        import sys
        root = os.path.dirname(HERE)
        if root not in sys.path:
            sys.path.append(root)
        from gamelogger import apps
        for lib in apps.steam_libraries():
            p = os.path.join(lib, "steamapps", "common", "Cyberpunk 2077", "bin", "x64", "Cyberpunk2077.exe")
            if os.path.isfile(p):
                return p
    except Exception:
        pass
    try:
        import winreg
        for key in (r"SOFTWARE\WOW6432Node\GOG.com\Games\1423049311", r"SOFTWARE\GOG.com\Games\1423049311"):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as k:
                    folder = winreg.QueryValueEx(k, "path")[0]
                p = os.path.join(folder, "bin", "x64", "Cyberpunk2077.exe")
                if os.path.isfile(p):
                    return p
            except OSError:
                continue
    except ImportError:
        pass
    return None


def default_games():
    """The starting list on a new PC: only games found installed here that can run a benchmark with no clicks.
    Anything else is added from the Clock sweep tab (Add a game, then Teach)."""
    games = []
    cp = _cyberpunk_exe()
    if cp:
        games.append({"id": "cyberpunk", "name": "Cyberpunk 2077", "type": "cmd_bench",
                      "launch": cp, "args": "--launcher-skip -skipStartScreen -benchmark",
                      "exe_names": ["Cyberpunk2077.exe"],
                      "results_dir": os.path.join(DOCS, "CD Projekt Red", "Cyberpunk 2077", "benchmarkResults"),
                      "note": "Runs the built-in benchmark straight from launch (no clicks needed) and reads its average fps."})
    return games


def _atomic(path, obj, indent=1):
    tmp = "%s.%d.%d.tmp" % (path, os.getpid(), threading.get_ident())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=indent)
    os.replace(tmp, path)


def _read(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _doc():
    doc = _read(GAMES_FILE)
    if not isinstance(doc, dict) or not isinstance(doc.get("games"), list):
        doc = {"games": default_games()}
        _atomic(GAMES_FILE, doc)
    return doc


def load_games():
    return _doc()["games"]


def save_games(games):
    doc = _doc()
    doc["games"] = games
    _atomic(GAMES_FILE, doc)


# ---------------------------------------------------------------- saved plans
def load_plans():
    return [p for p in (_doc().get("plans") or []) if isinstance(p, dict)]


def save_plan(plan):
    name = str((plan or {}).get("name") or "").strip()[:40]
    if not name:
        raise ValueError("Give the plan a name")
    keep = {k: plan.get(k) for k in ("mode", "items", "total_min", "options", "search", "curve")}
    keep["name"] = name
    doc = _doc()
    plans = [p for p in (doc.get("plans") or []) if p.get("name") != name]
    plans.append(keep)
    doc["plans"] = plans[-20:]
    _atomic(GAMES_FILE, doc)


def delete_plan(name):
    doc = _doc()
    doc["plans"] = [p for p in (doc.get("plans") or []) if p.get("name") != name]
    _atomic(GAMES_FILE, doc)


def get_game(gid):
    for g in load_games():
        if g.get("id") == gid:
            return g
    raise KeyError("No such test: %s" % gid)


def put_game(game):
    games = load_games()
    for i, g in enumerate(games):
        if g.get("id") == game.get("id"):
            games[i] = game
            break
    else:
        games.append(game)
    save_games(games)


def launch_ok(g):
    t = (g.get("launch") or "").strip()
    return bool(t) and (t.lower().startswith("steam://") or os.path.exists(t))


def ready(g):
    if g.get("type") == "cmd_bench":
        return launch_ok(g)
    if not g.get("steps"):
        return False
    return launch_ok(g) and (g.get("type") != "taught_bench" or (g.get("bench_s") or 0) > 0)


def public_games():
    out = []
    for g in load_games():
        out.append({k: g.get(k) for k in ("id", "name", "type", "launch", "args", "exe_names", "save_dir", "roam", "note",
                                           "taught", "bench_s", "custom", "ingame_w", "slack")}
                   | {"steps": len(g.get("steps") or []), "repeat_steps": len(g.get("repeat_steps") or []),
                      "step_list": [{"name": x.get("name") or (x.get("button", "left") + " click"),
                                                                        "t": x.get("t"), "delay": x.get("delay"), "hold": x.get("hold")}
                                                                       for x in g.get("steps") or []],
                      "ready": ready(g), "launch_ok": launch_ok(g), "type_text": TYPES.get(g.get("type"), "")})
    return out


def update_game(changes):
    gid = str(changes.get("id") or "")
    try:
        g = get_game(gid)
    except KeyError:
        if not changes.get("new"):
            raise
        name = str(changes.get("name") or "").strip()[:60]
        if not name:
            raise ValueError("Give the game a name")
        base = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:30] or "game"
        ids = {x.get("id") for x in load_games()}
        gid, n = base, 2
        while gid in ids:
            gid, n = "%s_%d" % (base, n), n + 1
        g = {"id": gid, "name": name, "type": "roam", "custom": True, "roam": {"walk": True, "camera_speed": 5}}
    if "name" in changes and str(changes["name"]).strip():
        g["name"] = str(changes["name"]).strip()[:60]
    if "type" in changes and changes["type"] in TYPES:
        if changes["type"] == "cmd_bench" and g.get("id") != "cyberpunk":
            raise ValueError("Only Cyberpunk's benchmark can be started from the command line")
        g["type"] = changes["type"]
    if "launch" in changes:
        t = str(changes["launch"] or "").strip().strip('"')
        if t and not (t.lower().startswith("steam://") or os.path.isabs(t)):
            if t.isdigit():
                t = "steam://rungameid/" + t
            else:
                raise ValueError("Launch must be a Steam app number, a steam:// link or the full path of the game's .exe/.bat")
        g["launch"] = t
    if "args" in changes:
        g["args"] = str(changes["args"] or "").strip()[:200]
    if "exe_names" in changes:
        names = changes["exe_names"]
        if isinstance(names, str):
            names = [x.strip() for x in names.split(",")]
        g["exe_names"] = [os.path.basename(x) for x in names if x and x.strip()][:4]
    if "save_dir" in changes:
        g["save_dir"] = str(changes["save_dir"] or "").strip().strip('"') or None
    if isinstance(changes.get("roam"), dict):
        r = dict(g.get("roam") or {})
        if "walk" in changes["roam"]:
            r["walk"] = bool(changes["roam"]["walk"])
        if "camera_speed" in changes["roam"]:
            r["camera_speed"] = max(1, min(10, int(changes["roam"]["camera_speed"])))
        if "pause_vk" in changes["roam"] and changes["roam"]["pause_vk"] not in (None, ""):
            r["pause_vk"] = max(1, min(254, int(changes["roam"]["pause_vk"])))
        g["roam"] = r
    if "bench_s" in changes and changes["bench_s"] not in (None, ""):
        g["bench_s"] = max(10, min(1800, int(float(changes["bench_s"]))))
    if "slack" in changes and changes["slack"] not in (None, ""):
        g["slack"] = max(1.0, min(3.0, round(float(changes["slack"]), 2)))
    if isinstance(changes.get("steps_edit"), list) and g.get("steps"):
        old = g["steps"]
        new = []
        for e in changes["steps_edit"]:
            i = int(e.get("i", -1))
            if not 0 <= i < len(old):
                raise ValueError("Unknown step")
            st = dict(old[i])
            if e.get("delay") not in (None, ""):
                st["delay"] = round(max(0.0, min(600.0, float(e["delay"]))), 2)
            if e.get("hold") not in (None, ""):
                st["hold"] = round(max(0.03, min(10.0, float(e["hold"]))), 2)
            new.append(st)
        if not new:
            raise ValueError("Keep at least one step (or use Forget teaching)")
        g["steps"] = new
    if changes.get("forget"):
        for k in ("steps", "repeat_steps", "taught", "bench_s", "ingame_w"):
            g.pop(k, None)
    put_game(g)
    return g


def delete_game(gid):
    games = load_games()
    g = next((x for x in games if x.get("id") == gid), None)
    if not g:
        raise KeyError("No such test")
    if not g.get("custom"):
        raise ValueError("The built-in tests can't be removed (you can re-teach or edit them)")
    save_games([x for x in games if x.get("id") != gid])


# ---------------------------------------------------------------- results
def safe_id(sid):
    s = str(sid or "").strip()
    if not s or s in (".", "..") or not _SAFE_ID_RE.match(s):
        raise ValueError("Invalid test id")
    base = Path(ROOT).resolve()
    if (base / s).resolve().parent != base:
        raise ValueError("Invalid test id")
    return s


def summarise_runs(test):
    """Per test (and find-my-limit level): runs, passes, score/fps spread, frame times, coverage and the hottest readings."""
    by = {}
    for r in test.get("runs") or []:
        k = (r.get("level") or "") + "|" + str(r.get("test"))
        b = by.setdefault(k, {"test": r.get("test"), "level": r.get("level"), "name": r.get("name"), "runs": 0, "ok": 0, "secs": 0.0,
                              "vals": [], "unit": r.get("unit"),
                              "max_hotspot_c": None, "max_mem_junction_c": None, "max_pin_a": None, "max_conn_c": None,
                              "avg_power": [], "avg_mhz": [], "avg_v": [], "_fps": [], "_low": [], "_stut": 0, "_fsecs": 0.0,
                              "_top": 0, "_tops": 0, "max_mhz": None, "swings": 0, "_stretch": [], "capped_runs": 0,
                              "perf_warns": 0, "fg_factor": None})
        fr = r.get("frames") or {}
        if fr.get("frame_gen"):
            b["fg_factor"] = max(b["fg_factor"] or 0, int(fr["frame_gen"]))
        if r.get("perf_warn"):
            b["perf_warns"] += 1
        if fr.get("avg_fps"):
            b["_fps"].append(fr["avg_fps"])
        if fr.get("low1_fps"):
            b["_low"].append(fr["low1_fps"])
        b["_stut"] += fr.get("stutters") or 0
        b["_fsecs"] += fr.get("secs") or 0
        cv = (r.get("hw") or {}).get("cov") or {}
        if cv.get("top_n") is not None and cv.get("samples"):
            b["_top"] += cv["top_n"]
            b["_tops"] += cv["samples"]
        if cv.get("max_mhz"):
            b["max_mhz"] = max(b["max_mhz"] or 0, cv["max_mhz"])
        b["swings"] += cv.get("swings") or 0
        if cv.get("stretch_pct") is not None:
            b["_stretch"].append(cv["stretch_pct"])
        if r.get("capped"):
            b["capped_runs"] += 1
        b["runs"] += 1
        b["secs"] += r.get("dur_s") or 0
        if r.get("ok"):
            b["ok"] += 1
        if r.get("value") is not None and r.get("ok"):
            b["vals"].append(r["value"])
        hw = r.get("hw") or {}
        for key, src in (("max_hotspot_c", "max_hotspot_c"), ("max_mem_junction_c", "max_mem_junction_c"), ("max_pin_a", "max_pin_a"),
                         ("max_conn_c", "max_conn_c")):
            if hw.get(src) is not None:
                b[key] = max(b[key] or hw[src], hw[src])
        for key, src in (("avg_power", "avg_power_w"), ("avg_mhz", "avg_eff_mhz"), ("avg_v", "avg_core_v")):
            if hw.get(src) is not None:
                b[key].append(hw[src])
    out = []
    for b in by.values():
        vals = b.pop("vals")
        if vals:
            b.update(min=min(vals), max=max(vals), mean=sum(vals) / len(vals),
                     stability_pct=round(min(vals) / max(vals) * 100, 1) if max(vals) else None)
        for key in ("avg_power", "avg_mhz", "avg_v"):
            xs = b[key]
            b[key] = round(sum(xs) / len(xs), 3) if xs else None
        fps, low, st, fs = b.pop("_fps"), b.pop("_low"), b.pop("_stut"), b.pop("_fsecs")
        b["fps_avg"] = round(sum(fps) / len(fps), 1) if fps else None
        b["low1_min"] = round(min(low), 1) if low else None
        b["stutters"] = st if fps else None
        b["stutters_min"] = round(st / (fs / 60.0), 2) if fps and fs > 30 else None
        top, tops = b.pop("_top"), b.pop("_tops")
        b["top_pct"] = round(top / tops * 100, 1) if tops else None
        strs = b.pop("_stretch")
        b["stretch_pct"] = round(sorted(strs)[len(strs) // 2], 2) if strs else None
        out.append(b)
    return out


def coverage(test):
    """Whole-test coverage: share of loaded time at the top of the curve, peak clock, load swings, and 25 mV voltage bands."""
    top = tops = sw = 0
    mx = None
    vb_tot = {}
    for r in test.get("runs") or []:
        cv = (r.get("hw") or {}).get("cov") or {}
        if cv.get("top_n") is not None and cv.get("samples"):
            top += cv["top_n"]
            tops += cv["samples"]
        sw += cv.get("swings") or 0
        if cv.get("max_mhz"):
            mx = max(mx or 0, cv["max_mhz"])
        for mv_k, cnt in (cv.get("vbins") or {}).items():
            vb_tot[int(mv_k)] = vb_tot.get(int(mv_k), 0) + int(cnt or 0)
    tot_v = sum(vb_tot.values())
    vbins = [{"mv": mv, "n": cnt, "pct": round(cnt / tot_v * 100, 1)} for mv, cnt in sorted(vb_tot.items())] if tot_v else []
    fail = next((r for r in test.get("runs") or [] if not r.get("ok") and r.get("fail_kind") not in (None, "stopped")), None)
    snap = (fail or {}).get("crash_snap") or {}
    return {"top_pct": round(top / tops * 100, 1) if tops else None, "max_mhz": mx, "swings": sw, "v_top": test.get("v_top"),
            "top_mhz": test.get("top_mhz"), "vbins": vbins, "crash_v": snap.get("volt"), "crash_mhz": snap.get("clk")}


def history():
    out = []
    if not os.path.isdir(ROOT):
        return out
    for d in sorted(os.listdir(ROOT), reverse=True):
        t = _read(os.path.join(ROOT, d, "test.json"))
        if not t:
            continue
        out.append({"id": d, "title": t.get("title"), "started": t.get("started"), "result": t.get("result"), "mode": t.get("mode"),
                    "curve_mode": (t.get("curve") or {}).get("mode"),
                    "found": ((t.get("search") or {}).get("found") or {}).get("label"), "recheck": bool(t.get("recheck_of")),
                    "verdict": t.get("verdict"), "elapsed_s": t.get("elapsed_s"), "planned_s": t.get("planned_s"),
                    "runs": len(t.get("runs") or []), "fails": sum(1 for r in t.get("runs") or [] if not r.get("ok") and r.get("fail_kind") != "stopped")})
    return out


def detail(sid):
    sid = safe_id(sid)
    t = _read(os.path.join(ROOT, sid, "test.json"))
    if not t:
        raise KeyError("No such stability test")
    return {"test": t, "summary": summarise_runs(t), "coverage": coverage(t)}


def _parse_hw_ts(date_s, time_s):
    try:
        dp = (date_s or "").strip().split(".")
        tp = (time_s or "").strip().split(":")
        if len(dp) != 3 or len(tp) != 3:
            return None
        d, m, y = int(dp[0]), int(dp[1]), int(dp[2])
        hh, mm = int(tp[0]), int(tp[1])
        sp = tp[2].split(".")
        ss = int(sp[0])
        us = int((sp[1] + "000000")[:6]) if len(sp) > 1 and sp[1] else 0
        return datetime(y, m, d, hh, mm, ss, us).timestamp()
    except (ValueError, TypeError, OverflowError):
        return None


def telemetry_series(sid, max_pts=900):
    sid = safe_id(sid)
    folder = os.path.join(ROOT, sid)
    t = _read(os.path.join(folder, "test.json"))
    if not t:
        raise KeyError("No such stability test")
    started_ts = float(t.get("started_ts") or 0)
    hw_path = os.path.join(folder, "hwinfo.csv")
    if os.path.isfile(hw_path):
        import sys
        if HERE not in sys.path:
            sys.path.insert(0, HERE)
        import telemetry
        try:
            hw = telemetry.HwLog(hw_path)
            rows = hw.rows_between(0)
        except Exception:
            rows = []
        if len(rows) >= 2:
            n = len(rows)
            if n > max_pts:
                idxs = sorted({round(i * (n - 1) / (max_pts - 1)) for i in range(max_pts)})
                sel = [rows[i] for i in idxs]
            else:
                sel = rows
            ts_raw = [_parse_hw_ts(r[0], r[1]) if len(r) >= 2 else None for r in sel]
            first_ts = next((x for x in ts_raw if x is not None), None)
            if first_ts is None:
                base_ts = started_ts
                ts_raw = [base_ts + i for i in range(len(sel))]
            else:
                base_ts = min(started_ts, first_ts) if started_ts and abs(first_ts - started_ts) <= 3600 else first_ts
            t_arr = []
            prev_t = 0.0
            cols = {k: [] for k in (
                "gpu_clock", "gpu_eff_clock", "gpu_load", "gpu_voltage", "gpu_power",
                "lim_power", "lim_thermal", "lim_rel_volt", "lim_max_volt", "lim_util",
                "gpu_temp", "hotspot", "gpu_mem_temp", "cpu_temp", "conn_pin_max", "conn_temp",
            )}

            def _r(val, dec):
                return round(val, dec) if val is not None else None

            for idx, r in enumerate(sel):
                ts = ts_raw[idx]
                rel = round(ts - base_ts, 2) if ts is not None else prev_t
                if rel < prev_t:
                    rel = prev_t
                prev_t = rel
                t_arr.append(rel)
                v = hw.values(r)
                cols["gpu_clock"].append(_r(v.get("gpu_clock_mhz"), 1))
                cols["gpu_eff_clock"].append(_r(v.get("gpu_eff_mhz"), 1))
                cols["gpu_load"].append(_r(v.get("gpu_load"), 1))
                cols["gpu_voltage"].append(_r(v.get("gpu_volt"), 4))
                cols["gpu_power"].append(_r(v.get("gpu_power"), 1))
                cols["lim_power"].append(v.get("power_limited"))
                cols["lim_thermal"].append(v.get("lim_thermal"))
                cols["lim_rel_volt"].append(v.get("lim_rel_volt"))
                cols["lim_max_volt"].append(v.get("lim_max_volt"))
                cols["lim_util"].append(v.get("lim_util"))
                cols["gpu_temp"].append(_r(v.get("gpu_temp"), 1))
                cols["hotspot"].append(_r(v.get("hotspot"), 1))
                cols["gpu_mem_temp"].append(_r(v.get("mem_junction"), 1))
                cols["cpu_temp"].append(_r(v.get("cpu_temp"), 1))
                cols["conn_pin_max"].append(_r(v.get("pin_max"), 2))
                cols["conn_temp"].append(_r(v.get("conn_temp"), 1))
            out = {"source": "hwinfo", "base_ts": base_ts, "samples": n, "t": t_arr}
            for k, arr in cols.items():
                if any(x is not None for x in arr):
                    out[k] = arr
            return out

    sp = t.get("spark") or []
    if len(sp) >= 2:
        first_ts = float(sp[0][0])
        base_ts = min(started_ts, first_ts) if started_ts and abs(first_ts - started_ts) <= 3600 else first_ts
        t_arr = []
        gpu_clock, gpu_power, hotspot, gpu_voltage = [], [], [], []
        prev_t = 0.0
        for p in sp:
            rel = round(float(p[0]) - base_ts, 2)
            if rel < prev_t:
                rel = prev_t
            prev_t = rel
            t_arr.append(rel)
            gpu_clock.append(p[1] if len(p) > 1 and p[1] is not None and p[1] > 0 else None)
            gpu_power.append(p[2] if len(p) > 2 and p[2] is not None else None)
            hotspot.append(p[3] if len(p) > 3 and p[3] is not None and p[3] > 0 else None)
            gpu_voltage.append(p[4] if len(p) > 4 and p[4] is not None and p[4] > 0 else None)
        out = {"source": "spark", "base_ts": base_ts, "samples": len(sp), "t": t_arr}
        for k, arr in (("gpu_clock", gpu_clock), ("gpu_power", gpu_power), ("hotspot", hotspot), ("gpu_voltage", gpu_voltage)):
            if any(x is not None for x in arr):
                out[k] = arr
        return out
    return {"source": "none", "base_ts": started_ts, "samples": 0, "t": []}


def delete_test(sid):
    sid = safe_id(sid)
    p = os.path.join(ROOT, sid)
    if not os.path.isdir(p):
        raise KeyError("No such stability test")
    m = _read(MARKER) or {}
    if m.get("id") == sid:
        raise ValueError("That test is still marked as running")
    shutil.rmtree(p)


# ---------------------------------------------------------------- Windows event log
_NS = "{http://schemas.microsoft.com/win/2004/08/events/event}"


def _utc(ts):
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def query_events(log, xpath, count=40):
    """Events from wevtutil as dicts: provider, id, level, ts, data (list), msg."""
    import xml.etree.ElementTree as ET
    try:
        out = subprocess.run(["wevtutil", "qe", log, "/q:" + xpath, "/f:RenderedXml", "/rd:true", "/c:%d" % count],
                             capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=25, creationflags=NOWIN).stdout
    except Exception:
        return []
    evs = []
    for chunk in re.findall(r"<Event .*?</Event>", out or "", flags=re.S):
        try:
            e = ET.fromstring(chunk)
        except ET.ParseError:
            continue
        sysn = e.find(_NS + "System")
        if sysn is None:
            continue
        prov = sysn.find(_NS + "Provider")
        tc = sysn.find(_NS + "TimeCreated")
        st = (tc.get("SystemTime") if tc is not None else "") or ""
        ts = None
        mt = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d+)?", st)
        if mt:
            try:
                ts = datetime.strptime(mt.group(1), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp() + float(mt.group(2) or 0)
            except ValueError:
                ts = None
        data = [(d.text or "") for d in e.iter(_NS + "Data")]
        msg = e.find(_NS + "RenderingInfo/" + _NS + "Message")
        evs.append({"provider": prov.get("Name") if prov is not None else "", "id": int((sysn.findtext(_NS + "EventID") or "0").strip() or 0),
                    "level": int((sysn.findtext(_NS + "Level") or "0").strip() or 0), "ts": ts, "data": data,
                    "msg": ((msg.text if msg is not None else "") or "").strip()[:300]})
    return evs


_MOD_DLL_SUFFIXES = (".asi",)
_MOD_DLL_WORDS = ("reshade", "optiscaler", "specialk", "shader", "dlssg", "enb", "fsr3", "mod")
_PROXY_DLLS = ("dxgi.dll", "d3d11.dll", "d3d12.dll", "d3d9.dll", "dinput8.dll", "version.dll", "winmm.dll", "winhttp.dll")
_NV_DLLS = ("nvwgf2umx.dll", "nvwgf2um.dll", "nvd3dumx.dll", "nvd3dum.dll", "nvoglv64.dll", "nvgpucomp64.dll",
            "nvlddmkm.sys", "nvwgf2umx_cfg.dll", "nvldumdx.dll", "nvcuda64.dll")
_BUGCHECK_CODES = {
    "0x116": "VIDEO_TDR_FAILURE (GPU reset/overclock instability)",
    "0x119": "VIDEO_SCHEDULER_INTERNAL_ERROR (GPU/VRAM instability)",
    "0x124": "WHEA_UNCORRECTABLE_ERROR (hardware/CPU/PCIe voltage or clock)",
    "0x101": "CLOCK_WATCHDOG_TIMEOUT (CPU hang/undervolt)",
    "0x9c": "MACHINE_CHECK_EXCEPTION (CPU/hardware fault)",
    "0x0a": "IRQL_NOT_LESS_OR_EQUAL",
    "0x133": "DPC_WATCHDOG_VIOLATION",
}


def _classify_module(mod):
    low = (mod or "").strip().lower()
    if not low:
        return "game"
    if low in _NV_DLLS or low.startswith("nv"):
        return "driver"
    if low.endswith(_MOD_DLL_SUFFIXES) or any(w in low for w in _MOD_DLL_WORDS) or low in _PROXY_DLLS:
        return "mod"
    return "game"


def instability_events(since, exe_names=()):
    """Driver resets, LiveKernelEvent 141/117/193, DWM/WHEA errors and crashes of these programs since `since`."""
    t = _utc(since - 2)
    sys_q = ("*[System[((Provider[@Name='nvlddmkm']) or "
             "((Provider[@Name='Display'] or Provider[@Name='Microsoft-Windows-WHEA-Logger']) and (Level=1 or Level=2 or Level=3)))"
             " and TimeCreated[@SystemTime>='%s']]]" % t)
    out = []
    for e in query_events("System", sys_q):
        if e["provider"] == "Microsoft-Windows-WHEA-Logger":
            sub = "whea_pcie" if e["id"] == 17 else ("whea_cpu" if e["id"] in (18, 19) else "whea")
            who = "PCIe/GPU link" if sub == "whea_pcie" else ("CPU core/cache" if sub == "whea_cpu" else "hardware")
            out.append({"kind": "whea", "subkind": sub, "ts": e["ts"],
                        "text": "WHEA %s error (event %d)%s" % (who, e["id"], (": " + e["msg"][:160]) if e["msg"] else "")})
        elif e["provider"] == "Display":
            if e["id"] != 4101:
                continue
            out.append({"kind": "tdr", "blame": "driver", "ts": e["ts"],
                        "text": "NVIDIA driver error / reset (Display event 4101)%s" % ((": " + e["msg"][:160]) if e["msg"] else "")})
        elif e["provider"] == "nvlddmkm":
            if e["level"] not in (1, 2, 3) and e["id"] not in (0, 13, 14, 153):
                continue
            out.append({"kind": "tdr", "blame": "driver", "ts": e["ts"],
                        "text": "NVIDIA driver error / reset (nvlddmkm event %d)%s" % (e["id"], (": " + e["msg"][:160]) if e["msg"] else "")})
    pats = [n.strip().lower() for n in exe_names if n and n.strip()]
    app_q = "*[System[(EventID=1000 or EventID=1001 or EventID=1002) and TimeCreated[@SystemTime>='%s']]]" % t
    for e in query_events("Application", app_q):
        if e["id"] == 1001:
            joined = " ".join(e["data"] + [e["msg"]]).lower()
            m_lke = re.search(r"livekernelevent[^\d]*\b(141|117|193)\b", joined)
            if m_lke:
                out.append({"kind": "tdr", "blame": "driver", "ts": e["ts"],
                            "text": "Silent GPU hardware timeout (Windows LiveKernelEvent %s)" % m_lke.group(1)})
            continue
        app = (e["data"][0] if e["data"] else "").strip()
        low = app.lower()
        if not low:
            continue
        if low == "dwm.exe":
            out.append({"kind": "tdr", "blame": "driver", "ts": e["ts"],
                        "text": "Desktop Window Manager crashed (dwm.exe - GPU/display driver instability)"})
        elif pats and any(fnmatch.fnmatch(low, p) for p in pats):
            mod = e["data"][3].strip() if e["id"] == 1000 and len(e["data"]) > 3 else None
            blame = _classify_module(mod) if e["id"] == 1000 else "game"
            out.append({"kind": "crash" if e["id"] == 1000 else "hang", "blame": blame, "module": mod, "ts": e["ts"],
                        "text": ("%s crashed%s%s" % (app, (" in " + mod) if mod else "", " [mod]" if blame == "mod" else ""))
                        if e["id"] == 1000 else "%s stopped responding (Windows closed it)" % app})
    return out


def restart_events(since):
    t = _utc(since - 2)
    q = ("*[System[TimeCreated[@SystemTime>='%s'] and ((Provider[@Name='Microsoft-Windows-Kernel-Power'] and EventID=41)"
         " or (Provider[@Name='Microsoft-Windows-WER-SystemErrorReporting'] and EventID=1001)"
         " or (Provider[@Name='EventLog'] and (EventID=6008 or EventID=6005)))]]" % t)
    return query_events("System", q, count=20)


# ---------------------------------------------------------------- post-mortem (PC restarted / engine died mid-test)
def _decode_bugcheck(msg):
    m = re.search(r"0x[0-9a-fA-F]+", msg or "")
    if not m:
        return None
    code = "0x" + m.group(0)[2:].lstrip("0").lower().zfill(2)
    return _BUGCHECK_CODES.get(code) or _BUGCHECK_CODES.get(m.group(0).lower())


def _copy_latest_hwinfo_tail(folder):
    if not folder or os.path.isfile(os.path.join(folder, "hwinfo.csv")):
        return
    try:
        import glob
        live_dir = os.path.join(os.path.dirname(HERE), "GameLogger", "GameLogger", "data", "hwinfo_live")
        cands = glob.glob(os.path.join(live_dir, "*.csv")) + glob.glob(os.path.join(live_dir, "*.CSV"))
        if not cands:
            return
        src = max(cands, key=os.path.getmtime)
        sz = os.path.getsize(src)
        with open(src, "rb") as f:
            head_raw = f.read(65536)
            nl = b"\n\x00" if head_raw[:2] == b"\xff\xfe" else b"\n"
            idx = head_raw.find(nl)
            head = head_raw[:idx + len(nl)] if idx >= 0 else head_raw
            start = max(len(head), sz - 2_000_000)
            f.seek(start)
            tail = f.read()
        if start > len(head):
            nl_pos = tail.find(nl)
            tail = tail[nl_pos + len(nl):] if nl_pos >= 0 else tail
        with open(os.path.join(folder, "hwinfo.csv"), "wb") as out:
            out.write(head)
            out.write(tail)
    except Exception:
        pass


def post_mortem():
    """Call when no engine is running. Returns (title, message) if an interrupted test was found and recorded."""
    m = _read(MARKER)
    if not m:
        return None
    sid = m.get("id")
    folder = os.path.join(ROOT, sid) if sid and _SAFE_ID_RE.match(sid) else None
    t = _read(os.path.join(folder, "test.json")) if folder else None
    last = float(m.get("heartbeat") or m.get("started_ts") or time.time())
    evs = restart_events(float(m.get("started_ts") or last))
    bug = next((e for e in evs if e["provider"].endswith("SystemErrorReporting")), None)
    kp = next((e for e in evs if e["provider"].endswith("Kernel-Power")), None)
    unexp = next((e for e in evs if e["provider"] == "EventLog" and e["id"] == 6008), None)
    boot = next((e for e in evs if e["provider"] == "EventLog" and e["id"] == 6005), None)
    if bug:
        hint = _decode_bugcheck(bug["msg"])
        why = "The PC blue-screened during the test (%s)%s." % (
            bug["msg"][:160] or "BugCheck", (" — " + hint) if hint else "")
        kind = "bsod"
    elif kp:
        why = "The PC restarted without shutting down properly during the test (Kernel-Power 41): a hard crash or power loss."
        kind = "system_crash"
    elif unexp:
        why = "Windows shut down unexpectedly during the test (EventLog 6008)."
        kind = "system_crash"
    elif boot:
        why = "Windows restarted normally while the test was running (for example for updates)."
        kind = "restart"
    else:
        why = "The test engine stopped without finishing (GameLogger was closed or the engine crashed)."
        kind = "engine"
    when = time.strftime("%H:%M", time.localtime(last))
    cur = m.get("current") or {}
    where = (" during %s" % cur.get("name")) if cur.get("name") else ""
    msg = "%s Last sign of life %s%s." % (why, when, where)
    if t:
        t.setdefault("runs", []).append({"test": cur.get("test"), "name": cur.get("name") or "?", "n": cur.get("run"),
                                         "start": cur.get("since"), "end": last, "ok": False, "fail_kind": kind, "fail": why})
        try:
            pre_evs = instability_events(float(m.get("started_ts") or last))
            if pre_evs:
                t["events"] = [{"kind": e["kind"], "text": e["text"],
                                "when": time.strftime("%H:%M:%S", time.localtime(e["ts"])) if e.get("ts") else ""}
                               for e in pre_evs][:20]
        except Exception:
            pass
        _copy_latest_hwinfo_tail(folder)
        t["result"] = "failed" if kind in ("bsod", "system_crash") else "interrupted"
        t["verdict"] = ("FAILED: " if t["result"] == "failed" else "Interrupted: ") + msg
        t["ended"] = time.strftime("%Y-%m-%d %H:%M", time.localtime(last))
        t["elapsed_s"] = round(last - float(m.get("started_ts") or last))
        try:
            _atomic(os.path.join(folder, "test.json"), t)
        except OSError:
            pass
    try:
        os.remove(MARKER)
    except OSError:
        pass
    return ("Stability test " + ("failed" if kind in ("bsod", "system_crash") else "interrupted"), msg)



# ---------------------------------------------------------------- phone alerts (ntfy)
PUSH_FILE = os.path.join(HERE, "stability_push.json")
_TOPIC_RE = re.compile(r"^[A-Za-z0-9_-]{6,64}$")


def push_cfg():
    c = _read(PUSH_FILE) or {}
    return {"enabled": bool(c.get("enabled")), "server": c.get("server") or "https://ntfy.sh", "topic": c.get("topic") or "",
            "all_alerts": bool(c.get("all_alerts", True))}


def set_push(changes):
    c = push_cfg()
    if "server" in changes:
        sv = str(changes["server"] or "").strip().rstrip("/")
        if not re.match(r"^https?://[A-Za-z0-9.\-]+(:\d+)?(/[A-Za-z0-9._\-/]*)?$", sv):
            raise ValueError("Server must be a web address like https://ntfy.sh")
        c["server"] = sv
    if "topic" in changes:
        tp = str(changes["topic"] or "").strip()
        if tp and not _TOPIC_RE.match(tp):
            raise ValueError("Topic: 6-64 letters, numbers, - or _")
        c["topic"] = tp
    if "enabled" in changes:
        c["enabled"] = bool(changes["enabled"])
    if "all_alerts" in changes:
        c["all_alerts"] = bool(changes["all_alerts"])
    if c["enabled"] and not c["topic"]:
        import secrets
        c["topic"] = "gamelogger-" + secrets.token_hex(6)
    _atomic(PUSH_FILE, c)
    return c


def push(title, msg, level="info", force=False):
    """Send a notification to the ntfy app on your phone. Returns (ok, error)."""
    c = push_cfg()
    if not (c["enabled"] or force) or not c["topic"]:
        return False, "Phone alerts are off"
    import urllib.request
    prio = {"failed": "urgent", "interrupted": "high", "alert": "high"}.get(level, "default")
    tags = {"failed": "rotating_light", "interrupted": "warning", "passed": "white_check_mark", "alert": "warning"}.get(level, "computer")
    req = urllib.request.Request("%s/%s" % (c["server"], c["topic"]), data=str(msg or "").encode("utf-8"), method="POST",
                                 headers={"Title": str(title or "GameLogger").encode("ascii", "replace").decode("ascii"),
                                          "Priority": prio, "Tags": tags})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return 200 <= r.status < 300, None
    except Exception as e:
        return False, str(e)


# ---------------------------------------------------------------- "Ask Claude" about a stability test
def _f(v, d=0, unit=""):
    if v is None:
        return "-"
    try:
        return ("%." + str(d) + "f%s") % (float(v), unit)
    except (TypeError, ValueError):
        return str(v)


def _dur(s):
    s = int(s or 0)
    return "%dh %02dm" % (s // 3600, (s % 3600) // 60) if s >= 3600 else "%d min" % max(0, round(s / 60))


def _hardware_line():
    """'RTX 3080, Core i9-10900K' for this PC (read from Windows and nvidia-smi, never assumed)."""
    try:
        import sys
        root = os.path.dirname(HERE)
        if root not in sys.path:
            sys.path.append(root)
        from gamelogger import apps, hwlimits
        g = apps.nvidia_gpus()
        gpu = re.sub(r"^NVIDIA\s+(GeForce\s+)?", "", g[0]["name"]) if g else "NVIDIA GPU"
        return "%s, %s" % (gpu, hwlimits.cpu_short())
    except Exception:
        return "my PC"


def brief(sid, attached=None):
    """The test written out for a new Claude chat. attached: None (text only), "folder" or "zip"."""
    d = detail(sid)
    t, summ, cov = d["test"], d["summary"], d["coverage"]
    o = t.get("options") or {}
    L = ["I ran a stability test of my GPU overclock (%s) with GameLogger. Is it stable, what does "
         "any failure point to, and what should I change or test next?" % _hardware_line(), "",
         "# %s" % t.get("title"), "Result: %s" % (t.get("verdict") or t.get("result")),
         "Started %s, ran %s of %s planned. Options: %s." % (t.get("started"), _dur(t.get("elapsed_s")), _dur(t.get("planned_s")), ", ".join(x for x in [
             "G-SYNC/V-Sync off" if o.get("sync_off") else "G-SYNC/V-Sync as normal", "light-load swings" if o.get("swings") else None,
             ("every other game run capped at %s fps" % o["cap_fps"]) if o.get("cap_fps") else None,
             "stock clocks" if o.get("profile") == "stock" else (("Afterburner Profile%s" % o["profile"]) if o.get("profile") else None),
             "WHEA errors ignored" if o.get("stop_on_whea") is False else None] if x))]
    if t.get("recheck_of"):
        L.append("This was a re-check of an earlier failed test: %s (%s)." % (t["recheck_of"].get("title"), t["recheck_of"].get("verdict")))
    L += ["", "## Settings tested"] + ["- %s: %s" % kv for kv in (t.get("settings") or {}).items()]
    if cov.get("top_pct") is not None or cov.get("max_mhz"):
        L += ["", "## Coverage", "Top of the V/F curve: %s V and up (%s MHz). Time there under load: %s. Peak clock: %s MHz. Big load swings: %s." % (
            _f(cov.get("v_top"), 3), _f(cov.get("top_mhz")), _f(cov.get("top_pct"), 1, "%"), _f(cov.get("max_mhz")), cov.get("swings"))]
        if cov.get("vbins"):
            L.append("Voltage bands (mV): " + ", ".join("%d-%d mV %.0f%%" % (b["mv"], b["mv"] + 25, b["pct"]) for b in cov["vbins"]))
    s = t.get("search")
    if s:
        L += ["", "## Find-my-limit levels (%s, %s min each)" % (s.get("what"), s.get("level_min"))]
        L += ["- %s: %s%s" % (lv["label"], lv.get("result", "not reached"), (" - " + lv["fail"]) if lv.get("fail") else "") for lv in s.get("levels") or []]
    c = t.get("curve")
    if c:
        if c.get("mode") == "scan":
            L += ["", "## Target curve scan (%s%s-%s mV, %s min per point)" % (
                "live in-game, " if c.get("live") else "", c.get("lo_mv"), c.get("hi_mv"), c.get("step_min"))]
            L += ["- %d mV%s: %s%s%s" % (
                st["mv"], (" (%d MHz)" % st["mhz"]) if st.get("mhz") else "",
                st.get("result", "not reached"),
                (" - on target %.0f%% (med %.0f mV)" % (st["on_target_pct"], st["med_mv"])) if st.get("on_target_pct") is not None else "",
                (" - " + st["fail"]) if st.get("fail") else ""
            ) for st in c.get("steps") or []]
        else:
            L += ["", "## Target curve (%s)" % ("point %s mV" % c.get("mv") if c.get("mode") == "point" else "band %s-%s mV" % (c.get("lo_mv"), c.get("hi_mv")))]
            if c.get("cap_mhz"):
                L.append("Afterburner V/F ceiling flattened at %s MHz (%s mV)." % (c["cap_mhz"], c.get("hi_mv")))
    L += ["", "## Per test", "| Test | Runs ok | Time | Result avg (min-max) | Consistency | 1% low | Stutters/min | Top of curve | Peak MHz | Stretch | Avg W | Max hotspot | Max VRAM | Max conn | Max pin A |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for b in summ:
        res = ("%s (%s-%s) %s" % (_f(b.get("mean"), 1), _f(b.get("min"), 1), _f(b.get("max"), 1), b.get("unit") or "")) if b.get("mean") is not None else "-"
        L.append("| %s%s | %s/%s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            b["name"], (" @ " + b["level"]) if b.get("level") else "", b["ok"], b["runs"], _dur(b["secs"]), res, _f(b.get("stability_pct"), 1, "%"),
            _f(b.get("low1_min"), 1, " fps"), _f(b.get("stutters_min"), 2), _f(b.get("top_pct"), 1, "%"), _f(b.get("max_mhz")),
            _f(b.get("stretch_pct"), 2, "%"), _f(b.get("avg_power")), _f(b.get("max_hotspot_c"), 1), _f(b.get("max_mem_junction_c"), 1),
            _f(b.get("max_conn_c"), 1), _f(b.get("max_pin_a"), 2)))
    fail = next((r for r in t.get("runs") or [] if not r.get("ok") and r.get("fail_kind") not in (None, "stopped")), None)
    if fail:
        L += ["", "## What failed", "%s, run %s, %s into the run: %s (%s%s)." % (
            fail.get("name"), fail.get("n"), _dur(fail.get("dur_s")), fail.get("fail"), fail.get("fail_kind"),
            (", blame: " + fail["blame"]) if fail.get("blame") else "")]
        cs = fail.get("crash_snap")
        if isinstance(cs, dict) and any(cs.get(k) is not None for k in ("volt", "clk", "power", "hotspot")):
            L.append("At crash instant: %s MHz (eff %s MHz) @ %s V, %s W, hotspot %s C, VRAM %s C, max pin %s A, CPU %s C." % (
                _f(cs.get("clk")), _f(cs.get("eff_clk")), _f(cs.get("volt"), 3), _f(cs.get("power")),
                _f(cs.get("hotspot"), 1), _f(cs.get("vram_t"), 1), _f(cs.get("pin_max"), 2), _f(cs.get("cpu_t"), 1)))
    if t.get("events"):
        L += ["", "## Windows event log during the test"] + ["- %s %s" % (e.get("when"), e.get("text")) for e in t["events"][:12]]
    runs = (t.get("runs") or [])[-25:]
    if runs:
        L += ["", "## Runs (latest %d)" % len(runs), "| # | Test | Length | Result | Score/fps | Capped | Top of curve | Peak MHz | 1% low | Max hotspot |",
              "|---|---|---|---|---|---|---|---|---|---|"]
        for r in runs:
            cv = (r.get("hw") or {}).get("cov") or {}
            L.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
                r.get("n"), (r.get("name") or "Run") + ((" @ " + r["level"]) if r.get("level") else ""), _dur(r.get("dur_s")),
                "ok" if r.get("ok") else (r.get("fail_kind") or "fail"), _f(r.get("value"), 1), r.get("capped") or "-",
                _f(cv.get("top_pct"), 1, "%"), _f(cv.get("max_mhz")), _f((r.get("frames") or {}).get("low1_fps"), 0),
                _f((r.get("hw") or {}).get("max_hotspot_c"), 1)))
    if attached:
        L += ["", "Attached: test.json (every run in full), hwinfo.csv (HWiNFO's sensor log for the whole test, as HWiNFO wrote it; "
              "maybe cp1252) and frames-*.csv (PresentMon's per-frame log for the failing run and the last runs before it)."]
    return "\n".join(L)


def export(sid, root, zip_it=False):
    """The test's files for Claude: written to <root>/stability-<id>/ (and packed into a .zip for the phone)."""
    import gzip
    sid = safe_id(sid)
    src = os.path.join(ROOT, sid)
    t = _read(os.path.join(src, "test.json"))
    if not t:
        raise KeyError("No such stability test")
    out = os.path.join(str(root), "stability-" + sid)
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    files = ["test.json"]
    shutil.copy2(os.path.join(src, "test.json"), os.path.join(out, "test.json"))
    if os.path.isfile(os.path.join(src, "hwinfo.csv")):
        shutil.copy2(os.path.join(src, "hwinfo.csv"), os.path.join(out, "hwinfo.csv"))
        files.append("hwinfo.csv")
    runs = t.get("runs") or []
    want = [r for r in runs if r.get("frames_file") and not r.get("ok")] + [r for r in runs if r.get("frames_file")][-3:]
    seen = set()
    for r in want:
        fn = r["frames_file"]
        if fn in seen or not os.path.isfile(os.path.join(src, fn)):
            continue
        seen.add(fn)
        plain = fn[:-3] if fn.endswith(".gz") else fn
        if fn.endswith(".gz"):
            with gzip.open(os.path.join(src, fn), "rb") as a, open(os.path.join(out, plain), "wb") as b:
                shutil.copyfileobj(a, b)
        else:
            shutil.copy2(os.path.join(src, fn), os.path.join(out, plain))
        files.append(plain)
    text = brief(sid, "zip" if zip_it else "folder")
    with open(os.path.join(out, "summary.md"), "w", encoding="utf-8") as f:
        f.write(text)
    files.append("summary.md")
    info = {"folder": out, "files": [{"name": n, "bytes": os.path.getsize(os.path.join(out, n))} for n in files], "text": text}
    if zip_it:
        import zipfile
        z = out + ".zip"
        with zipfile.ZipFile(z + ".tmp", "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for n in files:
                zf.write(os.path.join(out, n), arcname="stability-%s/%s" % (sid, n))
        os.replace(z + ".tmp", z)
        info["zip"] = z
    return info
