"""Run Intel PresentMon (console app) for per-frame timing while a game runs.

PresentMon opens its --output_file without file sharing (_wfopen_s), so on Windows nothing else can read that CSV
until PresentMon exits: the live view's frame-rate and frame-time graphs stayed empty for the whole game. So
PresentMon now writes its CSV to stdout (--output_stdout, which it flushes after every frame) and a small reader
thread copies it into the session's presentmon.csv. GameLogger opens that file with normal sharing, so the live
view can follow it while the game runs, and the analysis after the game reads the same file as before.

If PresentMon won't start in that mode, it falls back to the old file mode: the session still gets its full
frame analysis afterwards, only the live frame graphs are missing."""
import codecs
import glob
import logging
import os
import subprocess
import threading
import time

from . import paths, winapi

log = logging.getLogger("gamelogger.presentmon")
SESSION_NAME = "GameLogger"
HEADER_KEY = "msbetweenpresents"          # a column every PresentMon CSV has; marks the header line
NORMAL_PRIORITY_CLASS = 0x00000020         # PresentMon keeps normal priority even though GameLogger runs below normal


def find_exe(cfg):
    p = cfg.get("presentmon_path") or ""
    if p and os.path.isfile(p):
        return p
    cands = glob.glob(str(paths.TOOLS / "PresentMon*.exe"))
    cands = [c for c in cands if "x86" not in os.path.basename(c).lower()]
    return max(cands, key=os.path.getmtime) if cands else None


def _sniff(buf):
    """Encoding of PresentMon's stdout: plain text through a pipe, but cope with UTF-16 or a BOM as well."""
    if buf.startswith(codecs.BOM_UTF8):
        return "utf-8-sig"
    if buf.startswith(codecs.BOM_UTF16_LE) or buf.startswith(codecs.BOM_UTF16_BE):
        return "utf-16"
    if len(buf) >= 4 and buf[1] == 0 and buf[3] == 0:
        return "utf-16-le"
    return "utf-8"


def _boost_this_thread():
    """GameLogger runs below normal priority so it never competes with a game. This one thread drains PresentMon's
    pipe, so it's lifted back to the level of a normal thread: PresentMon never waits on it."""
    if not winapi.IS_WINDOWS:
        return
    try:
        import ctypes
        k = ctypes.WinDLL("kernel32")                          # own instance: its prototypes don't leak elsewhere
        k.GetCurrentThread.restype = ctypes.c_void_p
        k.SetThreadPriority.argtypes = (ctypes.c_void_p, ctypes.c_int)
        k.SetThreadPriority(k.GetCurrentThread(), 2)          # THREAD_PRIORITY_HIGHEST within the process class
    except Exception:
        pass


class Pump(threading.Thread):
    """Copies PresentMon's stdout into the session CSV from the header line on. Writes are flushed about twice a
    second so the live view sees fresh frames, and the pipe is always drained so PresentMon can never block."""

    def __init__(self, stream, out_path):
        super().__init__(name="presentmon-pipe", daemon=True)
        self.stream, self.out_path = stream, out_path
        self.rows = 0
        self.bytes = 0
        self.header = False
        self.error = None
        self.last_data = None

    def run(self):
        _boost_this_thread()
        out = None
        try:
            out = open(self.out_path, "w", encoding="utf-8", newline="")
        except OSError as e:
            self.error = f"couldn't write {self.out_path}: {e}"
            log.error(self.error)
        dec, pending, rest, last_flush = None, b"", "", 0.0
        try:
            while True:
                chunk = self.stream.read(65536)              # raw pipe: returns whatever is there, b"" at the end
                if not chunk:
                    break
                self.bytes += len(chunk)
                self.last_data = time.time()
                if dec is None:
                    pending += chunk
                    if len(pending) < 4:
                        continue
                    dec = codecs.getincrementaldecoder(_sniff(pending))(errors="replace")
                    chunk, pending = pending, b""
                lines = (rest + dec.decode(chunk)).split("\n")
                rest = lines.pop()
                self._write(out, lines)
                now = time.monotonic()
                if out and now - last_flush >= 0.5:
                    out.flush()
                    last_flush = now
            if dec is None and pending:
                dec = codecs.getincrementaldecoder(_sniff(pending + b"\0\0\0\0"))(errors="replace")
                rest += dec.decode(pending)
            if dec is not None:
                rest += dec.decode(b"", final=True)
            if rest.strip():
                self._write(out, [rest])
        except Exception as e:
            self.error = f"PresentMon output reader failed: {e}"
            log.exception("PresentMon output reader failed")
            try:                                             # keep draining so PresentMon never stalls on a full pipe
                while self.stream.read(65536):
                    pass
            except Exception:
                pass
        finally:
            if out:
                try:
                    out.close()
                except OSError:
                    pass

    def _write(self, out, lines):
        for ln in lines:
            ln = ln.rstrip("\r")
            if not self.header:
                if HEADER_KEY in ln.lower() and "," in ln:
                    self.header = True
                    ln = ln.lstrip("﻿")
                else:
                    continue                                 # status text before the CSV isn't data
            elif not ln.strip():
                continue
            else:
                self.rows += 1
            if out:
                try:
                    out.write(ln + "\n")
                except OSError as e:
                    if not self.error:
                        self.error = f"couldn't write frame data: {e}"
                        log.error(self.error)


class Capture:
    def __init__(self, exe, out_csv, process_names=None, session_name=SESSION_NAME):
        self.exe = exe
        self.out_csv = str(out_csv)
        self.names = process_names
        self.session_name = session_name
        self.proc = None
        self.pump = None
        self.started_at = None
        self.error = None
        self.mode = None            # "pipe" (live view works) or "file" (fallback: analysis only)
        # PC latency (the NVIDIA overlay's "Average PC Latency": input sampled -> frame on screen), from the
        # Reflex / PC Latency markers games with Reflex send. Dropped if this PresentMon won't start with it.
        self.extra = ["--track_pc_latency"]

    def _cmd(self, pipe):
        cmd = [self.exe, "--session_name", self.session_name, "--stop_existing_session", "--no_console_stats"]
        cmd += self.extra
        cmd += ["--output_stdout"] if pipe else ["--output_file", self.out_csv]
        for n in self.names or []:
            cmd += ["--process_name", n]
        return cmd

    def _launch(self, pipe):
        console = os.path.join(os.path.dirname(self.out_csv), "presentmon_console.txt")
        try:
            os.makedirs(os.path.dirname(self.out_csv), exist_ok=True)
        except OSError:
            pass
        try:
            errlog = open(console, "w")
        except OSError:
            errlog = subprocess.DEVNULL
        try:
            self.started_at = time.time()
            self.proc = subprocess.Popen(self._cmd(pipe), stdout=subprocess.PIPE if pipe else errlog,
                                         stderr=errlog, stdin=subprocess.DEVNULL, bufsize=0,
                                         creationflags=winapi.CREATE_NO_WINDOW | (NORMAL_PRIORITY_CLASS if winapi.IS_WINDOWS else 0))
        except Exception as e:
            self.error = f"PresentMon failed to start: {e}"
            self.proc = None
            return False
        finally:
            if errlog is not subprocess.DEVNULL:
                errlog.close()                               # the child has its own copy of the handle
        if pipe:
            self.pump = Pump(self.proc.stdout, self.out_csv)
            self.pump.start()
        time.sleep(2)
        if self.proc.poll() is not None:
            self.error = (f"PresentMon exited straight away (code {self.proc.returncode}). It needs admin rights - "
                          "turn GameLogger on from its window. Details: data/sessions/<session>/presentmon_console.txt")
            if self.pump:
                self.pump.join(timeout=5)
                self.pump = None
            self.proc = None
            return False
        return True

    def start(self, pipe=True):
        log.info("starting PresentMon (%s targets)", len(self.names or []) or "all")
        if pipe and self._launch(pipe=True):
            self.mode = "pipe"
            return True
        if self.extra:
            log.warning("PresentMon didn't start with PC latency tracking (%s) - trying without it", self.error)
            self.extra = []
            if pipe and self._launch(pipe=True):
                self.mode, self.error = "pipe", None
                return True
        if pipe:
            log.warning("PresentMon didn't start with live output (%s) - trying file output", self.error)
        if self._launch(pipe=False):
            self.mode = "file"
            self.error = None
            log.warning("PresentMon is writing to a file: frames are analysed after the game, but the live view "
                        "can't show them while it runs")
            return True
        log.error(self.error)
        return False

    def stop(self):
        if not self.proc:
            return
        if self.proc.poll() is None:
            # Official clean stop: ask the named trace session to end; the capturing process then flushes and exits.
            winapi.run_quiet([self.exe, "--session_name", self.session_name, "--terminate_existing_session"], timeout=20)
            try:
                self.proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                log.warning("PresentMon didn't exit cleanly; terminating")
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
        if self.pump:
            self.pump.join(timeout=20)                       # every frame written before the file is analysed
            if self.pump.is_alive():
                log.warning("PresentMon output reader still busy after the capture ended")
            elif self.pump.error:
                log.warning(self.pump.error)
            log.info("PresentMon captured %d frame rows", self.pump.rows)
        self.proc = None

    def silent(self):
        """Live output mode, running, but not a single byte from PresentMon yet."""
        return self.mode == "pipe" and self.pump is not None and self.pump.bytes == 0 and \
            self.proc is not None and self.proc.poll() is None
