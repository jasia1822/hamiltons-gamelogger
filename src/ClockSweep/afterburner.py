"""MSI Afterburner control: read/write the GPU profile .cfg, shift the V/F curve, set the VRAM offset,
and restart Afterburner on a chosen profile.

The .cfg is only edited while Afterburner is closed (it rewrites the file when it exits).
VFCurve blob (Format=2): 12-byte header (uint32 version, uint32 point count, uint32 reserved), then one
12-byte record per point: float voltage_mV, float base_MHz, float offset_MHz. Effective clock = base + offset.
"""
import os
import shutil
import struct
import subprocess
import sys
import time

NOWIN = 0x08000000  # CREATE_NO_WINDOW: no console flash for tasklist/taskkill/nvidia-smi

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the GameLogger folder
if _ROOT not in sys.path:
    sys.path.append(_ROOT)
from gamelogger import apps  # noqa: E402  (finds Afterburner wherever it's installed)

AB_DIR = apps.afterburner_dir() or os.path.join(apps.PFX, "MSI Afterburner")
AB_EXE = os.path.join(AB_DIR, "MSIAfterburner.exe")
CURVE_KEYS = ("PowerLimit", "CoreClkBoost", "VFCurve", "MemClkBoost", "CoreVoltageBoost")


# ---------------------------------------------------------------- cfg file
def cfg_path():
    """The profile file for the card in use. Never falls back to a file left from another card."""
    p = apps.afterburner_profile_cfg()
    if not p:
        raise RuntimeError("Couldn't find MSI Afterburner's profile file for this graphics card. Open Afterburner "
                           "once (and save any profile) so it creates it, then try again.")
    return p


class Cfg:
    """Line-preserving INI editor (keeps CRLF, encoding and key order)."""

    def __init__(self, path):
        self.path = path
        raw = open(path, "rb").read()
        if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
            self.enc = "utf-16"
        else:
            self.enc = "cp1252"
        text = raw.decode(self.enc)
        self.nl = "\r\n" if "\r\n" in text else "\n"
        self.lines = text.split(self.nl)

    def _find(self, section, key=None):
        sec_start = None
        for i, ln in enumerate(self.lines):
            s = ln.strip()
            if s.startswith("[") and s.endswith("]"):
                if sec_start is not None:
                    return sec_start, i, None
                if s[1:-1].lower() == section.lower():
                    sec_start = i
                continue
            if sec_start is not None and key is not None and "=" in ln:
                if ln.split("=", 1)[0].strip().lower() == key.lower():
                    return sec_start, None, i
        if sec_start is not None:
            return sec_start, len(self.lines), None
        return None, None, None

    def sections(self):
        return [ln.strip()[1:-1] for ln in self.lines if ln.strip().startswith("[") and ln.strip().endswith("]")]

    def get(self, section, key, default=None):
        _, _, idx = self._find(section, key)
        if idx is None:
            return default
        return self.lines[idx].split("=", 1)[1]

    def set(self, section, key, value):
        start, end, idx = self._find(section, key)
        if start is None:
            raise KeyError("Section [%s] not in %s" % (section, self.path))
        if idx is not None:
            self.lines[idx] = "%s=%s" % (key, value)
        else:
            ins = end
            while ins > start + 1 and self.lines[ins - 1].strip() == "":
                ins -= 1
            self.lines.insert(ins, "%s=%s" % (key, value))

    def remove(self, section, key):
        _, _, idx = self._find(section, key)
        if idx is not None:
            del self.lines[idx]

    def keys(self, section):
        """Key names of a section, in file order."""
        start, end, _ = self._find(section)
        if start is None:
            return []
        out = []
        for ln in self.lines[start + 1:end]:
            if "=" in ln and not ln.strip().startswith(("[", ";")):
                out.append(ln.split("=", 1)[0].strip())
        return out

    def add_section(self, name):
        """Add an empty [name] at the end of the file (a profile slot Afterburner has never saved)."""
        if name in self.sections():
            return
        end = len(self.lines)
        while end > 0 and self.lines[end - 1] == "":
            end -= 1
        self.lines[end:end] = ["[%s]" % name]

    def save(self):
        data = self.nl.join(self.lines).encode(self.enc)
        tmp = self.path + ".sweep-tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, self.path)


# ---------------------------------------------------------------- V/F curve
class Curve:
    def __init__(self, hexstr):
        self.raw = bytearray(bytes.fromhex(hexstr.strip()))
        self.version, self.count, self.reserved = struct.unpack_from("<III", self.raw, 0)
        if not (0 < self.count <= 1000) or 12 + self.count * 12 > len(self.raw):
            raise ValueError("Unrecognised VFCurve layout (count=%s)" % self.count)
        self.points = [list(struct.unpack_from("<fff", self.raw, 12 + i * 12)) for i in range(self.count)]

    def to_hex(self):
        b = bytearray(self.raw)
        for i, (v, f, o) in enumerate(self.points):
            struct.pack_into("<fff", b, 12 + i * 12, v, f, o)
        return b.hex().upper()

    def shifted(self, delta_mhz, from_mv=0.0, to_mv=None):
        c = Curve(self.to_hex())
        for p in c.points:
            v = p[0]
            if v <= 0:
                continue
            if v >= from_mv and (to_mv is None or v <= to_mv):
                p[2] += delta_mhz
        return c

    def target_at(self, mv):
        """Effective MHz (base+offset) of the nearest point at or below mv."""
        best = None
        for v, f, o in self.points:
            if 0 < v <= mv:
                best = f + o
        return best

    def summary(self, volts=(850, 900, 950, 1000, 1050)):
        return {v: (round(self.target_at(v)) if self.target_at(v) else None) for v in volts}

    def flatten_at(self, max_mv):
        """Return a copy of the curve clamped flat above max_mv at max_mv's effective MHz."""
        max_mv = float(max_mv)
        cap_mhz = self.target_at(max_mv)
        if cap_mhz is None:
            raise ValueError("No curve point at or below %s mV" % max_mv)
        c = Curve(self.to_hex())
        for p in c.points:
            if p[0] > max_mv:
                p[2] = cap_mhz - p[1]
        return c

    def points_in(self, lo_mv=825.0, hi_mv=1090.0):
        """Return rounded V/F points within [lo_mv, hi_mv] for UI plotting."""
        return [
            {"mv": round(v, 1), "base": round(f), "offset": round(o), "mhz": round(f + o)}
            for v, f, o in self.points
            if lo_mv <= v <= hi_mv
        ]


# ---------------------------------------------------------------- process control
def _pids(image="MSIAfterburner.exe"):
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq " + image, "/FO", "CSV", "/NH"],
                         capture_output=True, text=True, creationflags=NOWIN).stdout
    pids = []
    for ln in out.splitlines():
        parts = [p.strip('"') for p in ln.split('","')]
        if len(parts) > 1 and parts[0].lower() == image.lower():
            try:
                pids.append(int(parts[1]))
            except ValueError:
                pass
    return pids


def running():
    return bool(_pids())


def close(timeout=25):
    """Ask Afterburner to exit (it saves its cfg on exit), force only if it ignores the request."""
    pids = _pids()
    if not pids:
        return True
    for pid in pids:
        subprocess.run(["taskkill", "/PID", str(pid)], capture_output=True, creationflags=NOWIN)
    t0 = time.time()
    while time.time() - t0 < timeout:
        time.sleep(1)
        if not _pids():
            time.sleep(1.5)
            return True
    for pid in _pids():
        subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, creationflags=NOWIN)
    time.sleep(2)
    return not _pids()


def start(profile=None, settle_s=12):
    """Start Afterburner on a saved slot, or with no slot (profile None or "stock"): it then keeps what's applied,
    or applies the user's own start-up settings if they have that switched on."""
    if profile in (None, "", "stock"):
        subprocess.Popen([AB_EXE], cwd=AB_DIR)
    else:
        subprocess.Popen([AB_EXE, "-Profile%d" % int(profile)], cwd=AB_DIR)
    time.sleep(settle_s)
    return running()


# ---------------------------------------------------------------- high-level
BACKUP_ROOT = os.path.join(_ROOT, "data", "afterburner-backups")


def backup_all(reason="backup", keep=30):
    """Copy Afterburner's whole Profiles folder (every card's file) into data\\afterburner-backups\\<time>-<reason>.
    Done before every change, so "Put my Afterburner profiles back" can always undo GameLogger."""
    src = os.path.join(AB_DIR, "Profiles")
    if not os.path.isdir(src):
        return None
    tag = "".join(ch for ch in str(reason) if ch.isalnum() or ch == "-")[:30] or "backup"
    dst = os.path.join(BACKUP_ROOT, "%s-%s" % (time.strftime("%Y%m%d-%H%M%S"), tag))
    n = 2
    while os.path.exists(dst):
        dst = os.path.join(BACKUP_ROOT, "%s-%s-%d" % (time.strftime("%Y%m%d-%H%M%S"), tag, n))
        n += 1
    shutil.copytree(src, dst)
    olds = sorted(d for d in os.listdir(BACKUP_ROOT) if os.path.isdir(os.path.join(BACKUP_ROOT, d)))
    first = [d for d in olds[:1]]                       # the very first backup is the PC as it was: always kept
    for d in olds[1:-keep] if len(olds) > keep + 1 else []:
        if d not in first:
            shutil.rmtree(os.path.join(BACKUP_ROOT, d), ignore_errors=True)
    return dst


def list_backups():
    if not os.path.isdir(BACKUP_ROOT):
        return []
    return sorted((d for d in os.listdir(BACKUP_ROOT) if os.path.isdir(os.path.join(BACKUP_ROOT, d))), reverse=True)


def restore_all(name=None, log=print):
    """Put a whole-folder backup back (newest if name is None): closes Afterburner, copies the files, starts it again."""
    names = list_backups()
    if not names:
        raise RuntimeError("There are no Afterburner backups yet")
    name = name or names[0]
    if name not in names:
        raise ValueError("No such backup")
    src = os.path.join(BACKUP_ROOT, name)
    log("Putting your Afterburner profiles back from the backup of %s..." % name[:15])
    if not close():
        raise RuntimeError("Afterburner would not close, so nothing was changed")
    backup_all("before-putting-back")
    dst = os.path.join(AB_DIR, "Profiles")
    for fn in os.listdir(src):
        shutil.copy2(os.path.join(src, fn), os.path.join(dst, fn))
    ok = start(None)
    log("Done. Afterburner is running again." if ok else "Done, but Afterburner didn't start - start it yourself.")
    return bool(ok)


def backup(dest_dir, tag="backup"):
    src = cfg_path()
    backup_all(tag)
    os.makedirs(dest_dir, exist_ok=True)
    dst = os.path.join(dest_dir, "afterburner-%s.cfg" % tag)
    shutil.copy2(src, dst)
    return src, dst


def restore(backup_file, profile, log=print, scratch=None, power=None):
    """Put the profile file back and re-apply exactly what was applied before the test:
    profile N = the saved slot it matched; "stock" = stock clocks at the user's own power limit (applied through the
    scratch slot first, then the original file goes back so the scratch slot is empty again)."""
    if profile == "stock":
        log("Putting back stock clocks (at your own power limit), then your profile file...")
    else:
        log("Restoring Afterburner profiles from backup and applying Profile%d..." % int(profile))
    # check everything before closing Afterburner: a missing backup used to leave it closed
    if not backup_file or not os.path.isfile(backup_file):
        log("WARNING: the backup %s is missing - Afterburner left as it is." % backup_file)
        return False
    try:
        dst = cfg_path()
    except Exception as e:
        log("WARNING: Afterburner's profile file wasn't found (%s) - Afterburner left as it is." % e)
        return False
    if not close():
        log("WARNING: Afterburner would not close cleanly - skipping overwrite to avoid corrupting profiles.")
        return False
    if profile == "stock" and scratch:
        try:
            write_slot(int(scratch), "stock", power_pct=power)
            if start(int(scratch)):
                time.sleep(2)
            close()
        except Exception as e:
            log("!! Couldn't apply stock clocks first (%s) - putting the file back anyway." % e)
            close()
    again = None if profile == "stock" else profile
    try:
        shutil.copy2(backup_file, dst)
    except OSError as e:
        log("WARNING: could not put the backup back (%s) - restarting Afterburner as it is." % e)
        start(again)
        return False
    ok = start(again)
    log(("Afterburner restarted on %s." % ("stock clocks" if profile == "stock" else "Profile%d" % int(profile)))
        if ok else "WARNING: Afterburner did not restart - start it yourself.")
    return bool(ok)


def template_section(cfg, exclude=None):
    """A saved section to copy keys from (Startup first, then any profile), or None in a file with nothing saved.
    exclude: the test slot itself, which is never its own template."""
    for sec in ["Startup"] + ["Profile%d" % n for n in range(1, 6)]:
        if sec != exclude and sec in cfg.sections() and cfg.keys(sec):
            return sec
    return None


def saved_slots(cfg=None):
    """Profile slot numbers that hold something the user saved."""
    cfg = cfg or Cfg(cfg_path())
    return [n for n in range(1, 6) if "Profile%d" % n in cfg.sections() and cfg.keys("Profile%d" % n)]


def write_slot(slot, base_profile, curve_delta=0, from_mv=0.0, to_mv=None, mem_mhz=None, power_pct=None, flatten_mv=None, zero_offsets=False):
    """Copy [Profile<base>] (or Startup/section name) into [Profile<slot>] with the requested changes. Afterburner must be closed."""
    cfg = Cfg(cfg_path())
    if base_profile == "stock":                 # stock clocks: start from any saved section with every offset zeroed
        base = template_section(cfg, exclude="Profile%d" % slot)
        zero_offsets = True
    else:
        base = base_profile if (isinstance(base_profile, str) and not base_profile.isdigit()) else ("Profile%d" % int(base_profile))
        if base not in cfg.sections():
            raise KeyError("Afterburner has no [%s] saved" % base)
    dst = "Profile%d" % slot
    if base == dst:
        raise ValueError("The test slot can't be the profile it starts from")
    if dst not in cfg.sections():               # a slot never saved: create it from the base's own keys (fans etc.)
        cfg.add_section(dst)
        if base:
            for k in cfg.keys(base):
                cfg.set(dst, k, cfg.get(base, k))
        else:
            cfg.set(dst, "Format", "2")
    vals = ({k: cfg.get(base, k) for k in CURVE_KEYS} if base else
            {"PowerLimit": None, "CoreClkBoost": "0", "VFCurve": None, "MemClkBoost": "0", "CoreVoltageBoost": None})
    info = {}
    if vals.get("VFCurve"):
        curve = Curve(vals["VFCurve"])
        if zero_offsets:
            for p in curve.points:
                p[2] = 0.0
        if curve_delta:
            curve = curve.shifted(curve_delta, from_mv, to_mv)
        if flatten_mv is not None:
            curve = curve.flatten_at(float(flatten_mv))
            info["flatten_mv"] = float(flatten_mv)
            cap = curve.target_at(float(flatten_mv))
            if cap is not None:
                info["cap_mhz"] = round(cap)
        vals["VFCurve"] = curve.to_hex()
        info["curve"] = curve.summary()
    elif zero_offsets or curve_delta:           # plain core offset (no curve saved): zero first, then the step
        cur = 0 if zero_offsets else int(vals.get("CoreClkBoost") or 0)
        if cur >= 1000000:                      # Afterburner's "curve mode" marker without a curve
            cur = 0
        vals["CoreClkBoost"] = str(cur + int(curve_delta * 1000))
    if zero_offsets:
        vals["MemClkBoost"] = "0"
        if vals.get("CoreVoltageBoost") is not None:
            vals["CoreVoltageBoost"] = "0"
    if mem_mhz is not None:
        vals["MemClkBoost"] = str(int(round(mem_mhz * 1000)))
    if power_pct:
        vals["PowerLimit"] = str(int(power_pct))
    info["mem_offset"] = int(vals.get("MemClkBoost") or 0) // 1000
    info["power_pct"] = vals.get("PowerLimit")
    for k, v in vals.items():
        if v is not None:
            cfg.set(dst, k, v)
        else:
            cfg.remove(dst, k)
    cfg.save()
    return info


def apply(slot, base_profile, log=print, **changes):
    log("  Closing Afterburner...")
    if not close():
        raise RuntimeError("Afterburner would not close")
    info = write_slot(slot, base_profile, **changes)
    log("  Starting Afterburner on Profile%d..." % slot)
    if not start(slot):
        raise RuntimeError("Afterburner did not start")
    return info


def apply_permanent_core(base_profile, curve_delta, from_mv=0.0, ref_cfg_file=None, log=print):
    """Permanently shift [Profile<base_profile>]'s V/F curve (reading the baseline curve from ref_cfg_file if
    provided so applying a sweep twice doesn't double-shift) and restart Afterburner on that profile."""
    log("  Closing Afterburner...")
    if not close():
        raise RuntimeError("Afterburner would not close")
    cfg = Cfg(cfg_path())
    sec = "Profile%d" % int(base_profile)
    if sec not in cfg.sections():
        raise KeyError("Afterburner has no [%s] saved" % sec)
    src = Cfg(ref_cfg_file) if (ref_cfg_file and os.path.exists(ref_cfg_file)) else cfg
    if sec not in src.sections():
        src = cfg
    vf = src.get(sec, "VFCurve")
    if vf:
        curve = Curve(vf)
        if curve_delta:
            curve = curve.shifted(curve_delta, from_mv)
        cfg.set(sec, "VFCurve", curve.to_hex())
    elif curve_delta:
        cur = int(src.get(sec, "CoreClkBoost") or 0)
        cfg.set(sec, "CoreClkBoost", str(cur + int(curve_delta * 1000)))
    cfg.save()
    log("  Starting Afterburner on %s..." % sec)
    if not start(int(base_profile)):
        raise RuntimeError("Afterburner did not start")


def apply_permanent_vram(base_profile, mem_mhz, log=print):
    """Permanently update [Profile<base_profile>]'s MemClkBoost and restart Afterburner on that profile."""
    log("  Closing Afterburner...")
    if not close():
        raise RuntimeError("Afterburner would not close")
    cfg = Cfg(cfg_path())
    sec = "Profile%d" % int(base_profile)
    if sec not in cfg.sections():
        raise KeyError("Afterburner has no [%s] saved" % sec)
    cfg.set(sec, "MemClkBoost", str(int(round(mem_mhz * 1000))))
    cfg.save()
    log("  Starting Afterburner on %s..." % sec)
    if not start(int(base_profile)):
        raise RuntimeError("Afterburner did not start")
