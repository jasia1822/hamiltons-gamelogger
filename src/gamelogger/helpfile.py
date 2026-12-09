"""Save a help file: one zip to attach to a GitHub issue when something doesn't work.

In it: a fresh self-test report, GameLogger's own logs, the Setup log, the Clock sweep logs and its interrupted-test
record, what this PC can use (features), a PC summary, the settings, RHI's newest logs, and a copy of the Afterburner
profile file for the card in use (read only, never changed). Left out: sessions, recordings, game saves and artwork.
Text is scrubbed: the Windows user folder and the PC's name become <you> and <pc>, GitHub tokens become <token>."""
import ctypes
import datetime
import json
import os
import platform
import re
import threading
import time
import zipfile

from . import paths

TAIL = 2 << 20                       # bytes kept from the end of each log
TEXT = {".log", ".txt", ".json", ".cfg", ".ini", ".csv", ".md"}


def desktop():
    """The real Desktop folder (OneDrive moves it on many Windows 11 PCs)."""
    try:
        buf = ctypes.create_unicode_buffer(520)
        if ctypes.windll.shell32.SHGetFolderPathW(0, 0x10, 0, 0, buf) == 0 and buf.value:
            return buf.value
    except Exception:
        pass
    return os.path.join(os.path.expanduser("~"), "Desktop")


def _scrub_rules():
    rules = []
    prof = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    user = os.environ.get("USERNAME") or os.path.basename(prof)
    if user:
        for sep in ("\\", "\\\\", "/"):          # plain, JSON-escaped and forward-slash spellings
            rules.append((re.compile(re.escape("Users" + sep + user) + r"(?=[\\/\"' ]|$)", re.I | re.M),
                          "Users" + sep + "<you>"))
        rules.append((re.compile(r"\\" + re.escape(user) + r"(?=[\r\n\"' ,;:]|$)", re.I), r"\\<you>"))
        rules.append((re.compile(r"(?i)\bfor\s+" + re.escape(user) + r"(?=[\r\n\"' ,;:.`]|$)"), "for <you>"))
        if len(user) >= 4 and user.lower() not in {"user", "users", "admin", "administrator", "owner", "gamer", "gaming",
                                                   "player", "home", "windows", "default", "guest", "test"}:
            rules.append((re.compile(r"\b" + re.escape(user) + r"\b", re.I), "<you>"))
    rules.append((re.compile(r"S-1-5-21(?:-\d+){4}"), "<sid>"))      # the Windows account ID (in mVolt+'s folder)
    rules.append((re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"), "<token>"))   # RHI's logs
    pc = os.environ.get("COMPUTERNAME") or ""
    if len(pc) >= 4:
        rules.append((re.compile(r"\b" + re.escape(pc) + r"\b", re.I), "<pc>"))
    return rules


def scrub(text, rules=None):
    for rx, rep in (rules if rules is not None else _scrub_rules()):
        text = rx.sub(lambda _m, r=rep: r, text)
    return text


def _read_text(path):
    with open(path, "rb") as f:
        size = os.path.getsize(path)
        if size > TAIL:
            f.seek(size - TAIL)
        raw = f.read()
    t = raw.decode("utf-8", errors="replace")
    return ("[...only the last %d KB of this file...]\n" % (TAIL >> 10) + t) if size > TAIL else t


def _fresh_doctor(cfg, wait_s=90):
    """Run the self-test (what Check setup does) so the report is from now, not from install day."""
    from . import doctor
    done = {}

    def go():
        try:
            doctor.run_doctor(cfg)
            done["ok"] = True
        except Exception as e:
            done["error"] = str(e)
    t = threading.Thread(target=go, daemon=True)
    t.start()
    t.join(wait_s)
    return "finished" if done.get("ok") else ("failed: " + done["error"] if "error" in done else "still running")


def pc_summary(cfg):
    lines = ["GameLogger help file, made %s" % datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
             "Windows: %s (%s)" % (platform.platform(), platform.version())]
    ver = paths.ROOT / "VERSION.txt"
    if ver.exists():
        lines.append("GameLogger: " + ver.read_text(encoding="utf-8", errors="replace").strip())
    from . import apps, hwlimits
    for label, fn in (("Graphics card", hwlimits.gpu_info), ("Processor", hwlimits.cpu_name),
                      ("MSI Afterburner", apps.afterburner_version), ("Afterburner profile file", apps.afterburner_profile_cfg),
                      ("3DMark", apps.threedmark), ("mVolt+", apps.mvolt_exe), ("HWiNFO", lambda: cfg.get("hwinfo_path") or "found automatically")):
        try:
            lines.append("%s: %s" % (label, fn()))
        except Exception as e:
            lines.append("%s: (couldn't check: %s)" % (label, e))
    return "\n".join(lines) + "\n"


def _files():
    """(path on this PC, name in the zip) for everything that goes in."""
    out = []
    for p in sorted(paths.LOGS.glob("*.log*")) + [paths.LOGS / "doctor.txt", paths.LOGS / "doctor.json"]:
        out.append((p, "logs/" + p.name))
    setup = paths.ROOT / "setup"
    for pat in ("*.log", "*.txt"):
        out += [(p, "setup/" + p.name) for p in sorted(setup.glob(pat))]
    cs = paths.ROOT / "ClockSweep"
    logs = sorted(cs.rglob("*.log"), key=lambda p: p.stat().st_mtime, reverse=True)[:12] if cs.exists() else []
    out += [(p, "clocksweep/" + p.name) for p in logs]
    for name in ("pending_restore.json", "settings.json", "stability_games.json"):
        out.append((cs / name, "clocksweep/" + name))
    out.append((paths.CONFIG_PATH, "settings/config.json"))
    # RHI's own newest logs (its first scan, Update DLSS's source): the last two sessions and the last crash report
    rhi_logs = os.path.join(os.environ.get("LOCALAPPDATA", ""), "RHI", "logs")
    if os.path.isdir(rhi_logs):
        from pathlib import Path
        for pat, keep in (("session_*.txt", 2), ("crash_*.txt", 1)):
            newest = sorted(Path(rhi_logs).glob(pat), key=lambda p: p.stat().st_mtime, reverse=True)[:keep]
            out += [(p, "rhi/" + p.name) for p in newest]
    try:
        from . import apps
        ab = apps.afterburner_profile_cfg()
        if ab:
            out.append((ab, "afterburner/" + os.path.basename(str(ab))))
    except Exception:
        pass
    return [(p, n) for p, n in out if os.path.isfile(str(p))]


def build(cfg, dest_dir=None, run_doctor=True):
    """Write the zip (to the Desktop unless dest_dir is given) and return its full path."""
    rules = _scrub_rules()
    notes = []
    if run_doctor:
        notes.append("Self-test: " + _fresh_doctor(cfg))
    dest_dir = dest_dir or desktop()
    try:
        os.makedirs(dest_dir, exist_ok=True)
    except OSError:
        dest_dir = str(paths.DATA / "help")
        os.makedirs(dest_dir, exist_ok=True)
    if os.path.normcase(os.path.abspath(dest_dir)) == os.path.normcase(str(paths.DATA / "help")):
        for old in sorted((paths.DATA / "help").glob("GameLogger help *.zip"))[:-2]:   # phone downloads: keep 3
            try:
                old.unlink()
            except OSError:
                pass
    name = "GameLogger help %s.zip" % datetime.datetime.now().strftime("%Y-%m-%d %H%M%S")
    path = os.path.join(dest_dir, name)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("pc.txt", scrub(pc_summary(cfg), rules))
        try:
            from . import features
            z.writestr("features.json", scrub(json.dumps(features.compute(cfg), indent=1, default=str), rules))
        except Exception as e:
            notes.append("features: " + str(e))
        bk = paths.DATA / "afterburner-backups"
        if bk.exists():
            z.writestr("afterburner/backups.txt", "\n".join(sorted(p.name for p in bk.iterdir())) + "\n")
        for p, arc in _files():
            try:
                if os.path.splitext(str(p))[1].lower() in TEXT:
                    z.writestr(arc, scrub(_read_text(p), rules))
                else:
                    z.write(str(p), arc)
            except OSError as e:
                notes.append("%s: %s" % (arc, e))
        z.writestr("README.txt", "Attach this file to an issue on Hamiltons GameLogger's GitHub page. It has GameLogger's logs and settings, "
                   "not your games, saves or recordings.\n\n" + "\n".join(notes) + "\n")
    return path
