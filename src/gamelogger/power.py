"""Whole-PC power from the wall, and what it costs to run.

Measured from HWiNFO where it can be: the graphics card (board power), the processor (package power), the RAM (each
DDR5 stick's PMIC reports its own power), how busy each drive was and how fast the fans and pump spun. The rest is
estimated from Settings (motherboard and chipset, fans at the speed they ran, pump, USB devices and lighting), then
the power supply's efficiency at that load is added on top to get the figure from the wall socket.

measure() runs once per session and keeps only the measured inputs. estimate() turns them into watts and pence with
the current settings, so changing your electricity price or fan count updates every session straight away."""
import json
import os
import re
import threading

import numpy as np

from . import paths

VRM_EFF = 0.90           # CPU power delivery on the motherboard: package power is what the CPU uses, not what it draws
# power-supply efficiency at 230 V by share of its rated load (80 Plus / Cybenetics typical curves)
CURVES = {
    "bronze":   [(0.0, 0.60), (0.02, 0.68), (0.05, 0.78), (0.10, 0.84), (0.20, 0.87), (0.50, 0.89), (1.00, 0.86)],
    "gold":     [(0.0, 0.62), (0.02, 0.72), (0.05, 0.82), (0.10, 0.88), (0.20, 0.915), (0.50, 0.925), (1.00, 0.905)],
    "platinum": [(0.0, 0.65), (0.02, 0.75), (0.05, 0.85), (0.10, 0.90), (0.20, 0.93), (0.50, 0.945), (1.00, 0.92)],
    "titanium": [(0.0, 0.70), (0.02, 0.80), (0.05, 0.88), (0.10, 0.92), (0.20, 0.945), (0.50, 0.96), (1.00, 0.94)],
}
# per drive: watts when idle and when flat out (what HWiNFO's "Total Activity" scales between)
DRIVE_W = {"nvme": (1.5, 6.0), "sata_ssd": (0.4, 3.0), "hdd": (1.6, 2.4), "hdd35": (4.5, 7.5)}
DRIVE_NAMES = {"nvme": "NVMe SSD", "sata_ssd": "SATA SSD", "hdd": "hard drive", "hdd35": "hard drive"}
FAN_FULL_RPM = 2000.0


def psu_efficiency(dc_w, rating_w, grade):
    pts = CURVES.get(grade, CURVES["gold"])
    x = max(0.0, float(dc_w)) / max(1.0, float(rating_w))
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return float(np.interp(min(x, 1.2), xs, ys))


# ------------------------------------------------------------------ measuring (once per session)
def _mean(v):
    v = np.asarray(v, dtype=float)
    v = v[np.isfinite(v)]
    return float(v.mean()) if v.size else None


def _drive_kind(drive_group, smart_groups):
    """'Drive: Samsung SSD 990 PRO 2TB (S7DN...) [C:]' -> nvme / sata_ssd / hdd, from its S.M.A.R.T. columns."""
    serial = re.search(r"\(([^)]+)\)", drive_group)
    names = smart_groups.get(serial.group(1)) if serial else None
    label = drive_group.split(":", 1)[-1].strip()
    if names is not None:
        if any(n.startswith("Drive Available Spare") for n in names):
            return "nvme", label
        if any(n.startswith("Drive Remaining Life") for n in names):
            return "sata_ssd", label
        return ("hdd35" if re.search(r"(?i)\b(ST[2-9]\d{3}DM|WD\d{2,}[EP]Z|3\.5)", label) else "hdd"), label
    if re.search(r"(?i)nvme|\b9[789]0 ?(pro|evo)|\bsn\d{3}|\bp[35]\b|t[57]00|\bkc3000|\bfirecuda 5", label):
        return "nvme", label
    if re.search(r"(?i)ssd", label):
        return "sata_ssd", label
    return "hdd", label


def measure(hw, series):
    """Measured inputs for the power estimate, averaged over the whole session -> dict (stored in the summary)."""
    cols = hw.columns
    out = {"gpu_w": _mean(series.get("gpu_power")) if series.get("gpu_power") is not None else None,
           "cpu_w": _mean(series.get("cpu_power")) if series.get("cpu_power") is not None else None}
    # RAM: DDR5 sticks report their own power (PMIC)
    dimm = [c for c in cols if re.match(r"(?i)^DDR\d+ DIMM", c.group) and re.match(r"(?i)^Total Power", c.name)]
    if dimm:
        v = np.nansum(np.vstack([np.where(np.isfinite(c.values), c.values, np.nan) for c in dimm]), axis=0)
        out["ram_w"] = _mean(v)
        out["ram_sticks"] = len(dimm)
    else:
        out["ram_sticks"] = len({c.group for c in cols if re.match(r"(?i)^DDR\d+ DIMM", c.group)}) or None
    # drives: how busy each one was
    smart = {}
    for c in cols:
        if c.group.startswith("S.M.A.R.T."):
            m = re.search(r"\(([^)]+)\)", c.group)
            if m:
                smart.setdefault(m.group(1), []).append(c.name)
    drives = []
    for c in cols:
        if c.group.startswith("Drive:") and re.match(r"(?i)^Total Activity", c.name):
            kind, label = _drive_kind(c.group, smart)
            act = _mean(c.values)
            drives.append({"name": re.sub(r"\s*\([^)]*\)", "", label)[:60], "kind": kind,
                           "activity": round(act, 1) if act is not None else None})
    out["drives"] = drives
    # fans on the motherboard (GPU fans are inside the graphics card's own power) and the pump
    fans, pump = [], []
    for c in cols:
        if c.unit != "RPM" or re.match(r"(?i)^(d|i)?GPU", c.group) or re.match(r"(?i)^GPU", c.name):
            continue
        m = _mean(c.values)
        if m is None or m < 150:                 # header with nothing plugged in
            continue
        (pump if re.search(r"(?i)pump|w_pump|aio", c.name) else fans).append(m)
    out["fan_rpm"] = round(float(np.mean(fans))) if fans else None
    out["fan_headers"] = len(fans)
    out["pump_rpm"] = round(float(np.mean(pump))) if pump else None
    return {k: (round(v, 2) if isinstance(v, float) else v) for k, v in out.items()}


# ------------------------------------------------------------------ estimating (with the current settings)
_cfg_cache = {"mtime": None, "cfg": None, "ver": 0}
_lock = threading.Lock()


def settings():
    """The power settings from config.json, re-read only when the file changes (cheap to call often)."""
    from . import config
    try:
        mt = os.path.getmtime(paths.CONFIG_PATH)
    except OSError:
        mt = None
    with _lock:
        if _cfg_cache["cfg"] is None or _cfg_cache["mtime"] != mt:
            try:
                with open(paths.CONFIG_PATH, encoding="utf-8") as f:
                    user = json.load(f)
            except (OSError, ValueError):
                user = {}
            c = {k: user.get(k, config.DEFAULTS[k]) for k in config.DEFAULTS
                 if k.startswith(("pc_", "psu_", "electricity_", "currency"))}
            _cfg_cache["ver"] += 1
            c["_ver"] = _cfg_cache["ver"]
            _cfg_cache.update(mtime=mt, cfg=c)
        return _cfg_cache["cfg"]


# amounts are kept in hundredths of the currency, the way the price is entered: (symbol, how a hundredth is written)
CURRENCIES = {"GBP": ("£", "p"), "EUR": ("€", "c"), "USD": ("$", "¢"), "CAD": ("$", "¢"), "AUD": ("$", "c"), "NZD": ("$", "c")}


def currency(cfg=None):
    return str((cfg or settings()).get("currency") or "GBP").strip().upper() or "GBP"


def money(minor, cfg=None, small=True):
    """45 -> '45p', 320 -> '£3.20' (or '€3.20', '$3.20'); a currency not in the list -> '3.20 SEK'."""
    if minor is None:
        return "-"
    code = currency(cfg)
    sym, unit = CURRENCIES.get(code, (None, None))
    if small and unit and abs(minor) < 100:
        return f"{minor:.1f}{unit}" if abs(minor) < 10 else f"{minor:.0f}{unit}"
    return f"{sym}{minor / 100:,.2f}" if sym else f"{minor / 100:,.2f} {code}"


def money_small(minor, cfg=None):
    """A rate such as the cost an hour or the price per kWh: '14.7p', '14.7¢', or '0.147 SEK'."""
    if minor is None:
        return "-"
    code = currency(cfg)
    sym, unit = CURRENCIES.get(code, (None, None))
    return f"{minor:.1f}{unit}" if unit else f"{minor / 100:.3f} {code}"


def fan_watts(cfg, rpm):
    """Watts for one fan: a small fixed part plus the motor, which goes with the cube of speed (fan laws)."""
    full = float(cfg.get("pc_fan_w", 2.0))
    if rpm is None:
        return round(full * 0.45, 2)              # no speed reading: about half speed
    frac = min(1.3, max(0.0, rpm / FAN_FULL_RPM))
    return round(0.15 * full + 0.85 * full * frac ** 3, 2)


def fixed_parts(p, cfg):
    """Everything except the graphics card and processor -> [{name, w, how, detail}]"""
    parts = []
    try:
        set_sticks = int(float(cfg.get("pc_ram_sticks") or 0))
    except (TypeError, ValueError):
        set_sticks = 0
    sticks = p.get("ram_sticks") or set_sticks or 2       # HWiNFO's count, else Settings (or setup), else 2
    if p.get("ram_w") is not None:
        parts.append({"name": "RAM", "w": p["ram_w"], "how": "measured",
                      "detail": f"{sticks} sticks, from their own power sensors"})
    else:
        parts.append({"name": "RAM", "w": 3.5 * sticks, "how": "estimated", "detail": f"{sticks} sticks at about 3.5 W"})
    parts.append({"name": "Motherboard and chipset", "w": float(cfg.get("pc_board_w", 15)), "how": "estimated",
                  "detail": "set in Settings"})
    dr = p.get("drives") or []
    if dr:
        w = 0.0
        for d in dr:
            lo, hi = DRIVE_W.get(d["kind"], DRIVE_W["sata_ssd"])
            w += lo + (hi - lo) * min(100.0, d.get("activity") or 0.0) / 100.0
        kinds = {}
        for d in dr:
            kinds[DRIVE_NAMES.get(d["kind"], "drive")] = kinds.get(DRIVE_NAMES.get(d["kind"], "drive"), 0) + 1
        parts.append({"name": "Drives", "w": round(w, 1), "how": "estimated",
                      "detail": ", ".join(f"{n} {k}{'s' if n > 1 else ''}" for k, n in kinds.items()) + ", by how busy they were"})
    else:
        parts.append({"name": "Drives", "w": 5.0, "how": "estimated", "detail": "no drive readings"})
    n = int(cfg.get("pc_case_fans", 4))
    if n:
        per = fan_watts(cfg, p.get("fan_rpm"))
        parts.append({"name": "Case and radiator fans", "w": round(per * n, 1), "how": "estimated",
                      "detail": f"{n} fans at about {per:.1f} W each" + (f", averaging {p['fan_rpm']:,} RPM" if p.get("fan_rpm") else "")})
    pump = float(cfg.get("pc_pump_w", 0))
    if pump:
        parts.append({"name": "Liquid cooler pump", "w": pump, "how": "estimated",
                      "detail": f"running at {p['pump_rpm']:,} RPM" if p.get("pump_rpm") else "set in Settings"})
    other = float(cfg.get("pc_other_w", 8))
    if other:
        parts.append({"name": "USB devices and lighting", "w": other, "how": "estimated", "detail": "set in Settings"})
    return parts


def estimate(p, cfg=None):
    """Watts from the wall and pence an hour for one session's measured inputs (summary['power'])."""
    if not p or p.get("gpu_w") is None:
        return None
    cfg = cfg or settings()
    parts = [{"name": "Graphics card", "w": p["gpu_w"], "how": "measured", "detail": "board power, from HWiNFO"}]
    if p.get("cpu_w") is not None:
        parts.append({"name": "Processor", "w": p["cpu_w"], "how": "measured", "detail": "package power, from HWiNFO"})
        parts.append({"name": "Processor power delivery", "w": round(p["cpu_w"] * (1 / VRM_EFF - 1), 1), "how": "estimated",
                      "detail": "losses in the motherboard's CPU power stages (about 10%)"})
    else:
        parts.append({"name": "Processor", "w": 60.0, "how": "estimated", "detail": "no package power reading"})
    parts += fixed_parts(p, cfg)
    dc = sum(x["w"] for x in parts)
    eff = psu_efficiency(dc, cfg.get("psu_watts", 850), cfg.get("psu_grade", "gold"))
    wall = dc / eff
    parts.append({"name": "Power supply losses", "w": round(wall - dc, 1), "how": "estimated",
                  "detail": f"{eff * 100:.1f}% efficient at this load ({cfg.get('psu_grade', 'gold')}, {cfg.get('psu_watts', 850)} W)"})
    price = float(cfg.get("electricity_p_per_kwh", 26.3))
    for x in parts:
        x["w"] = round(float(x["w"]), 1)
    measured = sum(x["w"] for x in parts if x["how"] == "measured")
    return {"wall_w": round(wall, 1), "dc_w": round(dc, 1), "psu_eff": round(eff, 4), "parts": parts,
            "measured_share": round(measured / wall * 100, 1) if wall else None,
            "pence_per_hour": round(wall / 1000.0 * price, 2), "price": price}


def model(p, cfg=None):
    """What the dashboard needs to draw whole-PC power second by second from the GPU and CPU power lanes."""
    cfg = cfg or settings()
    if not p or p.get("gpu_w") is None:
        return None
    const = sum(x["w"] for x in fixed_parts(p, cfg))
    return {"const_w": round(const, 1), "vrm_eff": VRM_EFF, "cpu_default_w": 60.0, "psu_watts": cfg.get("psu_watts", 850),
            "curve": CURVES.get(cfg.get("psu_grade", "gold"), CURVES["gold"]),
            "price": float(cfg.get("electricity_p_per_kwh", 26.3))}
