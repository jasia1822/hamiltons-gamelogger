"""Self-test. Prints a checklist, saves data/logs/doctor.txt (to share) and doctor.json (read by setup and the panel).

Every check is guarded on its own, and the report is always written, so one odd result can never hide the rest."""
import json
import re
import time
import traceback

from . import context, control, detect, hwinfo, parse_hwinfo, paths, presentmon, sensors, winapi

OK, BAD, WARN = "ok", "fail", "warn"
TAG = {OK: "[ OK ]", BAD: "[FAIL]", WARN: "[WARN]"}

HOTKEY_HELP = """In HWiNFO: open the Sensors window, click Configure (the cog), General tab, Sensor Logging:
tick 'Enable Toggling Hot Key', click in the box and press {hk}, then OK.
If HWiNFO says it failed to register the hotkey, pick another combo (two of Ctrl/Alt/Shift plus a key)
and enter the same one in GameLogger's Settings."""

# Fix it buttons in Check setup. "setup" and "settings" are done by the panel itself (Setup asks Windows for admin
# rights in the usual way); the rest need admin rights, so the agent does them and then runs the check again.
FIX_LABELS = {
    "setup": "Repair: run Setup again",
    "settings": "Open Settings",
    "hotkey": "Set it up for me",
    "hwinfo_window": "Fix it",
    "hwinfo_poll": "Set it to 2 seconds",
}
AGENT_FIXES = ("hotkey", "hwinfo_window", "hwinfo_poll")
SENSORS_ONLY = {"SensorsOnly": 1, "ShowWelcomeAndProgress": 0, "OpenSystemSummary": 0}


def apply_fix(cfg, name):
    """Do one of the agent's fixes. Returns (ok, message for the top of the next check). Run with GameLogger off."""
    from . import config, hwsetup
    if name not in AGENT_FIXES:
        return False, "That fix isn't one GameLogger knows."
    hw = hwinfo.HWiNFO(cfg, {})
    if not hw.exe:
        return False, "HWiNFO64 isn't installed, so there was nothing to set. Use Repair to install it."
    if name == "hotkey":
        try:
            winapi.check_hotkey(cfg["hwinfo_hotkey"])
        except ValueError:
            config.update(cfg, {"hwinfo_hotkey": hwsetup.FALLBACKS[0]})
        was_running = hw.running()
        combo = hwsetup.auto_hotkey(cfg, hw.exe)
        if not was_running:
            hw.close()                          # it opened HWiNFO to test the combo: GameLogger is off, so close it
        if combo:
            return True, f"Fixed: HWiNFO's logging hotkey is now {combo}, the same one GameLogger presses."
        return False, ("HWiNFO's hotkey couldn't be set by itself. Follow the steps under 'HWiNFO isn't logging' below "
                       "(it's two clicks in HWiNFO's settings).")
    # the INI fixes: HWiNFO writes its whole INI back when it closes normally, so end it without saving first
    if hw.running():
        hw.close(only_ours=False)
        for _ in range(20):
            if not hw.running():
                break
            time.sleep(0.5)
    try:
        if name == "hwinfo_window":
            hw.write_settings(SENSORS_ONLY)
            return True, "Fixed: HWiNFO now opens straight to its Sensors window."
        hw.write_poll_ms(2000)
        config.update(cfg, {"hwinfo_poll_ms": 2000})
        return True, "Fixed: HWiNFO now records every 2 seconds."
    except (OSError, ValueError) as e:
        return False, f"Couldn't change HWiNFO's settings ({e}). Running Setup again can repair HWiNFO."


def run_doctor(cfg, first=None):
    items = list(first or [])

    def out(status, msg, detail=None, key="", fix=None):
        items.append({"status": status, "msg": msg, "detail": str(detail or ""), "key": key,
                      "fix": fix or "", "fix_label": FIX_LABELS.get(fix or "", "")})
        try:
            print(f"{TAG[status]} {msg}")
            for d in str(detail or "").splitlines():
                print("        " + d)
        except Exception:
            pass

    def guarded(name, fn):
        try:
            fn()
        except Exception as e:
            out(WARN, f"The {name} check stopped early: {e}", traceback.format_exc(limit=3))

    state = {"running": None, "logger_on": False}

    def basics():
        out(OK if winapi.IS_WINDOWS else BAD, "Windows")
        out(OK if winapi.is_admin() else BAD, "Running with admin rights",
            None if winapi.is_admin() else "Run the check from the GameLogger window (Check setup), or run Hamiltons GameLogger Setup again.",
            key="admin", fix=None if winapi.is_admin() else "setup")
        for mod, need in (("psutil", True), ("numpy", True), ("pystray", False), ("PIL", False)):
            try:
                __import__(mod)
                out(OK, f"Python package {mod}")
            except ImportError:
                out(BAD if need else WARN, f"Python package {mod} is missing", "Run Hamiltons GameLogger Setup again.", fix="setup")

    def tasks():
        if not winapi.IS_WINDOWS:
            return
        missing = [t for t in (control.TASK_AGENT, control.TASK_AUTOSTART, control.TASK_PANEL, control.TASK_DASHBOARD)
                   if not control.task_exists(t)]
        out(OK if not missing else BAD, "Scheduled tasks installed" if not missing else "Some scheduled tasks are missing",
            ", ".join(missing) + " - run Hamiltons GameLogger Setup again." if missing else None, key="tasks",
            fix="setup" if missing else None)
        b = control.find_browser(cfg.get("app_browser", "auto"))
        out(OK if b else WARN, f"App windows open with {b}" if b else "Chrome/Edge not found - the dashboard opens in your default browser")

    def games():
        det = detect.Detector(cfg)
        by = {}
        for g in det.libraries:
            by[g.source] = by.get(g.source, 0) + 1
        out(OK if det.libraries else WARN, f"Game libraries: {len(det.libraries)} games found",
            ", ".join(f"{k}: {v}" for k, v in sorted(by.items())) or "None found - add your games folder in Settings.",
            fix=None if det.libraries else "settings")
        running = det.match(detect.snapshot_processes())
        state["running"] = running
        state["logger_on"] = control.logger_status(cfg) is not None
        if state["logger_on"]:
            out(WARN, "GameLogger is switched on - skipping the hotkey test",
                "Switch it off in the GameLogger window, then run the check again.")
        elif running:
            out(WARN, "A game is running: " + ", ".join(m.game.name for m in running.values()),
                "Close it for the HWiNFO hotkey test.")

    def hwinfo_check():
        try:
            winapi.check_hotkey(cfg["hwinfo_hotkey"])
        except ValueError as e:
            out(WARN, f"The HWiNFO hotkey {cfg['hwinfo_hotkey']} isn't a safe choice", str(e), fix="hotkey")
        hw = hwinfo.HWiNFO(cfg, {})
        out(OK if hw.exe else BAD, f"HWiNFO64 found: {hw.exe}" if hw.exe else "HWiNFO64 not found",
            None if hw.exe else "Run Hamiltons GameLogger Setup again (it installs HWiNFO), or install HWiNFO64 (free) from hwinfo.com.",
            key="hwinfo", fix=None if hw.exe else "setup")
        if not (hw.exe and winapi.IS_WINDOWS and not state["running"] and not state["logger_on"]):
            return
        was_running = hw.running()
        try:
            ok = hw.ensure_logging()
            out(OK if hw.running() else BAD, "HWiNFO is running" + (" (opened by GameLogger)" if not was_running else ""))
            win = hw.sensors_window_open()
            out(OK if win else WARN, "HWiNFO's Sensors window is open" if win else "HWiNFO opened without its Sensors window",
                None if win else "In HWiNFO's settings tick 'Sensors-only' so it opens straight to the sensors.",
                fix=None if win else "hwinfo_window")
            if not ok:
                out(BAD, "HWiNFO isn't logging", HOTKEY_HELP.format(hk=cfg["hwinfo_hotkey"]), key="hotkey", fix="hotkey")
                return
            time.sleep(7)                   # let a few samples land so the polling interval can be measured
            old = hw.rotate()
            if not (old and hw.current_log and hw.current_log != old):
                out(BAD, "The logging hotkey didn't toggle logging", HOTKEY_HELP.format(hk=cfg["hwinfo_hotkey"]),
                    key="hotkey", fix="hotkey")
                return
            out(OK, f"The logging hotkey {cfg['hwinfo_hotkey']} works", key="hotkey")
            time.sleep(1)
            try:
                log_ = parse_hwinfo.parse(old)
                summ, _ = sensors.summarise(log_, cfg)
                iv = log_.sample_interval_s
                if iv > 0:
                    out(OK if iv <= 2.1 else WARN, f"HWiNFO records every {iv:.1f} s",
                        None if iv <= 2.1 else "Set the polling period to 1000-2000 ms in HWiNFO for useful graphs.",
                        fix=None if iv <= 2.1 else "hwinfo_poll")
                found = sorted(summ["metrics"])
                missing = [m[0] for m in sensors.METRICS if m[0] not in summ["metrics"] and not m[0].startswith("lim_")]
                out(OK, f"{len(found)} sensors recognised", ", ".join(found))
                if missing:
                    out(WARN, f"{len(missing)} sensors not in the log", ", ".join(missing) +
                        "\nFine if your hardware doesn't have them; otherwise check they aren't hidden in HWiNFO.")
                groups = {c.group for c in log_.columns}
                risky = []
                smart = [g for g in groups if g.lower().startswith("s.m.a.r.t")]
                spd = [g for g in groups if re.search(r"(?i)\bDIMM\b|\bSPD\b", g)]
                if smart:
                    risky.append(f"drive S.M.A.R.T. ({len(smart)} drive{'s' if len(smart) > 1 else ''})")
                if spd:
                    risky.append(f"memory SPD/PMIC ({len(spd)} stick{'s' if len(spd) > 1 else ''})")
                if any(re.search(r"(?i)\bEC\b|embedded controller", g) for g in groups):
                    risky.append("embedded controller")
                if risky:
                    out(OK, "HWiNFO polls sensors that cause hitches on some PCs: " + ", ".join(risky),
                        "Usually harmless. If you ever get stutter that goes away with HWiNFO closed, switch those sensors "
                        "off in HWiNFO's settings or set its polling period to 2000 ms (GameLogger works fine with that).")
            except Exception as e:
                out(WARN, f"Couldn't read the test log yet ({e})")
            hw.discard(old)
        finally:
            try:
                hw.stop()
                if not was_running and cfg.get("close_hwinfo_when_off", True):
                    hw.close()
            except Exception:
                pass

    def presentmon_check():
        pm = presentmon.find_exe(cfg)
        out(OK if pm else BAD, f"PresentMon found: {pm}" if pm else "PresentMon not found",
            None if pm else "Run Hamiltons GameLogger Setup again (it puts PresentMon back), or put PresentMon-x.y.z-x64.exe in tools.",
            key="presentmon_found", fix=None if pm else "setup")
        if not (pm and winapi.IS_WINDOWS and not state["logger_on"]):
            return
        paths.ensure_dirs()
        test = paths.LOGS / "presentmon_test.csv"
        if test.exists():
            test.unlink()
        # the same capture a game session uses: frames must be readable while PresentMon is still running,
        # or the live view's frame graphs stay empty
        cap = presentmon.Capture(pm, test, None, session_name="GameLoggerDoctor")
        if not cap.start():
            out(BAD, "PresentMon test capture failed", cap.error, key="presentmon")
            return
        hdr, rows = "", 0
        try:
            time.sleep(3)
            with open(test, encoding="utf-8-sig", errors="replace") as f:     # read while PresentMon still writes
                lines = [ln for ln in f.read().splitlines() if ln.strip()]
            hdr = next((ln for ln in lines if "msbetweenpresents" in ln.lower()), "")
            rows = max(0, len(lines) - 1)
        except OSError:
            pass
        finally:
            cap.stop()
        if cap.mode == "pipe" and hdr and rows:
            out(OK, "PresentMon test capture worked, and frames can be read live",
                f"{rows} frames in 3 s. Columns: " + hdr[:240] + ("..." if len(hdr) > 240 else ""), key="presentmon")
        elif test.exists() and test.stat().st_size > 0:
            out(WARN, "PresentMon works, but only after a game closes",
                "The live view won't show frame graphs while you play (the session analysis is unaffected). "
                "Updating PresentMon (run Hamiltons GameLogger Setup again) usually fixes it.", key="presentmon", fix="setup")
        else:
            out(BAD, "PresentMon test capture didn't record any frames",
                "Is anything on screen moving? Run the check again with a window animating.", key="presentmon")

    def gpu():
        reg = context.gpu_registry()
        smi = context.nvidia_snapshot() if reg.get("gpu_make") in ("nvidia", None) else {}
        ctx = dict(reg, **(smi or {}))
        if not ctx:
            out(WARN, "Couldn't read which graphics card this is", "Driver changes won't be spotted between sessions.")
            return
        bits = [f"driver {ctx['driver']}"] if ctx.get("driver") else []
        if ctx.get("vram_total_mb"):
            bits.append(f"{ctx['vram_total_mb'] / 1024:.0f} GB video memory")
        if ctx.get("power_limit_w"):
            bits.append(f"power limit {ctx['power_limit_w']:g} W")
        if ctx.get("rebar") is not None:
            bits.append("Resizable BAR " + ("on" if ctx["rebar"] else "off"))
        out(OK, f"Graphics card: {ctx.get('gpu_name') or 'found'}" + (": " + ", ".join(bits) if bits else ""))

    try:
        for name, fn in (("basic", basics), ("scheduled task", tasks), ("game library", games),
                         ("HWiNFO", hwinfo_check), ("PresentMon", presentmon_check), ("graphics card", gpu)):
            guarded(name, fn)
    finally:
        report = "\n".join(f"{TAG[i['status']]} {i['msg']}" +
                           ("".join("\n        " + d for d in i["detail"].splitlines()) if i["detail"] else "")
                           for i in items)
        try:
            paths.ensure_dirs()
            (paths.LOGS / "doctor.txt").write_text(report, encoding="utf-8")
            (paths.LOGS / "doctor.json").write_text(json.dumps({"ts": time.time(), "items": items}), encoding="utf-8")
            print(f"\nSaved to {paths.LOGS / 'doctor.txt'}")
        except Exception:
            pass
    return items
