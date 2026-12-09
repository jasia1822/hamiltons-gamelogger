"""Switching MSI Afterburner profiles: per game (your choice, off unless you turn it on) and as the connector
emergency fallback (guard.py).

Afterburner applies a saved slot when it's started with -Profile1..-Profile5; with Afterburner already running, the
new copy hands the switch to the running one and exits. GameLogger's logger runs as admin, so this needs no UAC
prompt. Nothing here edits Afterburner's profile file: it only asks Afterburner to apply a slot you saved yourself,
and abprofile.detect() confirms the switch from Afterburner's live settings.

Per-game choices live in the 'ab_auto' setting: {game_key: {"on": bool, "slot": N}}.
After a connector emergency the 'ab_lock' setting holds what happened; while it's set, games don't switch profiles
on start or switch back on exit, so the safe profile stays applied until you clear it on the game page."""
import json
import logging
import os
import subprocess
import threading
import time

from . import abprofile, apps, store

log = logging.getLogger("gamelogger.abswitch")

SLOTS = (1, 2, 3, 4, 5)
_lock = threading.Lock()
NOWIN = 0x08000000


def _load(key, default):
    try:
        v = store.get_setting(key)
        return json.loads(v) if v else default
    except Exception:
        return default


def choices():
    d = _load("ab_auto", {})
    return d if isinstance(d, dict) else {}


def choice(game_key):
    c = choices().get(game_key) or {}
    slot = c.get("slot")
    return {"on": bool(c.get("on")) and slot in SLOTS, "slot": slot if slot in SLOTS else None}


def set_choice(game_key, on, slot):
    if slot is not None:
        slot = int(slot)
        if slot not in SLOTS:
            raise ValueError("Pick a profile from 1 to 5")
    if on and slot is None:
        raise ValueError("Pick which profile to use first")
    d = choices()
    d[game_key] = {"on": bool(on), "slot": slot}
    store.set_setting("ab_auto", json.dumps(d))
    return choice(game_key)


# ------------------------------------------------------------------ emergency lock
def lock_state():
    d = _load("ab_lock", None)
    return d if isinstance(d, dict) and d.get("ts") else None


def set_lock(info):
    store.set_setting("ab_lock", json.dumps(dict(info, ts=info.get("ts") or time.time())))


def clear_lock():
    store.set_setting("ab_lock", "")


# ------------------------------------------------------------------ applying a slot
def slot_labels():
    """[{slot, label, saved}] - the slots saved in Afterburner, named from GameLogger's 'profile N' notes."""
    try:
        saved = abprofile.saved_slots()
    except Exception:
        saved = {}
    notes = {}
    try:
        for p in store.profiles():
            nm = (p.get("name") or "").lower()
            if nm.startswith("profile ") and nm[8:].isdigit():
                desc = (p.get("description") or "").strip()
                if desc and not desc.lower().startswith("msi afterburner profile"):
                    notes[int(nm[8:])] = desc
    except Exception:
        pass
    return [{"slot": n, "label": notes.get(n, ""), "saved": n in saved} for n in SLOTS]


def current_slot():
    try:
        d = abprofile.detect()
    except Exception:
        return {"running": False, "slot": None}
    return d


def _matches_slot(cur, slot):
    return cur.get("slot") == slot or slot in (cur.get("also") or [])


def apply(slot, why="", wait_s=12.0, reapply=False):
    """Ask the running Afterburner to apply a saved slot, then confirm it from its live settings. reapply: send the
    switch even when that slot is already applied (a harmless way to check switching works).
    -> {"ok": bool, "slot": N, "was": N or None, "error": str}"""
    slot = int(slot)
    if slot not in SLOTS:
        return {"ok": False, "slot": slot, "error": "No such profile slot"}
    with _lock:
        before = current_slot()
        if not before.get("running"):
            return {"ok": False, "slot": slot, "was": None, "error": "MSI Afterburner isn't running"}
        if _matches_slot(before, slot) and not reapply:
            return {"ok": True, "slot": slot, "was": slot, "already": True}
        ab_exe = apps.afterburner_exe()
        if not ab_exe or not os.path.isfile(ab_exe):
            return {"ok": False, "slot": slot, "was": before.get("slot"), "error": "MSI Afterburner isn't installed"}
        log.info("Afterburner: applying Profile %d (%s)", slot, why or "requested")
        for attempt in (1, 2):
            try:
                subprocess.Popen([ab_exe, "-Profile%d" % slot], cwd=os.path.dirname(ab_exe), creationflags=NOWIN)
            except OSError as e:
                return {"ok": False, "slot": slot, "was": before.get("slot"), "error": f"Couldn't start Afterburner: {e}"}
            t0 = time.time()
            while time.time() - t0 < wait_s / 2:
                time.sleep(1.0)
                now = current_slot()
                if _matches_slot(before, slot) and time.time() - t0 < 3:
                    continue                    # re-applying the same slot: give Afterburner a moment first
                if _matches_slot(now, slot):
                    log.info("Afterburner: Profile %d applied", slot)
                    return {"ok": True, "slot": slot, "was": before.get("slot")}
            log.warning("Afterburner: Profile %d not confirmed after attempt %d", slot, attempt)
        return {"ok": False, "slot": slot, "was": before.get("slot"),
                "error": "Afterburner didn't confirm the switch (its live settings don't match the saved slot)"}


# ------------------------------------------------------------------ game start / end (called by the watcher)
def on_game_start(watcher, s):
    """Switch to the game's chosen slot, if you turned that on for it. Runs in its own thread: the switch takes a
    few seconds and the recording shouldn't wait for it."""
    c = choice(s.game.key)
    if not c["on"]:
        return
    lk = lock_state()
    if lk:
        with s.lock:
            s.meta["ab_switch"] = {"to": c["slot"], "skipped": "connector emergency lock"}
        log.warning("Afterburner: not switching for %s - the connector emergency lock is on", s.game.name)
        return

    def run():
        r = apply(c["slot"], why=f"{s.game.name} started")
        info = {"to": c["slot"], "from": r.get("was"), "ok": bool(r.get("ok")), "at": round(time.time() - s.meta["start_ts"], 1)}
        if r.get("already"):
            info["already"] = True
        if not r.get("ok"):
            info["error"] = r.get("error")
            try:
                watcher.notify("GameLogger: profile switch failed",
                               f"Couldn't switch Afterburner to Profile {c['slot']} for {s.game.name}: {r.get('error')}")
            except Exception:
                pass
        ended = False
        with s.lock:
            s.meta["ab_switch"] = info
            ended = bool(s.meta.get("end_ts"))
        if ended:
            if info.get("ok") and not info.get("already") and info.get("from") and not lock_state():
                now = current_slot()
                if _matches_slot(now, info["to"]):
                    rr = apply(info["from"], why=f"{s.game.name} already closed")
                    with s.lock:
                        info["restore"] = "ok" if rr.get("ok") else f"failed: {rr.get('error')}"
            return
        try:
            s.check_afterburner(force=True)       # tag the session with the slot that's applied now
        except Exception:
            log.exception("Afterburner re-check after switch failed")
    threading.Thread(target=run, name="ab-switch", daemon=True).start()


def on_game_end(watcher, s):
    """Put back the slot that was applied before the game started - only if we switched it, you didn't change
    it yourself meanwhile, and no connector emergency happened."""
    with s.lock:
        sw = s.meta.get("ab_switch") or {}
    if not sw.get("ok") or sw.get("already") or not sw.get("from"):
        return
    if lock_state():
        with s.lock:
            sw["restore"] = "skipped: connector emergency lock"
        return
    now = current_slot()
    if not _matches_slot(now, sw["to"]):
        with s.lock:
            sw["restore"] = "skipped: profile was changed during the game"
        log.info("Afterburner: not switching back - Profile %s is applied, not %s", now.get("slot"), sw["to"])
        return

    def run():
        r = apply(sw["from"], why=f"{s.game.name} closed")
        with s.lock:
            sw["restore"] = "ok" if r.get("ok") else f"failed: {r.get('error')}"
        if not r.get("ok"):
            try:
                watcher.notify("GameLogger: profile switch-back failed",
                               f"Couldn't put Afterburner back on Profile {sw['from']}: {r.get('error')}")
            except Exception:
                pass
    threading.Thread(target=run, name="ab-switch-back", daemon=True).start()
