"""Afterburner safety for Clock sweep, stability tests and Apply, on anyone's PC.

The rules (build plan, "Afterburner safety rules"):
- Before a test, read what Afterburner has applied right now. It must be one of the user's saved slots, or stock
  clocks. Anything else (unsaved tweaks) and the test doesn't start: we never guess what to put back.
- The test runs in a slot that has never been saved, or one the user chose to lend. Never one holding a profile.
- Afterwards exactly what was applied before goes back: that slot, or stock clocks at their own power limit.
- The power limit and voltage are never changed.
- Apply saves a result only into a slot the user picks, never over a saved profile unless they said so.
"""
import os
import sys

import afterburner as ab

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.append(_ROOT)
from gamelogger import abprofile  # noqa: E402

UNSAVED_MSG = ("Your current MSI Afterburner settings aren't saved in any profile slot, so Clock sweep couldn't put "
               "them back exactly afterwards. In Afterburner, save them to a profile slot (click the save icon, then a "
               "number), or press Reset to go back to stock. Then start again.")
NOT_RUNNING_MSG = ("MSI Afterburner isn't running, so Clock sweep can't see what you have applied. Open Afterburner, "
                   "then start again.")
NO_FREE_MSG = ("All five of your Afterburner profile slots hold profiles, and Clock sweep needs one to test in. Pick "
               "one for it to borrow in Clock sweep, Setup & limits (it's put back exactly afterwards), then start again.")
CORE_MARGIN_MHZ = 15             # one V/F curve step: Apply suggests this far below the limit found


def snapshot():
    """What Afterburner has applied now: {'slot', 'stock', 'power', 'mem'} - raises if it can't be read."""
    det = abprofile.detect() or {}
    cur = abprofile.live()
    if not det.get("running") or not cur:
        raise RuntimeError(NOT_RUNNING_MSG)
    offs = cur.get("offsets") or []
    core = cur.get("core")
    stock = (all(abs(o) <= abprofile.TOL_MHZ for o in offs) and not cur.get("mem")
             and (core in (None, 0) or core >= 1000000))
    return {"slot": det.get("slot"), "also": det.get("also") or [], "stock": bool(stock and not det.get("slot")),
            "power": cur.get("power"), "mem": cur.get("mem")}


def plan(cfg, log=print):
    """Decide base, scratch and restore for this run and write them into cfg. Call while Afterburner is running,
    before it's closed for the backup. Raises with a plain message when the test mustn't start."""
    snap = snapshot()
    if snap["slot"]:
        base = restore = int(snap["slot"])
        what = "Profile %d" % base
    elif snap["stock"]:
        base = restore = "stock"
        what = "stock clocks"
    else:
        raise RuntimeError(UNSAVED_MSG)
    saved = ab.saved_slots()
    lent = cfg.get("lend_slot")                  # only set when the user chose a slot to lend
    if lent and int(lent) in range(1, 6) and int(lent) != base:
        scratch = int(lent)
    else:
        free = [n for n in range(5, 0, -1) if n not in saved]
        if not free:
            raise RuntimeError(NO_FREE_MSG)
        scratch = free[0]
    cfg.update(base_profile=base, work_slot=scratch, restore_profile=restore, ab_power=snap.get("power"))
    log("Starting from %s (what's applied now), testing in empty Profile %d, then putting %s back afterwards."
        % (what, scratch, what))
    return cfg


def pending_record(cfg, backup, folder, **extra):
    """What pending_restore.json holds, with absolute paths so boot_restore can work before anyone signs in."""
    rec = {"backup": backup, "profile": cfg.get("restore_profile"), "scratch": cfg.get("work_slot"),
           "power": cfg.get("ab_power"), "folder": folder, "cfg": ab.cfg_path()}
    rec.update({k: v for k, v in extra.items() if v is not None})
    return rec


def restore_from_record(p, log=print):
    return ab.restore(p["backup"], p.get("profile") or "stock", log=log, scratch=p.get("scratch"), power=p.get("power"))


def save_result(target_slot, base, curve_delta=0, from_mv=0.0, mem_mhz=None, overwrite=False, log=print):
    """Apply: save a found setting into the slot the user picked (base = what the test started from), then apply it.
    Refuses to replace a saved profile unless overwrite is True. Afterburner must already be closed and backed up."""
    t = int(target_slot)
    if t not in range(1, 6):
        raise ValueError("Pick a profile slot from 1 to 5 to save it in")
    if t in ab.saved_slots() and not overwrite:
        raise ValueError("Profile %d already holds one of your profiles. Tick Replace it to overwrite it, or pick "
                         "an empty slot." % t)
    if t == base:
        # replacing the profile the test started from (it's back to its pre-test contents): shift it in place
        _shift_in_place(t, curve_delta, from_mv, mem_mhz)
    else:
        ab.write_slot(t, base, curve_delta=curve_delta, from_mv=from_mv, mem_mhz=mem_mhz)
    log("  Starting Afterburner on Profile %d..." % t)
    if not ab.start(t):
        raise RuntimeError("Afterburner did not start")
    return t


def _shift_in_place(slot, curve_delta, from_mv, mem_mhz):
    c = ab.Cfg(ab.cfg_path())
    sec = "Profile%d" % slot
    vf = c.get(sec, "VFCurve")
    if vf and curve_delta:
        c.set(sec, "VFCurve", ab.Curve(vf).shifted(curve_delta, from_mv).to_hex())
    elif curve_delta:
        cur = int(c.get(sec, "CoreClkBoost") or 0)
        cur = 0 if cur >= 1000000 else cur
        c.set(sec, "CoreClkBoost", str(cur + int(curve_delta * 1000)))
    if mem_mhz is not None:
        c.set(sec, "MemClkBoost", str(int(round(mem_mhz * 1000))))
    c.save()


def suggested(found_value, what):
    """The value Apply offers: one curve step below a core limit; memory and XBAR as found."""
    if what == "core" and found_value and found_value > CORE_MARGIN_MHZ:
        return found_value - CORE_MARGIN_MHZ
    return found_value
