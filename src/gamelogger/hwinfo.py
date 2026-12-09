"""Drive the FREE version of HWiNFO64: launch it, and toggle its sensor logging with the global logging hotkey.

Strategy: HWiNFO logs continuously while GameLogger runs. Hotkeys are only pressed while no game is running
(some games swallow global hotkeys). When a game closes, the log is 'rotated' (stop + start = new file) and
the game session is cut out of the finished file by timestamp.
"""
import glob
import logging
import os
import subprocess
import time

from . import paths, winapi

log = logging.getLogger("gamelogger.hwinfo")

COMMON_PATHS = [
    r"C:\Program Files\HWiNFO64\HWiNFO64.exe",
    r"C:\Program Files (x86)\HWiNFO64\HWiNFO64.exe",
    r"C:\Program Files\HWiNFO\HWiNFO64.exe",
]


def file_size(p):
    """Size read through an open handle - directory metadata on Windows lags behind for files being written."""
    try:
        with open(p, "rb") as f:
            f.seek(0, 2)
            return f.tell()
    except OSError:
        return -1


class HWiNFO:
    def __init__(self, cfg, status=None):
        self.cfg = cfg
        self.status = status if status is not None else {}
        self.exe = None
        self.current_log = None       # CSV HWiNFO is writing right now
        self.owned_logs = set()       # logs GameLogger started (safe to delete after slicing)
        self.last_rotate = time.time()
        self.find_exe()
        self.poll_ms = self.read_poll_ms() or 2000

    # ------------------------------------------------------------------ polling period (HWiNFO64.INI)
    # HWiNFO keeps its settings in HWiNFO64.INI next to the program: [Settings] SensorInterval=<ms> is the "Polling
    # period" in its Sensor settings. It reads the file when it starts and writes it back when it closes normally, so
    # a change only sticks if it's written while HWiNFO isn't running (and HWiNFO is then started fresh).
    POLL_CHOICES = (300, 500, 750, 1000, 2000, 3000)

    def ini_path(self):
        if not self.exe:
            return None
        base = os.path.splitext(os.path.basename(self.exe))[0]          # HWiNFO64 -> HWiNFO64.INI
        return os.path.join(os.path.dirname(self.exe), base + ".INI")

    @staticmethod
    def _decode(raw):
        if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
            return raw.decode("utf-16"), "utf-16"
        if raw.startswith(b"\xef\xbb\xbf"):
            return raw[3:].decode("utf-8", errors="replace"), "utf-8-sig"
        try:
            return raw.decode("utf-8"), "utf-8"
        except UnicodeDecodeError:
            return raw.decode("cp1252", errors="replace"), "cp1252"

    def read_poll_ms(self):
        p = self.ini_path()
        if not p or not os.path.exists(p):
            return None
        try:
            with open(p, "rb") as f:
                text, _ = self._decode(f.read())
        except OSError:
            return None
        section = None
        for line in text.splitlines():
            s = line.strip()
            if s.startswith("[") and s.endswith("]"):
                section = s[1:-1].strip().lower()
            elif section == "settings" and s.lower().startswith("sensorinterval="):
                try:
                    return int(s.split("=", 1)[1].strip())
                except ValueError:
                    return None
        return None

    def write_poll_ms(self, ms):
        """Set [Settings] SensorInterval in HWiNFO64.INI, keeping everything else. HWiNFO must not be running."""
        self.write_settings({"SensorInterval": int(ms)})
        log.info("HWiNFO polling period set to %d ms", ms)

    def write_settings(self, pairs):
        """Set keys in HWiNFO64.INI's [Settings] section, keeping everything else (same file encoding, other
        sections, comments). HWiNFO must not be running: it writes the whole file back when it closes normally."""
        p = self.ini_path()
        if not p:
            raise OSError("HWiNFO64 not found")
        text, enc = "", "cp1252"
        if os.path.exists(p):
            with open(p, "rb") as f:
                text, enc = self._decode(f.read())
        want = {str(k).lower(): (str(k), v) for k, v in pairs.items()}
        out, section, saw_settings, done = [], None, False, set()

        def add_missing():
            for lk, (k, v) in want.items():
                if lk not in done:
                    out.append(f"{k}={v}")
                    done.add(lk)

        for line in text.splitlines():
            s = line.strip()
            if s.startswith("[") and s.endswith("]"):
                if section == "settings":                       # leaving [Settings]: add the keys it didn't have
                    add_missing()
                section = s[1:-1].strip().lower()
                saw_settings = saw_settings or section == "settings"
            elif section == "settings" and "=" in s:
                lk = s.split("=", 1)[0].strip().lower()
                if lk in want:
                    if lk not in done:
                        k, v = want[lk]
                        out.append(f"{k}={v}")
                        done.add(lk)
                    continue
            out.append(line)
        if section == "settings":
            add_missing()
        elif not saw_settings:
            out += ["", "[Settings]"] if out else ["[Settings]"]
            add_missing()
        data = ("\r\n".join(out) + "\r\n")
        tmp = p + ".gamelogger.tmp"
        with open(tmp, "wb") as f:
            f.write(data.encode("utf-16") if enc == "utf-16" else data.encode("utf-8-sig" if enc == "utf-8-sig" else enc, errors="replace"))
        os.replace(tmp, p)
        log.info("HWiNFO settings written to %s: %s", p, ", ".join(f"{k}={v}" for k, v in pairs.items()))

    def apply_poll(self, ms):
        """Change HWiNFO's polling period: close HWiNFO, edit its INI, start it again and resume logging.
        Only call between games. Returns a short status text."""
        ms = int(ms or 0)
        if not ms:
            return "left as HWiNFO has it"
        if not self.exe and not self.find_exe():
            self.status["hwinfo_error"] = "HWiNFO64 not found, so its polling period can't be changed"
            return "HWiNFO not found"
        if self.read_poll_ms() == ms and self.running():
            self.poll_ms = ms
            return "already set"
        was_running = self.running()
        if was_running:
            self.stop()
            time.sleep(1)
            self.close(only_ours=False)            # ended without HWiNFO saving its INI, so the edit below sticks
            for _ in range(20):
                if not self.running():
                    break
                time.sleep(0.5)
        try:
            self.write_poll_ms(ms)
        except OSError as e:
            log.error("couldn't write HWiNFO's settings: %s", e)
            self.status["hwinfo_error"] = f"Couldn't change HWiNFO's polling period ({e})"
            if was_running:
                self.ensure_logging()
            return "failed"
        self.poll_ms = ms
        self.status.pop("hwinfo_error", None)
        self.ensure_logging()
        return "applied"

    # ------------------------------------------------------------------ discovery
    def process(self):
        import psutil
        for p in psutil.process_iter(["name", "exe"]):
            if (p.info.get("name") or "").lower() in ("hwinfo64.exe", "hwinfo.exe", "hwinfo32.exe"):
                return p
        return None

    def find_exe(self):
        cand = [self.cfg.get("hwinfo_path") or ""]
        p = self.process() if winapi.IS_WINDOWS else None
        if p is not None and p.info.get("exe"):
            cand.insert(0, p.info["exe"])
        if winapi.IS_WINDOWS:
            import winreg
            for hive, key in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\HWiNFO64_is1"),
                              (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\HWiNFO64_is1")):
                try:
                    with winreg.OpenKey(hive, key) as k:
                        cand.append(os.path.join(winreg.QueryValueEx(k, "InstallLocation")[0], "HWiNFO64.exe"))
                except OSError:
                    pass
        cand += COMMON_PATHS
        for c in cand:
            if c and os.path.isfile(c):
                self.exe = c
                return c
        self.exe = None
        return None

    def log_dirs(self):
        """Hotkey-started logs go to HWiNFO's working directory - check every likely place."""
        dirs = [str(paths.HWINFO_LIVE)]
        p = self.process()
        if p is not None:
            try:
                dirs.append(p.cwd())
            except Exception:
                pass
        if self.exe:
            dirs.append(os.path.dirname(self.exe))
        dirs += list(self.cfg.get("hwinfo_extra_log_dirs", []))
        windir = os.environ.get("WINDIR", r"C:\Windows")
        dirs += [os.path.join(windir, "System32"), os.path.join(windir, "SysWOW64")]
        out, seen = [], set()
        for d in dirs:
            n = os.path.normcase(os.path.normpath(d))
            if n not in seen and os.path.isdir(d):
                seen.add(n)
                out.append(d)
        return out

    def list_logs(self):
        files = set()
        for d in self.log_dirs():
            files.update(glob.glob(os.path.join(d, "HWiNFO_LOG_*.CSV")))
            files.update(glob.glob(os.path.join(d, "HWiNFO_LOG_*.csv")))
            if os.path.normcase(d) == os.path.normcase(str(paths.HWINFO_LIVE)):
                files.update(glob.glob(os.path.join(d, "*.csv")) + glob.glob(os.path.join(d, "*.CSV")))
        return {os.path.normpath(f) for f in files}

    def growing(self, path, wait=None):
        wait = wait or self._wait_s()
        a = file_size(path)
        time.sleep(wait)
        b = file_size(path)
        return a >= 0 and b > a

    def _wait_s(self):
        # long enough to see at least one new row at the current polling period (plus HWiNFO's read time)
        return max(3.5, (self.poll_ms or 2000) / 1000.0 * 1.6 + 0.6)

    # ------------------------------------------------------------------ control
    def running(self):
        return self.process() is not None

    def sensors_window_open(self):
        p = self.process()
        if p is None:
            return False
        return any("sensor" in t.lower() for t in winapi.window_titles_for_pid(p.pid))

    def compat_flags(self):
        """Windows compatibility settings on HWiNFO64.exe (its Properties, Compatibility tab), e.g. RUNASADMIN."""
        if not winapi.IS_WINDOWS or not self.exe:
            return ""
        import winreg
        out = []
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(hive, r"Software\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\Layers") as k:
                    i = 0
                    while True:
                        name, val, _ = winreg.EnumValue(k, i)
                        i += 1
                        if os.path.normcase(name) == os.path.normcase(self.exe):
                            out.append(str(val))
            except OSError:
                pass
        return " ".join(out).strip()

    def launch(self):
        if not self.exe and not self.find_exe():
            self.status["hwinfo_error"] = "HWiNFO64 not found - install it or set hwinfo_path in config.json"
            return False
        want = int(self.cfg.get("hwinfo_poll_ms", 0) or 0)
        if want and self.read_poll_ms() != want:
            try:
                self.write_poll_ms(want)
            except OSError as e:
                log.warning("couldn't set HWiNFO's polling period to %d ms: %s", want, e)
        self.poll_ms = self.read_poll_ms() or self.poll_ms
        log.info("launching HWiNFO: %s (log dir %s, elevated=%s, polling %s ms)", self.exe, paths.HWINFO_LIVE,
                 winapi.is_elevated(), self.poll_ms)
        try:
            subprocess.Popen([self.exe], cwd=str(paths.HWINFO_LIVE))
        except OSError as e:
            # CreateProcess refuses HWiNFO when "Run this program as an administrator" is ticked in its properties
            # (error 740), even though GameLogger is already elevated. Starting it the way Explorer does works.
            log.warning("starting HWiNFO directly failed (%s; compatibility settings: %s); trying the way Explorer starts programs",
                        e, self.compat_flags() or "none")
            ok, err = winapi.shell_open(self.exe, str(paths.HWINFO_LIVE))
            if not ok:
                log.error("couldn't start HWiNFO: %s / %s", e, err)
                if winapi.is_elevated():
                    self.status["hwinfo_error"] = (f"Windows wouldn't start HWiNFO ({e}; {err}). Start HWiNFO yourself once "
                                                   "(Sensors-only) and GameLogger will use it, or save a help file in Settings to share on GitHub.")
                else:
                    self.status["hwinfo_error"] = ("Couldn't start HWiNFO: GameLogger is running without administrator rights. "
                                                   "Turn it off and on from the GameLogger window, or run Hamiltons GameLogger Setup again.")
                return False
        t0 = time.time()
        while time.time() - t0 < 60:          # sensor init can take a while on first start
            time.sleep(2)
            if self.running() and self.sensors_window_open():
                time.sleep(4)
                if self.cfg.get("hwinfo_minimise", True):
                    p = self.process()
                    if p is not None:
                        winapi.minimise_windows(p.pid, "sensor")
                return True
        if self.running():
            self.status["hwinfo_error"] = ("HWiNFO started but its Sensors window didn't open - tick 'Sensors-only' "
                                           "in HWiNFO's start-up options")
            log.warning(self.status["hwinfo_error"])
            return True
        self.status["hwinfo_error"] = "HWiNFO did not start (it may be waiting on a prompt of its own: check the taskbar)"
        log.warning(self.status["hwinfo_error"])
        return False

    def press(self):
        log.debug("pressing HWiNFO logging hotkey %s", self.cfg["hwinfo_hotkey"])
        winapi.send_hotkey(self.cfg["hwinfo_hotkey"])

    def _wait_new_log(self, before, timeout=15):
        t0 = time.time()
        while time.time() - t0 < timeout:
            time.sleep(1)
            new = self.list_logs() - before
            if new:
                return max(new, key=lambda f: os.path.getctime(f))
        return None

    def _wait_stopped(self, path, timeout=20):
        """True once the file has stopped growing."""
        t0 = time.time()
        last = file_size(path)
        quiet_since = time.time()
        while time.time() - t0 < timeout:
            time.sleep(1)
            s = file_size(path)
            if s != last:
                last, quiet_since = s, time.time()
            elif time.time() - quiet_since >= 5:
                return True
        return False

    def find_active_log(self):
        """A log HWiNFO is already writing (e.g. left running from before)."""
        cands = sorted(self.list_logs(), key=lambda f: os.path.getctime(f), reverse=True)[:5]
        sizes = {f: file_size(f) for f in cands}
        time.sleep(self._wait_s())
        for f in cands:
            if file_size(f) > sizes[f] >= 0:
                return f
        return None

    def ensure_logging(self, allow_hotkey=True):
        """Make sure HWiNFO is running and logging. Returns True when a growing log file is known."""
        if not winapi.IS_WINDOWS:
            return False
        if not self.running():
            if not self.cfg.get("hwinfo_launch_if_not_running", True):
                self.status["hwinfo_error"] = "HWiNFO is not running"
                return False
            if not self.launch():
                return False
        if self.current_log and os.path.exists(self.current_log) and self.growing(self.current_log):
            self.status.pop("hwinfo_error", None)
            return True
        active = self.find_active_log()
        if active:
            self.current_log = active
            self.status.pop("hwinfo_error", None)
            log.info("HWiNFO already logging to %s", active)
            return True
        if not allow_hotkey:
            return False
        for attempt in range(2):            # a second press covers the case where logging was on but undetected
            before = self.list_logs()
            self.press()
            new = self._wait_new_log(before)
            if new:
                self.current_log = new
                self.owned_logs.add(new)
                self.last_rotate = time.time()
                self.status.pop("hwinfo_error", None)
                log.info("HWiNFO logging started: %s", new)
                return True
        self.status["hwinfo_error"] = ("Pressing the HWiNFO logging hotkey did nothing. Check HWiNFO > Configure "
                                       "Sensors > General > Sensor Logging hotkey matches "
                                       f"{self.cfg['hwinfo_hotkey']} (run 'doctor').")
        log.warning(self.status["hwinfo_error"])
        return False

    def rotate(self):
        """Close the current log and start a new one. Returns the finished log's path (or None)."""
        old = self.current_log
        if not winapi.IS_WINDOWS or not old or not self.running():
            self.ensure_logging()
            return None
        self.press()
        if not self._wait_stopped(old):
            log.warning("HWiNFO log %s still growing after stop hotkey", old)
        before = self.list_logs()
        self.press()
        new = self._wait_new_log(before)
        if new:
            self.current_log = new
            self.owned_logs.add(new)
        else:
            self.current_log = None
            self.ensure_logging()
        self.last_rotate = time.time()
        return old

    def stop(self):
        """Stop logging (used when GameLogger quits)."""
        if winapi.IS_WINDOWS and self.current_log and self.current_log in self.owned_logs and self.running():
            if self.growing(self.current_log, wait=2.5):
                self.press()
        self.current_log = None

    def opened_by_us(self, p=None):
        """True when this HWiNFO was started by GameLogger (or its setup): those run in GameLogger's log folder.
        A copy you opened yourself is left alone when GameLogger switches off."""
        p = p or self.process()
        if p is None:
            return False
        try:
            return os.path.normcase(os.path.abspath(p.cwd())) == os.path.normcase(str(paths.HWINFO_LIVE))
        except Exception:
            return True       # can't tell (no rights to read it): treat it as ours, as before

    def close(self, only_ours=True):
        """Close HWiNFO completely (used when GameLogger is switched off)."""
        import psutil
        p = self.process()
        if p is None:
            return False
        if only_ours and not self.opened_by_us(p):
            log.info("HWiNFO was already open before GameLogger - leaving it running")
            return False
        try:
            p.terminate()
            p.wait(8)
        except psutil.TimeoutExpired:
            p.kill()
        except Exception:
            pass
        self.current_log = None
        log.info("HWiNFO closed")
        return True

    def discard(self, path):
        """Delete a finished log that GameLogger created."""
        in_live = os.path.normcase(os.path.dirname(os.path.abspath(path))) == os.path.normcase(str(paths.HWINFO_LIVE))
        if path in self.owned_logs or in_live:
            try:
                os.remove(path)
            except OSError:
                pass
            self.owned_logs.discard(path)
