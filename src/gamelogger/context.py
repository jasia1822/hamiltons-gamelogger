"""Snapshot of things that change performance between sessions: graphics card and driver, video memory, power limit,
PCIe link, Resizable BAR, game + upscaler DLL versions. Everything here is READ-ONLY - game folders are only listed.

The graphics card's name, driver and video memory come from the Windows registry, so any make works (NVIDIA, AMD,
Intel). On NVIDIA cards nvidia-smi adds the power limit, PCIe link and Resizable BAR.

Nothing here runs while you play: nvidia-smi briefly wakes the driver (a known cause of a hitch in some games) and the
folder scan reads the disk, so both run after the game has closed. While the game runs only its exe version is read."""
import logging
import os
import platform
import re
import shutil

from . import winapi

log = logging.getLogger("gamelogger.context")

DLSS_DLLS = {
    "nvngx_dlss.dll": "DLSS Super Resolution",
    "nvngx_dlssg.dll": "DLSS Frame Generation",
    "nvngx_dlssd.dll": "DLSS Ray Reconstruction",
    "libxess.dll": "XeSS",
    "amd_fidelityfx_dx12.dll": "FSR (DX12)",
}
MOD_MARKERS = {
    "optiscaler.ini": "OptiScaler",
    "reshade.ini": "ReShade",
    "ue4ss.dll": "UE4SS",
    "dxgi.dll": "dxgi.dll proxy (ReShade/OptiScaler/other)",
    "winmm.dll": "winmm.dll proxy",
    "version.dll": "version.dll proxy",
}


DISPLAY_CLASS = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
NOT_A_GPU = re.compile(r"(?i)basic (display|render)|microsoft|virtual|parsec|remote|indirect|idd|spacedesk|displaylink|citrix|vmware|"
                       r"hyper-v|sunshine|meta |oculus|steam streaming|duet|splashtop|luminon")
_gpu_cache = {"t": 0.0, "v": None}


def _nvidia_driver(v):
    """Windows' 32.0.15.6094 -> NVIDIA's 560.94 (the last five digits of the last two parts)."""
    digits = "".join(v.split(".")[-2:])
    return f"{digits[-5:-2]}.{digits[-2:]}" if len(digits) >= 5 and digits.isdigit() else v


def gpu_registry(max_age=60):
    """The main graphics card from the registry (the one with the most video memory): name, driver, VRAM, make."""
    import time
    if _gpu_cache["v"] is not None and time.time() - _gpu_cache["t"] < max_age:
        return dict(_gpu_cache["v"])
    try:
        import winreg
    except ImportError:
        return {}
    best = None
    try:
        root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, DISPLAY_CLASS)
    except OSError:
        return {}
    with root:
        i = 0
        while True:
            try:
                sub = winreg.EnumKey(root, i)
            except OSError:
                break
            i += 1
            if not sub.isdigit():
                continue
            try:
                with winreg.OpenKey(root, sub) as k:
                    def val(n):
                        try:
                            return winreg.QueryValueEx(k, n)[0]
                        except OSError:
                            return None
                    name = str(val("DriverDesc") or "").strip()
                    if not name or NOT_A_GPU.search(name):
                        continue
                    mem = val("HardwareInformation.qwMemorySize")
                    if mem is None:
                        mem = val("HardwareInformation.MemorySize")
                    if isinstance(mem, bytes):
                        mem = int.from_bytes(mem[:8], "little")
                    mem = int(mem or 0) if not isinstance(mem, str) else 0
                    drv = str(val("DriverVersion") or "")
                    prov = str(val("ProviderName") or "")
                    make = ("nvidia" if re.search(r"(?i)nvidia", name + prov) else "amd" if re.search(r"(?i)amd|radeon|advanced micro", name + prov)
                            else "intel" if re.search(r"(?i)intel", name + prov) else "")
                    if make == "nvidia":
                        drv = _nvidia_driver(drv)
                    elif make == "amd":
                        drv = str(val("RadeonSoftwareVersion") or val("ReleaseVersion") or drv).split("-")[0].strip() or drv
                    cand = {"gpu_name": name, "driver": drv or None, "vram_total_mb": round(mem / 1048576) if mem > 0 else None,
                            "gpu_make": make or None}
                    if best is None or (mem or 0) > (best.get("_mem") or 0):
                        best = dict(cand, _mem=mem)
            except OSError:
                continue
    if not best:
        return {}
    best.pop("_mem", None)
    out = {k: v for k, v in best.items() if v}
    _gpu_cache.update(t=time.time(), v=out)
    return dict(out)


# what a driver update is called in a session's "changes" (the card's make, as it was then)
DRIVER_LABELS = ("NVIDIA driver", "AMD driver", "Intel driver", "Graphics driver")


def driver_label(ctx):
    make = (ctx or {}).get("gpu_make")
    if not make and re.search(r"(?i)nvidia|geforce|\brtx\b|\bgtx\b", str((ctx or {}).get("gpu_name") or "")):
        make = "nvidia"
    return {"nvidia": "NVIDIA driver", "amd": "AMD driver", "intel": "Intel driver"}.get(make or "", "Graphics driver")


def _smi():
    exe = shutil.which("nvidia-smi") or os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "System32", "nvidia-smi.exe")
    return exe if os.path.isfile(exe) else None


def _query(exe, fields):
    rc, out = winapi.run_quiet([exe, "--query-gpu=" + ",".join(fields), "--format=csv,noheader,nounits"], timeout=15)
    if rc != 0 or not out.strip():
        return None
    vals = [v.strip() for v in out.strip().splitlines()[0].split(",")]
    return dict(zip(fields, vals)) if len(vals) == len(fields) else None


def _num(v):
    try:
        return round(float(v), 1)
    except (TypeError, ValueError):
        return None


def nvidia_snapshot():
    exe = _smi()
    if not exe:
        return {}
    d = _query(exe, ["name", "driver_version", "vbios_version", "power.limit", "power.default_limit", "power.max_limit",
                     "pcie.link.gen.max", "pcie.link.width.max", "pcie.link.width.current", "clocks.max.graphics",
                     "clocks.max.memory"])
    if d is None:   # an unknown field fails the whole query - retry with the basics
        d = _query(exe, ["name", "driver_version", "power.limit"]) or {}
    out = {
        "gpu_name": d.get("name"), "driver": d.get("driver_version"), "vbios": d.get("vbios_version"),
        "power_limit_w": _num(d.get("power.limit")), "power_default_w": _num(d.get("power.default_limit")),
        "power_max_w": _num(d.get("power.max_limit")),
        "pcie_gen_max": _num(d.get("pcie.link.gen.max")), "pcie_width_max": _num(d.get("pcie.link.width.max")),
        "pcie_width_now": _num(d.get("pcie.link.width.current")),   # the width doesn't drop at idle (the speed does)
    }
    # Resizable BAR: BAR1 is the full VRAM size when it's on, 256 MB when off
    rc, txt = winapi.run_quiet([exe, "-q", "-d", "MEMORY"], timeout=15)
    m = re.search(r"BAR1 Memory Usage\s*\n\s*Total\s*:\s*(\d+)\s*MiB", txt or "")
    if m:
        out["bar1_mib"] = int(m.group(1))
        out["rebar"] = int(m.group(1)) > 1024
    return {k: v for k, v in out.items() if v is not None}


def scan_game_folder(root, max_depth=6, max_files=20000):
    """DLSS/XeSS/FSR DLL versions and mod markers found in the game folder."""
    dlls, mods = {}, set()
    if not root or not os.path.isdir(root):
        return dlls, sorted(mods)
    base = root.rstrip("\\/").count(os.sep)
    seen = 0
    for dirpath, dirnames, filenames in os.walk(root):
        if dirpath.count(os.sep) - base >= max_depth:
            dirnames[:] = []
        for f in filenames:
            seen += 1
            fl = f.lower()
            if fl in DLSS_DLLS:
                v = winapi.file_version(os.path.join(dirpath, f)) or "present"
                label = DLSS_DLLS[fl]
                if label not in dlls or _vkey(v) > _vkey(dlls[label]):
                    dlls[label] = v
            elif fl in MOD_MARKERS:
                mods.add(MOD_MARKERS[fl])
        if seen > max_files:
            break
    return dlls, sorted(mods)


def _vkey(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or "")) or (0,)


def quick(main_exe_path=None):
    """The cheap part, taken while the game starts: Windows build, the graphics card (registry) and the game's exe version."""
    ctx = {"windows": platform.version()}
    try:
        ctx.update(gpu_registry())
    except Exception as e:
        log.warning("graphics card lookup failed: %s", e)
    if main_exe_path:
        ctx["game_exe_version"] = winapi.file_version(main_exe_path)
    return {k: v for k, v in ctx.items() if v is not None}


def after_game(game, exe_path=None):
    """nvidia-smi (NVIDIA cards), game-folder scan, NVIDIA driver profile, and RenoDX/Luma HDR mod scan after the game closes."""
    ctx = {}
    is_nv = True
    try:
        from . import hwlimits
        is_nv = hwlimits.gpu_info().get("vendor") == "nvidia"
    except Exception:
        pass
    if is_nv:
        try:
            ctx.update(nvidia_snapshot())
        except Exception as e:
            log.warning("nvidia-smi failed: %s", e)
    if not ctx.get("gpu_name"):            # not NVIDIA (or nvidia-smi failed): the registry still names the card
        try:
            ctx.update({k: v for k, v in gpu_registry().items() if k not in ctx})
        except Exception as e:
            log.warning("graphics card lookup failed: %s", e)
    try:
        dlls, mods = scan_game_folder(game.root)
        ctx["upscaler_dlls"] = dlls
        ctx["mods_detected"] = mods
    except Exception as e:
        log.warning("game folder scan failed: %s", e)
    if is_nv:
        try:
            from . import nvprofile
            nvp = nvprofile.read_profile(exe_path)
            if nvp.get("available"):
                ctx["nv_profile"] = {
                    "profile_name": nvp.get("profile_name"),
                    "has_game_profile": nvp.get("has_game_profile"),
                    "summary": nvp.get("summary") or {},
                }
        except Exception as e:
            log.debug("NVIDIA profile snapshot failed: %s", e)
    try:
        from . import hdrmod
        hm = hdrmod.scan(game.root)
        if hm.get("found"):
            ctx["hdr_mod"] = {
                "primary": hm.get("primary"),
                "peak_nits": hm.get("peak_nits"),
                "paper_white_nits": hm.get("paper_white_nits"),
                "ui_nits": hm.get("ui_nits"),
            }
    except Exception as e:
        log.debug("HDR mod scan failed: %s", e)
    return {k: v for k, v in ctx.items() if v is not None}


def snapshot(game, main_exe_path=None):
    ctx = quick(main_exe_path)
    ctx.update(after_game(game, main_exe_path))
    return ctx
