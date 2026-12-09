"""The on/off panel behind the desktop shortcut.

Runs as you (not admin) only while its window is open. It shows the little control page in an app window,
asks the admin agent (via Task Scheduler) to start or stop everything, and - while GameLogger is off - can
serve the dashboard so you can still look at old sessions."""
import json
import logging
import os
import threading
import time
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse

from . import __version__, config, control, paths, server, stats, store, winapi

log = logging.getLogger("gamelogger.panel")
PANEL_SIZE = (440, 780)


class Panel:
    def __init__(self, cfg):
        self.cfg = cfg
        self.last_beat = time.time() + 40          # grace period while the window opens
        self.bye_at = None                          # the panel page said it was closing
        self.transition = None
        self.error = None
        self.viewer = None                          # ServerHandle when we host the dashboard ourselves
        self.lock = threading.Lock()
        self._setup_ok = None
        self._proc_cache = (0, {})

    # ------------------------------------------------------------------ state
    def setup_ok(self):
        if self._setup_ok is None:
            self._setup_ok = (not winapi.IS_WINDOWS) or control.task_exists(control.TASK_AGENT) or bool(os.environ.get("GAMELOGGER_DEV_TASKS"))
        return self._setup_ok

    def processes(self):
        ts, cache = self._proc_cache
        if time.time() - ts < 2:
            return cache
        import psutil
        names = set()
        for p in psutil.process_iter(["name"]):
            n = (p.info.get("name") or "").lower()
            if n in ("hwinfo64.exe", "hwinfo.exe"):
                names.add("hwinfo")
            elif n.startswith("presentmon"):
                names.add("presentmon")
        out = {"hwinfo": "hwinfo" in names, "presentmon": "presentmon" in names}
        self._proc_cache = (time.time(), out)
        return out

    def state(self):
        st = control.logger_status(self.cfg, timeout=0.6)
        cs = control.state()
        enabled = cs.get("enabled", False)
        tr = self.transition
        if tr and tr["kind"] == "on" and st and st.get("state") not in ("starting",) and st.get("phase") == "Ready":
            self.transition = tr = None
        if tr and tr["kind"] == "on" and not st and cs.get("port_error") and (cs.get("port_error_ts") or 0) >= tr["started"] - 1:
            self.error = cs["port_error"]
            self.transition = tr = None
        if tr and tr["kind"] == "on" and time.time() - tr["started"] > 150:
            self.error = "GameLogger didn't start. Check data\\logs\\gamelogger.log, or run Hamiltons GameLogger Setup again."
            self.transition = tr = None
        if tr:
            mode = "starting" if tr["kind"] == "on" else "stopping"
        elif st:
            mode = "on"
        else:
            mode = "off"
        phase = (st or {}).get("phase") if st else None
        if tr and tr["kind"] == "off":
            wp = (st or {}).get("phase")
            stopping = bool(st) and st.get("state") in ("stopping", "off", "stopped") and wp and wp != "Done"
            phase = wp if stopping else tr.get("phase", "Closing everything")
        if tr and tr["kind"] == "on" and not st:
            phase = "Starting GameLogger"
        rows = store.list_sessions()
        last = None
        if rows:
            s = rows[-1]
            last = stats.brief(s)
            last["grade"] = ((s.get("summary") or {}).get("frames") or {}).get("grade")
        midnight = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
        today = [s for s in rows if s["start_ts"] >= midnight]
        try:
            from . import features
            show_picker = not (features.state("ab_tagging", self.cfg) == "ready" and self.cfg.get("detect_afterburner_profile", True))
        except Exception:
            show_picker = True
        return {
            "mode": mode, "enabled": enabled, "phase": phase, "logger": st, "error": self.error,
            "profiles": [p["name"] for p in store.profiles()],
            "active_profile": store.get_setting("active_profile", "Default"),
            "show_profile_picker": show_picker,
            "last": last, "today": {"sessions": len(today), "hours": sum(stats.km(s)["play_h"] for s in today)},
            "processes": self.processes(), "setup_ok": self.setup_ok(), "viewer": self.viewer is not None,
            "dashboard_port": self.cfg.get("dashboard_port", 8765), "version": __version__,
            "doctor": self.doctor_result(),
        }

    def doctor_result(self):
        p = paths.LOGS / "doctor.json"
        if p.exists():
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
                return {"ts": p.stat().st_mtime, "items": d.get("items", [])}
            except Exception:
                return None
        return None

    # ------------------------------------------------------------------ actions
    def turn_on(self):
        with self.lock:
            if self.transition and self.transition.get("kind") == "on":
                return
            self.error = None
            if not self.setup_ok():
                self.error = "GameLogger isn't fully installed yet. Run Hamiltons GameLogger Setup again."
                return
            self.stop_viewer()
            control.set_enabled(True, reason="turned on from panel")
            ok, rid = control.request("start")
            if not ok:
                self.error = "Couldn't start the GameLogger task. Run Hamiltons GameLogger Setup again to repair it."
                return
            self.transition = {"kind": "on", "started": time.time(), "id": rid}

    def turn_off(self):
        with self.lock:
            if self.transition and self.transition.get("kind") == "off":
                return
            self.error = None
            tr = {"kind": "off", "started": time.time(), "phase": "Closing everything"}
            self.transition = tr
        threading.Thread(target=self._off_flow, args=(tr,), daemon=True).start()

    def _off_flow(self, tr):
        try:
            if control.logger_status(self.cfg):
                try:
                    control.http_json(control.logger_url(self.cfg, "/api/control/off"), {}, timeout=5)
                except Exception:
                    pass
                t0 = time.time()
                while time.time() - t0 < 150 and control.logger_status(self.cfg, timeout=0.8):
                    time.sleep(0.8)
            with self.lock:
                if self.transition is tr:
                    tr["phase"] = "Making sure nothing is left running"
            ok, rid = control.request("stop")
            if ok:
                t0 = time.time()
                while time.time() - t0 < 60:
                    r = control.result()
                    if r.get("id") == rid:
                        break
                    time.sleep(0.6)
            else:
                control.set_enabled(False, reason="turned off (cleanup task unavailable)")
        finally:
            with self.lock:
                self._proc_cache = (0, {})
                if self.transition is tr:
                    self.transition = None

    def set_profile(self, name):
        if name not in [p["name"] for p in store.profiles()]:
            raise ValueError("Unknown profile")
        if control.logger_status(self.cfg):
            control.http_json(control.logger_url(self.cfg, "/api/active_profile"), {"name": name})
        else:
            store.set_setting("active_profile", name)

    def ensure_dashboard(self):
        """The logger serves the dashboard while on; while off we serve it ourselves (read-only history)."""
        if control.logger_status(self.cfg) or self.viewer:
            return True
        try:
            self.viewer = server.serve(self.cfg, lan=False)
            return True
        except OSError as e:
            self.error = (f"Couldn't open the dashboard on port {self.cfg.get('dashboard_port', 8765)}: another app may be "
                          f"using it. Set dashboard_port in config.json (in GameLogger's folder) to another number, "
                          f"such as 8775, then switch GameLogger off and on. ({e})")
            return False

    def stop_viewer(self):
        if self.viewer:
            self.viewer.stop()
            self.viewer = None

    def open(self, what="dashboard", sid=None):
        if not self.ensure_dashboard():
            return False
        url = control.logger_url(self.cfg, "/")
        if what == "live":
            url += "#/live"
        elif what == "session" and sid:
            url += f"#/session/{sid}"
        elif what == "settings":
            url += "#/settings"
        if os.environ.get("GAMELOGGER_DEV_TASKS"):
            return True
        return control.open_window(url, self.cfg, size=(1600, 1000), maximized=True)

    def check(self):
        if control.logger_status(self.cfg):
            self.error = "Turn GameLogger off first - the check presses the HWiNFO hotkey itself."
            return
        try:
            (paths.LOGS / "doctor.json").unlink()
        except OSError:
            pass
        ok, _ = control.request("doctor")
        if not ok:
            self.error = "Couldn't run the check task. Run Hamiltons GameLogger Setup again to repair it."

    def fix(self, name):
        """A Fix it button in Check setup. Returns True when the check runs again afterwards (the agent's fixes)."""
        from . import doctor
        self.error = None
        if name == "settings":
            self.open("settings")
            return False
        if name == "setup":
            setup = paths.ROOT / "setup" / "GameLogger Setup.exe"
            if not setup.is_file():
                self.error = "Setup's copy isn't in GameLogger's folder. Run Hamiltons GameLogger Setup again (from its GitHub page)."
                return False
            ok, err = winapi.shell_open(str(setup), str(setup.parent), 1)
            if not ok:
                self.error = f"Couldn't start Setup ({err})."
            return False
        if name not in doctor.AGENT_FIXES:
            raise ValueError("Unknown fix")
        if control.logger_status(self.cfg):
            self.error = "Turn GameLogger off first, then press the button again."
            return False
        try:
            (paths.LOGS / "doctor.json").unlink()
        except OSError:
            pass
        ok, _ = control.request("fix", fix=name)
        if not ok:
            self.error = "Couldn't run GameLogger's admin task. Run Hamiltons GameLogger Setup again to repair it."
        return ok

    def alive(self):
        """Runs while its window (or a dashboard window it serves) is open. A minimised Chrome window only wakes its
        timers about once a minute, so silence alone has to last a while before it counts as closed; a page that
        says goodbye ends it within seconds."""
        if self.transition is not None:
            return True
        beats = [self.last_beat]
        if self.viewer:
            beats.append(self.viewer.app.last_beat)
        last = max(beats)
        if self.bye_at and last <= self.bye_at:
            return time.time() - self.bye_at < 5
        return time.time() - last < 150


def make_handler(panel: Panel):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            log.debug(fmt, *args)

        def _send(self, code, body, ctype):
            try:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                log.debug("panel client disconnected during %s %s", self.command, self.path)

        def _json(self, obj, code=200):
            self._send(code, json.dumps(server.clean(obj)).encode(), "application/json; charset=utf-8")

        def _ok_host(self):
            host = (self.headers.get("Host") or "").split(":")[0].lower()
            return host in ("127.0.0.1", "localhost")

        def do_GET(self):
            if not self._ok_host():
                return self._send(403, b"forbidden", "text/plain")
            p = urlparse(self.path).path
            try:
                if p == "/panel/api/state":
                    panel.last_beat = time.time()
                    return self._json(panel.state())
                if p == "/panel/api/ping":
                    return self._json({"app": "gamelogger-panel", "pid": os.getpid()})
                if p in ("/", "/panel"):
                    return self._file(paths.DASHBOARD / "panel.html")
                if p.startswith("/assets/"):
                    return self._file(paths.ASSETS / p[8:])
                if p.startswith("/art/"):
                    return self._file(paths.ART / p[5:])
                return self._file(paths.DASHBOARD / p.lstrip("/"))
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                log.debug("panel client disconnected during GET %s", p)
            except Exception as e:
                log.exception("panel GET failed")
                return self._json({"error": str(e)}, 500)

        def do_POST(self):
            if not self._ok_host():
                return self._json({"error": "forbidden"}, 403)
            origin = self.headers.get("Origin")
            if origin:
                uo = urlparse(origin)
                host = (self.headers.get("Host") or "").lower()
                if uo.scheme not in ("http", "https") or uo.netloc.lower() != host:
                    return self._json({"error": "forbidden"}, 403)
            p = urlparse(self.path).path
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if n > 0:
                    ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
                    if ctype != "application/json":
                        return self._json({"error": "Content-Type must be application/json"}, 415)
                b = json.loads(self.rfile.read(n) or b"{}") if n else {}
                panel.last_beat = time.time()
                if p == "/panel/api/heartbeat":
                    return self._json({"ok": True})
                if p == "/panel/api/bye":
                    panel.bye_at = time.time()               # exit soon unless the page comes back (reload)
                    return self._json({"ok": True})
                if p == "/panel/api/toggle":
                    (panel.turn_on if b.get("on") else panel.turn_off)()
                    return self._json({"ok": True})
                if p == "/panel/api/profile":
                    panel.set_profile(b["name"])
                    return self._json({"ok": True})
                if p == "/panel/api/profile/new":
                    store.add_profile(b.get("name", ""), b.get("description", ""))
                    panel.set_profile(b["name"].strip()[:60])
                    return self._json({"ok": True})
                if p == "/panel/api/open":
                    return self._json({"ok": panel.open(b.get("what", "dashboard"), b.get("id")),
                                       "url": control.logger_url(panel.cfg, "/")})
                if p == "/panel/api/check":
                    panel.check()
                    return self._json({"ok": True})
                if p == "/panel/api/fix":
                    return self._json({"ok": True, "rechecks": panel.fix(str(b.get("fix") or ""))})
                if p == "/panel/api/dismiss":
                    panel.error = None
                    return self._json({"ok": True})
                return self._json({"error": "Unknown endpoint"}, 404)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                log.debug("panel client disconnected during POST %s", p)
            except (ValueError, KeyError) as e:
                return self._json({"error": str(e)}, 400)
            except Exception as e:
                log.exception("panel POST failed")
                return self._json({"error": str(e)}, 500)

        def _file(self, path):
            path = os.path.normpath(str(path))
            roots = [os.path.normpath(str(r)) for r in (paths.DASHBOARD, paths.ASSETS, paths.ART)]
            if not any(path.startswith(r + os.sep) for r in roots) or not os.path.isfile(path):
                return self._send(404, b"not found", "text/plain")
            import mimetypes
            ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
            if path.endswith(".js"):
                ctype = "text/javascript"
            if ctype.startswith("text/") or ctype.endswith("javascript"):
                ctype += "; charset=utf-8"
            with open(path, "rb") as f:
                self._send(200, f.read(), ctype)

    return H


def run(cfg=None):
    cfg = cfg or config.load()
    port = int(cfg.get("panel_port", 8766))
    url = f"http://127.0.0.1:{port}/panel"
    # already open? bring it to the front instead of opening a second one
    try:
        if control.http_json(f"http://127.0.0.1:{port}/panel/api/ping", timeout=0.8).get("app") == "gamelogger-panel":
            if not control.focus_window("GameLogger"):
                control.open_window(url, cfg, size=PANEL_SIZE)
            return
    except Exception:
        pass
    store.init()
    panel = Panel(cfg)
    try:
        httpd = server.Server(("127.0.0.1", port), make_handler(panel))
    except OSError as e:
        log.warning("panel port %s busy (%s); falling back to a free local port", port, e)
        try:
            httpd = server.Server(("127.0.0.1", 0), make_handler(panel))
            port = httpd.server_address[1]
            url = f"http://127.0.0.1:{port}/panel"
        except OSError as e2:
            log.error("panel could not start on any local port: %s", e2)
            if winapi.IS_WINDOWS:
                try:
                    import ctypes
                    ctypes.windll.user32.MessageBoxW(
                        None,
                        f"GameLogger couldn't open its window because local port {port} is busy ({e2}).",
                        "Hamiltons GameLogger",
                        0x10,
                    )
                except Exception:
                    pass
            return
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, name="panel", daemon=True).start()
    log.info("panel on %s", url)
    if not os.environ.get("GAMELOGGER_DEV_TASKS"):
        control.open_window(url, cfg, size=PANEL_SIZE)
    try:
        while panel.alive():
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    log.info("panel window closed - exiting")
    panel.stop_viewer()
    httpd.shutdown()
