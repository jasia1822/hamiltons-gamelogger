"""Stability test engine: run benchmarks and games over and over for the time you set, and stop the moment something
crashes. Started by GameLogger's Clock sweep tab (Stability test) through sweep.py, which provides status/log/stop.

Each test in a run is one of (see stabdata.py for the list):
  3DMark       a saved 3DMark calibration, run again and again
  cmd_bench    Cyberpunk 2077: started with -benchmark, relaunched for every run, average fps read from summary.json
  taught_bench Gears of War: E-Day: its benchmark is started with the clicks/keys you taught it, relaunched every run
  roam         FF7 Remake / Rebirth: loads your save with the presses you taught it, then walks about at random while
               turning the camera until its time is up

Options on top:
  light-load swings  during roam turns it pauses (Esc) or looks at the sky now and then, so load drops and comes back
                     and the card climbs to the top of its curve - where light-load crashes come from
  capped turns       every other game run/turn starts with the driver frame limiter set (e.g. 60 fps)
  frame times        PresentMon records every frame of each game run: average, 1% low and stutters
  test on            what's applied now, stock clocks (all offsets removed) or a saved Afterburner profile; anything
                     changed is backed up first and put back at the end (pending_restore.json covers a crash)
  find my limit      runs the tests at a setting, and on a crash lowers it a step and tries again, until one passes
Coverage: each run reports how long the card spent at the top of its V/F curve, the highest clock it reached, how
many big load swings there were and how far the effective clock fell behind the requested one (clock stretching).

It counts as a failure (and the test stops, with an alarm and a notification) when the game or 3DMark closes by
itself, stops responding, shows an error box or a crash reporter; 3DMark marks a run FAILED; the NVIDIA driver resets;
Windows logs a WHEA error; the GPU drops to idle for a minute mid-run; or a Clock sweep safety limit trips. After a
driver reset Afterburner and mVolt+ are restarted so your overclock is applied again.
"""
import collections
import csv
import glob
import gzip
import json
import math
import os
import random
import shutil
import statistics
import subprocess
import threading
import time
import traceback

import afterburner as ab
import absafe
import gameinput as gi
import gpuclock
import mvolt
import nvdrs
import rtss
import stabdata as sd
import tdmark
import telemetry

HERE = os.path.dirname(os.path.abspath(__file__))
PENDING = os.path.join(HERE, "pending_restore.json")
NOWIN = 0x08000000
CRASH_REPORTERS = ["crashreportclient*", "*crashreporter*", "*crash_reporter*", "*errorreporter*", "*bugsplat*", "*crashsender*"]
WATCHDOGS = ["*crashpad_handler*", "*sentry*", "*crash_handler*", "*crashhandler*"]
STANDBY_GRACE_S = 90       # a hidden crash reporter started within this long of the game is a standby watcher, not a crash
STOPPED = "Stopped from the dashboard"
STOPPED_KEYS = "Stopped with Ctrl+Alt+End on the PC"
CAP_KINDS = ("cmd_bench", "taught_bench", "roam")
DEFAULTS = {"idle_w": 60, "idle_s": 60, "hang_s": 30, "load_hang_s": 120, "window_timeout_s": 300, "settle_s": 15,
            "bench_timeout_s": 600, "save_backups_keep": 6, "roam_turn_min": 15, "swing_every_s": (80, 170),
            "pm_session": "GLStability"}


class Fail(Exception):
    def __init__(self, kind, text, blame=None, subkind=None):
        super().__init__(text)
        self.kind = kind
        self.blame = blame
        self.subkind = subkind


class Stop(Exception):
    pass


def _classify(trip):
    return "whea" if trip.startswith("WHEA") else ("telemetry" if "telemetry" in trip else "safety")


class StabDog(telemetry.Watchdog):
    """The Clock sweep watchdog (pin current, connector, hotspot, VRAM, HWiNFO stalls) plus WHEA errors."""

    def __init__(self, hw, limits, whea=True, **kw):
        super().__init__(hw, limits, **kw)
        self.whea = whea
        self.whea_base = None
        self.whea_path = None

    def _check_row(self, r):
        super()._check_row(r)
        if self.tripped or not self.whea:
            return
        v = self.last.get("whea")
        if v is None:
            return
        if self.whea_path != self.hw.path or self.whea_base is None:
            self.whea_path, self.whea_base = self.hw.path, v
            return
        if v > self.whea_base:
            self.tripped = "WHEA: Windows logged %d new hardware error%s during the test - an unstable overclock or undervolt is the usual cause" % (
                v - self.whea_base, "s" if v - self.whea_base != 1 else "")


# ---------------------------------------------------------------- watching one game / 3DMark run
class Monitor:
    def __init__(self, ctx, dog, name, exe_names, launched_at, opt, on_exit=None):
        self.ctx, self.dog, self.name = ctx, dog, name
        self.names = list(exe_names or [])
        self.since = launched_at - 5
        self.t_launch = launched_at
        self.opt = opt
        self.on_exit = on_exit          # returns True when the game closing now is expected
        self.expect_exit = False
        self.active = False             # GPU-idle check only while the run is meant to load the GPU
        self.in_swing = False           # True during light-load pause/sky swings
        self.fc = None
        self._fc_sz = 0
        self._fc_same = None
        self.pids, self.roots, self.pnames = set(), set(), set()
        self.seen = False
        self.window_at = None
        self.hung_since = self.idle_since = None
        self.t_proc = self.t_dlg = 0.0
        self.t_ev = time.time()
        self.err = None
        self.game_t0 = None

    def scan(self):
        ps = gi.game_procs(self.names, self.since)
        self.pids = {p.pid for p in ps}
        for p in ps:
            try:
                self.pnames.add(p.info.get("name") if hasattr(p, "info") else p.name())
            except Exception:
                pass
            try:
                exe_dir = os.path.dirname(p.exe())
                d = exe_dir
                for _ in range(3):
                    parent = os.path.dirname(d)
                    if len(parent) <= 3:
                        break
                    d = parent
                if len(d) > 3:
                    self.roots.add(os.path.normcase(d))
                elif len(exe_dir) > 3:
                    self.roots.add(os.path.normcase(exe_dir))
            except Exception:
                pass
        if ps:
            self.seen = True
            t = min((p.info.get("create_time") or time.time()) if hasattr(p, "info") else time.time() for p in ps)
            self.game_t0 = t if self.game_t0 is None else min(self.game_t0, t)
        return ps

    def hwnd(self):
        return gi.main_window(self.pids) if self.pids else None

    def events(self):
        try:
            all_names = list(dict.fromkeys(self.names + list(self.pnames)))
            return sd.instability_events(self.t_launch, all_names)
        except Exception:
            return []

    def _ev_fail(self, evs):
        if not self.opt.get("stop_on_whea", True):
            evs = [x for x in evs if x.get("kind") != "whea"]
        if not evs:
            return None
        e = next((x for x in evs if x["kind"] == "tdr"), None) or next((x for x in evs if x["kind"] == "whea"), None) or evs[0]
        return Fail(e["kind"], e["text"], blame=e.get("blame"), subkind=e.get("subkind"))

    def _reporters(self):
        import fnmatch
        import re
        import psutil
        for p in psutil.process_iter(["pid", "name", "create_time"]):
            try:
                n = (p.info["name"] or "").lower()
                ct = p.info["create_time"] or 0
                if ct < self.since + 1:
                    continue
                if any(fnmatch.fnmatch(n, x) for x in CRASH_REPORTERS) and not any(fnmatch.fnmatch(n, x) for x in WATCHDOGS):
                    shown = bool(gi.windows([p.pid]))
                    if not shown and (self.game_t0 is None or ct < self.game_t0 + STANDBY_GRACE_S):
                        continue                           # started with the game and hidden: waits in the background for a crash
                    try:
                        exe = os.path.normcase(p.exe())
                    except Exception:
                        exe = ""
                    if (exe and any(exe.startswith(r) for r in self.roots)) or (not exe and n.startswith("crashreportclient")):
                        return Fail("crash", "%s opened its crash reporter (%s)" % (self.name, p.info["name"]))
                elif n == "werfault.exe" and self.pids:
                    m = re.search(r"-p\s+(\d+)", " ".join(p.cmdline()))
                    if m and int(m.group(1)) in self.pids:
                        return Fail("crash", "%s crashed (Windows Error Reporting opened)" % self.name)
            except Exception:
                continue
        return None

    def poll(self):
        """None if all is well, else a Fail/Stop (also kept in .err)."""
        if self.err:
            return self.err
        self.err = self._poll()
        return self.err

    def _poll(self):
        if self.dog.tripped:
            return Fail(_classify(self.dog.tripped), self.dog.tripped)
        if self.ctx.stop_requested():
            return Stop(STOPPED)
        if gi.stop_keys():
            return Stop(STOPPED_KEYS)
        now = time.time()
        if now - self.t_proc >= 1.0:
            self.t_proc = now
            ps = self.scan()
            if self.seen and not ps and not self.expect_exit:
                if self.on_exit and self.on_exit():
                    self.expect_exit = True
                else:
                    time.sleep(2.5)
                    evs = self.events()
                    why = "; ".join(e["text"] for e in evs[:2])
                    kind = next((e["kind"] for e in evs if e["kind"] in ("tdr", "whea")), "crash")
                    return Fail(kind, "%s closed by itself%s" % (self.name, (" - " + why) if why else " (crashed to desktop)"))
            if ps:
                f = self._reporters()
                if f:
                    return f
        h = self.hwnd() if self.pids else None
        if h and self.window_at is None:
            self.window_at = now
        if h and gi.is_hung(h):
            self.hung_since = self.hung_since or now
            lim = self.opt["hang_s"] if self.active else self.opt["load_hang_s"]
            if now - self.hung_since >= lim:
                return Fail("hang", "%s stopped responding for %d s" % (self.name, lim))
        else:
            self.hung_since = None
        if self.active and self.pids and now - self.t_dlg >= 2:
            self.t_dlg = now
            dl = gi.dialogs(self.pids)
            if dl:
                return Fail("dialog", "%s showed an error box: %s" % (self.name, dl[0][:120]))
        pw = (self.dog.last or {}).get("gpu_power")
        if self.active and not self.in_swing and pw is not None and pw < self.opt["idle_w"]:
            self.idle_since = self.idle_since or now
            if now - self.idle_since >= self.opt["idle_s"]:
                return Fail("stall", "The GPU dropped to idle (%.0f W) for %d s in the middle of %s - frozen, or stuck on a menu"
                            % (pw, self.opt["idle_s"], self.name))
        else:
            self.idle_since = None
        if self.active and not self.in_swing and self.fc and getattr(self.fc, "out", None):
            try:
                sz = os.path.getsize(self.fc.out) if os.path.isfile(self.fc.out) else 0
            except OSError:
                sz = 0
            if sz > 500:
                if sz != self._fc_sz:
                    self._fc_sz, self._fc_same = sz, now
                elif self._fc_same and now - self._fc_same >= 20.0:
                    return Fail("hang", "%s stopped presenting frames for 20 s (GPU render freeze)" % self.name)
        else:
            self._fc_same = None
        if now - self.t_ev >= 30:
            self.t_ev = now
            evs = self.events()
            if evs:
                f = self._ev_fail(evs)
                if f:
                    return f
        return None

    def check(self):
        e = self.poll()
        if e:
            raise e

    def abort_text(self):
        e = self.poll()
        return str(e) if e else None

    def sleep(self, secs):
        end = time.time() + max(0.0, secs)
        while time.time() < end:
            self.check()
            time.sleep(min(0.25, max(0.0, end - time.time())))

    def wait_window(self, timeout):
        t0 = time.time()
        while time.time() - t0 < timeout:
            self.check()
            if self.hwnd():
                return
            time.sleep(0.5)
        raise Fail("launch", "%s's window never appeared (waited %d s)" % (self.name, timeout))


# ---------------------------------------------------------------- starting and closing games
def _shortcut(game):
    """A .lnk with the game's arguments, so Explorer can start it with normal (not admin) rights."""
    d = os.path.join(HERE, "launch")
    os.makedirs(d, exist_ok=True)
    lnk = os.path.join(d, game["id"] + ".lnk")
    q = lambda s: str(s).replace("'", "''")
    tgt = game["launch"]
    ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%s'); $s.TargetPath='%s'; $s.Arguments='%s'; "
          "$s.WorkingDirectory='%s'; $s.WindowStyle=1; $s.Save()" % (q(lnk), q(tgt), q(game.get("args") or ""), q(os.path.dirname(tgt))))
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True, timeout=30, creationflags=NOWIN)
    if not os.path.exists(lnk):
        raise RuntimeError("Couldn't make the launch shortcut for %s" % game["name"])
    return lnk


def launch(game, log):
    names = game.get("exe_names") or []
    if names and gi.game_procs(names):
        raise RuntimeError("%s is already running - close it first." % game["name"])
    tgt = (game.get("launch") or "").strip()
    if not tgt:
        raise RuntimeError("No launch target set for %s" % game["name"])
    if not tgt.lower().startswith("steam://"):
        if not os.path.exists(tgt):
            raise RuntimeError("Can't find %s (%s)" % (game["name"], tgt))
        if game.get("args"):
            tgt = _shortcut(game)
    log("  Starting %s..." % game["name"])
    t = time.time()
    # Through Explorer, so the game runs with normal rights like it does when you start it (this engine is admin).
    subprocess.Popen(["explorer.exe", tgt])
    return t


def close_game(game, since, log, timeout=25, force=False):
    """Close the game this test started (and any leftover crash reporter dialogs)."""
    names = game.get("exe_names") or []
    ps = gi.game_procs(names, since - 5)
    if ps:
        log("  %s %s..." % ("Force-closing" if force else "Closing", game["name"]))
        if not force:
            pids = {p.pid for p in ps}
            h = gi.main_window(pids)
            if h:
                gi.post_close(h)
            t0 = time.time()
            while time.time() - t0 < timeout:
                time.sleep(1)
                if not gi.game_procs(names, since - 5):
                    break
        for p in gi.game_procs(names, since - 5):
            try:
                p.kill()
            except Exception:
                pass
        time.sleep(2 if force else 4)
        if not force and gi.game_procs(names, since - 5):
            raise RuntimeError("%s wouldn't close - close it yourself, then start the test again." % game["name"])
    for p in gi.game_procs(CRASH_REPORTERS + ["werfault.exe"], since - 5):
        try:
            p.kill()
        except Exception:
            pass
    return True


def _wait_responsive(mon, need=1.5, limit=60):
    """Wait until the game's window has answered Windows for `need` seconds in a row (loading screens that freeze
    the window make this wait instead of pressing keys into nothing)."""
    t0, ok_since = time.time(), None
    while time.time() - t0 < limit:
        mon.check()
        h = mon.hwnd()
        if h and not gi.is_hung(h):
            ok_since = ok_since or time.time()
            if time.time() - ok_since >= need:
                return True
        else:
            ok_since = None
        time.sleep(0.25)
    return False


def replay(mon, game, log, steps=None):
    """Repeat the taught presses. Long waits (loading) are stretched by the game's slack setting, and each press waits
    for the window to be responsive, so a slow load doesn't make a press land too early."""
    steps = (game.get("steps") or []) if steps is None else steps
    slack = float(game.get("slack") or 1.25)
    for i, s in enumerate(steps):
        d = float(s.get("delay", 2))
        mon.sleep(d * slack if d > 4 else d)
        _wait_responsive(mon)
        h = mon.hwnd()
        if not h:
            raise Fail("crash", "%s's window disappeared while loading" % game["name"])
        for _ in range(3):
            if gi.focus(h) or gi.is_front(mon.pids):
                break
            time.sleep(1)
        if not gi.is_front(mon.pids):
            raise RuntimeError("Couldn't bring %s to the front to press its keys" % game["name"])
        if s.get("t") == "click":
            l, t, r, b = gi.rect(h)
            hold = float(s.get("hold") or 0.08)
            log("  Step %d/%d: %s click%s" % (i + 1, len(steps), s.get("button", "left"), (" (hold %.1fs)" % hold) if hold >= 0.3 else ""))
            gi.click(l + s["fx"] * (r - l), t + s["fy"] * (b - t), s.get("button", "left"), hold=hold)
        else:
            log("  Step %d/%d: %s" % (i + 1, len(steps), gi.key_name(s["vk"])))
            gi.tap(s["vk"], s.get("hold", 0.08))


ACTIONS = [(("W",), 6), (("W", "A"), 2), (("W", "D"), 2), ((), 2), (("S",), 1), (("A",), 1), (("D",), 1)]


def roam(mon, game, until, log, swings=False, opt=None, on_swing=None, on_swing_window=None):
    """Walk about at random while turning the camera, until `until`. Input only goes in while the game is in front.
    With swings, every minute or two it either pauses the game (Esc, 20-40 s) or stops and looks at the sky
    (15-25 s), so the load drops and comes back."""
    ro = game.get("roam") or {}
    walk = ro.get("walk", True)
    pause_vk = int(ro.get("pause_vk") or 0x1B)
    px_s = 70 * int(ro.get("camera_speed", 5)) + 50          # 1 -> 120, 5 -> 400, 10 -> 750 px/s of mouse movement
    lo, hi = (opt or DEFAULTS)["swing_every_s"]
    held = set()

    def release():
        for k in list(held):
            gi.key_up(gi.VK[k])
            held.discard(k)

    def hold(keys):
        for k in list(held):
            if k not in keys:
                gi.key_up(gi.VK[k])
                held.discard(k)
        for k in keys:
            if k not in held:
                gi.key_down(gi.VK[k])
                held.add(k)

    cam_dir = random.choice((-1, 1))
    now = time.time()
    next_flip, next_act = now + random.uniform(12, 35), now
    next_swing = now + random.uniform(lo, hi) if swings else float("inf")
    swing = None                    # (kind, started_at, ends_at)
    acc_x = acc_y = 0.0
    pitch_prev = 0.0
    t_last = now
    t_chk = 0.0
    away_since, t_focus = None, 0.0
    try:
        while time.time() < until:
            now = time.time()
            dt, t_last = min(0.1, now - t_last), now
            if now - t_chk >= 0.5:
                t_chk = now
                mon.check()
            if not gi.is_front(mon.pids):
                release()
                away_since = away_since or now
                if now - t_focus > 3:
                    t_focus = now
                    h = mon.hwnd()
                    if h:
                        gi.focus(h)
                if now - away_since > 90:
                    raise RuntimeError("Something kept %s from staying in front for 90 s, so it can't be driven" % game["name"])
                time.sleep(0.1)
                continue
            if away_since is not None:
                away_since = None
                pitch_prev = 0.0
                acc_y = 0.0
            if swing:                                        # a light-load stretch is under way
                kind, s_t0, ends = swing
                if now >= ends:
                    if kind == "pause":
                        gi.tap(pause_vk)
                    else:
                        for _ in range(6):
                            gi.mouse_move(0, 55)
                            time.sleep(0.03)
                    mon.in_swing = False
                    if on_swing_window:
                        on_swing_window(s_t0, now)
                    swing, next_swing, next_act = None, now + random.uniform(lo, hi), now
                    pitch_prev, acc_y = 0.0, 0.0
                    log("  Back to roaming.")
                time.sleep(0.1)
                continue
            if now >= next_swing and until - now > 50:
                release()
                kind = "pause" if random.random() < 0.6 else "sky"
                secs = random.uniform(20, 40) if kind == "pause" else random.uniform(15, 25)
                if kind == "pause":
                    log("  Light-load swing: pausing for %d s." % secs)
                    gi.tap(pause_vk)
                else:
                    log("  Light-load swing: standing still looking at the sky for %d s." % secs)
                    for _ in range(6):
                        gi.mouse_move(0, -55)
                        time.sleep(0.03)
                mon.in_swing = True
                swing = (kind, now, time.time() + secs)
                if on_swing:
                    on_swing(kind)
                continue
            if walk and now >= next_act:
                keys = random.choices([a for a, _ in ACTIONS], weights=[w for _, w in ACTIONS])[0]
                hold(keys)
                next_act = now + random.uniform(2.5, 7.0)
            if now >= next_flip:
                cam_dir, next_flip = -cam_dir, now + random.uniform(12, 35)
            acc_x += cam_dir * px_s * dt
            pitch = math.sin(now / 2.9) * px_s * 0.12
            acc_y += pitch - pitch_prev
            pitch_prev = pitch
            dx, dy = int(acc_x), int(acc_y)
            acc_x -= dx
            acc_y -= dy
            if dx or dy:
                gi.mouse_move(dx, dy)
            time.sleep(0.016)
    finally:
        release()
        mon.in_swing = False
        if swing:
            if on_swing_window:
                try:
                    on_swing_window(swing[1], time.time())
                except Exception:
                    pass
            if swing[0] == "pause":
                try:
                    if gi.is_front(mon.pids):
                        gi.tap(pause_vk)                         # don't leave the game paused
                except Exception:
                    pass


def backup_saves(game, log, keep=6):
    """Copy the game's newest saves somewhere safe before the test (skipped when nothing changed since last time)."""
    d = game.get("save_dir")
    if not d or not os.path.isdir(d):
        return None
    files = []
    for root, _, fs in os.walk(d):
        for f in fs:
            p = os.path.join(root, f)
            try:
                files.append((p, os.stat(p)))
            except OSError:
                pass
    savs = sorted([x for x in files if x[0].lower().endswith(".sav")], key=lambda x: x[1].st_mtime, reverse=True)
    pick = [x for x in files if not x[0].lower().endswith(".sav")] + savs[:6]
    sig = sorted([os.path.relpath(p, d), st.st_size, int(st.st_mtime)] for p, st in pick)
    gdir = os.path.join(sd.SAVE_BACKUPS, game["id"])
    os.makedirs(gdir, exist_ok=True)
    man = sd._read(os.path.join(gdir, "last.json")) or {}
    if man.get("sig") == sig and os.path.isdir(man.get("folder") or ""):
        log("  Saves unchanged since the last backup (%s)." % os.path.basename(man["folder"]))
        return man["folder"]
    dest = os.path.join(gdir, time.strftime("%Y%m%d-%H%M%S"))
    total = 0
    for p, st in pick:
        out = os.path.join(dest, os.path.relpath(p, d))
        os.makedirs(os.path.dirname(out), exist_ok=True)
        shutil.copy2(p, out)
        total += st.st_size
    sd._atomic(os.path.join(gdir, "last.json"), {"sig": sig, "folder": dest})
    olds = sorted(x for x in os.listdir(gdir) if os.path.isdir(os.path.join(gdir, x)))
    for x in olds[:-keep]:
        shutil.rmtree(os.path.join(gdir, x), ignore_errors=True)
    log("  Backed up %d save file(s) (%.0f MB) to save-backups\\%s\\%s." % (len(pick), total / 1e6, game["id"], os.path.basename(dest)))
    return dest


# ---------------------------------------------------------------- frame times (PresentMon)
def _pm_exe():
    root = os.path.join(os.path.dirname(HERE), "GameLogger", "GameLogger", "tools")
    c = [x for x in glob.glob(os.path.join(root, "PresentMon*.exe")) if "x86" not in os.path.basename(x).lower()]
    return max(c, key=os.path.getmtime) if c else None


class FrameCap:
    """PresentMon writing one game run's frames to a CSV (gzipped once parsed)."""

    def __init__(self, exe, session, out_csv):
        self.exe, self.session, self.out = exe, session, out_csv
        self.proc = None
        self.t0 = None

    def start(self, names):
        if not self.exe or not names:
            return False
        cmd = [self.exe, "--session_name", self.session, "--stop_existing_session", "--no_console_stats", "--output_file", self.out]
        for n in sorted(names):
            cmd += ["--process_name", n]
        try:
            self.proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NOWIN)
            self.t0 = time.time()
            return True
        except Exception:
            self.proc = None
            return False

    def stop(self):
        if not self.proc:
            return
        try:
            subprocess.run([self.exe, "--session_name", self.session, "--terminate_existing_session"], capture_output=True,
                           timeout=20, creationflags=NOWIN)
        except Exception:
            pass
        try:
            self.proc.wait(timeout=10)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass
        self.proc = None


def _collapse_fg(fts):
    """Collapse alternating DLSS FG / MFG frame times so lows and stutters follow real rendered frames."""
    n = len(fts)
    if n < 240:
        return fts, None
    short_n = long_n = 0
    for i in range(0, n, 240):
        blk = sorted(fts[i:i + 240])
        typ = blk[min(len(blk) - 1, int(len(blk) * 0.90))]
        short_n += sum(1 for x in blk if x < 0.35 * typ)
        long_n += sum(1 for x in blk if x > 0.60 * typ)
    if short_n / n < 0.28 or long_n <= 0:
        return fts, None
    k = int(min(4, max(2, round(n / max(1, long_n)))))
    out = []
    acc = 0.0
    for i, x in enumerate(fts):
        acc += x
        if i >= k:
            acc -= fts[i - k]
            out.append(acc / k)
        else:
            out.append(acc / (i + 1))
    return out, k


def frame_stats(path, skip_s=0.0, swing_windows=None, base_ts=None):
    """Average fps, 1% low, worst frame and stutters (collapsing DLSS FG if active, and excluding roam swing windows)."""
    if not path or not os.path.isfile(path) or os.path.getsize(path) < 200:
        try:
            if path and os.path.isfile(path):
                os.remove(path)
        except OSError:
            pass
        return None
    by_sc = {}
    try:
        with open(path, newline="", encoding="utf-8-sig", errors="replace") as f:
            rd = csv.reader(f)
            header = None
            for row in rd:
                if row and any(h.strip().lower() == "msbetweenpresents" for h in row):
                    header = [h.strip().lower() for h in row]
                    break
            if not header:
                return None
            i_ft = header.index("msbetweenpresents")
            i_t = next((header.index(c) for c in ("cpustarttime", "timeinseconds") if c in header), None)
            i_sc = header.index("swapchainaddress") if "swapchainaddress" in header else None
            i_pid = header.index("processid") if "processid" in header else None
            req_i = max(i for i in (i_ft, i_t, i_sc, i_pid) if i is not None)
            for r in rd:
                if len(r) <= req_i:
                    continue
                try:
                    ft = float(r[i_ft])
                    t = float(r[i_t]) if i_t is not None else None
                except ValueError:
                    continue
                key = ((r[i_pid] if i_pid is not None else ""), (r[i_sc] if i_sc is not None else ""))
                by_sc.setdefault(key, []).append((t, ft))
    except OSError:
        return None
    if not by_sc:
        return None
    rows = max(by_sc.values(), key=len)
    scale = 1.0
    t0 = rows[0][0]
    if t0 is not None:
        span = rows[-1][0] - t0
        dur = sum(ft for _, ft in rows) / 1000.0
        scale = 1000.0 if dur and span > dur * 100 else 1.0     # CPUStartTime is in ms in PresentMon 2, seconds in 1
        if skip_s:
            rows = [(t, ft) for t, ft in rows if (t - t0) / scale >= skip_s]
        if swing_windows and base_ts is not None:
            rows = [(t, ft) for t, ft in rows if not any(w0 <= base_ts + (t - t0) / scale <= w1 for w0, w1 in swing_windows)]
    raw_fts = [ft for _, ft in rows if 0 < ft < 5000]
    if len(raw_fts) < 30:
        try:
            os.remove(path)
        except OSError:
            pass
        return None
    secs = sum(raw_fts) / 1000.0
    avg_fps = round(len(raw_fts) / secs, 1) if secs else None
    fts, fg_factor = _collapse_fg(raw_fts)
    srt = sorted(fts)
    med = statistics.median(srt)
    p99 = srt[min(len(srt) - 1, int(len(srt) * 0.99))]
    stut = sum(1 for x in fts if x > max(25.0, 2.5 * med))
    blocks, cur, acc = [], 0, 0.0
    for ft in raw_fts:
        acc += ft
        cur += 1
        if acc >= 5000:
            blocks.append(round(cur / (acc / 1000.0), 1))
            cur, acc = 0, 0.0
    out = {"avg_fps": avg_fps, "low1_fps": round(1000.0 / p99, 1) if p99 else None,
           "max_ms": round(srt[-1], 1), "stutters": stut, "stutters_min": round(stut / (secs / 60.0), 2) if secs > 30 else None,
           "frames": len(raw_fts), "secs": round(secs), "fps5": blocks[-720:]}
    if fg_factor:
        out["frame_gen"] = fg_factor
    try:
        with open(path, "rb") as src, gzip.open(path + ".gz", "wb", compresslevel=6) as dst:
            shutil.copyfileobj(src, dst)
        os.remove(path)
        out["gz_ok"] = True
    except OSError:
        out["gz_ok"] = False
    return out


# ---------------------------------------------------------------- HWiNFO numbers per run (incl. coverage)
def top_voltage(curve_hex):
    """Voltage where your V/F curve reaches (within 20 MHz of) its highest clock in normal operating range."""
    try:
        c = ab.Curve(curve_hex)
        pts = [(v, f + o) for v, f, o in c.points if 0 < v <= 1085.0]
        if not pts:
            pts = [(v, f + o) for v, f, o in c.points if v > 0]
        mx = max(e for _, e in pts)
        return round(min(v for v, e in pts if e >= mx - 20) / 1000.0, 3), round(mx)
    except Exception:
        return None, None


def _hw_rows_since(dog, mark):
    segs = getattr(dog, "log_segments", None) or [(dog.hw.path, 0)]
    seg_idx, off0 = mark if isinstance(mark[0], int) else (0, mark[1])
    rows = []
    all_vals = []
    for i, (path, seg_off) in enumerate(segs[seg_idx:]):
        start = off0 if i == 0 else max(0, seg_off)
        try:
            hw = dog.hw if path == dog.hw.path else telemetry.HwLog(path)
            part = hw.rows_between(start)
            rows.extend(part)
            all_vals.extend(hw.values(r) for r in part)
        except Exception:
            continue
    return rows, all_vals


def hw_stats(dog, mark, v_top=None, power_limit=300.0):
    pl = float(power_limit or 300.0)
    load_w = min(150.0, max(40.0, 0.45 * pl))
    stretch_w = min(120.0, max(35.0, 0.35 * pl))
    try:
        rows, vals = _hw_rows_since(dog, mark)
        if not rows:
            return {}
        out = dog.hw.summarise(rows, load_power=load_w)
    except Exception:
        return {}
    loaded = [v for v in vals if (v.get("gpu_power") or 0) >= min(60.0, load_w)]
    cov = {}
    clocks = [v["gpu_clock_mhz"] for v in loaded if v.get("gpu_clock_mhz")]
    volts = [v["gpu_volt"] for v in loaded if v.get("gpu_volt")]
    if clocks:
        cov["max_mhz"] = round(max(clocks))
    if volts:
        cov["max_v"] = round(max(volts), 3)
        vbins = {}
        for x in volts:
            mv = max(750, min(1125, (int(round(x * 1000)) // 25) * 25))
            k = str(mv)
            vbins[k] = vbins.get(k, 0) + 1
        cov["vbins"] = vbins
    if v_top and volts:
        top = [x for x in volts if x >= v_top - 0.0125]
        cov["top_pct"] = round(len(top) / len(volts) * 100, 1)
        cov["top_n"] = len(top)
        cov["v_top"] = v_top
    lo_w, hi_w = 0.42 * pl, 0.75 * pl
    swings, below = 0, False
    for v in vals:
        p = v.get("gpu_power")
        if p is None:
            continue
        if p < lo_w:
            below = True
        elif p > hi_w and below:
            swings += 1
            below = False
    cov["swings"] = swings
    ratios = [v["gpu_eff_mhz"] / v["gpu_clock_mhz"] for v in vals
              if (v.get("gpu_power") or 0) >= stretch_w and v.get("gpu_eff_mhz") and v.get("gpu_clock_mhz")]
    if len(ratios) >= 5:
        cov["stretch_pct"] = round(max(0.0, (1 - statistics.median(ratios)) * 100), 2)
    cov["samples"] = len(loaded)
    out["cov"] = cov
    return out


def _curve_run_stats(dog, mark, target_mv, lo_mv, hi_mv, cap_fps=0):
    """Return how accurately GPU voltage sat within [lo_mv, hi_mv] during the run."""
    try:
        _rows, vals = _hw_rows_since(dog, mark)
    except Exception:
        return None
    volts = [v["gpu_volt"] * 1000.0 for v in vals if (v.get("gpu_power") or 0) >= 60 and v.get("gpu_volt")]
    if not volts:
        return None
    tol = 10.0 if lo_mv >= hi_mv else 8.0
    in_band = [mv for mv in volts if (lo_mv - tol) <= mv <= (hi_mv + tol)]
    out = {
        "target_mv": round(target_mv, 1),
        "lo_mv": round(lo_mv, 1),
        "hi_mv": round(hi_mv, 1),
        "on_target_pct": round(len(in_band) / len(volts) * 100.0, 1),
        "med_mv": round(statistics.median(volts), 1),
        "samples": len(volts),
    }
    if cap_fps:
        out["cap_fps"] = int(cap_fps)
    return out


# ---------------------------------------------------------------- clocks for the test (backed up, always put back)
class Tuning:
    """Puts other clocks on for a test (stock, a saved profile, or a find-my-limit level) and puts yours back after.
    Uses Afterburner's scratch slot like the Clock sweep, and pending_restore.json so a crash can't lose your profile."""

    def __init__(self, ctx, cfg, folder):
        self.ctx, self.cfg, self.folder = ctx, cfg, folder
        self.ab_backup = self.mv_backup = None
        self.ab_closed = False
        self.mv_changed = False
        self.active = False

    def begin(self, need_mvolt=False):
        absafe.plan(self.cfg, self.ctx.log)    # what's applied now -> what goes back; an empty slot to test in
        self.ctx.log("Closing Afterburner to back up your profiles...")
        if not ab.close():
            raise RuntimeError("Afterburner would not close - nothing was changed.")
        self.ab_closed = True
        _, self.ab_backup = ab.backup(self.folder, "before-stability")
        extra = {}
        if need_mvolt:
            _, self.mv_backup = mvolt.backup(self.folder)
            extra = {"mvolt_backup": self.mv_backup, "mvolt_profile": mvolt.profile_file()}
        sd._atomic(PENDING, absafe.pending_record(self.cfg, self.ab_backup, self.folder, **extra))
        self.active = True
        self.ctx.log("Backups saved; they're put back at the end, even after a crash.")

    def _start_ab(self, slot):
        self.ctx.log("  Starting Afterburner on Profile%d..." % slot)
        if not ab.start(slot):
            raise RuntimeError("Afterburner did not start")
        self.ab_closed = False

    def stock(self):
        """Every offset off: the curve with no offsets, VRAM +0, and XBAR/SYS +0 in mVolt+. Power limit kept."""
        if self.mv_backup:
            self.ctx.log("  Setting XBAR and SYS to +0 in mVolt+...")
            if not mvolt.close():
                raise RuntimeError("mVolt+ would not close")
            for dom in ("xbar", "sys_clock"):
                try:
                    if mvolt.current(dom)["enabled"]:
                        mvolt.set_offset(dom, 0)
                except Exception:
                    pass
            self.mv_changed = True
            if not mvolt.start():
                raise RuntimeError("mVolt+ did not start")
        if not ab.close():
            raise RuntimeError("Afterburner would not close")
        # stock clocks in the empty test slot, at the user's own power limit (never changed)
        ab.write_slot(self.cfg["work_slot"], "stock", power_pct=self.cfg.get("ab_power"))
        self._start_ab(self.cfg["work_slot"])
        return ab.Cfg(ab.cfg_path()).get("Profile%d" % self.cfg["work_slot"], "VFCurve")

    def profile(self, p):
        if not ab.close():
            raise RuntimeError("Afterburner would not close")
        self._start_ab(int(p))
        return ab.Cfg(ab.cfg_path()).get("Profile%d" % int(p), "VFCurve")

    def level(self, what, value, from_mv=0):
        pct = self.cfg.get("ab_power")       # the power limit applied before the test: kept, never changed
        if what == "core":
            ab.apply(self.cfg["work_slot"], self.cfg["base_profile"], log=self.ctx.log, curve_delta=value, from_mv=from_mv, power_pct=pct)
        elif what == "vram":
            ab.apply(self.cfg["work_slot"], self.cfg["base_profile"], log=self.ctx.log, mem_mhz=value, power_pct=pct)
        else:
            mvolt.apply("xbar", value, log=self.ctx.log)
            self.mv_changed = True
            ab.apply(self.cfg["work_slot"], self.cfg["base_profile"], log=self.ctx.log, power_pct=pct)
        self.ab_closed = False
        return ab.Cfg(ab.cfg_path()).get("Profile%d" % self.cfg["work_slot"], "VFCurve")

    def flatten(self, max_mv, curve_delta=0, prof=None):
        """Copy the chosen source profile into scratch work_slot flattened flat above max_mv mV and apply it."""
        pct = self.cfg.get("ab_power")       # the power limit applied before the test: kept, never changed
        zero_offsets = (prof == "stock")
        if zero_offsets and self.mv_backup and not self.mv_changed:
            self.ctx.log("  Setting XBAR and SYS to +0 in mVolt+...")
            if not mvolt.close():
                raise RuntimeError("mVolt+ would not close")
            for dom in ("xbar", "sys_clock"):
                try:
                    if mvolt.current(dom)["enabled"]:
                        mvolt.set_offset(dom, 0)
                except Exception:
                    pass
            self.mv_changed = True
            if not mvolt.start():
                raise RuntimeError("mVolt+ did not start")
        if zero_offsets:
            src = self.cfg["base_profile"]
        elif prof:
            src = int(prof)
        else:
            try:
                secs = ab.Cfg(ab.cfg_path()).sections()
                src = "Startup" if "Startup" in secs else self.cfg["base_profile"]
            except Exception:
                src = self.cfg["base_profile"]
        ab.apply(self.cfg["work_slot"], src, log=self.ctx.log,
                 curve_delta=curve_delta, flatten_mv=max_mv, power_pct=pct, zero_offsets=zero_offsets)
        self.ab_closed = False
        return ab.Cfg(ab.cfg_path()).get("Profile%d" % self.cfg["work_slot"], "VFCurve")

    def end(self):
        if not self.active:
            return True
        ok = True
        if self.mv_backup and self.mv_changed:
            try:
                ok = bool(mvolt.restore(self.mv_backup, log=self.ctx.log)) and ok
            except Exception as e:
                ok = False
                self.ctx.log("!! Couldn't restore mVolt+: %s" % e)
        if self.ab_backup:
            try:
                ok = bool(ab.restore(self.ab_backup, self.cfg["restore_profile"], log=self.ctx.log,
                                     scratch=self.cfg.get("work_slot"), power=self.cfg.get("ab_power"))) and ok
            except Exception as e:
                ok = False
                self.ctx.log("!! Couldn't restore Afterburner: %s - use Restore Afterburner on the Clock sweep tab." % e)
        if ok:
            try:
                os.remove(PENDING)
            except OSError:
                pass
        self.active = False
        return ok


def reapply_after_reset(S):
    """A driver reset drops the card to stock clocks. Restart Afterburner and mVolt+ so your overclock is back."""
    if not S.cfg.get("reapply_after_reset", True):
        return
    S.ctx.log("Re-applying your overclock after the driver reset...")
    try:
        if mvolt.close():
            mvolt.start()
    except Exception as e:
        S.ctx.log("!! Couldn't restart mVolt+: %s" % e)
    if S.tuning and S.tuning.active:
        return                                       # the scratch profile is re-applied by the next level / the restore
    try:
        ab.close()
        if S.ab_profile:
            ab.start(S.ab_profile)
        else:
            subprocess.Popen([ab.AB_EXE], cwd=ab.AB_DIR)
            time.sleep(10)
        S.ctx.log("Afterburner restarted%s." % ((" on Profile%d" % S.ab_profile) if S.ab_profile else ""))
        S.reapplied = True
    except Exception as e:
        S.ctx.log("!! Couldn't restart Afterburner: %s" % e)


class CurveController(threading.Thread):
    """Closed-loop RTSS framerate & live GPU clock controller that holds/steps target V/F points in real time."""

    def __init__(self, S, target_mv, lo_mv=None, hi_mv=None, min_fps=30, max_fps=360, adj_interval_s=4.0,
                 use_rtss=True, live_steps=None, deadline=None):
        super().__init__(daemon=True)
        self.S = S
        self.min_fps = int(min_fps)
        self.max_fps = int(max_fps)
        self.adj_interval_s = float(adj_interval_s)
        self.use_rtss = bool(use_rtss)
        self.live_steps = live_steps
        self.deadline = deadline
        self.step_idx = 0
        self.step_started = None
        self.step_end = None
        self.step_volts = []
        self._lgc_warned = False
        self._stop_ev = threading.Event()
        self._lock = threading.RLock()
        self.cap_fps = 0
        self.target_mv = float(target_mv)
        self.lo_mv = float(lo_mv if lo_mv is not None else target_mv)
        self.hi_mv = float(hi_mv if hi_mv is not None else target_mv)
        self.on_n = 0
        self.total_n = 0
        self.last_adj = 0.0

    def reset(self, target_mv, lo_mv=None, hi_mv=None):
        """Switch target voltage window (e.g. between Curve scan steps) and uncap RTSS."""
        with self._lock:
            self.target_mv = float(target_mv)
            self.lo_mv = float(lo_mv if lo_mv is not None else target_mv)
            self.hi_mv = float(hi_mv if hi_mv is not None else target_mv)
            self.on_n = 0
            self.total_n = 0
            self.step_volts = []
            self.last_adj = 0.0
            if self.cap_fps and self.use_rtss:
                try:
                    rtss.set_limit(0)
                except Exception:
                    pass
                self.cap_fps = 0

    def activate_step(self, idx, now=None):
        """Lock live GPU clock ceiling & target voltage for `live_steps[idx]` without restarting the game."""
        if not self.live_steps or not (0 <= idx < len(self.live_steps)):
            return
        now = time.time() if now is None else now
        with self._lock:
            self.step_idx = idx
            st = self.live_steps[idx]
            mhz = st.get("mhz")
            if mhz:
                try:
                    gpuclock.lock_max(mhz)
                except Exception as e:
                    if not self._lgc_warned:
                        self._lgc_warned = True
                        self.S.ctx.log("!! Couldn't lock live clock ceiling (%s) - steering with RTSS only." % e)
            self.reset(st["mv"], st["mv"], st["mv"])
            self.step_started = None
            self.step_end = None
            self.S.level = st["label"]
            self.S.curve_target_mv = st["mv"]
            self.S.curve_band = (st["mv"], st["mv"])
            self.S.v_top = st["mv"] / 1000.0
        self.S.ctx.status(levels=self.live_steps, level_i=idx)
        self.S.ctx.log("##### Live curve step %d/%d: %d mV%s #####" % (
            idx + 1, len(self.live_steps), st["mv"], (" (%d MHz)" % mhz) if mhz else ""))

    def finalize_step(self, result="pass", fail_msg=None, fail_kind=None):
        """Record pass/fail metrics for the current live scan step."""
        if not self.live_steps:
            return
        with self._lock:
            if not (0 <= self.step_idx < len(self.live_steps)):
                return
            st = self.live_steps[self.step_idx]
            st["result"] = result
            if self.total_n:
                st["on_target_pct"] = round(100.0 * self.on_n / self.total_n, 1)
            if self.step_volts:
                st["med_mv"] = round(statistics.median(self.step_volts), 1)
            if fail_msg:
                st["fail"] = fail_msg
            if fail_kind:
                st["fail_kind"] = fail_kind
        try:
            self.S.save()
        except Exception:
            pass

    def stop(self):
        self._stop_ev.set()

    def _apply_cap(self, fps):
        if not self.use_rtss:
            return
        target = 0 if fps <= 0 else max(self.min_fps, min(self.max_fps, int(round(fps))))
        if target == self.cap_fps:
            return
        try:
            self.cap_fps = rtss.set_limit(target)
            self.S.ctx.log("  RTSS cap -> %s" % (("%d fps" % self.cap_fps) if self.cap_fps else "unlimited"))
        except Exception as e:
            self.S.ctx.log("!! Couldn't update RTSS cap (%s)" % e)

    def _step(self, now=None):
        now = time.time() if now is None else now
        S = self.S
        v = S.dog.last or {}
        volt_v = v.get("gpu_volt")
        mv = round(float(volt_v) * 1000.0, 1) if volt_v is not None else None
        clk = round(float(v["gpu_clock_mhz"])) if v.get("gpu_clock_mhz") is not None else None
        mon = S.active_mon
        fps = rtss.current_fps((mon.pids or None) if mon else None) if self.use_rtss else None
        with self._lock:
            active = bool(mon and mon.active and not mon.in_swing)
            if self.live_steps and self.deadline and 0 <= self.step_idx < len(self.live_steps):
                if self.step_end is None and active:
                    rem_steps = max(1, len(self.live_steps) - self.step_idx)
                    dur_s = max(15.0, (self.deadline - now) / rem_steps)
                    self.step_started = now
                    self.step_end = now + dur_s
                    st = self.live_steps[self.step_idx]
                    S.ctx.log("  Holding %d mV%s for %s (%d step%s left)" % (
                        st["mv"], (" (%d MHz)" % st["mhz"]) if st.get("mhz") else "",
                        _fmt_dur(dur_s), rem_steps, "" if rem_steps == 1 else "s"))
                elif self.step_end is not None and now >= self.step_end and self.step_idx + 1 < len(self.live_steps):
                    self.finalize_step("pass")
                    self.activate_step(self.step_idx + 1, now=now)
                    rem_steps = max(1, len(self.live_steps) - self.step_idx)
                    dur_s = max(15.0, (self.deadline - now) / rem_steps)
                    self.step_started = now
                    self.step_end = now + dur_s
            t_mv, lo, hi = self.target_mv, self.lo_mv, self.hi_mv
            tol_lo, tol_hi = lo - (10.0 if lo >= hi else 6.0), hi + (10.0 if lo >= hi else 6.0)
            state = "waiting"
            if active and mv is not None:
                self.total_n += 1
                self.step_volts.append(mv)
                if tol_lo <= mv <= tol_hi:
                    self.on_n += 1
                    state = "on_target"
                elif mv > tol_hi:
                    state = "too_high"
                else:
                    state = "too_low"
                if self.use_rtss and now - self.last_adj >= self.adj_interval_s:
                    pwr_lim = bool(v.get("power_limited"))
                    if mv > tol_hi:
                        if self.cap_fps == 0:
                            base = fps if (fps and fps > self.min_fps) else 140.0
                            new_cap = round(base * 0.85)
                        else:
                            step = max(3, min(18, round((mv - t_mv) * 0.2)))
                            new_cap = self.cap_fps - step
                        self._apply_cap(max(self.min_fps, new_cap))
                        self.last_adj = now
                    elif mv < tol_lo:
                        if pwr_lim:
                            if self.cap_fps == 0 and fps and fps >= self.min_fps + 10:
                                self._apply_cap(round(fps * 0.90))
                                self.last_adj = now
                            elif self.cap_fps > self.min_fps:
                                step = max(3, min(15, round((t_mv - mv) * 0.15)))
                                self._apply_cap(max(self.min_fps, self.cap_fps - step))
                                self.last_adj = now
                        elif self.cap_fps > 0:
                            step = max(3, min(18, round((t_mv - mv) * 0.2)))
                            new_cap = self.cap_fps + step
                            if new_cap >= self.max_fps or (fps is not None and fps < self.cap_fps - 4):
                                new_cap = 0
                            self._apply_cap(new_cap)
                            self.last_adj = now
            pct = round(100.0 * self.on_n / self.total_n, 1) if self.total_n else None
            live = {
                "target_mv": round(t_mv),
                "lo_mv": round(lo),
                "hi_mv": round(hi),
                "cap_fps": self.cap_fps,
                "actual_mv": mv,
                "actual_mhz": clk,
                "fps": fps,
                "on_target_pct": pct,
                "state": state,
            }
            if self.live_steps:
                live["step_i"] = self.step_idx
                live["step_n"] = len(self.live_steps)
                if self.step_end is not None:
                    live["step_left_s"] = max(0, round(self.step_end - now))
            S.curve_live = live
        S.ctx.status(curve_live=live)

    def run(self):
        while not self._stop_ev.wait(2.0):
            try:
                self._step()
            except Exception:
                pass


# ---------------------------------------------------------------- one run of each kind
def _hw_mark(dog):
    segs = getattr(dog, "log_segments", None)
    if segs:
        return len(segs) - 1, dog.hw.size()
    return dog.hw.path, dog.hw.size()


def run_3dmark(S, cal_name, n):
    ctx, dog = S.ctx, S.dog
    cal = tdmark.load_calibration(cal_name)
    t0 = time.time()
    mon = Monitor(ctx, dog, "3DMark", ["3DMark.exe", "3DMark*.exe"], t0, S.opt)
    S.active_mon = mon
    S.set_phase("benchmark", "3DMark %s" % cal_name, n)
    run = {"value": None, "unit": "points"}
    try:
        why = tdmark.start_run(cal, S.cfg["threedmark_exe"], log=ctx.log, abort=mon.abort_text)
        path = None
        if why is None:
            wait_t0 = time.time()
            def wait_abort():
                mon.active = (time.time() - wait_t0) > 35.0
                return mon.abort_text()
            timeout = max(S.cfg["result_timeout_s"], 2400) if "stress" in cal_name.lower() else S.cfg["result_timeout_s"]
            # the free 3DMark saves no result file: a run that loads the GPU and finishes cleanly still passes
            path, why = tdmark.wait_result(t0, timeout, abort=wait_abort,
                                           power_fn=lambda: (dog.last or {}).get("gpu_power"))
        if mon.err:
            raise mon.err
        if why:
            raise Fail("crash", "3DMark: " + why)
        if path is None:
            ctx.log("  Finished cleanly (no score: the free 3DMark doesn't save results, which is fine for a crash test)")
            run["extra"] = {"no_score": True}
        else:
            res = tdmark.parse_result(path)
            if res.get("failed"):
                raise Fail("crash", "3DMark marked the run as FAILED%s" % ((" (score %s)" % res["score"]) if res.get("score") else ""))
            if res.get("stress"):
                run["unit"] = "%"
            run.update(value=res.get("score"), extra={k: res.get(k) for k in ("fps", "tdm_core_mhz", "tdm_xbar_mhz", "tdm_mem_mhz") if res.get(k)})
            ctx.log("  Score: %s" % res.get("score"))
    finally:
        S.active_mon = None
        mon.expect_exit = True
        tdmark.close()
    evs = [e for e in sd.instability_events(t0, ["3DMark.exe"])]
    if evs:
        f = mon._ev_fail(evs)
        if f:
            raise f
    return run


def _frames_start(S, mon, n, tag):
    if not S.opt.get("frames") or not S.pm_exe:
        return None
    mon.scan()
    names = sorted(x for x in mon.pnames if x)
    if not names:
        return None
    fc = FrameCap(S.pm_exe, S.opt["pm_session"], os.path.join(S.folder, "frames-%03d-%s.csv" % (len(S.test["runs"]) + 1, tag)))
    if fc.start(names):
        mon.fc = fc
        return fc
    return None


def _frames_end(S, fc, rec, skip_s=0.0):
    if not fc:
        return
    base_ts = fc.t0
    fc.stop()
    st = frame_stats(fc.out, skip_s, rec.get("swing_windows"), base_ts)
    if st:
        gz_ok = st.pop("gz_ok", False)
        rec["frames"] = st
        if gz_ok:
            rec["frames_file"] = os.path.basename(fc.out) + ".gz"
        S.ctx.log("  Frames: avg %.0f fps, 1%% low %.0f fps%s, %d stutter%s, worst %.0f ms." % (
            st["avg_fps"] or 0, st["low1_fps"] or 0,
            (" (%dx FG)" % st["frame_gen"]) if st.get("frame_gen") else "",
            st["stutters"], "" if st["stutters"] == 1 else "s", st["max_ms"]))


def run_cmd_bench(S, game, n, rec):
    ctx, dog = S.ctx, S.dog
    rd = game.get("results_dir") or ""
    before = set(os.listdir(rd)) if os.path.isdir(rd) else set()

    def new_summary():
        if not os.path.isdir(rd):
            return None
        for d in sorted(set(os.listdir(rd)) - before, reverse=True):
            p = os.path.join(rd, d, "summary.json")
            if os.path.isfile(p) and os.path.getsize(p) > 0:
                return p
        return None

    S.set_phase("launching", game["name"], n)
    t0 = launch(game, ctx.log)
    S.started_game = (game, t0)
    mon = Monitor(ctx, dog, game["name"], game["exe_names"], t0, S.opt, on_exit=lambda: new_summary() is not None)
    S.active_mon = mon
    fc = None
    try:
        mon.wait_window(S.opt["window_timeout_s"])
        h0 = mon.hwnd()
        if h0:
            gi.focus(h0)
        S.set_phase("benchmark", game["name"], n)
        fc = _frames_start(S, mon, n, game["id"])
        t_win = time.time()
        summary = None
        t_focus = 0.0
        while time.time() - t0 < S.opt["bench_timeout_s"]:
            now = time.time()
            mon.active = now - t_win > 75
            h = mon.hwnd() if (not summary and mon.pids) else None
            gap = 3.0 if (now - t_win < 35.0) else 10.0
            if not summary and now - t_focus > gap and mon.pids and (not gi.is_front(mon.pids) or gi.is_iconic(h)):
                t_focus = now                          # in front, like when you run it yourself (no input is sent)
                if h:
                    gi.focus(h)
            summary = summary or new_summary()
            if summary:
                mon.expect_exit = True
            mon.check()
            if summary and not mon.pids:
                break
            if summary and time.time() - os.path.getmtime(summary) > 30:
                break
            time.sleep(0.5)
        if not summary:
            raise Fail("hang", "%s's benchmark didn't finish within %d s" % (game["name"], S.opt["bench_timeout_s"]))
        time.sleep(1.5)
        with open(summary, encoding="utf-8") as f:
            data = (json.load(f) or {}).get("Data") or {}
        fps = data.get("averageFps")
        ctx.log("  Average %.1f fps (min %.1f, max %.1f)" % (fps or 0, data.get("minFps") or 0, data.get("maxFps") or 0))
        return {"value": round(fps, 2) if fps else None, "unit": "fps",
                "extra": {"min_fps": round(data.get("minFps") or 0, 1), "max_fps": round(data.get("maxFps") or 0, 1),
                          "res": "%sx%s" % (data.get("renderWidth"), data.get("renderHeight")), "version": data.get("gameVersion"),
                          "folder": os.path.basename(os.path.dirname(summary))}}
    finally:
        S.active_mon = None
        mon.expect_exit = True
        _frames_end(S, fc, rec, skip_s=15)
        close_game(game, t0, ctx.log, force=bool(isinstance(mon.err, Fail) and mon.err.kind == "safety"))
        S.started_game = None


def run_taught_bench(S, game, n, rec, keep_open=False, sess=None):
    ctx, dog = S.ctx, S.dog
    fc = None
    ok = False
    if sess and sess.get("mon"):
        mon, t0 = sess["mon"], sess["t0"]
        S.active_mon = mon
        mon.active = False
        mon.check()
        S.set_phase("loading", game["name"], n)
        ctx.log("  Restarting benchmark in-game...")
    else:
        S.set_phase("launching", game["name"], n)
        t0 = launch(game, ctx.log)
        S.started_game = (game, t0)
        mon = Monitor(ctx, dog, game["name"], game["exe_names"], t0, S.opt)
        S.active_mon = mon
        try:
            mon.wait_window(S.opt["window_timeout_s"])
            S.set_phase("loading", game["name"], n)
        except Exception:
            S.active_mon = None
            mon.expect_exit = True
            close_game(game, t0, ctx.log, force=bool(isinstance(mon.err, Fail) and mon.err.kind == "safety"))
            if sess is not None:
                sess.clear()
            S.started_game = None
            raise
    try:
        replay_steps = game["repeat_steps"] if (sess and sess.get("mon") and game.get("repeat_steps")) else None
        replay(mon, game, ctx.log, steps=replay_steps)
        S.set_phase("benchmark", game["name"], n)
        fc = _frames_start(S, mon, n, game["id"])
        mon.sleep(10)
        mon.active = True
        mon.sleep(max(10, (game.get("bench_s") or 60) + 10))
        ok = True
        return {"value": None, "unit": None}
    finally:
        mon.active = False
        S.active_mon = None
        _frames_end(S, fc, rec, skip_s=5)
        if keep_open and sess is not None and ok and mon.err is None:
            sess["mon"], sess["t0"] = mon, t0
        else:
            mon.expect_exit = True
            close_game(game, t0, ctx.log, force=bool(isinstance(mon.err, Fail) and mon.err.kind == "safety"))
            if sess is not None:
                sess.clear()
            S.started_game = None


def _gpu_median(dog, mon, secs):
    vals, end = [], time.time() + secs
    while time.time() < end:
        mon.check()
        p = (dog.last or {}).get("gpu_power")
        if p is not None:
            vals.append(p)
        time.sleep(0.5)
    return statistics.median(vals) if vals else None


def run_roam(S, game, n, until, rec):
    ctx, dog = S.ctx, S.dog
    try:
        b = backup_saves(game, ctx.log, S.opt["save_backups_keep"])
        if b:
            S.test.setdefault("save_backups", {})[game["id"]] = b
    except Exception as e:
        raise RuntimeError("Couldn't back up %s's saves (%s) - not starting it without a backup." % (game["name"], e))
    for attempt in (1, 2):
        S.set_phase("launching", game["name"], n)
        t0 = launch(game, ctx.log)
        S.started_game = (game, t0)
        mon = Monitor(ctx, dog, game["name"], game["exe_names"], t0, S.opt)
        S.active_mon = mon
        fc = None
        retry = False
        try:
            mon.wait_window(S.opt["window_timeout_s"])
            S.set_phase("loading", game["name"], n)
            replay(mon, game, ctx.log)
            mon.sleep(S.opt["settle_s"])
            mon.active = True
            ref = game.get("ingame_w")
            if ref:
                med = _gpu_median(dog, mon, 12)
                need = max(100.0, ref * (0.2 if rec.get("capped") else 0.4))
                if med is not None and med < need:
                    ctx.log("  Doesn't look like it got into the game (GPU at %.0f W, about %.0f W when you taught it)%s." % (
                        med, ref, " - loading again" if attempt == 1 else ""))
                    retry = True
            if not retry:
                fc = _frames_start(S, mon, n, game["id"])
                S.set_phase("roaming", game["name"], n, until=until)
                ctx.log("  In the game: roaming until %s%s" % (time.strftime("%H:%M", time.localtime(until)),
                                                              " with light-load swings" if S.opt.get("swings") else ""))
                roam(mon, game, until, ctx.log, swings=S.opt.get("swings"), opt=S.opt,
                     on_swing=lambda k: rec.__setitem__("swings_done", rec.get("swings_done", 0) + 1),
                     on_swing_window=lambda a, b: rec.setdefault("swing_windows", []).append([a, b]))
                return {"value": None, "unit": None}
        finally:
            S.active_mon = None
            mon.expect_exit = True
            _frames_end(S, fc, rec)
            close_game(game, t0, ctx.log, force=bool(isinstance(mon.err, Fail) and mon.err.kind == "safety"))
            S.started_game = None
        time.sleep(5)
    raise RuntimeError("%s didn't get into the game twice in a row - try Dry run, or re-teach it." % game["name"])


# ---------------------------------------------------------------- the test
class State:
    def __init__(self, ctx, cfg, opt, test, folder, dog):
        self.ctx, self.cfg, self.opt, self.test, self.folder, self.dog = ctx, cfg, opt, test, folder, dog
        self.started_game = None
        self.current = {}
        self.tally = {}
        self.brief = []
        self.spark = []
        self.pre_crash_buf = collections.deque(maxlen=30)
        self._buf_lock = threading.Lock()
        self._alarm_threads = []
        self.best_val = {}
        self.t_spark = 0.0
        self.tuning = None
        self.ab_profile = None
        self.reapplied = False
        self.v_top = None
        self.level = None
        self.pm_exe = _pm_exe()
        self.game_runs = 0
        self.capping = False
        self.deadline = None
        self.active_mon = None
        self.curve_ctrl = None
        self.curve_band = None
        self.curve_target_mv = None
        self.curve_live = None

    def on_sample(self, v):
        live = self.ctx._live_dict(v)
        if v.get("gpu_clock_mhz") is not None:
            live["gpu_clock_mhz"] = round(float(v["gpu_clock_mhz"]))
        if v.get("gpu_volt") is not None:
            live["gpu_volt"] = round(float(v["gpu_volt"]), 3)
        now = time.time()
        snap = {
            "ts": round(now, 1),
            "clk": round(float(v["gpu_clock_mhz"])) if v.get("gpu_clock_mhz") is not None else None,
            "eff_clk": round(float(v["gpu_eff_mhz"])) if v.get("gpu_eff_mhz") is not None else None,
            "volt": round(float(v["gpu_volt"]), 3) if v.get("gpu_volt") is not None else None,
            "power": round(float(v["gpu_power"])) if v.get("gpu_power") is not None else None,
            "hotspot": round(float(v["hotspot"]), 1) if v.get("hotspot") is not None else None,
            "vram_t": round(float(v["mem_junction"]), 1) if v.get("mem_junction") is not None else None,
            "pin_max": round(float(v["pin_max"]), 2) if v.get("pin_max") is not None else None,
            "conn_t": round(float(v["conn_temp"]), 1) if v.get("conn_temp") is not None else None,
            "cpu_t": round(float(v["cpu_temp"]), 1) if v.get("cpu_temp") is not None else None,
        }
        with self._buf_lock:
            self.pre_crash_buf.append(snap)
            if now - self.t_spark >= 2:
                self.t_spark = now
                self.spark = (self.spark + [[round(now), round(v.get("gpu_clock_mhz") or v.get("gpu_eff_mhz") or 0),
                                             round(v.get("gpu_power") or 0), round(v.get("hotspot") or 0, 1),
                                             round(v.get("gpu_volt") or 0, 3)]])[-300:]
                spark_copy = list(self.spark)
            else:
                spark_copy = None
        if spark_copy is not None:
            self.ctx.status(live=live, spark=spark_copy)
        else:
            self.ctx.status(live=live)

    def set_phase(self, phase, name, n, until=None):
        self.current = {"name": name, "run": n, "phase": phase, "since": time.time(), "until": until,
                        "test": self.current.get("test"), "level": self.level}
        self.ctx.status(phase=phase, current=self.current)

    def save(self):
        sd._atomic(os.path.join(self.folder, "test.json"), self.test)

    def add_run(self, run):
        self.test["runs"].append(run)
        key = run["test"] + ("@" + run["level"] if run.get("level") else "")
        t = self.tally.setdefault(key, {"test": run["test"], "name": run["name"] + ((" @ " + run["level"]) if run.get("level") else ""),
                                        "runs": 0, "ok": 0, "unit": run.get("unit"), "vals": []})
        t["runs"] += 1
        if run.get("ok"):
            t["ok"] += 1
            if run.get("value") is not None:
                t["vals"] = (t["vals"] + [run["value"]])[-30:]
        self.brief = (self.brief + [{"name": run["name"], "ok": run.get("ok"), "dur": run.get("dur_s"), "kind": run.get("fail_kind"),
                                     "capped": run.get("capped"), "level": run.get("level")}])[-80:]
        self.save()
        self.ctx.status(tally=list(self.tally.values()), runs_brief=self.brief)


def snapshot(curve_section="Startup"):
    snap = {}
    try:
        c = ab.Cfg(ab.cfg_path())
        su = c.get(curve_section, "VFCurve")
        prof = next((p for p in range(1, 6) if su and c.get("Profile%d" % p, "VFCurve") == su
                     and c.get("Profile%d" % p, "MemClkBoost") == c.get(curve_section, "MemClkBoost")), None)
        snap["Afterburner"] = ("Profile%d" % prof) if prof else "custom (not one of your saved profiles)"
        if su:
            cv = ab.Curve(su).summary((950, 1000, 1050))
            snap["Curve"] = " · ".join("%.2f V %s MHz" % (v / 1000, m) for v, m in cv.items() if m)
        snap["VRAM"] = "%+d MHz" % (int(c.get(curve_section, "MemClkBoost") or 0) // 1000)
        snap["Power"] = "%s%%" % c.get(curve_section, "PowerLimit")
    except Exception:
        pass
    for dom, name in (("xbar", "XBAR"), ("sys_clock", "SYS")):
        try:
            m = mvolt.current(dom)
            snap[name] = ("%+d MHz" % m["offset_mhz"]) if m["enabled"] else "off"
        except Exception:
            pass
    smi = telemetry.nvsmi() or {}
    if smi.get("power_limit"):
        snap["Power"] = "%s (%d W)" % (snap.get("Power", "?"), smi["power_limit"])
    try:
        snap["Driver"] = subprocess.run(["nvidia-smi", "--query-gpu=driver_version", "--format=csv,noheader"], capture_output=True,
                                        text=True, timeout=10, creationflags=NOWIN).stdout.strip()
    except Exception:
        pass
    return snap


def _applied_profile():
    try:
        c = ab.Cfg(ab.cfg_path())
        su = c.get("Startup", "VFCurve")
        return next((p for p in range(1, 6) if su and c.get("Profile%d" % p, "VFCurve") == su
                     and c.get("Profile%d" % p, "MemClkBoost") == c.get("Startup", "MemClkBoost")), None), su
    except Exception:
        return None, None


ALARM_S = 5.0                                   # how long the failure alarm sounds for
ALARM_LOG = os.path.join(os.path.dirname(HERE), "GameLogger", "GameLogger", "data", "alarms_stability.jsonl")


def _alarm(msg="", test=None):
    """Sounds for about ALARM_S seconds and adds the failure to GameLogger's Alarms page."""
    try:
        rec = {"ts": time.time(), "kind": "stability", "source": "stability", "msg": msg or "Stability test failed"}
        if isinstance(test, dict):
            rec["test_id"], rec["where"] = test.get("id"), test.get("title")
        with open(ALARM_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass
    try:
        import winsound
        end = time.monotonic() + ALARM_S
        while time.monotonic() < end - 0.3:
            winsound.Beep(1760, 160)
            winsound.Beep(1175, 220)
            time.sleep(0.12)
    except Exception:
        pass


def _fmt_dur(s):
    s = int(max(0, s))
    h, m = s // 3600, (s % 3600) // 60
    return ("%dh %02dm" % (h, m)) if h else ("%d min" % max(1, m) if s >= 60 else "%d s" % s)


def check_display():
    """Games need a real screen: with every monitor off, Windows drops to a 1024x768 stand-in display and games run
    at that size, far below normal load (and odd things happen), so a test then proves nothing."""
    w, h = gi.screen_size()
    if w and w < 1280 and h <= 1024:
        raise RuntimeError("No monitor or TV is switched on - Windows is showing a %dx%d stand-in desktop, so games would run "
                           "at that size and the test wouldn't mean anything. Turn the screen on, then start it again." % (w, h))


def plan_items(job, games):
    """[(item dict, game or None)] from the job, checked."""
    out = []
    for it in job.get("items") or []:
        tid = str(it.get("test") or "")
        mins = max(1, min(600, int(it.get("minutes") or 10)))
        if tid.startswith("3dmark:"):
            cal = tid.split(":", 1)[1]
            tdmark.load_calibration(cal)                          # raises if it isn't calibrated
            out.append(({"test": tid, "name": "3DMark " + cal, "kind": "3dmark", "cal": cal, "minutes": mins}, None))
        else:
            g = next((x for x in games if x.get("id") == tid), None)
            if not g:
                raise ValueError("Unknown test: %s" % tid)
            if not sd.ready(g):
                raise ValueError("%s isn't ready yet - %s" % (g["name"], "teach it first" if sd.launch_ok(g) else "its launch path is missing"))
            out.append(({"test": tid, "name": g["name"], "kind": g["type"], "minutes": mins}, g))
    if not out:
        raise ValueError("Pick at least one test")
    return out


def _idle_drop_check(S, dog, name, n, secs=25):
    ctx = S.ctx
    S.set_phase("idle drop check", name, n)
    ctx.log("  Idle / P-state drop check (%ds)..." % secs)
    end = time.time() + secs
    t0 = time.time()
    while time.time() < end:
        if dog.tripped:
            raise Fail(_classify(dog.tripped), dog.tripped)
        if ctx.stop_requested():
            raise Stop(STOPPED)
        if gi.stop_keys():
            raise Stop(STOPPED_KEYS)
        time.sleep(min(0.5, max(0.0, end - time.time())))
    evs = sd.instability_events(t0, ["3DMark.exe"])
    if not S.opt.get("stop_on_whea", True):
        evs = [e for e in evs if e.get("kind") != "whea"]
    if evs:
        e = next((x for x in evs if x["kind"] == "tdr"), None) or evs[0]
        raise Fail(e["kind"], e["text"], blame=e.get("blame"), subkind=e.get("subkind"))


def _check_perf_regression(S, item, rec):
    cov = (rec.get("hw") or {}).get("cov") or {}
    st = cov.get("stretch_pct")
    if st is not None and st >= 5.0:
        return "Clock stretching averaged %.1f%% (effective clock well below requested)" % st
    val = rec.get("value")
    if val is None or val <= 0:
        return None
    key = (item["test"], S.level or "", bool(rec.get("capped")))
    best = S.best_val.get(key)
    if best is None or val > best:
        S.best_val[key] = val
        return None
    drop = (1.0 - val / best) * 100.0
    lim = 1.5 if (S.test.get("search") or {}).get("what") == "vram" else 2.5
    if drop >= lim:
        return "%s dropped %.1f%% below earlier best (%s vs %s %s - possible VRAM ECC / throttling)" % (
            item["name"], drop, val, round(best, 1), rec.get("unit") or "")
    return None


def _equal_turns(items, total_s):
    """Timed cycles share the time equally. The minutes set per test are the preferred turn length: as many whole
    rounds as fit the total at that length are used, and every turn gets total / turns. Returns the turn count."""
    n = len(items)
    pref = sum(i["minutes"] for i, _ in items) / float(n)
    rounds = max(1, int(round(total_s / 60.0 / (pref * n))))
    per = total_s / 60.0 / (rounds * n)
    for i, _ in items:
        i["minutes"] = round(per, 1)
    return rounds * n


def run_plan(S, items, mode, deadline, turns=None):
    """Run the tests until `deadline` (one test again and again, or taking turns). Raises Fail/Stop.
    turns: equal-share cycle (_equal_turns). Before each turn the time left is split between the turns still to
    come, so launches, loading and closing eat into every turn alike instead of cutting the last one short."""
    ctx, dog = S.ctx, S.dog
    k = 0
    counts = {}
    while (time.time() < deadline - 60 or k == 0) and not (turns and k >= turns):
        item, game = items[k % len(items)]
        k += 1
        turn = item["minutes"] * 60 if mode == "cycle" else None
        if turns and mode == "cycle":
            turn = max(60.0, (deadline - time.time()) / (turns - k + 1))
        if item["kind"] == "roam" and S.opt.get("cap_fps") and turn is None:
            turn = S.opt["roam_turn_min"] * 60                # capped turns need a relaunch, so long roams are split
        slice_end = min(deadline, time.time() + turn) if turn else deadline
        if item["kind"] == "roam" and slice_end - time.time() < 180 and k > len(items):
            ctx.log("Under 3 minutes left - not starting another %s turn." % item["name"])
            break
        S.current["test"] = item["test"]
        ctx.log("=== %s%s ===" % (item["name"], (" (%d min turn)" % round(turn / 60)) if turn else ""))
        use_repeat = (item["kind"] == "taught_bench" and bool((game or {}).get("repeat_steps"))
                      and not S.opt.get("cap_fps") and not S.opt.get("idle_check"))
        sess = {} if use_repeat else None
        first = True
        try:
            while first or (item["kind"] != "roam" and time.time() < slice_end - 15):
                first = False
                if ctx.stop_requested():
                    raise Stop(STOPPED)
                check_display()
                n = counts[item["test"]] = counts.get(item["test"], 0) + 1
                rec = {"test": item["test"], "name": item["name"], "n": n, "start": time.time(), "ok": False}
                if S.level:
                    rec["level"] = S.level
                if S.opt.get("cap_fps") and item["kind"] in CAP_KINDS:
                    S.game_runs += 1
                    cap = S.opt["cap_fps"] if S.game_runs % 2 == 0 else None
                    try:
                        nvdrs.cap_set(cap)
                        S.capping = True
                        if cap:
                            rec["capped"] = cap
                    except Exception as e:
                        ctx.log("!! Couldn't set the frame limiter (%s) - running this one as normal." % e)
                mark = _hw_mark(dog)
                t_run = time.time()
                ctx.log("Run %d of %s%s" % (n, item["name"], (" (capped at %d fps)" % rec["capped"]) if rec.get("capped") else ""))
                ctx.status(eta_s=max(0, round(S.deadline - time.time())))
                try:
                    if item["kind"] == "3dmark":
                        out = run_3dmark(S, item["cal"], n)
                    elif item["kind"] == "cmd_bench":
                        out = run_cmd_bench(S, game, n, rec)
                    elif item["kind"] == "taught_bench":
                        out = run_taught_bench(S, game, n, rec, keep_open=use_repeat, sess=sess)
                    else:
                        out = run_roam(S, game, n, slice_end, rec)
                    rec.update(out)
                    rec["ok"] = True
                except (Fail, Stop) as e:
                    rec["fail_kind"] = e.kind if isinstance(e, Fail) else "stopped"
                    rec["fail"] = str(e)
                    if isinstance(e, Fail):
                        if e.blame:
                            rec["blame"] = e.blame
                        if e.subkind:
                            rec["subkind"] = e.subkind
                        with S._buf_lock:
                            if S.pre_crash_buf:
                                rec["pre_crash"] = list(S.pre_crash_buf)
                                rec["crash_snap"] = S.pre_crash_buf[-1]
                    raise
                except Exception as e:
                    rec["fail_kind"] = "error"
                    rec["fail"] = str(e)
                    raise
                finally:
                    rec["end"] = time.time()
                    rec["dur_s"] = round(rec["end"] - t_run)
                    rec["hw"] = hw_stats(dog, mark, S.v_top, S.cfg.get("expect_power_limit_w")
                                     or (telemetry.nvsmi() or {}).get("power_limit") or 300)
                    if S.curve_band:
                        cs = _curve_run_stats(dog, mark, S.curve_target_mv or S.curve_band[0], S.curve_band[0], S.curve_band[1],
                                              S.curve_ctrl.cap_fps if S.curve_ctrl else 0)
                        if cs:
                            rec["curve"] = cs
                    if rec.get("ok"):
                        warn_msg = _check_perf_regression(S, item, rec)
                        if warn_msg:
                            rec["perf_warn"] = warn_msg
                            ctx.log("  !! " + warn_msg)
                            if S.opt.get("stop_on_regression"):
                                rec["ok"] = False
                                rec["fail_kind"] = "regression"
                                rec["fail"] = warn_msg
                    S.add_run(rec)
                    ctx.status(eta_s=max(0, round(S.deadline - time.time())))
                    if rec.get("fail_kind") == "regression" and S.opt.get("stop_on_regression"):
                        raise Fail("regression", rec["fail"])
                cov = (rec["hw"] or {}).get("cov") or {}
                ctx.log("  Run %d of %s passed (%s)%s." % (n, item["name"], _fmt_dur(rec["dur_s"]),
                        (", %.0f%% at the top of the curve, peak %s MHz" % (cov["top_pct"], cov.get("max_mhz"))) if cov.get("top_pct") is not None else ""))
                if S.opt.get("idle_check") and time.time() < deadline - 90:
                    _idle_drop_check(S, dog, item["name"], n, secs=25)
                S.set_phase("between runs", item["name"], n)
        finally:
            if sess and sess.get("mon"):
                m = sess["mon"]
                m.expect_exit = True
                m.active = False
                S.active_mon = None
                try:
                    close_game(game, sess["t0"], ctx.log, force=bool(isinstance(m.err, Fail) and m.err.kind == "safety"))
                except Exception:
                    pass
                S.started_game = None
                sess.clear()


def run(cfg, job, ctx):
    check_display()
    gi.keep_awake(True)
    try:
        return _run_impl(cfg, job, ctx)
    finally:
        gi.keep_awake(False)


def _run_impl(cfg, job, ctx):
    games = sd.load_games()
    curve = job.get("curve") if isinstance(job.get("curve"), dict) else None
    search = None if curve else (job.get("search") if isinstance(job.get("search"), dict) else None)
    mode = "cycle" if (job.get("mode") == "cycle" or ((search or curve) and len(job.get("items") or []) > 1)) else "single"
    items = plan_items(job, games)
    if mode == "single":
        items = items[:1]
    opt = dict(DEFAULTS)
    opt.update(
        stop_on_whea=bool(job.get("stop_on_whea", True)),
        swings=bool(job.get("swings", True)),
        frames=bool(job.get("frames", True)),
        cap_fps=int(job.get("cap_fps") or 0) or None,
        idle_check=bool(job.get("idle_check", False)),
        stop_on_regression=bool(job.get("stop_on_regression", bool(search and search.get("what") == "vram"))),
    )
    if opt["cap_fps"]:
        opt["cap_fps"] = max(20, min(240, opt["cap_fps"]))
    sync_off = bool(job.get("sync_off", False))
    prof = job.get("profile")                                     # None = as applied, "stock", or 1-5
    if prof in ("", "now"):
        prof = None
    if prof not in (None, "stock"):
        prof = int(prof)
        if not 1 <= prof <= 5:
            raise ValueError("Afterburner profiles are 1-5")
    names = [i["name"] for i, _ in items]
    turns = None                                                  # equal-share timed cycle (_equal_turns)
    levels = []
    level_min = 0
    confirm_min = 0
    curve_cfg = None
    scan_steps = []
    step_min = 0
    if curve:
        cmode = curve.get("mode") if curve.get("mode") in ("point", "band", "scan") else "point"
        use_rtss = bool(curve.get("rtss", True))
        if use_rtss:
            opt["cap_fps"] = None
        if cmode == "point":
            mv = max(800, min(1125, int(round(float(curve.get("mv") or 950)))))
            total_s = max(1, min(24 * 60, int(job.get("total_min") or 30))) * 60
            title = "Target point %d mV for %s (%s)" % (mv, _fmt_dur(total_s), " + ".join(names))
            curve_cfg = {"mode": "point", "mv": mv, "lo_mv": mv, "hi_mv": mv, "rtss": use_rtss}
        elif cmode == "band":
            lo_mv = max(800, min(1125, int(round(float(curve.get("lo_mv") or 925)))))
            hi_mv = max(800, min(1125, int(round(float(curve.get("hi_mv") or 975)))))
            if lo_mv > hi_mv:
                lo_mv, hi_mv = hi_mv, lo_mv
            mid_mv = round((lo_mv + hi_mv) / 2)
            total_s = max(1, min(24 * 60, int(job.get("total_min") or 30))) * 60
            title = "Target band %d-%d mV for %s (%s)" % (lo_mv, hi_mv, _fmt_dur(total_s), " + ".join(names))
            curve_cfg = {"mode": "band", "lo_mv": lo_mv, "hi_mv": hi_mv, "mv": mid_mv, "rtss": use_rtss}
        else:
            raw_pts = curve.get("points")
            if isinstance(raw_pts, list) and raw_pts:
                pts = sorted({max(800, min(1125, int(round(float(x))))) for x in raw_pts})[:20]
            else:
                lo_mv = max(800, min(1125, int(round(float(curve.get("lo_mv") or 875)))))
                hi_mv = max(800, min(1125, int(round(float(curve.get("hi_mv") or 1025)))))
                if lo_mv > hi_mv:
                    lo_mv, hi_mv = hi_mv, lo_mv
                step_mv = max(10, min(100, int(round(float(curve.get("step_mv") or 25)))))
                pts = list(range(lo_mv, hi_mv + 1, step_mv))[:20] or [lo_mv]
            live_scan = bool(curve.get("live", True))
            scan_steps = [{"mv": mv, "mhz": None, "value": mv, "label": "%d mV" % mv} for mv in pts]
            if live_scan:
                try:
                    ab_cfg = ab.Cfg(ab.cfg_path())
                    src_sec = (ab.template_section(ab_cfg) if prof == "stock" else (("Profile%d" % prof) if prof else
                               ("Startup" if "Startup" in ab_cfg.sections() else ab.template_section(ab_cfg))))
                    hx = ab_cfg.get(src_sec, "VFCurve")
                    if hx:
                        cv = ab.Curve(hx)
                        if prof == "stock":
                            for p in cv.points:
                                p[2] = 0.0
                        for st_row in scan_steps:
                            m = cv.target_at(st_row["mv"])
                            if m:
                                st_row["mhz"] = round(m)
                    if not all(r["mhz"] for r in scan_steps):
                        live_scan = False
                except Exception:
                    live_scan = False
            if live_scan:
                total_min = max(2, min(24 * 60, int(job.get("total_min") or (len(pts) * (curve.get("step_min") or 5)))))
                total_s = total_min * 60
                step_min = round(total_min / len(pts), 1)
                title = "Live curve scan: %d-%d mV (%d pts over %s) (%s)" % (
                    pts[0], pts[-1], len(pts), _fmt_dur(total_s), " + ".join(names))
            else:
                step_min = max(2, min(60, int(curve.get("step_min") or 5)))
                if len(items) > 1:
                    sum_m = sum(i["minutes"] for i, _ in items) or len(items)
                    for i, _ in items:
                        i["minutes"] = max(2, round(step_min * i["minutes"] / sum_m))
                total_s = step_min * len(pts) * 60
                title = "Curve scan: %d-%d mV (%d pts × %d min) (%s)" % (pts[0], pts[-1], len(pts), step_min, " + ".join(names))
            curve_cfg = {"mode": "scan", "points": pts, "lo_mv": pts[0], "hi_mv": pts[-1],
                         "step_min": step_min, "steps": scan_steps, "rtss": use_rtss, "live": live_scan}
        if prof == "stock":
            title += " at stock clocks"
        elif prof:
            title += " on Profile%d" % prof
    elif search:
        prof = None
        what = search.get("what") if search.get("what") in ("core", "vram", "xbar") else "core"
        search["what"] = what
        step = abs(int(search.get("step") or {"core": 15, "vram": 250, "xbar": 50}[what])) or 15
        start = int(search.get("start") or 0)
        nmax = max(1, min(12, int(search.get("max_steps") or 6)))
        level_min = max(3, min(240, int(search.get("level_min") or 20)))
        confirm_min = max(0, min(240, int(search.get("confirm_min") or 0)))
        if len(items) > 1:
            sum_m = sum(i["minutes"] for i, _ in items) or len(items)
            for i, _ in items:
                i["minutes"] = max(2, round(level_min * i["minutes"] / sum_m))
        vals = [start - step * k for k in range(nmax)]
        if what == "core" and max(abs(v) for v in vals) > cfg["max_core_shift_mhz"]:
            raise ValueError("Goes past the %d MHz safety cap" % cfg["max_core_shift_mhz"])
        if what == "vram":
            vals = [v for v in vals if v >= 0]
            if not vals or max(vals) > cfg["max_vram_offset_mhz"]:
                raise ValueError("VRAM offsets must be 0 to +%d MHz" % cfg["max_vram_offset_mhz"])
        if what == "xbar" and max(abs(v) for v in vals) > cfg["max_xbar_offset_mhz"]:
            raise ValueError("Goes past the %d MHz XBAR cap" % cfg["max_xbar_offset_mhz"])
        lab = {"core": lambda v: "Curve %+d MHz" % v, "vram": lambda v: "VRAM +%d" % v, "xbar": lambda v: "XBAR %+d" % v}[what]
        levels = [{"value": v, "label": lab(v)} for v in vals]
        total_s = (level_min * len(levels) + confirm_min) * 60
        title = "Find my limit: %s, %s to %s, %d min each%s (%s)" % (
            {"core": "core curve", "vram": "VRAM", "xbar": "XBAR"}[what],
            levels[0]["label"], levels[-1]["label"], level_min,
            (" + %d min confirm" % confirm_min) if confirm_min else "", " + ".join(names))
    else:
        total_s = max(1, min(24 * 60, int(job.get("total_min") or 60))) * 60
        if mode == "cycle":
            turns = _equal_turns(items, total_s)
            rounds = turns // len(items)
            title = "Cycle %s for %s (%d round%s, %g min turns)" % (
                " → ".join(names), _fmt_dur(total_s), rounds, "s" if rounds != 1 else "", items[0][0]["minutes"])
        else:
            title = "%s for %s" % (names[0], _fmt_dur(total_s))
        if prof == "stock":
            title += " at stock clocks"
        elif prof:
            title += " on Profile%d" % prof
    recheck = None
    if job.get("recheck_of"):
        try:
            recheck = sd.detail(job["recheck_of"])["test"]
            title = "Re-check: " + title
        except Exception:
            recheck = None
    sid = time.strftime("%Y%m%d-%H%M%S")
    folder = os.path.join(sd.ROOT, sid)
    t_start = time.time()
    deadline = t_start + total_s
    test = {"id": sid, "title": title, "mode": "curve" if curve else ("search" if search else mode), "started": time.strftime("%Y-%m-%d %H:%M"),
            "started_ts": t_start, "planned_s": total_s, "items": [i for i, _ in items],
            "options": {"sync_off": sync_off, "stop_on_whea": opt["stop_on_whea"], "swings": opt["swings"], "frames": opt["frames"],
                        "cap_fps": opt["cap_fps"], "idle_check": opt["idle_check"],
                        "stop_on_regression": opt["stop_on_regression"], "profile": prof},
            "runs": [], "result": "running"}
    if curve_cfg:
        test["curve"] = curve_cfg
    if recheck:
        test["recheck_of"] = {"id": job["recheck_of"], "title": recheck.get("title"), "verdict": recheck.get("verdict")}
    ctx.status(state="running", kind="stability", id=sid, title=title, started=t_start, deadline=deadline, total_s=total_s,
               phase="starting", current=None, tally=[], runs_brief=[], spark=[], prompt=None, live=None, eta_s=total_s,
               verdict=None, result=None, levels=None, level_i=None, curve_live=None)
    ctx.log("Stability test: %s" % title)

    hwpath = telemetry.find_active_log(wait_s=4.5)
    if not hwpath:
        raise RuntimeError("No live HWiNFO log found, so the safety limits can't be watched. Make sure GameLogger is on.")
    os.makedirs(folder, exist_ok=True)
    hw = telemetry.HwLog(hwpath)
    hw_start = (hw.path, hw.size())
    dog = StabDog(hw, cfg["limits"], whea=opt["stop_on_whea"])
    S = State(ctx, cfg, opt, test, folder, dog)
    S.deadline = deadline
    dog.on_sample = S.on_sample
    marker = {"id": sid, "started_ts": t_start, "pid": os.getpid(), "heartbeat": t_start}
    sd._atomic(sd.MARKER, marker)
    hb_stop = threading.Event()

    def heartbeat():
        while not hb_stop.wait(20):
            try:
                sd._atomic(sd.MARKER, dict(marker, heartbeat=time.time(), current=S.current))
            except Exception:
                pass
    threading.Thread(target=heartbeat, daemon=True).start()

    sync_turned_off = False
    result, verdict, fail = "passed", None, None
    try:
        S.ab_profile, cur_curve = _applied_profile()
        smi = telemetry.nvsmi() or {}
        want = cfg.get("expect_power_limit_w")
        if want and smi.get("power_limit") is not None and smi["power_limit"] < want - 1:
            ctx.log("Note: the GPU power limit is %.0f W, not your usual %d W - testing at what's set now." % (smi["power_limit"], want))
        live_scan = bool(curve and curve_cfg["mode"] == "scan" and curve_cfg.get("live"))
        if (curve and not live_scan) or search or prof:
            S.tuning = Tuning(ctx, cfg, folder)
            S.tuning.begin(need_mvolt=bool(prof == "stock" or (search and search.get("what") == "xbar")))
            test["ab_base"] = cfg.get("base_profile")      # what the test started from (Apply builds on it)
            if prof == "stock" and (live_scan or not curve):
                ctx.log("Switching to stock clocks (no curve, VRAM, XBAR or SYS offsets) for this test...")
                cur_curve = S.tuning.stock()
            elif prof and (live_scan or not curve):
                ctx.log("Switching Afterburner to Profile%d for this test..." % prof)
                cur_curve = S.tuning.profile(prof)
            elif curve and curve_cfg["mode"] in ("point", "band"):
                cap_mv = curve_cfg["hi_mv"]
                src_desc = "stock clocks" if prof == "stock" else (("Profile%d" % prof) if prof else "current curve")
                ctx.log("Flattening V/F curve (%s) ceiling at %d mV on Profile%d..." % (src_desc, cap_mv, cfg["work_slot"]))
                cur_curve = S.tuning.flatten(cap_mv, prof=prof)
                if cur_curve:
                    cap_mhz = ab.Curve(cur_curve).target_at(cap_mv)
                    if cap_mhz:
                        curve_cfg["cap_mhz"] = round(cap_mhz)
                S.curve_target_mv = curve_cfg["mv"]
                S.curve_band = (curve_cfg["lo_mv"], curve_cfg["hi_mv"])
        snap_sec = "Profile%d" % cfg["work_slot"] if (prof == "stock" or (curve and not live_scan and curve_cfg["mode"] != "scan")) else ("Profile%d" % prof if prof else "Startup")
        test["settings"] = snapshot(snap_sec)
        if prof == "stock":
            test["settings"]["Afterburner"] = "stock clocks (all offsets removed)"
        elif curve:
            if curve_cfg["mode"] == "point":
                test["settings"]["Target curve"] = "%d mV ceiling%s" % (curve_cfg["mv"], (" (%d MHz)" % curve_cfg["cap_mhz"]) if curve_cfg.get("cap_mhz") else "")
            elif curve_cfg["mode"] == "band":
                test["settings"]["Target curve"] = "%d-%d mV band%s" % (curve_cfg["lo_mv"], curve_cfg["hi_mv"], (" (%d MHz cap)" % curve_cfg["cap_mhz"]) if curve_cfg.get("cap_mhz") else "")
            elif live_scan:
                test["settings"]["Target curve"] = "Live scan %d-%d mV (%d pts)" % (curve_cfg["lo_mv"], curve_cfg["hi_mv"], len(scan_steps))
            else:
                test["settings"]["Target curve"] = "Scan %d-%d mV (%d pts)" % (curve_cfg["lo_mv"], curve_cfg["hi_mv"], len(scan_steps))
        S.v_top, top_mhz = top_voltage(cur_curve) if cur_curve else (None, None)
        if S.v_top:
            test["v_top"], test["top_mhz"] = S.v_top, top_mhz
        ctx.log("Testing on: " + ", ".join("%s %s" % kv for kv in test["settings"].items()))
        if sync_off:
            try:
                r = nvdrs.bench_off()
                sync_turned_off = not r.get("already")
                ctx.log("V-Sync and G-SYNC: " + ("turned off for the test." if sync_turned_off else "already off."))
            except Exception as e:
                ctx.log("!! Couldn't turn off V-Sync/G-SYNC (%s) - carrying on with them as they are." % e)
        S.save()
        if live_scan:
            use_rtss_now = bool(curve_cfg.get("rtss", True)) and rtss.available()
            if curve_cfg.get("rtss", True) and not use_rtss_now:
                ctx.log("!! RTSS is not running - live scan will step clock ceilings without RTSS.")
            S.curve_ctrl = CurveController(S, scan_steps[0]["mv"], scan_steps[0]["mv"], scan_steps[0]["mv"],
                                           use_rtss=use_rtss_now, live_steps=scan_steps, deadline=deadline)
            S.curve_ctrl.activate_step(0)
            S.curve_ctrl.start()
        elif curve and curve_cfg.get("rtss", True):
            if rtss.available():
                first_mv = curve_cfg.get("mv") or curve_cfg["points"][0]
                b = S.curve_band or (first_mv, first_mv)
                S.curve_ctrl = CurveController(S, first_mv, b[0], b[1])
                S.curve_ctrl.start()
                ctx.log("RTSS live frame limiter enabled for Target Curve.")
            else:
                ctx.log("!! RTSS is not running - relying on Afterburner V/F curve ceiling only.")
        dog.start()
        if live_scan:
            if mode == "cycle" and turns is None:
                turns = _equal_turns(items, deadline - time.time())
            while S.curve_ctrl.step_idx < len(scan_steps) and time.time() < deadline - 15:
                try:
                    run_plan(S, items, mode, deadline, turns=turns)
                    S.curve_ctrl.finalize_step("pass")
                    break
                except Fail as e:
                    cur_i = S.curve_ctrl.step_idx
                    st = scan_steps[cur_i]
                    S.curve_ctrl.finalize_step("fail", str(e), e.kind)
                    nxt_i = cur_i + 1
                    nxt = scan_steps[nxt_i]["label"] if nxt_i < len(scan_steps) else None
                    ctx.log("!! %s crashed: %s%s" % (st["label"], e, (" - advancing to %s." % nxt) if nxt else ""))
                    ctx.status(notify={"id": time.time(), "title": "Curve scan: %s failed" % st["label"],
                                       "msg": "%s. %s" % (str(e)[:160], ("Moving to %s." % nxt) if nxt else "Last point finished."),
                                       "level": "info"})
                    if S.started_game:
                        try:
                            close_game(S.started_game[0], S.started_game[1], ctx.log, force=(e.kind == "safety"))
                        except Exception:
                            pass
                        S.started_game = None
                    if e.kind == "tdr":
                        reapply_after_reset(S)
                    if e.kind == "whea" and dog.tripped:
                        dog.tripped = None
                        dog.whea_base = (dog.last or {}).get("whea", dog.whea_base)
                    if dog.tripped:
                        raise
                    if nxt_i < len(scan_steps) and time.time() < deadline - 30:
                        S.curve_ctrl.activate_step(nxt_i)
                        time.sleep(8)
                    else:
                        break
            S.level = None
            passed_pts = [st for st in scan_steps if st.get("result") == "pass"]
            failed_pts = [st for st in scan_steps if st.get("result") == "fail"]
            if not failed_pts:
                verdict = "PASSED: live curve scan clean across all %d points (%d-%d mV in %s)." % (
                    len(scan_steps), scan_steps[0]["mv"], scan_steps[-1]["mv"], _fmt_dur(time.time() - t_start))
            else:
                result = "failed"
                verdict = "FAILED: unstable at %s (%d/%d points passed)." % (
                    ", ".join(st["label"] for st in failed_pts), len(passed_pts), len(scan_steps))
                t_al = threading.Thread(target=_alarm, args=(verdict, test), daemon=True)
                t_al.start()
                S._alarm_threads.append(t_al)
        elif curve and curve_cfg["mode"] == "scan":
            for si, st in enumerate(scan_steps):
                S.level = st["label"]
                S.curve_target_mv = st["mv"]
                S.curve_band = (st["mv"], st["mv"])
                S.deadline = time.time() + (len(scan_steps) - si) * step_min * 60
                ctx.status(levels=scan_steps, level_i=si)
                ctx.log("##### Curve point %d of %d: %d mV #####" % (si + 1, len(scan_steps), st["mv"]))
                cv_hex = S.tuning.flatten(st["mv"], prof=prof)
                if cv_hex:
                    cap_mhz = ab.Curve(cv_hex).target_at(st["mv"])
                    if cap_mhz:
                        st["mhz"] = round(cap_mhz)
                    v, m = top_voltage(cv_hex)
                    if v:
                        S.v_top = v
                        test["v_top"], test["top_mhz"] = v, m
                if S.curve_ctrl:
                    S.curve_ctrl.reset(st["mv"], st["mv"], st["mv"])
                lv_end = time.time() + step_min * 60
                try:
                    run_plan(S, items, mode, lv_end)
                    st["result"] = "pass"
                    st["minutes"] = step_min
                except Fail as e:
                    st.update(result="fail", fail=str(e), fail_kind=e.kind)
                    nxt = scan_steps[si + 1]["label"] if si + 1 < len(scan_steps) else None
                    ctx.log("!! %s crashed: %s%s" % (st["label"], e, (" - scanning %s next." % nxt) if nxt else ""))
                    ctx.status(notify={"id": time.time(), "title": "Curve scan: %s failed" % st["label"],
                                       "msg": "%s. %s" % (str(e)[:160], ("Moving to %s." % nxt) if nxt else "Last point finished."),
                                       "level": "info"})
                    if S.started_game:
                        try:
                            close_game(S.started_game[0], S.started_game[1], ctx.log, force=(e.kind == "safety"))
                        except Exception:
                            pass
                        S.started_game = None
                    if e.kind == "tdr":
                        reapply_after_reset(S)
                    if e.kind == "whea" and dog.tripped:
                        dog.tripped = None
                        dog.whea_base = (dog.last or {}).get("whea", dog.whea_base)
                    if dog.tripped:
                        raise
                    time.sleep(8)
                finally:
                    step_runs = [r for r in test["runs"] if r.get("level") == st["label"] and r.get("curve")]
                    if step_runs:
                        on_pcts = [r["curve"]["on_target_pct"] for r in step_runs if r["curve"].get("on_target_pct") is not None]
                        med_mvs = [r["curve"]["med_mv"] for r in step_runs if r["curve"].get("med_mv") is not None]
                        if on_pcts:
                            st["on_target_pct"] = round(sum(on_pcts) / len(on_pcts), 1)
                        if med_mvs:
                            st["med_mv"] = round(sum(med_mvs) / len(med_mvs), 1)
                    S.save()
            S.level = None
            passed_pts = [st for st in scan_steps if st.get("result") == "pass"]
            failed_pts = [st for st in scan_steps if st.get("result") == "fail"]
            if not failed_pts:
                verdict = "PASSED: curve scan clean across all %d points (%d-%d mV, %d min each)." % (
                    len(scan_steps), scan_steps[0]["mv"], scan_steps[-1]["mv"], step_min)
            else:
                result = "failed"
                verdict = "FAILED: unstable at %s (%d/%d points passed)." % (
                    ", ".join(st["label"] for st in failed_pts), len(passed_pts), len(scan_steps))
                t_al = threading.Thread(target=_alarm, args=(verdict, test), daemon=True)
                t_al.start()
                S._alarm_threads.append(t_al)
        elif not search:
            if mode == "cycle" and turns is None:          # target point / band over several tests: equal turns too
                turns = _equal_turns(items, deadline - time.time())
            run_plan(S, items, mode, deadline, turns=turns)
            n_runs = len(test["runs"])
            verdict = "PASSED: %s with no crashes - %d run%s across %s." % (
                _fmt_dur(time.time() - t_start), n_runs, "s" if n_runs != 1 else "", ", ".join(sorted({r["name"] for r in test["runs"]})) or "nothing")
            if curve:
                pcts = [r["curve"]["on_target_pct"] for r in test["runs"] if (r.get("curve") or {}).get("on_target_pct") is not None]
                if pcts:
                    avg_pct = round(sum(pcts) / len(pcts))
                    verdict += " GPU spent ~%d%% of loaded time on target (%d-%d mV)." % (avg_pct, curve_cfg["lo_mv"], curve_cfg["hi_mv"])
        else:
            test["search"] = {"what": search["what"], "from_mv": int(search.get("from_mv") or 0), "levels": levels, "found": None,
                              "level_min": level_min, "confirm_min": confirm_min}
            found = None
            for li, lv in enumerate(levels):
                S.level = lv["label"]
                S.deadline = time.time() + (len(levels) - li) * level_min * 60 + confirm_min * 60
                ctx.status(levels=levels, level_i=li)
                ctx.log("##### Level %d of %d: %s #####" % (li + 1, len(levels), lv["label"]))
                curve = S.tuning.level(search["what"], lv["value"], test["search"]["from_mv"])
                v, m = top_voltage(curve) if curve else (None, None)
                if v:
                    S.v_top = v
                    test["v_top"], test["top_mhz"] = v, m
                lv_end = time.time() + level_min * 60
                try:
                    run_plan(S, items, mode, lv_end)
                    if confirm_min > 0:
                        S.set_phase("confirming", lv["label"], 0)
                        ctx.log("  %s passed %d min screen - running %d min confirmation soak..." % (lv["label"], level_min, confirm_min))
                        run_plan(S, items, mode, time.time() + confirm_min * 60)
                        lv.update(result="pass", minutes=level_min + confirm_min, confirmed=True)
                    else:
                        lv.update(result="pass", minutes=level_min)
                    found = lv
                    break
                except Fail as e:
                    lv.update(result="fail", fail=str(e), fail_kind=e.kind)
                    nxt = levels[li + 1]["label"] if li + 1 < len(levels) else None
                    ctx.log("!! %s crashed: %s%s" % (lv["label"], e, (" - trying %s next." % nxt) if nxt else ""))
                    ctx.status(notify={"id": time.time(), "title": "Stability: %s crashed" % lv["label"],
                                       "msg": "%s. %s" % (str(e)[:160], ("Trying %s next." % nxt) if nxt else "That was the last step."),
                                       "level": "info"})
                    if S.started_game:
                        try:
                            close_game(S.started_game[0], S.started_game[1], ctx.log, force=(e.kind == "safety"))
                        except Exception:
                            pass
                        S.started_game = None
                    if e.kind == "tdr":
                        reapply_after_reset(S)
                    if e.kind == "whea" and dog.tripped:
                        dog.tripped = None                       # count WHEA errors afresh for the next level
                        dog.whea_base = (dog.last or {}).get("whea", dog.whea_base)
                    if dog.tripped:
                        raise                                    # a safety limit (or lost telemetry): stop everything
                    time.sleep(10)
                finally:
                    S.save()
            S.level = None
            test["search"]["found"] = found
            failed = [lv for lv in levels if lv.get("result") == "fail"]
            ok_min = level_min + confirm_min
            if found and not failed:
                verdict = "PASSED: stable at %s, your starting setting, for %d min." % (found["label"], ok_min)
            elif found:
                verdict = "Found it: stable at %s for %d min, after crashes at %s." % (found["label"], ok_min, ", ".join(lv["label"] for lv in failed))
            else:
                result = "failed"
                verdict = "FAILED: still crashing at %s, the last step tried - stopped searching." % levels[-1]["label"]
                t_al = threading.Thread(target=_alarm, args=(verdict, test), daemon=True)
                t_al.start()
                S._alarm_threads.append(t_al)
    except Stop as e:
        result = "stopped"
        ok_runs = sum(1 for r in test["runs"] if r.get("ok"))
        verdict = "Stopped after %s (%s). %d run%s finished without a crash." % (_fmt_dur(time.time() - t_start), e, ok_runs, "s" if ok_runs != 1 else "")
    except Fail as e:
        result, fail = "failed", e
        verdict = "FAILED after %s: %s" % (_fmt_dur(time.time() - t_start), e)
        ctx.log("!! " + str(e))
        threading.Thread(target=_alarm, args=(verdict, test), daemon=True).start()
    except Exception as e:
        result = "error"
        verdict = "Test stopped by an error: %s" % e
        ctx.log("!! %s" % e)
        ctx.log(traceback.format_exc())
    finally:
        ctx.status(phase="finishing", prompt=None, curve_live=None)
        hb_stop.set()
        if S.curve_ctrl:
            S.curve_ctrl.stop()
            S.curve_ctrl.join(timeout=3)
        if gpuclock.restore_if_needed():
            ctx.log("GPU clock ceiling reset back to normal.")
        if rtss.restore():
            ctx.log("RTSS frame limiter put back as it was.")
        if S.started_game:
            try:
                close_game(S.started_game[0], S.started_game[1], ctx.log, force=bool(fail and fail.kind == "safety"))
            except Exception as e:
                ctx.log("!! %s" % e)
        tdmark.close()
        dog.stop()
        dog.join(timeout=5)
        if S.capping:
            try:
                nvdrs.cap_restore()
                ctx.log("Frame limiter put back as it was.")
            except Exception as e:
                ctx.log("!! Couldn't put the frame limiter back (%s)." % e)
        if sync_turned_off:
            try:
                nvdrs.bench_on()
                ctx.log("V-Sync and G-SYNC settings put back.")
            except Exception as e:
                ctx.log("!! Couldn't put V-Sync/G-SYNC back (%s) - use the button on the Clock sweep tab." % e)
        evs = []
        try:
            evs = sd.instability_events(t_start, sorted({n for _, g in items if g for n in (g.get("exe_names") or [])} | {"3DMark.exe"}))
            test["events"] = [{"kind": e["kind"], "blame": e.get("blame"), "text": e["text"],
                               "when": time.strftime("%H:%M:%S", time.localtime(e["ts"])) if e.get("ts") else ""}
                              for e in evs][:20]
        except Exception:
            pass
        bad_ev = next((e for e in evs if e["kind"] == "tdr" or (e["kind"] == "whea" and opt["stop_on_whea"])), None)
        if result == "passed" and bad_ev:
            result = "failed"
            fail = Fail(bad_ev["kind"], bad_ev["text"], blame=bad_ev.get("blame"), subkind=bad_ev.get("subkind"))
            verdict = "FAILED after %s: %s (logged late in final run)" % (_fmt_dur(time.time() - t_start), bad_ev["text"])
            ctx.log("!! " + verdict)
            threading.Thread(target=_alarm, args=(verdict, test), daemon=True).start()
        if not search and not curve and ((fail and fail.kind == "tdr") or any(e["kind"] == "tdr" for e in evs)):
            reapply_after_reset(S)
            if S.reapplied:
                verdict += " Afterburner and mVolt+ were restarted afterwards so your overclock is applied again."
        if S.tuning:
            if S.tuning.end():
                verdict += " Your own settings are back on."
            else:
                verdict += " Couldn't put all your settings back automatically - press Restore Afterburner on the Clock sweep tab."
        rc_failed = recheck and any(not r.get("ok") and r.get("fail_kind") not in (None, "stopped") for r in recheck.get("runs") or [])
        if rc_failed and result in ("passed", "failed"):
            where = "at stock clocks" if prof == "stock" else ("on Profile%d" % prof if prof else "on the same settings")
            if result == "passed":
                verdict += " So the earlier crash points at your overclock: the same test ran clean %s." % where
            else:
                verdict += " It crashed %s too, so the earlier crash points at the game, its mods or something other than the overclock." % where
            test["recheck_result"] = result
        try:
            _save_hwinfo_slice(dog, hw_start, folder)
        except Exception:
            pass
        if S.spark:
            test["spark"] = S.spark[-240:]
        test.update(result=result, verdict=verdict, ended=time.strftime("%Y-%m-%d %H:%M"), elapsed_s=round(time.time() - t_start))
        S.save()
        try:
            os.remove(sd.MARKER)
        except OSError:
            pass
        ctx.log("Verdict: " + verdict)
        ttl = {"passed": "Stability test passed", "failed": "Stability test FAILED", "stopped": "Stability test stopped"}.get(result, "Stability test ended")
        ctx.status(state="finished", phase=None, verdict=verdict, result=result, finished=time.time(), live=None, eta_s=None,
                   current=None, notify={"id": time.time(), "title": ttl, "msg": verdict[:250], "level": result})
        for t_al in S._alarm_threads:
            t_al.join(timeout=6.0)
    return sid


def _save_hwinfo_slice(dog, start, folder):
    """The HWiNFO rows for the whole test (even across log rotations) for Ask Claude."""
    segs = getattr(dog, "log_segments", None) or [start]
    seg_idx, off0 = start if isinstance(start[0], int) else (0, start[1])
    head_written = False
    out_path = os.path.join(folder, "hwinfo.csv")
    with open(out_path, "wb") as out:
        for i, (path, seg_off) in enumerate(segs[seg_idx:]):
            if not path or not os.path.isfile(path):
                continue
            off = off0 if i == 0 else max(0, seg_off)
            with open(path, "rb") as f:
                first = f.read(65536)
                nl = b"\n\x00" if first[:2] == b"\xff\xfe" else b"\n"
                pos = first.find(nl)
                head = first[:pos + len(nl)] if pos >= 0 else first
                f.seek(off)
                data = f.read()
            if off <= len(head):
                data = data[max(0, len(head) - off):]
            if not head_written:
                out.write(head)
                head_written = True
            out.write(data)


# ---------------------------------------------------------------- teaching a game, dry run, applying a found limit
def _ingame_power(samples):
    xs = [x for x in samples if x is not None]
    return round(statistics.median(xs)) if len(xs) >= 5 else None


def _record_input_steps(ctx, game, names, t0, pids, start_t, goal, prompt_fn, allow_skip_f10=False):
    """Record keyboard/mouse inputs into `game` until F9 (or F10 if allow_skip_f10). Returns (steps, pids, stop_key, err_msg)."""
    vks = gi.RECORD_KEYS + [0x01, 0x02]
    gi.clear_key_states(vks + [gi.VK_F9, gi.VK_F10])
    steps, down = [], {}
    last_t = start_t
    t_scan = 0.0
    while True:
        if ctx.stop_requested() or gi.stop_keys():
            return None, pids, "cancel", "Teaching cancelled - nothing saved."
        if gi.pressed(gi.VK_F9):
            t_rel = time.time()
            while gi.pressed(gi.VK_F9) and time.time() - t_rel < 2.0:
                time.sleep(0.03)
            return steps, pids, "f9", None
        if allow_skip_f10 and gi.pressed(gi.VK_F10):
            t_rel = time.time()
            while gi.pressed(gi.VK_F10) and time.time() - t_rel < 2.0:
                time.sleep(0.03)
            return steps, pids, "f10", None
        now = time.time()
        if now - t_scan >= 2:
            t_scan = now
            cur = {p.pid for p in gi.game_procs(names, t0 - 5)}
            if not cur:
                return None, pids, "closed", "%s closed - nothing saved." % game["name"]
            pids = cur
        alt = gi.pressed(gi.VK_ALT)
        for vk in vks:
            p = gi.pressed(vk)
            if p and vk not in down:
                ev = None
                if vk == 0x09 and alt:
                    pass                                   # Alt+Tab is you switching windows, not a game step
                elif gi.is_front(pids):
                    if vk in (0x01, 0x02):
                        wpid, _ = gi.window_under_cursor_pid()
                        h = gi.main_window(pids)
                        if wpid in pids and h:
                            x, y = gi.cursor()
                            l, t, r, b = gi.rect(h)
                            ev = {"t": "click", "button": "left" if vk == 0x01 else "right",
                                  "fx": round((x - l) / max(1, r - l), 5), "fy": round((y - t) / max(1, b - t), 5)}
                    else:
                        ev = {"t": "key", "vk": vk, "name": gi.key_name(vk), "hold": 0.08}
                if ev:
                    ev["delay"] = round(now - last_t, 2)
                    last_t = now
                    steps.append(ev)
                    down[vk] = (now, len(steps) - 1)
                    what = ev.get("name") or (ev["button"] + " click")
                    ctx.log("  Recorded %s (after %.1f s)" % (what, ev["delay"]))
                    prompt_fn("%d step%s recorded (last: %s). Keep going - press F9 the moment %s." % (len(steps), "s" if len(steps) > 1 else "", what, goal))
                else:
                    down[vk] = None
            elif not p and vk in down:
                d = down.pop(vk)
                if d:
                    steps[d[1]]["hold"] = round(min(10.0, max(0.05, now - d[0])), 2)
        time.sleep(0.01)


def teach(cfg, job, ctx):
    game = sd.get_game(str(job.get("game") or ""))
    if game.get("type") == "cmd_bench":
        raise ValueError("%s's benchmark starts from the command line - there's nothing to teach." % game["name"])
    bench = game.get("type") == "taught_bench"
    check_display()
    gi.keep_awake(True)
    ctx.status(state="running", kind="teach", title="Teaching %s" % game["name"], phase="launching", prompt=None, game=game["id"])
    ctx.log("Teaching %s." % game["name"])
    t0 = launch(game, ctx.log)
    names = game.get("exe_names") or []

    def bail(msg):
        gi.keep_awake(False)
        ctx.log(msg)
        try:
            close_game(game, t0, ctx.log)
        except Exception:
            pass
        ctx.status(state="finished", phase=None, prompt=None, verdict=msg)

    def prompt(text):
        ctx.status(prompt=text)

    prompt("Starting %s - wait for its window..." % game["name"])
    t_wait = time.time()
    pids, hwnd = set(), None
    while time.time() - t_wait < 300:
        if ctx.stop_requested() or gi.stop_keys():
            return bail("Teaching cancelled - nothing saved.")
        pids = {p.pid for p in gi.game_procs(names, t0 - 5)}
        hwnd = gi.main_window(pids) if pids else None
        if hwnd:
            break
        time.sleep(0.5)
    if not hwnd:
        return bail("%s's window didn't appear within 5 minutes - nothing saved." % game["name"])
    t_win = time.time()
    goal = "the benchmark has started" if bench else "you're in control of your character"
    base = ("Now use the PC's keyboard and mouse (not a controller) to get %s from here, exactly as you normally would. "
            "Every key and click in the game is recorded with its timing. Press F9 the moment %s. Ctrl+Alt+End cancels."
            % ("to the benchmark and start it" if bench else "into the game (e.g. Continue on the title screen)", goal))
    prompt(base)
    ctx.status(phase="recording")
    ctx.log("Recording from when the window appeared.")
    steps, pids, stop_key, err = _record_input_steps(ctx, game, names, t0, pids, t_win, goal, prompt)
    if err:
        return bail(err)
    t_f9 = time.time()
    try:
        import psutil
        fg = gi.foreground_pid()
        if fg and fg in pids:
            nm = psutil.Process(fg).name()
            if nm and nm.lower() not in [n.lower() for n in names]:
                names = [nm] + names
    except Exception:
        pass
    if not steps:
        return bail("No key presses or clicks in the game were recorded - nothing saved. Use the PC's keyboard/mouse while %s is in front." % game["name"])
    game = sd.get_game(game["id"])
    game["exe_names"] = names
    rep_steps = None
    if bench:
        prompt("Got it: %d steps. Let the benchmark run - press F10 when it finishes and its results show (Ctrl+Alt+End cancels)." % len(steps))
        ctx.status(phase="timing the benchmark")
        gi.clear_key_states([gi.VK_F10])
        while not gi.pressed(gi.VK_F10):
            if ctx.stop_requested() or gi.stop_keys():
                return bail("Teaching cancelled - nothing saved.")
            if not gi.game_procs(names, t0 - 5):
                return bail("%s closed before F10 - nothing saved." % game["name"])
            time.sleep(0.05)
        t_rel = time.time()
        while gi.pressed(gi.VK_F10) and time.time() - t_rel < 2.0:
            time.sleep(0.03)
        game["bench_s"] = round(time.time() - t_f9)
        ctx.log("Benchmark took about %d s." % game["bench_s"])
        ctx.status(phase="recording repeat")
        prompt("Benchmark took %d s. Optional: stay in %s, click back to the menu and start the benchmark again, then press F9 as soon as it starts (so tests loop without closing the game). Or press F10 to skip." % (game["bench_s"], game["name"]))
        rep_raw, pids, rep_key, rep_err = _record_input_steps(
            ctx, game, names, t0, pids, time.time(),
            "the 2nd benchmark has started (or press F10 to skip)", prompt, allow_skip_f10=True)
        if rep_err:
            return bail(rep_err)
        if rep_key == "f9" and rep_raw:
            rep_steps = rep_raw
            ctx.log("Saved %d in-game loop steps." % len(rep_steps))
    game["steps"] = steps
    if rep_steps:
        game["repeat_steps"] = rep_steps
    else:
        game.pop("repeat_steps", None)
    game["taught"] = time.strftime("%Y-%m-%d %H:%M")
    sd.put_game(game)
    ctx.log("Saved %d steps for %s." % (len(steps), game["name"]))
    verdict = "Taught %s: %d steps%s%s." % (
        game["name"], len(steps),
        (", benchmark about %d s" % game["bench_s"]) if bench else "",
        (", loops in-game (%d steps)" % len(rep_steps)) if rep_steps else "")
    if not bench:
        prompt("Saved. Now a 20-second roam so you can check it walks and turns the camera - hands off the keyboard and mouse.")
        ctx.status(phase="trying roam")
        w = _try_roam(cfg, ctx, game, names, t0, 20)
        if w.get("ingame_w"):
            game = sd.get_game(game["id"])
            game["ingame_w"] = w["ingame_w"]
            sd.put_game(game)
        verdict += w.get("note", "")
    try:
        close_game(game, t0, ctx.log)
    except Exception as e:
        ctx.log("!! %s" % e)
    gi.keep_awake(False)
    ctx.status(state="finished", phase=None, prompt=None, verdict=verdict)


def _try_roam(cfg, ctx, game, names, t0, secs):
    """A short roam, recording the GPU power while in the game (used later to check a test really got in)."""
    hw = telemetry.find_active_log(wait_s=1.0)
    dog = StabDog(telemetry.HwLog(hw), cfg["limits"], whea=False) if hw else None
    if dog:
        dog.start()
    else:
        dog = type("NoDog", (), {"tripped": None, "last": {}})()
    mon = Monitor(ctx, dog, game["name"], names, t0, dict(DEFAULTS))
    samples = []
    stop_s = threading.Event()

    def sampler():
        while not stop_s.wait(0.5):
            samples.append((dog.last or {}).get("gpu_power"))
    threading.Thread(target=sampler, daemon=True).start()
    out = {}
    try:
        mon.scan()
        roam(mon, game, time.time() + secs, ctx.log)
        out["note"] = " Roam check done - if it turned too fast or slow, change the camera speed in its settings."
    except (Fail, Stop, RuntimeError) as e:
        out["note"] = " (Roam check stopped: %s)" % e
    finally:
        stop_s.set()
        if hasattr(dog, "stop"):
            dog.stop()
    out["ingame_w"] = _ingame_power(samples[2:])
    if out["ingame_w"]:
        ctx.log("In-game GPU power about %d W." % out["ingame_w"])
    return out


def dry_run(cfg, job, ctx):
    """Start the game and do what a test turn does (taught presses, then 30 s of roaming or the benchmark starting),
    without recording a test - to check the taught steps still work."""
    game = sd.get_game(str(job.get("game") or ""))
    if not sd.ready(game):
        raise ValueError("%s isn't ready - teach it first." % game["name"])
    check_display()
    gi.keep_awake(True)
    ctx.status(state="running", kind="dryrun", title="Dry run: %s" % game["name"], phase="launching", prompt=None, game=game["id"])
    hw = telemetry.find_active_log(wait_s=1.0)
    dog = StabDog(telemetry.HwLog(hw), cfg["limits"], whea=False) if hw else type("NoDog", (), {"tripped": None, "last": {}})()
    if hasattr(dog, "start"):
        dog.start()
    t0 = launch(game, ctx.log)
    verdict = None
    try:
        mon = Monitor(ctx, dog, game["name"], game["exe_names"], t0, dict(DEFAULTS))
        mon.wait_window(DEFAULTS["window_timeout_s"])
        ctx.status(phase="taught steps")
        if game["type"] != "cmd_bench":
            replay(mon, game, ctx.log)
        if game["type"] == "roam":
            mon.sleep(DEFAULTS["settle_s"])
            ctx.status(phase="roaming")
            if hasattr(dog, "stop"):
                dog.stop()
            w = _try_roam(cfg, ctx, game, mon.names, t0, 30)
            if w.get("ingame_w"):
                g = sd.get_game(game["id"])
                g["ingame_w"] = w["ingame_w"]
                sd.put_game(g)
            verdict = "Dry run done: %s loaded and roamed%s." % (game["name"], (" (GPU about %d W)" % w["ingame_w"]) if w.get("ingame_w") else "")
        else:
            ctx.status(phase="benchmark")
            mon.sleep(25)
            verdict = "Dry run done: %s got to its benchmark and ran 25 s of it." % game["name"]
    except (Fail, Stop, RuntimeError) as e:
        verdict = "Dry run stopped: %s" % e
    finally:
        gi.keep_awake(False)
        if hasattr(dog, "stop"):
            dog.stop()
        try:
            close_game(game, t0, ctx.log)
        except Exception as e:
            ctx.log("!! %s" % e)
    ctx.log(verdict)
    ctx.status(state="finished", phase=None, prompt=None, verdict=verdict)


def apply_found(cfg, job, ctx):
    """Save a find-my-limit result permanently: the curve into Profile<base>, VRAM into it, or XBAR into mVolt+."""
    d = sd.detail(job.get("id"))
    t = d["test"]
    s = t.get("search") or {}
    found = s.get("found")
    if not found:
        raise ValueError("That test didn't find a stable setting")
    folder = os.path.join(sd.ROOT, sd.safe_id(t["id"]))
    ctx.status(state="running", kind="stab_apply", title="Applying " + found["label"], phase="applying", prompt=None)
    what = s.get("what")
    base = t.get("ab_base")                        # what the test started from: a slot number or "stock"
    if what in ("core", "vram") and base not in (1, 2, 3, 4, 5, "stock"):
        raise ValueError("This test is from before the safety changes; run it again to apply a result")
    target = job.get("target_slot")
    if what in ("core", "vram") and not target:
        raise ValueError("Pick which Afterburner profile slot to save it in")
    # the value saved: by default one curve step below the core limit found (the user can type their own)
    value = job.get("value")
    value = absafe.suggested(found["value"], what) if value in (None, "") else float(value)
    try:
        now = absafe.snapshot()
        back = now["slot"] or ("stock" if now["stock"] else None)
    except Exception:
        back = None
    ab_bak = None
    mv_bak = None
    try:
        if what in ("core", "vram"):
            if not ab.close():
                raise RuntimeError("Afterburner would not close")
            _, ab_bak = ab.backup(folder, "before-apply")
            if what == "core":
                absafe.save_result(target, base, curve_delta=value, from_mv=s.get("from_mv", 0),
                                   overwrite=bool(job.get("overwrite")), log=ctx.log)
            else:
                absafe.save_result(target, base, mem_mhz=value, overwrite=bool(job.get("overwrite")), log=ctx.log)
        else:
            mv_bak = os.path.join(folder, "mvolt-before-apply.json")
            shutil.copy2(mvolt.profile_file(), mv_bak)
            mvolt.apply("xbar", value, log=ctx.log)
            if ab.close():
                ab.start(back if back else None)
    except Exception:
        if mv_bak and os.path.exists(mv_bak):
            try:
                mvolt.restore(mv_bak, log=ctx.log)
            except Exception:
                pass
        if ab_bak and os.path.exists(ab_bak):
            try:
                ab.close()
                shutil.copy2(ab_bak, ab.cfg_path())
                ab.start(back if isinstance(back, int) else None)
            except Exception:
                pass
        raise
    label = ("%+d MHz" % value) if what in ("core", "vram", "xbar") else found["label"]
    s["applied"] = {"label": label, "found": found["label"], "slot": target, "when": time.strftime("%Y-%m-%d %H:%M")}
    sd._atomic(os.path.join(folder, "test.json"), t)
    where = "mVolt+'s startup profile" if what == "xbar" else "Afterburner Profile %s" % target
    ctx.log("Applied %s to %s." % (label, where))
    ctx.status(state="finished", phase=None, verdict="Saved %s to %s (backup kept in the test's folder)." % (label, where),
               finished=time.time())
