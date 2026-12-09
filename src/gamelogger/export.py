"""The full logs of one session, ready to hand to Claude: the HWiNFO CSV, the PresentMon CSV and the written briefing.

export(s) writes them to data/exports/<session id>/ (the "Ask Claude" button attaches that folder in the Claude
desktop app) and zip_path(s) packs the same files into one .zip for the phone, where files can't be attached by link.

PresentMon's own CSV is kept (gzipped) for sessions recorded with v2.4 onwards, for presentmon_csv_days. For older
sessions, or once it has been tidied away, the CSV is rebuilt from GameLogger's per-frame store (frames.npz): every
frame is there, with the main PresentMon columns, but not every column PresentMon wrote."""
import gzip
import os
import shutil
import time
import zipfile

import numpy as np

from . import frames, paths
from .parse_presentmon import MODE_NAMES

EXPORTS = paths.DATA / "exports"
KEEP = 6                                      # newest exports kept; older ones are removed as new ones are made

# PresentMon 2.x column names for what frames.npz stores
PM_COLS = [("t", "TimeInSeconds", 6), ("ft", "MsBetweenPresents", 4), ("disp", "MsBetweenDisplayChange", 4),
           ("display_latency", "MsUntilDisplayed", 4), ("display_latency_v2", "DisplayLatency", 4), ("cpu_busy", "MsCPUBusy", 4), ("cpu_wait", "MsCPUWait", 4),
           ("gpu_busy", "MsGPUBusy", 4), ("gpu_wait", "MsGPUWait", 4), ("pc_latency", "MsPCLatency", 4),
           ("input_latency", "MsAllInputToPhotonLatency", 4), ("click_latency", "MsClickToPhotonLatency", 4),
           ("displayed_time", "DisplayedTime", 4), ("dropped", "Dropped", 0)]

README = """Files from GameLogger for one gaming session.

summary.md       GameLogger's write-up: headline numbers, findings, setup, sensor summary and a timeline.
hwinfo.csv       HWiNFO's sensor log for the session, as HWiNFO wrote it: one row per poll, every sensor
                 HWiNFO showed. The first column is the date and time. It may be in the Windows ANSI code
                 page (cp1252) rather than UTF-8, and HWiNFO repeats the header as the last line.
presentmon.csv   {pm}
Times in summary.md are minutes:seconds from the start of the session. In hwinfo.csv they are wall-clock times;
the session started at {start} (local time). {pmtime}
"""
PM_RAW = ("PresentMon's own log: one row per frame the game presented, every column PresentMon 2.x writes.")
PM_REBUILT = ("Every frame the game presented, rebuilt from GameLogger's per-frame store because PresentMon's own CSV\n"
              "                 wasn't kept for this session. Main PresentMon columns only, named as PresentMon names them;\n"
              "                 TimeInSeconds is seconds from the start of the session. PresentMode comes from the frame's\n"
              "                 present mode.")


def _session_dir(s):
    return paths.DATA / (s.get("folder") or os.path.join("sessions", s["id"]))


def _find(folder, base):
    for name in (base, base + ".gz"):
        p = folder / name
        if p.exists():
            return p
    return None


def _copy_plain(src, dst):
    if str(src).endswith(".gz"):
        with gzip.open(src, "rb") as a, open(dst, "wb") as b:
            shutil.copyfileobj(a, b, 1 << 20)
    else:
        shutil.copyfile(src, dst)


def _rebuild_presentmon(npz, dst, app_name=""):
    pm = frames.load_npz(str(npz))
    n = len(pm.get("t", []))
    cols = [(k, name, d) for k, name, d in PM_COLS if k in pm and len(pm[k]) == n]
    modes = pm.get("mode_code") if "mode_code" in pm and len(pm["mode_code"]) == n else None
    with open(dst, "w", encoding="utf-8", newline="\n") as f:
        f.write(",".join(["Application"] + [c[1] for c in cols] + (["PresentMode"] if modes is not None else [])) + "\n")
        app = (pm.get("meta") or {}).get("process") or app_name or ""
        step = 20000
        for i0 in range(0, n, step):
            chunk = [np.asarray(pm[k][i0:i0 + step], dtype=float) for k, _, _ in cols]
            mc = modes[i0:i0 + step] if modes is not None else None
            lines = []
            for j in range(len(chunk[0]) if chunk else 0):
                row = [app] + ["" if not np.isfinite(c[j]) else f"{c[j]:.{d}f}" for c, (_, _, d) in zip(chunk, cols)]
                if mc is not None:
                    row.append(MODE_NAMES.get(int(mc[j]), "") if np.isfinite(mc[j]) else "")
                lines.append(",".join(row))
            f.write("\n".join(lines) + "\n")
    return n


def _tidy():
    if not EXPORTS.exists():
        return
    items = sorted((p for p in EXPORTS.iterdir()), key=lambda p: p.stat().st_mtime, reverse=True)
    dirs = [p for p in items if p.is_dir()]
    zips = [p for p in items if p.suffix == ".zip"]
    for p in dirs[KEEP:]:
        shutil.rmtree(p, ignore_errors=True)
    for p in zips[KEEP:]:
        try:
            p.unlink()
        except OSError:
            pass


def _write_logs(s, out):
    """hwinfo.csv and presentmon.csv for one session into folder out. Returns (files, presentmon kind)."""
    src = _session_dir(s)
    hw = _find(src, "hwinfo.csv")
    pm_raw = _find(src, "presentmon.csv")
    npz = src / "frames.npz"
    if not hw and not pm_raw and not npz.exists():
        raise FileNotFoundError(f"The logs of {s['game_name']} on {time.strftime('%d %b', time.localtime(s['start_ts']))} "
                                "have been tidied away (Settings, Keep per-frame data for).")
    out.mkdir(parents=True, exist_ok=True)
    files = []
    if hw:
        _copy_plain(hw, out / "hwinfo.csv")
        files.append("hwinfo.csv")
    pm_kind = None
    if pm_raw:
        _copy_plain(pm_raw, out / "presentmon.csv")
        pm_kind = "raw"
    elif npz.exists():
        _rebuild_presentmon(npz, out / "presentmon.csv", ((s.get("summary") or {}).get("frames") or {}).get("process") or "")
        pm_kind = "rebuilt"
    if pm_kind:
        files.append("presentmon.csv")
    return files, pm_kind


def _pm_offset_text(s, pm_kind):
    if pm_kind != "raw":
        return ""
    try:
        from .processor import load_meta
        meta = load_meta(str(_session_dir(s)))
        off = (meta.get("pm_started_at") or s["start_ts"]) - s["start_ts"]
        return f"presentmon.csv's time column counts from when PresentMon started, {off:.1f} s after the session began."
    except Exception:
        return "presentmon.csv's time column counts from when PresentMon started, a few seconds after the session began."


def export(s, brief_text):
    """Write the session's logs to data/exports/<id>/. Returns {folder, files, presentmon} or raises FileNotFoundError."""
    out = EXPORTS / s["id"]
    if out.exists():
        shutil.rmtree(out, ignore_errors=True)
    files, pm_kind = _write_logs(s, out)
    (out / "summary.md").write_text(brief_text, encoding="utf-8")
    start = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(s["start_ts"]))
    pmtime = _pm_offset_text(s, pm_kind)
    (out / "README.txt").write_text(README.format(pm=PM_RAW if pm_kind == "raw" else PM_REBUILT if pm_kind else "(no frame data)",
                                                  start=start, pmtime=pmtime), encoding="utf-8")
    files += ["summary.md", "README.txt"]
    _tidy()
    return {"folder": str(out), "files": [{"name": f, "bytes": (out / f).stat().st_size} for f in files], "presentmon": pm_kind}


def zip_path(s, brief_text):
    """Export, then pack the folder into data/exports/<id>.zip. Returns the zip's path."""
    info = export(s, brief_text)
    folder = info["folder"]
    z = EXPORTS / f"{s['id']}.zip"
    tmp = z.with_suffix(".zip.tmp")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for f in info["files"]:
            zf.write(os.path.join(folder, f["name"]), arcname=f"{s['id']}/{f['name']}")
    os.replace(tmp, z)
    return z


def _label(i):
    return "ABCD"[i]


def export_many(sessions, brief_text):
    """Logs of 2-4 sessions side by side: data/exports/compare-<ids>/A-<id>/..., B-<id>/... plus summary.md."""
    key = "compare-" + "-".join(s["id"][:15] for s in sessions)
    out = EXPORTS / key
    if out.exists():
        shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True, exist_ok=True)
    files, notes = [], []
    for i, s in enumerate(sessions):
        sub = f"{_label(i)}-{s['id']}"
        f, kind = _write_logs(s, out / sub)
        files += [f"{sub}/{x}" for x in f]
        when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(s["start_ts"]))
        pm = {"raw": "PresentMon's own log, every column", "rebuilt": "rebuilt from GameLogger's per-frame store, main columns only"}.get(kind, "none")
        notes.append(f"{sub}/  Session {_label(i)}: {s['game_name']}, started {when} (local time), profile {s.get('profile') or 'Default'}.\n"
                     f"     presentmon.csv: {pm}. {_pm_offset_text(s, kind)}")
    (out / "summary.md").write_text(brief_text, encoding="utf-8")
    (out / "README.txt").write_text(
        "Files from GameLogger comparing gaming sessions.\n\nsummary.md  GameLogger's side-by-side write-up.\n\n" + "\n".join(notes) +
        "\n\nEach folder has hwinfo.csv (HWiNFO's sensor log: one row per poll, wall-clock times, possibly cp1252, header repeated "
        "as the last line) and presentmon.csv (one row per frame).\n", encoding="utf-8")
    files += ["summary.md", "README.txt"]
    _tidy()
    return {"folder": str(out), "files": [{"name": f, "bytes": (out / f).stat().st_size} for f in files]}


def zip_many(sessions, brief_text):
    info = export_many(sessions, brief_text)
    folder = info["folder"]
    z = EXPORTS / (os.path.basename(folder) + ".zip")
    tmp = z.with_suffix(".zip.tmp")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for f in info["files"]:
            zf.write(os.path.join(folder, f["name"]), arcname=f"{os.path.basename(folder)}/{f['name']}")
    os.replace(tmp, z)
    return z
