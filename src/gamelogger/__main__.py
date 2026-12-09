"""GameLogger command line.

  python -m gamelogger panel          the on/off window (what the desktop shortcut opens)
  python -m gamelogger agent          admin helper started by Task Scheduler (start / stop / check)
  python -m gamelogger run            the logger itself (normally started by the agent)
  python -m gamelogger open-dashboard open the dashboard window
  python -m gamelogger dashboard      dashboard only, read-only (no logging)
  python -m gamelogger on / off       switch everything on, or close HWiNFO, PresentMon and GameLogger (off needs admin)
  python -m gamelogger doctor         check HWiNFO, the hotkey, PresentMon and game detection
  python -m gamelogger games          list the games GameLogger can see (--short: one line per store, for setup)
  python -m gamelogger features       what this PC has and which parts of the app it shows (--json)
  python -m gamelogger configure k=v  change settings the way the Settings page does (setup; --add-game-dir DIR)
  python -m gamelogger hwsetup        set HWiNFO's logging hotkey automatically (setup)
  python -m gamelogger reprocess      re-analyse every saved session
  python -m gamelogger sensors ID     show which HWiNFO columns were used for a session
"""
import argparse
import logging
import logging.handlers
import os
import sys
import time

from . import __version__, config, control, paths, winapi


def setup_logging(verbose=False, name="gamelogger.log"):
    paths.ensure_dirs()
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    fh = logging.handlers.RotatingFileHandler(paths.LOGS / name, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root.addHandler(fh)
    if sys.stdout:
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%H:%M:%S"))
        root.addHandler(sh)


def _app_id():
    if winapi.IS_WINDOWS:
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("GameLogger.App")
        except Exception:
            pass


def _below_normal_priority():
    """GameLogger never competes with a game for the CPU: the logger runs below normal priority, and so does anything
    it starts (HWiNFO, nvidia-smi). PresentMon is started at normal priority so it never drops frames' events."""
    if not winapi.IS_WINDOWS:
        return
    try:
        import psutil
        psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    except Exception as e:
        logging.getLogger("gamelogger").warning("couldn't lower GameLogger's priority: %s", e)


def cmd_run(args):
    """The logger: watcher + dashboard server + tray icon. Exits when switched off."""
    from . import server, store, tray
    from .watcher import Watcher
    log = logging.getLogger("gamelogger")
    cfg = config.load()
    if not winapi.single_instance():
        log.info("GameLogger is already running")
        return
    _app_id()
    _below_normal_priority()
    log.info("GameLogger %s starting (admin=%s)", __version__, winapi.is_admin())
    if not winapi.is_admin() and winapi.IS_WINDOWS:
        log.warning("Not running as administrator: PresentMon needs admin rights. Start it from the GameLogger panel.")
    store.init()
    w = Watcher(cfg)
    handle = None
    try:
        handle = server.serve(cfg, w)
        w.on_exit.append(handle.stop)
        control.note(port_error="", port_error_ts=0)
    except OSError as e:
        msg = (f"Couldn't start the dashboard on port {cfg['dashboard_port']}: another app may be using it. "
               f"Set dashboard_port in config.json (in GameLogger's folder) to another number, such as 8775, "
               f"then switch GameLogger on again. ({e})")
        log.error(msg)
        control.note(port_error=msg, port_error_ts=time.time())
        control.set_enabled(False, reason="dashboard port busy")
        return
    t = w.start()
    if getattr(args, "no_tray", False) or not tray.run(w):
        try:
            while t.is_alive():
                t.join(1)
        except KeyboardInterrupt:
            log.info("stopping...")
            w.shutdown()
    t.join(timeout=180)
    log.info("GameLogger stopped")


def cmd_agent(args):
    """Admin helper. Started by Task Scheduler, so it never shows a UAC prompt."""
    setup_logging(args.verbose, "agent.log")
    log = logging.getLogger("gamelogger.agent")
    cfg = config.load()
    req = control.take_request()
    action = req["action"] if req else ("autostart" if args.autostart else "start")
    log.info("agent action: %s", action)
    if action in ("start", "autostart"):
        control.set_enabled(True, reason="started")
        control.set_autostart(True)
        if req:
            control.write_result(req["id"], "start", ok=True)
        logging.getLogger().handlers = []
        setup_logging(args.verbose)
        cmd_run(args)
    elif action == "stop":
        control.stop_everything(cfg, req["id"] if req else None)
    elif action == "doctor":
        from .doctor import run_doctor
        run_doctor(cfg)
        if req:
            control.write_result(req["id"], "doctor", ok=True)
    elif action == "fix" and req:                   # a Fix it button in Check setup: fix, then check again
        from .doctor import apply_fix, run_doctor
        try:
            ok, msg = apply_fix(cfg, req.get("fix"))
        except Exception as e:
            log.exception("fix %s failed", req.get("fix"))
            ok, msg = False, f"The fix stopped early ({e}). Running Setup again repairs most things."
        log.info("fix %s: %s", req.get("fix"), msg)
        run_doctor(config.load(), first=[{"status": "ok" if ok else "warn", "msg": msg, "detail": "", "key": "fix",
                                          "fix": "", "fix_label": ""}])
        control.write_result(req["id"], "fix", ok=ok, msg=msg)


def cmd_panel(args):
    from . import panel
    setup_logging(args.verbose, "panel.log")
    _app_id()
    panel.run(config.load())


def cmd_open_dashboard(args):
    cfg = config.load()
    url = control.logger_url(cfg, "/" + (f"#/{args.page}" if args.page else ""))
    if control.logger_status(cfg):
        control.open_window(url, cfg)
    else:   # logger off: the panel can host a read-only dashboard
        from . import panel
        panel.run(cfg)


def cmd_dashboard(args):
    from . import server
    setup_logging(args.verbose, "viewer.log")
    cfg = config.load()
    url = control.logger_url(cfg, "/")
    try:
        handle = server.serve(cfg, lan=False)
    except OSError:
        print("The dashboard is already running - opening it.")
        control.open_window(url, cfg)
        return
    print(f"Dashboard: {url}  (Ctrl+C to stop)")
    control.open_window(url, cfg)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        handle.stop()


STORE_NAMES = {"steam": "Steam", "epic": "Epic Games", "gog": "GOG", "ubisoft": "Ubisoft Connect", "ea": "EA app",
               "xbox": "Xbox app", "battlenet": "Battle.net", "riot": "Riot Games", "rockstar": "Rockstar Games",
               "amazon": "Amazon Games", "wargaming": "Wargaming", "custom": "Your own folders"}


def cmd_games(args):
    from . import detect
    cfg = config.load()
    libs = detect.scan_libraries(cfg)
    by = {}
    for g in libs:
        by.setdefault(g.source, []).append(g)
    if getattr(args, "short", False):       # for setup: one line per store, then the Steam library folders
        for src, gs in sorted(by.items(), key=lambda kv: -len(kv[1])):
            names = sorted({g.name for g in gs}, key=str.lower)
            more = f" and {len(names) - 6} more" if len(names) > 6 else ""
            print(f"{STORE_NAMES.get(src, src)}: {len(gs)} ({', '.join(names[:6])}{more})")
        steam = detect.steam_libraries()
        if steam:
            print("Steam libraries: " + ", ".join(steam))
        print(f"TOTAL {len(libs)}")
        return 0
    for src, gs in sorted(by.items()):
        print(f"\n{STORE_NAMES.get(src, src).upper()} ({len(gs)})")
        for g in sorted(gs, key=lambda g: g.name.lower()):
            print(f"  {g.name:<45} {g.root}")
    print(f"\n{len(libs)} games. Missing one? Add its folder in the dashboard's Settings page.")


def cmd_configure(args):
    """Change settings from setup: key=value pairs (validated like the Settings page), and --add-game-dir."""
    cfg = config.load()
    changes = {}
    for pair in args.pairs:
        if "=" not in pair:
            print(f"Not key=value: {pair}")
            return 2
        k, v = pair.split("=", 1)
        changes[k.strip()] = v.strip()
    if args.add_game_dir:
        dirs = list(cfg.get("extra_game_dirs") or [])
        for d in args.add_game_dir:
            d = os.path.normpath(d.strip().strip('"'))
            if os.path.isdir(d) and d.lower() not in [x.lower() for x in dirs]:
                dirs.append(d)
        changes["extra_game_dirs"] = dirs
    if not changes:
        return 0
    try:
        config.update(cfg, changes)
    except ValueError as e:
        print(e)
        return 2
    return 0


def cmd_hwsetup(args):
    """Set HWiNFO's logging hotkey automatically (setup). Prints the combo; exit 1 when it has to be done by hand."""
    from . import hwinfo, hwsetup
    setup_logging(args.verbose, "setup-hwinfo.log")
    cfg = config.load()
    mine = hwsetup.existing_combo()
    if mine:                                    # HWiNFO already has a logging hotkey: GameLogger presses that one
        if mine != cfg.get("hwinfo_hotkey"):
            config.update(cfg, {"hwinfo_hotkey": mine})
        print(f"         HWiNFO already uses {mine} as its logging hotkey, so GameLogger will press that.", flush=True)
        return 0
    exe = hwinfo.HWiNFO(cfg, {}).find_exe()
    if not exe:
        print("HWiNFO64 not found")
        return 1
    combo = hwsetup.auto_hotkey(cfg, exe, say=lambda m: print("         " + m, flush=True))
    if combo:
        print(f"         HWiNFO took {combo} as its logging hotkey.", flush=True)
        return 0
    print("         Couldn't set it automatically, so it's a quick job by hand instead.", flush=True)
    return 1


def cmd_features(args):
    """What this PC has and which parts of the app it shows (setup's summary; --json for the full detail)."""
    from . import features, store
    cfg = config.load()
    try:
        store.init()                        # sessions say whether HWiNFO has reported the connector's pins
    except Exception:
        pass
    d = features.detail(cfg, refresh=True)
    if getattr(args, "json", False):
        import json
        print(json.dumps(d, indent=1))
        return 0
    pc = d.get("pc") or {}
    gpu = pc.get("gpu_name") or "not found"
    if pc.get("vram_mb"):
        gpu += f" ({round(pc['vram_mb'] / 1024)} GB)"
    print(f"Graphics card: {gpu}")
    print(f"Processor:     {pc.get('cpu_name') or 'not found'}")
    if pc.get("ram_gb"):
        print(f"Memory:        {pc['ram_gb']} GB")
    shown = [f["label"] for f in d["features"] if f["shown"]]
    hidden = [f["label"] for f in d["features"] if not f["shown"]]
    print("SHOWN " + ("; ".join(shown) if shown else "-"))
    print("HIDDEN " + ("; ".join(hidden) if hidden else "-"))
    return 0


def cmd_reprocess(args):
    from . import processor, store
    setup_logging(args.verbose)
    cfg = config.load()
    store.init()
    n = processor.reprocess_all(cfg)
    print(f"Re-analysed {n} sessions.")


def cmd_sensors(args):
    from . import parse_hwinfo, processor, sensors
    folder = paths.SESSIONS / args.session
    p = processor._find(str(folder), "hwinfo.csv")
    if not p:
        print("No hwinfo.csv in", folder)
        return
    tmp, is_tmp = processor._gunzip_tmp(p)
    hw = parse_hwinfo.parse(tmp)
    mapping, gpu = sensors.find_columns(hw)
    print(f"{len(hw.columns)} columns, {len(hw.times)} samples, main GPU group: {gpu}")
    for m in sensors.METRICS:
        e = mapping.get(m[0])
        print(f"  {m[0]:<16} {'-' if e is None else (e.label if not isinstance(e, tuple) else 'mean of per-core columns')}")
    if is_tmp:
        os.remove(tmp)


def cmd_doctor(args):
    from .doctor import run_doctor
    setup_logging(args.verbose, "doctor.log")
    items = run_doctor(config.load())
    return 1 if any(i["status"] == "fail" for i in items) else 0


def cmd_hotkey(args):
    """Show or set the HWiNFO logging hotkey GameLogger presses (used by setup). Exit 3 = current one is unsafe."""
    cfg = config.load()
    if not args.combo:
        print(cfg["hwinfo_hotkey"])
        try:
            winapi.check_hotkey(cfg["hwinfo_hotkey"])
            return 0
        except ValueError as e:
            print(e)
            return 3
    try:
        config.update(cfg, {"hwinfo_hotkey": args.combo})
    except ValueError as e:
        print(e)
        return 2
    print(cfg["hwinfo_hotkey"])
    return 0


def cmd_on(args):
    """Ask the admin agent (scheduled task) to start everything."""
    control.set_enabled(True, reason="turned on")
    ok = control.run_task(control.TASK_AGENT)
    print("GameLogger is starting." if ok else "Couldn't start the GameLogger task - run Hamiltons GameLogger Setup again.")
    return 0 if ok else 1


def cmd_off(args):
    """Close GameLogger, PresentMon and HWiNFO (still starts again at next sign-in). Needs admin rights."""
    setup_logging(args.verbose, "agent.log")
    closed = control.stop_everything(config.load())
    print("Closed: " + (", ".join(closed) if closed else "nothing was running"))
    return 0


def cmd_assets(args):
    from . import assets
    print(assets.build())


def main():
    for stream in (sys.stdout, sys.stderr):     # Windows consoles/pipes use cp1252 etc.: show '?' instead of crashing
        try:
            stream.reconfigure(errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(prog="gamelogger", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd")
    r = sub.add_parser("run")
    r.add_argument("--no-tray", action="store_true")
    a = sub.add_parser("agent")
    a.add_argument("--autostart", action="store_true")
    a.add_argument("--no-tray", action="store_true")
    sub.add_parser("panel")
    o = sub.add_parser("open-dashboard")
    o.add_argument("page", nargs="?", default="")
    sub.add_parser("dashboard")
    sub.add_parser("doctor")
    sub.add_parser("on")
    hk = sub.add_parser("hotkey")
    hk.add_argument("combo", nargs="?", default="")
    sub.add_parser("off")
    gm = sub.add_parser("games")
    gm.add_argument("--short", action="store_true")
    cf = sub.add_parser("configure")
    cf.add_argument("pairs", nargs="*")
    cf.add_argument("--add-game-dir", action="append", default=[])
    sub.add_parser("hwsetup")
    ft = sub.add_parser("features")
    ft.add_argument("--json", action="store_true")
    sub.add_parser("reprocess")
    sub.add_parser("assets")
    s = sub.add_parser("sensors")
    s.add_argument("session")
    args = ap.parse_args()
    for k in ("no_tray", "autostart"):
        if not hasattr(args, k):
            setattr(args, k, False)
    if args.cmd in (None, "panel"):
        return cmd_panel(args)
    if args.cmd == "run":
        setup_logging(args.verbose)
    rc = {"run": cmd_run, "agent": cmd_agent, "open-dashboard": cmd_open_dashboard, "dashboard": cmd_dashboard,
          "doctor": cmd_doctor, "hotkey": cmd_hotkey, "on": cmd_on, "off": cmd_off, "games": cmd_games, "reprocess": cmd_reprocess,
          "configure": cmd_configure, "hwsetup": cmd_hwsetup, "features": cmd_features,
          "sensors": cmd_sensors, "assets": cmd_assets}[args.cmd](args)
    return rc if isinstance(rc, int) else 0


if __name__ == "__main__":
    sys.exit(main())
