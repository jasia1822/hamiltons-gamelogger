"""Read-only NVIDIA Driver Profile (NVAPI DRS / nvidiaProfileInspector) snapshot per game.

Reads effective settings (game profile overriding global base profile) straight from nvapi64.dll:
  - DLSS Super Resolution override & preset (A–M / Latest)
  - DLSS Ray Reconstruction override & preset
  - DLSS Frame Generation override & MFG count
  - Resizable BAR (enabled + size limit)
  - Low Latency Mode, Max Frame Rate, V-Sync, G-SYNC, Power Management, Anisotropic Filtering

Never writes anything to the NVIDIA driver store.
"""
import ctypes
import logging
import os

from . import winapi

log = logging.getLogger("gamelogger.nvprofile")

NVAPI_SETTING_NOT_FOUND = -160
NVAPI_EXECUTABLE_NOT_FOUND = -167

FN = {
    "Initialize": 0x0150E828,
    "CreateSession": 0x0694D52E,
    "DestroySession": 0xDAD9CFF8,
    "LoadSettings": 0x375DBD6B,
    "GetBaseProfile": 0xDA8466A0,
    "FindApplicationByName": 0xEEE566B2,
    "GetProfileInfo": 0x61CD6FD6,
    "GetSetting": 0x73BF8338,
}

# Known NVAPI DRS setting IDs (verified directly against live nvapi64.dll)
_DLSS_PRESETS = {
    0: "Default", 1: "Preset A", 2: "Preset B", 3: "Preset C", 4: "Preset D",
    5: "Preset E", 6: "Preset F", 7: "Preset G", 8: "Preset H", 9: "Preset I",
    10: "Preset J", 11: "Preset K", 12: "Preset L", 13: "Preset M", 0x00FFFFFF: "Latest",
}

SETTINGS_SPEC = [
    ("dlss_sr_override", 0x10E41E01, "DLSS SR override", {
        0: "Off", 1: "On",
    }),
    ("dlss_sr_preset", 0x10E41DF3, "DLSS SR preset", _DLSS_PRESETS),
    ("dlss_sr_mode", 0x10E41DF5, "DLSS SR quality override", {
        0: "Default", 1: "Performance", 2: "Balanced", 3: "Quality", 4: "Ultra Perf", 5: "DLAA", 6: "Custom",
    }),
    ("dlss_rr_override", 0x10E41E02, "DLSS RR override", {
        0: "Off", 1: "On",
    }),
    ("dlss_rr_preset", 0x10E41DF7, "DLSS RR preset", _DLSS_PRESETS),
    ("dlss_fg_override", 0x10E41E03, "DLSS FG override", {
        0: "Off", 1: "On",
    }),
    ("dlss_fg_count", 0x10E41DF1, "DLSS FG / MFG preset", {
        0: "Default", 1: "2×", 2: "3×", 3: "4×",
    }),
    ("rebar", 0x000F00BA, "Resizable BAR", {
        0: "Disabled", 1: "Enabled",
    }),
    ("rebar_size", 0x000F00FF, "rBAR size limit", {
        0x40000000: "1 GB", 0x60000000: "1.5 GB", 0x80000000: "2 GB", 0xC0000000: "3 GB",
    }),
    ("low_latency", 0x0005F543, "Low Latency Mode", {
        0: "Off", 1: "On", 2: "Ultra",
    }),
    ("frl", 0x10835002, "Max Frame Rate", None),
    ("vsync", 0x00A879CF, "Vertical Sync", {
        0x08416747: "Force off", 0x47814940: "Force on", 0x60925292: "App controlled",
        0x18888888: "Fast", 0x32610244: "Adaptive", 0x71271021: "Adaptive (half)",
    }),
    ("gsync", 0x10A879CF, "G-SYNC mode", {
        0: "Normal", 1: "Fixed refresh", 2: "G-SYNC",
    }),
    ("power_mgmt", 0x1057EB71, "Power management", {
        0: "Adaptive", 1: "Prefer max perf", 5: "Normal",
    }),
    ("af", 0x101E61A9, "Anisotropic filtering", {
        0: "App controlled", 1: "Off", 2: "2×", 4: "4×", 8: "8×", 16: "16×",
    }),
]


class _Setting(ctypes.Structure):
    _fields_ = [
        ("version", ctypes.c_uint32),
        ("settingName", ctypes.c_wchar * 2048),
        ("settingId", ctypes.c_uint32),
        ("settingType", ctypes.c_uint32),
        ("settingLocation", ctypes.c_uint32),
        ("isCurrentPredefined", ctypes.c_uint32),
        ("isPredefinedValid", ctypes.c_uint32),
        ("predefined", ctypes.c_uint8 * 4100),
        ("current", ctypes.c_uint8 * 4100),
    ]


class _AppV2(ctypes.Structure):
    _fields_ = [
        ("version", ctypes.c_uint32),
        ("isPredefined", ctypes.c_uint32),
        ("appName", ctypes.c_wchar * 2048),
        ("userFriendlyName", ctypes.c_wchar * 2048),
        ("launcher", ctypes.c_wchar * 2048),
        ("fileInFolder", ctypes.c_wchar * 2048),
    ]


class _ProfileInfo(ctypes.Structure):
    _fields_ = [
        ("version", ctypes.c_uint32),
        ("profileName", ctypes.c_wchar * 2048),
        ("gpuSupport", ctypes.c_uint32),
        ("isPredefined", ctypes.c_uint32),
        ("numOfApps", ctypes.c_uint32),
        ("numOfSettings", ctypes.c_uint32),
    ]


_SETTING_VER = ctypes.sizeof(_Setting) | (1 << 16)
_APP_VER = ctypes.sizeof(_AppV2) | (2 << 16)
_PROF_VER = ctypes.sizeof(_ProfileInfo) | (1 << 16)


def _fmt_val(key, raw, mapping):
    if raw is None:
        return None
    if key == "frl":
        return "Off" if raw == 0 else f"{raw} fps"
    if key == "rebar_size" and mapping and raw not in mapping:
        if raw >= 1024 * 1024 * 1024:
            return f"{raw / (1024**3):.1f} GB"
        if raw >= 1024 * 1024:
            return f"{raw // (1024**2)} MB"
    if mapping and raw in mapping:
        return mapping[raw]
    return hex(raw) if raw > 10000 else str(raw)


def read_profile(exe_name=None):
    """Read effective NVIDIA driver settings for exe_name (or Global Base Profile if None/not found)."""
    if not winapi.IS_WINDOWS:
        return {"available": False, "error": "Windows only"}
    try:
        dll = ctypes.WinDLL("nvapi64.dll")
    except OSError:
        return {"available": False, "error": "nvapi64.dll not found"}

    q = dll.nvapi_QueryInterface
    q.restype = ctypes.c_void_p
    q.argtypes = [ctypes.c_uint32]

    def fn(name, *args):
        p = q(FN[name])
        if not p:
            raise OSError(f"NVAPI {name} unavailable")
        return ctypes.CFUNCTYPE(ctypes.c_int, *args)(p)

    vp, u32 = ctypes.c_void_p, ctypes.c_uint32
    f_init = fn("Initialize")
    f_create = fn("CreateSession", ctypes.POINTER(vp))
    f_destroy = fn("DestroySession", vp)
    f_load = fn("LoadSettings", vp)
    f_base = fn("GetBaseProfile", vp, ctypes.POINTER(vp))
    f_find_app = fn("FindApplicationByName", vp, ctypes.c_wchar_p, ctypes.POINTER(vp), ctypes.POINTER(_AppV2))
    f_prof_info = fn("GetProfileInfo", vp, vp, ctypes.POINTER(_ProfileInfo))
    f_get = fn("GetSetting", vp, vp, u32, ctypes.POINTER(_Setting))

    if f_init() != 0:
        return {"available": False, "error": "NVAPI Initialize failed"}
    sess = vp()
    if f_create(ctypes.byref(sess)) != 0:
        return {"available": False, "error": "NVAPI CreateSession failed"}

    try:
        if f_load(sess) != 0:
            return {"available": False, "error": "NVAPI LoadSettings failed"}
        base_h = vp()
        f_base(sess, ctypes.byref(base_h))

        prof_h = None
        prof_name = "Global (Base Profile)"
        if exe_name:
            base = os.path.basename(exe_name)
            cand_names = [base, base.lower(), exe_name]
            for nm in dict.fromkeys(x for x in cand_names if x):
                ph = vp()
                app = _AppV2()
                app.version = _APP_VER
                rc = f_find_app(sess, nm, ctypes.byref(ph), ctypes.byref(app))
                if rc == 0 and ph.value:
                    prof_h = ph
                    pi = _ProfileInfo()
                    pi.version = _PROF_VER
                    if f_prof_info(sess, ph, ctypes.byref(pi)) == 0 and pi.profileName:
                        prof_name = pi.profileName
                    else:
                        prof_name = nm
                    break

        def _get_one(handle, sid):
            if not handle or not handle.value:
                return None
            st = _Setting()
            st.version = _SETTING_VER
            rc = f_get(sess, handle, sid, ctypes.byref(st))
            if rc != 0 or st.settingType != 0:
                return None
            val = int.from_bytes(bytes(st.current[:4]), "little")
            return {"value": val, "location": int(st.settingLocation), "predefined": bool(st.isCurrentPredefined)}

        items = []
        compact = {}
        for key, sid, label, mapping in SETTINGS_SPEC:
            gv = _get_one(prof_h, sid) if prof_h else None
            bv = _get_one(base_h, sid)
            eff = gv if gv is not None else bv
            if eff is None:
                continue
            scope = "game" if (gv is not None and eff.get("location") == 0) else ("global" if eff.get("location") == 1 else ("game" if gv is not None else "global"))
            text = _fmt_val(key, eff["value"], mapping)
            items.append({
                "key": key,
                "id": f"0x{sid:08X}",
                "label": label,
                "value": eff["value"],
                "text": text,
                "scope": scope,
                "custom": not eff["predefined"],
            })
            compact[key] = text

        return {
            "available": True,
            "profile_name": prof_name,
            "has_game_profile": prof_h is not None,
            "exe": os.path.basename(exe_name) if exe_name else None,
            "items": items,
            "summary": compact,
        }
    except Exception as e:
        log.debug("NVAPI DRS read failed: %s", e)
        return {"available": False, "error": str(e)}
    finally:
        f_destroy(sess)


def diff_profiles(prev_summary, cur_summary):
    """Return human-readable list of NVIDIA driver profile changes between two sessions."""
    if not isinstance(prev_summary, dict) or not isinstance(cur_summary, dict):
        return []
    labels = {k: lbl for k, _, lbl, _ in SETTINGS_SPEC}
    changes = []
    for k in sorted(set(prev_summary) | set(cur_summary)):
        a, b = prev_summary.get(k), cur_summary.get(k)
        if a != b:
            changes.append({"key": k, "label": labels.get(k, k), "from": a or "Default", "to": b or "Default"})
    return changes
