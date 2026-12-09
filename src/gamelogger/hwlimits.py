"""Sensible temperature limits and Clock sweep ceilings for the hardware in this PC.

People run anything from GTX 10 to RTX 50 cards and Intel or AMD CPUs, so nothing here is tuned to one PC. The card's memory
type decides its VRAM limits (it differs inside a series: a 3080 has GDDR6X, a 3060 GDDR6), the CPU family decides
the CPU limit. Standard library only, so the Clock sweep engine can import it too. Numbers are listed in the
the build plan for checking.
"""
import re

try:
    import winreg
except ImportError:
    winreg = None

# memory type -> (warn °C, serious °C, sweep stop °C); RTX 20 and older don't report a memory temperature at all
MEM_LIMITS = {
    "GDDR7": (94, 100, 96),
    "GDDR6X": (100, 106, 104),
    "GDDR6": (92, 98, 96),
    "GDDR5X": (90, 96, 94),
    "GDDR5": (90, 96, 94),
}
MEM_THROTTLE = {"GDDR7": 105, "GDDR6X": 110, "GDDR6": 100, "GDDR5X": 100, "GDDR5": 100}

# largest core-offset step a Clock sweep may try, per series (the find-my-limit test stops at the first crash anyway)
CORE_CEILING = {10: 200, 16: 200, 20: 200, 30: 250, 40: 300, 50: 450}

_GDDR6X = re.compile(r"\b(3070 ?ti|3080|3090|4070|4080|4090)\b", re.I)
_GDDR6X_NOT = re.compile(r"\b4070\b.*\bgddr6\b(?!x)", re.I)      # the later RTX 4070 GDDR6 version


def gpu_series(name):
    """10 / 16 / 20 / 30 / 40 / 50 from 'NVIDIA GeForce RTX 3080 Ti', or None."""
    m = re.search(r"\b(?:GTX|RTX)\s*(\d{4})", name or "", re.I)
    if not m:
        return None
    n = int(m.group(1))
    if 1000 <= n < 1100:
        return 10
    if 1600 <= n < 1700:
        return 16
    s = n // 1000 * 10
    return s if s in (20, 30, 40, 50) else None


def memory_type(name):
    """The card's video memory type from its model name ('GDDR6X'), or None if unknown."""
    s = gpu_series(name)
    n = name or ""
    if s is None and re.search(r"(?i)radeon", n):        # AMD (the AMD edition)
        if re.search(r"(?i)vega|radeon vii", n):
            return None                                 # HBM2: no GDDR limits apply
        if re.search(r"(?i)\bRX\s*[45]\d0\b", n):
            return "GDDR5"                              # RX 470 / 480 / 570 / 580 / 590
        if re.search(r"(?i)\bRX\s*\d{4}\b", n):
            return "GDDR6"                              # RX 5000, 6000, 7000 and 9000 series
        return None
    if s == 50:
        return "GDDR6" if re.search(r"\b5050\b", n) else "GDDR7"
    if s in (30, 40):
        if _GDDR6X.search(n) and not _GDDR6X_NOT.search(n):
            return "GDDR6X"
        return "GDDR6"
    if s == 20:
        return "GDDR6"
    if s == 16:
        return "GDDR6" if re.search(r"super|ti|1650 ?gddr6", n, re.I) else "GDDR5"
    if s == 10:
        return "GDDR5X" if re.search(r"\b1080\b", n) else "GDDR5"
    return None


def gpu_vendor(name):
    """'nvidia' / 'amd' / 'intel' from a card's name, or None."""
    n = name or ""
    if gpu_series(n) or re.search(r"(?i)nvidia|geforce|quadro|titan", n):
        return "nvidia"
    if re.search(r"(?i)radeon|\bamd\b", n):
        return "amd"
    if re.search(r"(?i)intel|\barc\b", n):
        return "intel"
    return None


def gpu_info(name=None):
    """{'name', 'vendor', 'series', 'memory', 'rtx', 'frame_gen', 'multi_frame_gen', 'hotspot_sensor'} for the card in
    use: the NVIDIA card nvidia-smi reports, otherwise the biggest card Windows lists (an AMD Radeon in the AMD edition).
    'series' is only ever set for NVIDIA cards."""
    if name is None:
        try:
            from . import apps
        except ImportError:
            import apps                     # imported from the Clock sweep engine
        g = apps.nvidia_gpus()
        name = g[0]["name"] if g else ""
        if not name:
            try:
                from . import context       # not from the Clock sweep engine (NVIDIA only, and nothing to add there)
                name = context.gpu_registry().get("gpu_name") or ""
            except Exception:
                name = ""
    s = gpu_series(name)
    return {"name": name, "vendor": gpu_vendor(name), "series": s, "memory": memory_type(name), "rtx": bool(s and s >= 20),
            "frame_gen": bool(s and s >= 40), "multi_frame_gen": s == 50,
            "hotspot_sensor": bool(s and 20 <= s <= 40)}


def sweep_limits(name=None):
    """Clock sweep / stability stop limits for this card: {'mem_junction_c', 'hotspot_c', 'gpu_c', 'max_core_shift_mhz'}.
    A limit is None where the card has no such sensor (RTX 50 has no hot spot reading; RTX 20 and older no VRAM one)."""
    g = gpu_info(name)
    mem = MEM_LIMITS.get(g["memory"] or "")
    return {
        "mem_junction_c": mem[2] if (mem and (g["series"] or 0) >= 30) else None,
        "hotspot_c": 102 if g["hotspot_sensor"] else None,
        "gpu_c": 88,
        "max_core_shift_mhz": CORE_CEILING.get(g["series"] or 0, 200),
    }


def mem_temp_advice(mt, name=None):
    """(level, title, detail) for a VRAM junction peak, or None if it's unremarkable for this card's memory."""
    g = gpu_info(name)
    lim = MEM_LIMITS.get(g["memory"] or "")
    if not lim or mt is None:
        return None
    warn, serious, _ = lim
    thr = MEM_THROTTLE.get(g["memory"], 105)
    if mt >= serious:
        return ("serious", f"GPU memory junction hit {mt:.0f} °C",
                f"{g['memory']} starts throttling around {thr} °C. Check the airflow over the card.")
    if mt >= warn:
        return ("warning", f"GPU memory junction reached {mt:.0f} °C", "Fine, but worth watching with a big memory offset.")
    return None


# ---------------------------------------------------------------- CPU
def cpu_name():
    """'AMD Ryzen 7 9800X3D 8-Core Processor' / 'Intel(R) Core(TM) i9-10900K CPU @ 3.70GHz' from Windows, or ''."""
    if winreg is None:
        return ""
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            return str(winreg.QueryValueEx(k, "ProcessorNameString")[0]).strip()
    except OSError:
        return ""


def cpu_short(name=None):
    """'Ryzen 7 9800X3D' / 'Core i9-10900K' / 'Core Ultra 7 265K' for messages."""
    n = name if name is not None else cpu_name()
    n = re.sub(r"\((R|TM)\)", "", n, flags=re.I)
    m = re.search(r"(Ryzen\s+\d\s+\w+|Core\s+Ultra\s+\d\s+\w+|Core\s+i\d-\w+)", n, re.I)
    return re.sub(r"\s+", " ", m.group(1)).strip() if m else (n.split("@")[0].strip() or "CPU")


def cpu_limit(name=None):
    """(limit °C, vendor) - the temperature where this CPU starts pulling its clocks back."""
    n = (name if name is not None else cpu_name()) or ""
    if re.search(r"\bAMD\b|Ryzen", n, re.I):
        if re.search(r"Ryzen\s+\d\s+7\d{3}X3D", n, re.I):
            return 89, "amd"
        if re.search(r"Ryzen\s+\d\s+5\d{3}", n, re.I):
            return 90, "amd"
        return 95, "amd"
    if re.search(r"Core\s*\(?TM\)?\s*Ultra|Core Ultra", n, re.I):
        return 105, "intel"
    if re.search(r"Intel", n, re.I):
        return 100, "intel"
    return 95, ""


def cpu_temp_advice(ct, name=None):
    """(level, title, detail) for a CPU temperature peak, or None."""
    if ct is None:
        return None
    lim, vendor = cpu_limit(name)
    short = cpu_short(name)
    boost = "PBO and boost start" if vendor == "amd" else "turbo boost starts"
    if ct >= lim - 3:
        return ("serious", f"CPU hit {ct:.0f} °C", f"The {short}'s limit is about {lim} °C, where {boost} pulling clocks back.")
    if ct >= lim - 10:
        return ("info", f"CPU peaked at {ct:.0f} °C", None)
    return None
