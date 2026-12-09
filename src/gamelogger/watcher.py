"""The background loop: spot a game starting, record it, wrap it up when it closes."""
import fnmatch
import logging
import os
import queue
import re
import threading
import time
import types

from . import (abprofile, abswitch, art, backups, clocksweep, context, control, detect, display, fpscap, gamesettings, guard, hdr,
               hogs, hotkeys, hwinfo, kernel, live, milestones, modwatch, overlay, parse_hwinfo, paths, presentmon, processor,
               screenshots, scskiller, store, trash, winapi)

log = logging.getLogger("gamelogger.watcher")

CRASH_REPORTERS = ["crashreportclient*", "*crashreporter*", "*crash_reporter*", "*crashpad_handler*",
                   "*bugsplat*", "*sentry*", "*crashsender*", "*errorreporter*"]
NOT_CRASH = ["unitycrashhandler*"]     # Unity's watchdog runs alongside every Unity game
WATCHDOGS, WATCHDOG_GRACE_S = processor.WATCHDOGS, processor.WATCHDOG_GRACE_S


def slug(s):
    return re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-")[:40] or "game"


class Session:
    def __init__(self, gm, cfg, profile, start_ts):
        self.game = gm.game
        self.id = time.strftime("%Y%m%d-%H%M%S", time.localtime(start_ts)) + "-" + slug(self.game.name)
        self.folder = str(paths.SESSIONS / self.id)
        os.makedirs(self.folder, exist_ok=True)
        main = detect.main_process(gm.procs)
        self.meta = {
            "id": self.id, "game_key": self.game.key, "game_name": self.game.name, "source": self.game.source,
            "root": self.game.root, "exe": main.name, "exe_path": main.exe,
            "exe_names": sorted({p.name for p in gm.procs}), "pids": sorted({p.pid for p in gm.procs}),
            "start_ts": start_ts, "end_ts": None, "last_seen": time.time(), "profile": profile,
            "status": "recording", "context": {}, "segments": [],
        }
        self.capture = None
        self.monitor = None
        self.kernel = None            # driver time sampler (kernel.py)
        self.hdr = None               # real Windows HDR brightness sampler (hdr.py)
        self.absent_since = None
        self.bg_since = None          # when the game stopped being the active window (alt-tab)
        self.hogs_before = None       # every process's CPU time when the session started
        self.display_tries = 0
        self.last_save = 0
        self.last_seen = time.time()
        self.lock = threading.Lock()
        self.cfg = cfg
        self.ab_checked = 0.0

    def check_afterburner(self, force=False):
        """Tag the session with the MSI Afterburner profile that's applied (abprofile), re-checked every 30 s.
        A switch mid-game is logged; the session takes the profile that ran longest."""
        now = time.time()
        if not self.cfg.get("detect_afterburner_profile", True):
            return
        if not force and now - self.ab_checked < self.cfg.get("afterburner_check_s", 30):
            return
        self.ab_checked = now
        try:
            d = abprofile.detect()
        except Exception:
            log.exception("Afterburner profile check failed")
            return
        if not d.get("running"):
            return
        ab = self.meta.setdefault("afterburner", {"log": []})
        rel = round(max(0.0, now - self.meta["start_ts"]), 1)
        slot = d.get("slot")
        if not ab["log"] or ab["log"][-1][1] != slot:
            ab["log"].append([rel if ab["log"] else 0.0, slot])
            log.info("Afterburner: %s", f"Profile {slot}" if slot else "settings not saved in any profile slot")
        best = abprofile.majority(ab["log"], rel)
        if best:
            nm = abprofile.ensure_profile(store, best)
            if nm != self.meta["profile"] or self.meta.get("profile_source") != "afterburner":
                self.meta.update(profile=nm, profile_source="afterburner")
                store.set_setting("active_profile", nm)

    def save(self):
        with self.lock:
            processor.save_meta(self.folder, self.meta)
        self.last_save = time.time()

    def update(self, gm):
        self.last_seen = time.time()
        self.meta["last_seen"] = self.last_seen
        self.check_afterburner()
        names = set(self.meta["exe_names"]) | {p.name for p in gm.procs}
        pids = set(self.meta["pids"]) | {p.pid for p in gm.procs}
        main = detect.main_process(gm.procs)
        self.meta.update(exe_names=sorted(names), pids=sorted(pids), exe=main.name, exe_path=main.exe)
        if time.time() - self.last_save > 30:
            self.save()

    def open_segment(self):
        segs = self.meta["segments"]
        return segs[-1] if segs and not segs[-1].get("end") else None


class Watcher:
    def __init__(self, cfg, notify=None):
        self.cfg = cfg
        self.notify = notify or (lambda title, msg: None)
        self.status = {"state": "starting", "phase": "Starting up", "admin": winapi.is_admin(),
                       "started_at": time.time(), "pid": os.getpid()}
        self.detector = detect.Detector(cfg)
        self.hw = hwinfo.HWiNFO(cfg, self.status)
        self.pm_exe = presentmon.find_exe(cfg) if cfg.get("use_presentmon", True) else None
        self.session = None
        self.pending = None
        self.paused = False
        self.queue = queue.Queue()
        self.processing_now = False
        self.stop_event = threading.Event()
        self.off_requested = False
        self.last_maint = 0
        self.last_purge = 0
        self.hotkey = None
        self.shot_hotkey = None
        self.compare_hotkey = None
        self.overlay_hotkey = None
        self.overlay_mode_hotkey = None
        self.overlay = None
        self.on_exit = []          # callbacks run when the watcher finishes (tray, web server)
        self.status["games_known"] = len(self.detector.libraries)
        if cfg.get("use_presentmon", True) and not self.pm_exe:
            self.status["presentmon_error"] = "PresentMon isn't in the tools folder. Run Hamiltons GameLogger Setup again to put it back."

    # ------------------------------------------------------------------ lifecycle
    def start(self):
        threading.Thread(target=self._worker, name="processor", daemon=True).start()
        t = threading.Thread(target=self.run, name="watcher", daemon=True)
        t.start()
        return t

    def run(self):
        store.init()
        if self.pm_exe:
            winapi.run_quiet([self.pm_exe, "--session_name", presentmon.SESSION_NAME, "--terminate_existing_session"])
            winapi.run_quiet([self.pm_exe, "--session_name", "GLStability", "--terminate_existing_session"])
        self.recover_orphans()
        threading.Thread(target=modwatch.auto_enable, name="modwatch-first-run", daemon=True).start()
        self.start_hotkey()
        try:
            pend = screenshots.get_pending_compare()
            if pend:
                self.status["compare_pending"] = {
                    "shot_id": pend["shot_id"], "game": pend["game_name"], "ts": pend["ts"],
                }
        except Exception:
            pass
        threading.Thread(target=self._reprocess_outdated, name="reprocess", daemon=True).start()
        self.status.update(state="idle", phase="Starting HWiNFO")
        try:
            self.hw.ensure_logging()
            want = int(self.cfg.get("hwinfo_poll_ms", 0) or 0)
            if want and self.hw.read_poll_ms() != want:      # HWiNFO was already open with another polling period
                self.hw_poll_pending = True
        except Exception:
            log.exception("HWiNFO start failed")
        self.guard = guard.ConnectorGuard(self)        # pin current and WireView temperature alerts
        self.guard.start()
        try:
            self.overlay = overlay.OverlayManager(self)
            self.overlay.start()
        except Exception:
            log.exception("overlay manager failed to start")
        self.status["phase"] = "Ready"
        self.last_maint = time.time()
        while not self.stop_event.is_set():
            try:
                self.tick()
            except Exception:
                log.exception("watcher tick failed")
            self.stop_event.wait(self._poll_s())
        self._shutdown()

    def _poll_s(self):
        """Seconds between checks for games (a hand-edited 0 or text in config.json would spin or stop the loop)."""
        try:
            return max(1.0, float(self.cfg.get("poll_interval_s", 3) or 3))
        except (TypeError, ValueError):
            return 3.0

    def _shutdown(self):
        off = self.off_requested
        self.status.update(state="stopping", phase="Saving your session" if self.session else "Closing")
        if self.session:
            self.end_session()
        t0 = time.time()
        while (not self.queue.empty() or self.processing_now) and time.time() - t0 < 120:
            self.status["phase"] = "Analysing the last session"
            time.sleep(0.5)
        if self.hotkey:
            self.hotkey.stop()
        if self.shot_hotkey:
            self.shot_hotkey.stop()
        if self.compare_hotkey:
            self.compare_hotkey.stop()
        if self.overlay_hotkey:
            self.overlay_hotkey.stop()
        if self.overlay_mode_hotkey:
            self.overlay_mode_hotkey.stop()
        if getattr(self, "overlay", None):
            self.overlay.stop()
        if getattr(self, "guard", None):
            self.guard.stop()
        try:
            self.status["phase"] = "Stopping HWiNFO logging"
            self.hw.stop()
            if off and self.cfg.get("close_hwinfo_when_off", True):
                self.status["phase"] = "Closing HWiNFO"
                self.hw.close()
        except Exception:
            log.exception("HWiNFO shutdown failed")
        if self.pm_exe:
            winapi.run_quiet([self.pm_exe, "--session_name", presentmon.SESSION_NAME, "--terminate_existing_session"])
            winapi.run_quiet([self.pm_exe, "--session_name", "GLStability", "--terminate_existing_session"])
        if off:
            control.cleanup_idle_logs()
            control.set_enabled(False, reason="turned off")
        self.status.update(state="off" if off else "stopped", phase="Done")
        for cb in self.on_exit:
            try:
                cb()
            except Exception:
                log.exception("exit callback failed")

    def shutdown(self):
        self.stop_event.set()

    def turn_off(self):
        """Full off for this session: save the session, close HWiNFO + PresentMon, exit (still starts at next sign-in)."""
        log.info("turning GameLogger off")
        self.status.update(state="stopping", phase="Saving your session" if self.session else "Closing GameLogger")
        self.off_requested = True
        self.stop_event.set()

    def start_hotkey(self):
        if self.hotkey:
            self.hotkey.stop()
            self.hotkey = None
        combo = self.cfg.get("benchmark_hotkey")
        if not combo:
            self.status.pop("hotkey_error", None)
        else:
            self.hotkey = hotkeys.HotkeyListener(combo, self.toggle_segment)
            self.hotkey.start()
            self.hotkey.ready.wait(3)
            if self.hotkey.ok is False:
                self.status["hotkey_error"] = self.hotkey.error
            else:
                self.status.pop("hotkey_error", None)
        self.start_shot_hotkey()
        self.start_compare_hotkey()
        self.start_overlay_hotkeys()

    def start_shot_hotkey(self):
        if self.shot_hotkey:
            self.shot_hotkey.stop()
            self.shot_hotkey = None
        combo = self.cfg.get("screenshot_hotkey")
        if not combo:
            self.status.pop("shot_hotkey_error", None)
            return
        self.shot_hotkey = hotkeys.HotkeyListener(combo, self._on_shot_hotkey)
        self.shot_hotkey.start()
        self.shot_hotkey.ready.wait(3)
        if self.shot_hotkey.ok is False:
            self.status["shot_hotkey_error"] = self.shot_hotkey.error
        else:
            self.status.pop("shot_hotkey_error", None)

    def start_compare_hotkey(self):
        if self.compare_hotkey:
            self.compare_hotkey.stop()
            self.compare_hotkey = None
        combo = self.cfg.get("compare_hotkey")
        if not combo:
            self.status.pop("compare_hotkey_error", None)
            return
        self.compare_hotkey = hotkeys.HotkeyListener(combo, self._on_compare_hotkey)
        self.compare_hotkey.start()
        self.compare_hotkey.ready.wait(3)
        if self.compare_hotkey.ok is False:
            self.status["compare_hotkey_error"] = self.compare_hotkey.error
        else:
            self.status.pop("compare_hotkey_error", None)

    def start_overlay_hotkeys(self):
        for attr, err_key, cfg_key, cb in (
            ("overlay_hotkey", "overlay_hotkey_error", "overlay_hotkey", self._on_overlay_toggle),
            ("overlay_mode_hotkey", "overlay_mode_hotkey_error", "overlay_mode_hotkey", self._on_overlay_cycle),
        ):
            cur = getattr(self, attr, None)
            if cur:
                cur.stop()
                setattr(self, attr, None)
            combo = self.cfg.get(cfg_key)
            if not combo:
                self.status.pop(err_key, None)
                continue
            hl = hotkeys.HotkeyListener(combo, cb)
            hl.start()
            hl.ready.wait(3)
            setattr(self, attr, hl)
            if hl.ok is False:
                self.status[err_key] = hl.error
            else:
                self.status.pop(err_key, None)

    def _on_overlay_toggle(self):
        if getattr(self, "overlay", None):
            self.overlay.toggle_visible()

    def _on_overlay_cycle(self):
        if getattr(self, "overlay", None):
            self.overlay.cycle_mode()

    def _on_shot_hotkey(self):
        threading.Thread(target=self.take_screenshot, kwargs={"delay_s": 0.0, "source": "hotkey"},
                         name="screenshot", daemon=True).start()

    def _on_compare_hotkey(self):
        threading.Thread(target=self.take_comparison_shot, kwargs={"delay_s": 0.0, "source": "hotkey"},
                         name="compare-shot", daemon=True).start()

    def take_screenshot(self, delay_s=0.0, source="api"):
        r = screenshots.capture(self, self.cfg, delay_s=delay_s, source=source)
        if r.get("ok") and r.get("shot"):
            sh = r["shot"]
            self.status["last_screenshot"] = {
                "id": sh["id"], "game": sh["game_name"], "hdr": bool(sh.get("hdr")), "ts": sh["ts"],
            }
        return r

    def take_comparison_shot(self, delay_s=0.0, source="api"):
        r = screenshots.capture_compare(self, self.cfg, delay_s=delay_s, source=source)
        if r.get("ok"):
            if r.get("stage") == "before" and r.get("pending"):
                p = r["pending"]
                self.status["compare_pending"] = {
                    "shot_id": p["shot_id"], "game": p["game_name"], "ts": p["ts"],
                }
            elif r.get("stage") == "paired" and r.get("comparison"):
                c = r["comparison"]
                self.status.pop("compare_pending", None)
                self.status["last_comparison"] = {
                    "id": c["id"], "game": c["game_name"], "hdr": bool(c.get("hdr")), "ts": c["ts"],
                }
        return r

    def cancel_comparison_pending(self, delete_shot_file=True):
        r = screenshots.cancel_pending_compare(delete_shot_file=delete_shot_file)
        self.status.pop("compare_pending", None)
        return r

    def reload_config(self, changed):
        """Called after settings change in the dashboard."""
        if {"extra_game_dirs", "include_exes", "exclude_exe_patterns", "exclude_game_names"} & set(changed):
            self.detector = detect.Detector(self.cfg)
            self.status["games_known"] = len(self.detector.libraries)
        if "benchmark_hotkey" in changed:
            self.start_hotkey()
        else:
            if "screenshot_hotkey" in changed:
                self.start_shot_hotkey()
            if "compare_hotkey" in changed:
                self.start_compare_hotkey()
            if "overlay_hotkey" in changed or "overlay_mode_hotkey" in changed:
                self.start_overlay_hotkeys()
        if any(k.startswith("overlay_") for k in changed) and getattr(self, "overlay", None):
            if "overlay_enabled" in changed:
                self.overlay.hidden_by_user = not bool(self.cfg.get("overlay_enabled", False))
            if "overlay_always_show" in changed and self.cfg.get("overlay_always_show", False):
                self.overlay.hidden_by_user = False
            self.overlay._force_redraw.set()
        if "hwinfo_poll_ms" in changed:
            self.hw_poll_pending = True             # applied at the next moment no game is running (restarts HWiNFO)
        if "presentmon_path" in changed or "use_presentmon" in changed:
            self.pm_exe = presentmon.find_exe(self.cfg) if self.cfg.get("use_presentmon", True) else None

    # ------------------------------------------------------------------ main loop
    def tick(self):
        try:
            clocksweep.pump(self.notify, self.status)   # stability test alerts -> Windows notifications + phone
        except Exception:
            log.exception("clock sweep notification pump failed")
        procs = detect.snapshot_processes()
        now = time.time()
        if self.session is None:
            if self.paused:
                self.status["state"] = "paused"
                return
            if clocksweep.running():
                self.pending = None
                self.status.update(state="sweep", phase=clocksweep.running_label(), game=None)
                return
            matches = self.detector.match(procs)
            if not matches:
                self.pending = None
                if self.status.get("state") == "sweep":
                    self.status["phase"] = "Ready"
                self.status.update(state="idle", game=None)
                if getattr(self, "hw_poll_pending", False):
                    self.hw_poll_pending = False
                    self.status["phase"] = "Restarting HWiNFO with the new polling period"
                    try:
                        self.status["hwinfo_poll"] = self.hw.apply_poll(self.cfg.get("hwinfo_poll_ms", 0))
                    except Exception:
                        log.exception("changing HWiNFO's polling period failed")
                    self.status["phase"] = "Ready"
                if now - self.last_maint > 60:
                    self.maintenance()
                return
            key, gm = max(matches.items(), key=lambda kv: detect.main_process(kv[1].procs).rss)
            if self.pending is None or self.pending[0] != key:
                self.pending = (key, now)
                self.status.update(state="pending", game=gm.game.name)
            elif now - self.pending[1] >= self.cfg.get("start_debounce_s", 8):
                self.start_session(gm)
            return

        s = self.session
        gm = self.detector.match(procs, rescan=False).get(s.game.key)    # no library rescans while you play
        if gm:
            s.absent_since = None
            s.update(gm)
            self.status["profile"] = s.meta["profile"]
            self._check_crash_reporters(s, procs)
            self._track_foreground(s, now)
            if not s.meta.get("display") and s.display_tries < 3 and now - s.meta["start_ts"] > 20 + 20 * s.display_tries:
                s.display_tries += 1                      # monitor and refresh rate: a few cheap calls, once
                s.meta["display"] = display.for_pids(s.meta["pids"])
            cap = s.capture
            if cap and not s.meta.get("pm_checked") and now - (cap.started_at or now) > 120:
                s.meta["pm_checked"] = True
                if cap.silent():         # safety net: live output never arrived, so record to a file instead
                    threading.Thread(target=self._presentmon_to_file, args=(s,), daemon=True).start()
        else:
            if s.absent_since is None:
                s.absent_since = now
            elif now - s.absent_since >= self.cfg.get("end_grace_s", 12):
                self.end_session()

    def _track_foreground(self, s, now):
        """Alt-tab and overlays: stretches where the game wasn't the active window are left out of its numbers."""
        fg = winapi.foreground_pid()
        if fg is None:
            return
        away = fg not in set(s.meta["pids"])
        if away and s.bg_since is None:
            s.bg_since = now
        elif not away and s.bg_since is not None:
            self._close_background(s, now)

    def _close_background(self, s, now):
        a, b = s.bg_since - s.meta["start_ts"], now - s.meta["start_ts"]
        s.bg_since = None
        if b - a >= 4:
            s.meta.setdefault("background", []).append([round(a, 1), round(b, 1)])

    def maintenance(self):
        """Only runs while no game is open, so pressing the HWiNFO hotkey can't land in a game."""
        self.last_maint = time.time()
        try:
            if self.hw.ensure_logging():
                if time.time() - self.hw.last_rotate > self.cfg.get("hwinfo_rotate_idle_minutes", 60) * 60:
                    old = self.hw.rotate()
                    if old:
                        self.hw.discard(old)
                for f in self.hw.list_logs():
                    if (os.path.dirname(os.path.abspath(f)) == os.path.abspath(str(paths.HWINFO_LIVE))
                            and f != self.hw.current_log and time.time() - os.path.getmtime(f) > 86400):
                        self.hw.discard(f)
        except Exception:
            log.exception("HWiNFO maintenance failed")
        try:                        # watched mod folders: spots a game update that broke mods before you launch it
            modwatch.idle_check(self)
        except Exception:
            log.exception("mod watch idle check failed")
        try:                        # one lightweight daily backup (config, DB, Afterburner, game settings)
            backups.maybe_daily_snapshot(self.cfg)
        except Exception:
            log.exception("daily backup check failed")
        try:                        # Curve history: keeps every version of your Afterburner profile slots (read-only)
            from . import abhistory
            abhistory.start_watch()
        except Exception:
            log.exception("profile history watch failed to start")
        if time.time() - self.last_purge > 86400:
            self.last_purge = time.time()
            try:
                n = processor.purge_old_raw(self.cfg)
                if n:
                    log.info("removed raw logs of %d old sessions (retention %s days)", n, self.cfg.get("raw_retention_days"))
                trash.purge_expired()
            except Exception:
                log.exception("retention cleanup failed")

    # ------------------------------------------------------------------ sessions
    def start_session(self, gm):
        start_ts = max(min(p.create_time for p in gm.procs), self.status["started_at"])
        profile = store.get_setting("active_profile", "Default")
        s = Session(gm, self.cfg, profile, start_ts)
        s.check_afterburner(force=True)          # the Afterburner profile applied right now, if it matches a slot
        profile = s.meta["profile"]
        self.session = s
        self.pending = None
        log.info("session start: %s (%s) profile=%s", s.game.name, s.meta["exe"], profile)
        self.status.update(state="recording", game=s.game.name, game_key=s.game.key, since=start_ts,
                           session_id=s.id, profile=profile, segment=None)
        try:                                     # your per-game Afterburner profile, if you turned it on for this game
            abswitch.on_game_start(self, s)
        except Exception:
            log.exception("per-game Afterburner switch failed")
        try:                                     # per-game RTSS FPS cap, if you turned it on for this game
            fpscap.on_game_start(self, s)
        except Exception:
            log.exception("per-game FPS cap failed")
        try:                                     # mod files and SCSKiller: read-only checks, in the background
            modwatch.on_game_start(self, s)
        except Exception:
            log.exception("mod watch check failed")
        try:
            scskiller.on_game_start(self, s)
        except Exception:
            log.exception("SCSKiller status check failed")
        try:
            store.upsert_game(s.game.key, s.game.name, s.game.source, s.game.appid)
        except Exception:
            log.exception("game record failed")
        art.ensure(s.game.key, s.game.name, s.game.source, s.game.appid, self.cfg)

        if self.pm_exe:
            names = detect.candidate_exes(s.game.root, self.detector) if s.game.root else None
            if names is not None:
                names = sorted(set(names) | set(s.meta["exe_names"]))
            s.meta["pm_targets"] = names or "all"
            cap = presentmon.Capture(self.pm_exe, os.path.join(s.folder, "presentmon.csv"), names)
            if cap.start():
                s.capture = cap
                s.meta["pm_started_at"] = cap.started_at
                s.meta["pm_mode"] = cap.mode
                self.status.pop("presentmon_error", None)
            else:
                s.meta["presentmon_error"] = cap.error
                self.status["presentmon_error"] = cap.error

        # HWiNFO should already be logging; only press the hotkey now if it isn't (the game is just launching)
        try:
            ok = self.hw.ensure_logging(allow_hotkey=True)
            s.meta["hwinfo_log_at_start"] = self.hw.current_log
            if not ok:
                s.meta["hwinfo_error"] = self.status.get("hwinfo_error", "HWiNFO not logging")
        except Exception as e:
            s.meta["hwinfo_error"] = f"HWiNFO error: {e}"
        try:
            s.meta["context"] = dict(context.quick(s.meta.get("exe_path")), **(s.meta.get("context") or {}))
        except Exception:
            log.exception("context snapshot failed")
        s.save()
        s.monitor = live.LiveMonitor(s, lambda: self.hw.current_log, self.cfg)
        s.monitor.start()

        if self.cfg.get("dpc_sampling", True):    # driver time per core, four times a second (tiny)
            try:
                s.kernel = kernel.Sampler(os.path.join(s.folder, "kernel.csv"), start_ts)
                s.kernel.start()
            except Exception:
                log.exception("driver time sampler failed to start")

        if self.cfg.get("hdr_sampling", False):   # real Windows HDR brightness, once every 5 seconds (off by default)
            try:
                s.hdr = hdr.Sampler(os.path.join(s.folder, "hdr.csv"), start_ts, s)
                s.hdr.start()
            except Exception:
                log.exception("HDR sampler failed to start")

        def cpu_before():               # one look at every process's CPU time while the game is still loading
            try:
                s.hogs_before = hogs.snapshot()
            except Exception:
                log.exception("process snapshot failed")
            try:                        # the game's settings files as they were at launch (already found, no search)
                gamesettings.snapshot_start(s.folder, s.game.key)
            except Exception:
                log.exception("start-of-session settings snapshot failed")
        threading.Thread(target=cpu_before, daemon=True).start()

    def _presentmon_to_file(self, s):
        log.warning("PresentMon sent no frames for 2 minutes in live mode - restarting it with file output")
        old = s.capture
        try:
            old.stop()
            cap = presentmon.Capture(old.exe, old.out_csv, old.names)
            ok = cap.start(pipe=False)
            if self.session is not s:          # the game closed meanwhile
                cap.stop()
            elif ok:
                s.capture = cap
                s.meta.update(pm_started_at=cap.started_at, pm_mode="file")
            else:
                s.capture = None
                s.meta["presentmon_error"] = cap.error
        except Exception:
            log.exception("PresentMon restart failed")

    def toggle_segment(self, action="toggle", name=None):
        s = self.session
        if not s:
            if self.cfg.get("benchmark_beeps", True):
                hotkeys.beep("none")
            return {"ok": False, "error": "No game is being recorded"}
        now = time.time()
        with s.lock:
            seg = s.open_segment()
            if seg and action in ("toggle", "stop"):
                seg["end"] = now
                result = {"ok": True, "state": "stopped", "segment": seg}
            elif not seg and action in ("toggle", "start"):
                seg = {"start": now, "end": None, "name": name or f"Run {len(s.meta['segments']) + 1}"}
                s.meta["segments"].append(seg)
                result = {"ok": True, "state": "started", "segment": seg}
            else:
                return {"ok": True, "state": "unchanged"}
        s.save()
        self.status["segment"] = seg if result["state"] == "started" else None
        if self.cfg.get("benchmark_beeps", True):
            hotkeys.beep("start" if result["state"] == "started" else "stop")
        log.info("benchmark run %s: %s", result["state"], seg["name"])
        return result

    def _check_crash_reporters(self, s, procs):
        if s.meta.get("crash_reporter"):
            return
        root = detect.norm(s.game.root) + os.sep if s.game.root else None
        pids = set(s.meta["pids"])
        age = time.time() - s.meta["start_ts"]
        base = s.__dict__.setdefault("watchdog_pids", set())
        for p in procs:
            n = p.name.lower()
            if any(fnmatch.fnmatch(n, x) for x in NOT_CRASH):
                continue
            if any(fnmatch.fnmatch(n, x) for x in CRASH_REPORTERS) and root and p.exe and detect.norm(p.exe).startswith(root):
                if any(fnmatch.fnmatch(n, x) for x in WATCHDOGS) and (age < WATCHDOG_GRACE_S or p.pid in base):
                    if p.pid not in base:
                        log.info("%s runs alongside %s (a crash handler on standby, not a crash)", p.name, s.game.name)
                    base.add(p.pid)
                    continue
                s.meta["crash_reporter"] = p.name
                s.meta["crash_reporter_at"] = round(age, 1)
            elif n == "werfault.exe":
                try:
                    import psutil
                    cmd = " ".join(psutil.Process(p.pid).cmdline())
                    m = re.search(r"-p\s+(\d+)", cmd)
                    if m and int(m.group(1)) in pids:
                        s.meta["crash_reporter"] = "Windows Error Reporting"
                except Exception:
                    pass
            if s.meta.get("crash_reporter"):
                log.warning("crash reporter detected for %s: %s", s.game.name, s.meta["crash_reporter"])
                return

    def end_session(self):
        s = self.session
        self.session = None
        end_ts = s.last_seen
        with s.lock:
            seg = s.open_segment()
            if seg:
                seg["end"] = end_ts
        s.meta["end_ts"] = end_ts
        ab = s.meta.get("afterburner")
        if ab and ab.get("log"):
            best = abprofile.majority(ab["log"], max(0.0, end_ts - s.meta["start_ts"]))
            if best:
                nm = abprofile.ensure_profile(store, best)
                if nm != s.meta["profile"] or s.meta.get("profile_source") != "afterburner":
                    s.meta.update(profile=nm, profile_source="afterburner")
        if s.bg_since is not None:
            self._close_background(s, min(end_ts, time.time()))
        log.info("session end: %s (%.1f min)", s.game.name, (end_ts - s.meta["start_ts"]) / 60)
        try:                       # back to the Afterburner profile you were on before, if GameLogger switched it
            abswitch.on_game_end(self, s)
        except Exception:
            log.exception("Afterburner switch-back failed")
        try:                       # restore RTSS FPS cap if GameLogger set one
            fpscap.on_game_end(self, s)
        except Exception:
            log.exception("FPS cap restore failed")
        if s.hogs_before:               # what else used the CPU while you played
            try:
                s.meta["hogs"] = hogs.compare(s.hogs_before, hogs.snapshot(), s.meta["start_ts"], end_ts, s.meta["pids"])
            except Exception:
                log.exception("process comparison failed")
        self.status.update(state="finishing", game=s.game.name, segment=None)
        if s.monitor:
            s.monitor.stop()
        if s.kernel:
            try:
                s.kernel.stop()
            except Exception:
                log.exception("driver time sampler stop failed")
        if s.hdr:
            try:
                s.hdr.stop()
            except Exception:
                log.exception("HDR sampler stop failed")
        if s.capture:
            try:
                s.capture.stop()
            except Exception:
                log.exception("PresentMon stop failed")
        try:
            time.sleep(3)          # let HWiNFO write the last samples
            old = self.hw.rotate()
            self._slice_hwinfo(s, [old, s.meta.get("hwinfo_log_at_start"), self.hw.current_log])
            if old:
                self.hw.discard(old)
        except Exception:
            log.exception("HWiNFO rotate/slice failed")
        try:                       # driver, power limit, DLSS files, NV profile, RenoDX/Luma: read now the game has closed
            c = context.after_game(s.game, s.meta.get("exe_path"))
            c.update(s.meta.get("context") or {})
            s.meta["context"] = c
        except Exception:
            log.exception("context snapshot failed")
        if self.cfg.get("backup_latest_saves", True):
            threading.Thread(
                target=backups.backup_latest_save,
                args=(s.game.key, s.game.name, s.meta.get("exe_path")),
                name="save-backup", daemon=True,
            ).start()
        try:                       # the game's own graphics settings files, and the monitor's model name
            s.meta["settings_files"] = gamesettings.snapshot(s.folder, s.game.key, s.game.name, s.meta.get("exe_path"),
                                                             s.game.root)
            if s.meta.get("display"):
                s.meta["display"] = display.friendly_name(s.meta["display"])
        except Exception:
            log.exception("settings / display snapshot failed")
        s.meta["status"] = "ended"
        s.save()
        self.queue.put(s.folder)
        self.status.update(state="idle", game=None, session_id=None)

    def live(self):
        s = self.session
        if not s:
            return {"active": False, "state": self.status.get("state")}
        snap = s.monitor.snapshot() if s.monitor else {}
        seg = s.open_segment()
        snap.update(active=True, game=s.game.name, game_key=s.game.key, session_id=s.id, profile=s.meta["profile"],
                    started=s.meta["start_ts"], elapsed=time.time() - s.meta["start_ts"], art=art.urls(s.game.key),
                    segment={"name": seg["name"], "elapsed": time.time() - seg["start"]} if seg else None,
                    runs=[{"name": x["name"], "length": (x.get("end") or time.time()) - x["start"]} for x in s.meta["segments"]],
                    hwinfo_error=s.meta.get("hwinfo_error"),
                    presentmon_error=s.meta.get("presentmon_error") or (
                        "PresentMon is saving frames to a file this time, so they appear on the session page after "
                        "you quit rather than here." if s.meta.get("pm_mode") == "file" else None))
        return snap

    def _slice_hwinfo(self, s, candidates, skip=False):
        if skip:
            return
        best, best_rows = None, 0
        for i, src in enumerate(dict.fromkeys(c for c in candidates if c and os.path.exists(c))):
            dst = os.path.join(s.folder, f"hwinfo_part{i}.csv")
            try:
                n = parse_hwinfo.slice_file(src, dst, s.meta["start_ts"], s.meta["end_ts"])
            except Exception:
                log.exception("slice failed for %s", src)
                continue
            if n > best_rows:
                if best:
                    os.remove(best)
                best, best_rows = dst, n
            else:
                os.remove(dst)
        if best:
            os.replace(best, os.path.join(s.folder, "hwinfo.csv"))
        elif not s.meta.get("hwinfo_error"):
            s.meta["hwinfo_error"] = "No HWiNFO samples were found for this session"

    def recover_orphans(self):
        """Sessions left 'recording' by a crash, restart or sign-out get closed and processed."""
        if not paths.SESSIONS.exists():
            return
        for d in sorted(os.listdir(paths.SESSIONS)):
            folder = os.path.join(paths.SESSIONS, d)
            try:
                meta = processor.load_meta(folder)
            except Exception:
                continue
            try:                          # one bad folder mustn't stop the watcher from starting (it would never record)
                self._recover_one(d, folder, meta)
            except Exception:
                log.exception("recovering session folder %s failed", d)

    def _recover_one(self, d, folder, meta):
        if meta.get("status") == "recording":
            meta["interrupted"] = True
            meta["end_ts"] = meta.get("last_seen") or meta["start_ts"]
            for seg in meta.get("segments") or []:
                seg.setdefault("end", None)
                if not seg["end"]:
                    seg["end"] = meta["end_ts"]
            meta["status"] = "ended"
            processor.save_meta(folder, meta)
            fake = Session.__new__(Session)
            fake.folder, fake.meta = folder, meta
            logs = []
            for f in self.hw.list_logs():
                try:
                    if os.path.getmtime(f) >= meta["start_ts"] - 60:
                        logs.append(f)
                except OSError:           # a log removed or renamed while we look
                    pass
            self._slice_hwinfo(fake, logs)
            try:                      # the driver/DLSS snapshot normally taken when the game closes
                c = context.after_game(types.SimpleNamespace(root=meta.get("root")))
                c.update(meta.get("context") or {})
                meta["context"] = c
            except Exception:
                log.exception("context snapshot failed")
            processor.save_meta(folder, meta)
            log.info("recovered interrupted session %s", d)
            self.queue.put(folder)
        elif meta.get("status") == "ended":
            self.queue.put(folder)

    def _reprocess_outdated(self):
        """After an update, re-analyse old sessions in the background so new metrics apply to them too. One at a
        time, and only while no game is running or about to: queued all at once, the backlog kept the processor busy
        through the next game, and turning off had to wait for it."""
        if self.stop_event.wait(20):
            return
        try:
            for folder in processor.needs_reprocess():
                while not self.stop_event.is_set() and (self.session is not None or self.pending is not None
                                                         or self.processing_now or not self.queue.empty()):
                    self.stop_event.wait(5 if self.session is None else 30)
                if self.stop_event.is_set():
                    return
                self.queue.put(folder)
        except Exception:
            log.exception("background reprocess failed")

    # ------------------------------------------------------------------ processing
    def _worker(self):
        while True:
            folder = self.queue.get()
            self.processing_now = True
            self.status["processing"] = self.queue.qsize() + 1
            fresh = True
            try:
                meta = processor.load_meta(folder)
                fresh = meta.get("status") != "processed"
                before = store.all_sessions() if fresh else None
                r = processor.process(folder, self.cfg)
                if r is None and fresh and not os.path.exists(folder):
                    mins = max(0.0, ((meta.get("end_ts") or meta["start_ts"]) - meta["start_ts"]) / 60)
                    limit = self.cfg.get("min_session_minutes", 2)
                    msg = (f"Not saved: {'under a minute' if mins < 1 else f'{mins:.0f} min'} of play. "
                           f"Sessions shorter than {limit} min are skipped unless the game crashed (change it in Settings).")
                    self.status["last_skipped"] = {"id": meta["id"], "game": meta.get("game_name"), "msg": msg, "ts": time.time()}
                    if self.cfg.get("notify_on_session", True):
                        self.notify(meta.get("game_name") or "GameLogger", msg)
                if r and fresh:
                    try:                  # the session is saved by now: a notification problem mustn't mark it failed
                        self._announce(r, before)
                    except Exception:
                        log.exception("session notification failed")
            except Exception:
                log.exception("processing failed for %s", folder)
                if fresh:
                    try:
                        meta = processor.load_meta(folder)
                        meta["status"] = "failed"
                        processor.save_meta(folder, meta)
                    except Exception:
                        pass
            finally:
                self.processing_now = False
                self.status["processing"] = self.queue.qsize()

    def _announce(self, r, before):
        """'Session saved' notification and the panel's last-session line."""
        f = r["summary"].get("frames") or {}
        n0 = lambda v: f"{v:.0f}" if isinstance(v, (int, float)) else "–"        # noqa: E731
        msg = (f"{n0(f.get('avg_fps'))} fps average, 1% low {n0(f.get('p1_low_fps'))}, smoothness {n0(f.get('score') or 0)}"
               if f else "Sensor data logged (no frame data)")
        top = next((i for i in r["insights"] if i["level"] in ("critical", "serious", "warning", "record")), None)
        if top:
            msg += f"\n{top['title']}"
        new_ms = []
        try:
            new_ms = [m for m in milestones.new_for(before or [], store.all_sessions())
                      if m["session_id"] == r["meta"]["id"]]
        except Exception:
            log.exception("milestones failed")
        if new_ms:
            msg += "\nMilestone: " + "; ".join(m["title"] for m in new_ms[:2])
        self.status["last_session"] = {"id": r["meta"]["id"], "game": r["meta"]["game_name"], "msg": msg,
                                       "ts": time.time(), "milestones": [m["title"] for m in new_ms]}
        if self.cfg.get("notify_on_session", True):
            self.notify(r["meta"]["game_name"], msg)
