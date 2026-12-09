"""System-tray icon while GameLogger is on (needs pystray + Pillow; without them it runs without an icon).

Right-click menu:
  status line, Open GameLogger / Open dashboard,
  Afterburner profile >  Profile 1-5 (applies the saved slot in MSI Afterburner; the tick is the slot applied now),
                         only on PCs with MSI Afterburner (features.py),
  Add-on apps >          the side-panel shortcuts from config.json 'launchers' (tools you open often),
  Start / stop benchmark run (while a game is recorded), Turn GameLogger off.
pystray builds the Windows menu only when told to, so a background loop rebuilds it whenever something shown in it
changes (state, game, applied profile, shortcuts)."""
import logging
import os
import threading
import time

from . import abswitch, config, control, features, paths, winapi

log = logging.getLogger("gamelogger.tray")


def _image(recording=False):
    from PIL import Image
    p = paths.ASSETS / ("tray-rec.png" if recording else "tray.png")
    if p.exists():
        return Image.open(p)
    from . import assets
    return assets.draw(64, recording=recording)


def _launchers(cfg):
    """Side-panel shortcuts, read fresh from config.json so edits show up without a restart."""
    try:
        items = config.load().get("launchers") or []
    except Exception:
        items = cfg.get("launchers") or []
    out = []
    for x in items:
        path = os.path.expandvars(os.path.expanduser(str((x or {}).get("path") or "").strip().strip('"')))
        out.append({"name": str(x.get("name") or os.path.basename(path) or "App"), "path": path,
                    "ok": bool(path) and os.path.isfile(path)})
    return out


def run(watcher):
    try:
        import pystray
    except Exception:
        log.info("pystray not installed - running without a tray icon")
        return False

    holder = {}
    ab = {"t": 0.0, "d": {"running": False, "slot": None}, "labels": [], "lt": 0.0}
    apps = {"t": 0.0, "list": []}

    def has_ab(_=None):
        try:
            return features.on("afterburner", watcher.cfg)
        except Exception:
            return True

    def ab_now(max_age=2.0):
        if not has_ab():
            return {"running": False, "slot": None}
        if time.time() - ab["t"] > max_age:
            ab.update(t=time.time(), d=abswitch.current_slot())
        return ab["d"]

    def ab_labels():
        if time.time() - ab["lt"] > 30:
            try:
                ab.update(lt=time.time(), labels=abswitch.slot_labels())
            except Exception:
                pass
        return ab["labels"] or [{"slot": n, "label": "", "saved": True} for n in abswitch.SLOTS]

    def app_list(max_age=10.0):
        if time.time() - apps["t"] > max_age:
            apps.update(t=time.time(), list=_launchers(watcher.cfg))
        return apps["list"]

    def notify(title, msg):
        try:
            holder["icon"].notify(msg, title)
        except Exception:
            pass

    def refresh_menu():
        try:
            holder["icon"].update_menu()
        except Exception:
            pass

    def state_text(_=None):
        st = watcher.status
        if st.get("state") == "recording":
            seg = " (benchmark run)" if st.get("segment") else ""
            return f"Recording {st.get('game')}{seg}"
        if st.get("state") in ("stopping", "off"):
            return "Turning off..."
        if st.get("hwinfo_error"):
            return "HWiNFO isn't logging - open GameLogger"
        return "Watching for games"

    # ---------------------------------------------------------------- Afterburner profiles
    def apply_slot(n):
        def f(icon, item):
            def go():
                r = abswitch.apply(n, why="tray menu")
                ab["t"] = 0.0
                if r.get("ok"):
                    notify("GameLogger", f"Afterburner Profile {n} " + ("was already applied" if r.get("already") else "applied"))
                else:
                    notify("GameLogger: profile not applied", f"Profile {n}: {r.get('error')}")
                refresh_menu()
            threading.Thread(target=go, name="tray-ab-apply", daemon=True).start()
        return f

    def profile_items():
        d = ab_now()
        if abswitch.lock_state():
            yield pystray.MenuItem("Connector emergency: auto-switching paused", None, enabled=False)
            yield pystray.Menu.SEPARATOR
        if not d.get("running"):
            yield pystray.MenuItem("MSI Afterburner isn't running", None, enabled=False)
            return
        for s in ab_labels():
            n = s["slot"]
            text = f"Profile {n}" + (f"  ·  {s['label'][:40]}" if s.get("label") else "") + ("" if s.get("saved") else "  (empty)")
            yield pystray.MenuItem(text, apply_slot(n), checked=lambda i, n=n: ab_now().get("slot") == n,
                                   radio=True, enabled=bool(s.get("saved")))
        if not d.get("slot"):
            yield pystray.Menu.SEPARATOR
            yield pystray.MenuItem("Applied now: settings not saved in a slot", None, enabled=False)

    def profile_label(_=None):
        d = ab_now()
        if not d.get("running"):
            return "Afterburner profile (not running)"
        return f"Afterburner profile (Profile {d['slot']})" if d.get("slot") else "Afterburner profile (unsaved)"

    # ---------------------------------------------------------------- add-on apps
    def launch(a):
        def f(icon, item):
            ok, err = winapi.shell_open(a["path"], os.path.dirname(a["path"]), 1)
            if not ok:
                notify("GameLogger", f"Couldn't open {a['name']}: {err}")
            else:
                log.info("opened %s from the tray (%s)", a["name"], a["path"])
        return f

    def app_items():
        L = app_list()
        if not L:
            yield pystray.MenuItem("No shortcuts yet", None, enabled=False)
        for a in L:
            yield pystray.MenuItem(a["name"] if a["ok"] else f"{a['name']} (not found)", launch(a), enabled=a["ok"])
        yield pystray.Menu.SEPARATOR
        yield pystray.MenuItem("Edit shortcuts...", open_settings)

    # ---------------------------------------------------------------- the rest
    def open_panel(icon, item):
        control.open_from_admin(control.TASK_PANEL)

    def open_dashboard(icon, item):
        control.open_from_admin(control.TASK_DASHBOARD, control.logger_url(watcher.cfg, "/"))

    def open_settings(icon, item):
        control.open_from_admin(control.TASK_DASHBOARD, control.logger_url(watcher.cfg, "/#/settings"))

    def toggle_run(icon, item):
        watcher.toggle_segment()
        refresh_menu()

    def run_label(_):
        s = watcher.session
        return "Stop benchmark run" if s and s.open_segment() else "Start benchmark run"

    def turn_off(icon, item):
        watcher.turn_off()

    menu = pystray.Menu(
        pystray.MenuItem(state_text, None, enabled=False),
        pystray.MenuItem("Open GameLogger", open_panel, default=True),
        pystray.MenuItem("Open dashboard", open_dashboard),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(profile_label, pystray.Menu(profile_items), visible=has_ab),
        pystray.MenuItem("Add-on apps", pystray.Menu(app_items)),
        pystray.MenuItem(run_label, toggle_run, visible=lambda i: watcher.session is not None),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Turn GameLogger off", turn_off),
    )
    icon = pystray.Icon("GameLogger", _image(), "GameLogger", menu)
    holder["icon"] = icon
    watcher.notify = notify
    watcher.on_exit.append(icon.stop)

    def refresh():
        last, last_title, last_sig = None, None, None
        while not watcher.stop_event.is_set():
            rec = watcher.status.get("state") == "recording"
            if rec != last:
                try:
                    icon.icon = _image(rec)
                except Exception:
                    pass
                last = rec
            title = "GameLogger - " + state_text()
            if title != last_title:            # only talk to the taskbar when something changed
                try:
                    icon.title = title
                    last_title = title
                except Exception:
                    pass
            try:                               # rebuild the menu when anything it shows has changed
                d = ab_now()
                s = watcher.session
                sig = (state_text(), has_ab(), d.get("running"), d.get("slot"), bool(abswitch.lock_state()),
                       bool(s and s.open_segment()), s is not None,
                       tuple((a["name"], a["ok"]) for a in app_list()),
                       tuple((x["slot"], x.get("label"), x.get("saved")) for x in (ab_labels() if has_ab() else ())))
                if sig != last_sig:
                    icon.update_menu()
                    last_sig = sig
            except Exception:
                log.debug("tray menu refresh failed", exc_info=True)
            watcher.stop_event.wait(2)
    threading.Thread(target=refresh, name="tray-refresh", daemon=True).start()
    icon.run()
    return True
