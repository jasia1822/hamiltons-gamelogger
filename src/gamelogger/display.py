"""Which monitor the game ran on, and its refresh rate and resolution.

for_pids() is a handful of cheap Windows calls (read once, ~20 s into a session). friendly_name() asks WMI for the
monitor's model name, which takes a PowerShell call, so it runs after the game has closed and is cached."""
import logging
import re

from . import winapi

log = logging.getLogger("gamelogger.display")
_names = None        # {pnp id: model name} from WMI, read once per run

if winapi.IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    _u = ctypes.WinDLL("user32", use_last_error=True)     # own instance: prototypes don't leak into winapi's

    class RECT(ctypes.Structure):
        _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG), ("right", wintypes.LONG), ("bottom", wintypes.LONG)]

    class MONITORINFOEXW(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", RECT), ("rcWork", RECT), ("dwFlags", wintypes.DWORD),
                    ("szDevice", wintypes.WCHAR * 32)]

    class DEVMODEW(ctypes.Structure):
        _fields_ = [("dmDeviceName", wintypes.WCHAR * 32), ("dmSpecVersion", wintypes.WORD),
                    ("dmDriverVersion", wintypes.WORD), ("dmSize", wintypes.WORD), ("dmDriverExtra", wintypes.WORD),
                    ("dmFields", wintypes.DWORD), ("dmUnion1", ctypes.c_byte * 16), ("dmColor", ctypes.c_short),
                    ("dmDuplex", ctypes.c_short), ("dmYResolution", ctypes.c_short), ("dmTTOption", ctypes.c_short),
                    ("dmCollate", ctypes.c_short), ("dmFormName", wintypes.WCHAR * 32), ("dmLogPixels", wintypes.WORD),
                    ("dmBitsPerPel", wintypes.DWORD), ("dmPelsWidth", wintypes.DWORD), ("dmPelsHeight", wintypes.DWORD),
                    ("dmDisplayFlags", wintypes.DWORD), ("dmDisplayFrequency", wintypes.DWORD),
                    ("dmICMMethod", wintypes.DWORD), ("dmICMIntent", wintypes.DWORD), ("dmMediaType", wintypes.DWORD),
                    ("dmDitherType", wintypes.DWORD), ("dmReserved1", wintypes.DWORD), ("dmReserved2", wintypes.DWORD),
                    ("dmPanningWidth", wintypes.DWORD), ("dmPanningHeight", wintypes.DWORD)]

    class DISPLAY_DEVICEW(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("DeviceName", wintypes.WCHAR * 32), ("DeviceString", wintypes.WCHAR * 128),
                    ("StateFlags", wintypes.DWORD), ("DeviceID", wintypes.WCHAR * 128), ("DeviceKey", wintypes.WCHAR * 128)]

    _EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    _u.EnumWindows.argtypes = (_EnumProc, wintypes.LPARAM)
    _u.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    _u.IsWindowVisible.argtypes = (wintypes.HWND,)
    _u.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(RECT))
    _u.MonitorFromWindow.argtypes = (wintypes.HWND, wintypes.DWORD)
    _u.MonitorFromWindow.restype = wintypes.HMONITOR
    _u.GetMonitorInfoW.argtypes = (wintypes.HMONITOR, ctypes.POINTER(MONITORINFOEXW))
    _u.EnumDisplaySettingsW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(DEVMODEW))
    _u.EnumDisplayDevicesW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(DISPLAY_DEVICEW), wintypes.DWORD)


def _game_window(pids):
    """The biggest visible top-level window belonging to the game's processes."""
    pids = set(pids or ())
    best = [None, 0]

    def cb(hwnd, _):
        p = wintypes.DWORD()
        _u.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value in pids and _u.IsWindowVisible(hwnd):
            r = RECT()
            if _u.GetWindowRect(hwnd, ctypes.byref(r)):
                area = max(0, r.right - r.left) * max(0, r.bottom - r.top)
                if area > best[1]:
                    best[0], best[1] = hwnd, area
        return True

    _u.EnumWindows(_EnumProc(cb), 0)
    return best[0]


def for_pids(pids):
    """{"device", "name", "pnp", "hz", "width", "height"} for the monitor showing the game's window, or None."""
    if not winapi.IS_WINDOWS:
        return None
    try:
        hwnd = _game_window(pids)
        if not hwnd:
            return None
        mon = _u.MonitorFromWindow(hwnd, 2)                       # MONITOR_DEFAULTTONEAREST
        mi = MONITORINFOEXW()
        mi.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if not _u.GetMonitorInfoW(mon, ctypes.byref(mi)):
            return None
        dm = DEVMODEW()
        dm.dmSize = ctypes.sizeof(DEVMODEW)
        out = {"device": mi.szDevice}
        if _u.EnumDisplaySettingsW(mi.szDevice, 0xFFFFFFFF, ctypes.byref(dm)):   # ENUM_CURRENT_SETTINGS
            out.update(hz=int(dm.dmDisplayFrequency), width=int(dm.dmPelsWidth), height=int(dm.dmPelsHeight))
        dd = DISPLAY_DEVICEW()
        dd.cb = ctypes.sizeof(DISPLAY_DEVICEW)
        if _u.EnumDisplayDevicesW(mi.szDevice, 0, ctypes.byref(dd), 1):         # EDD_GET_DEVICE_INTERFACE_NAME
            out["name"] = dd.DeviceString or None
            m = re.search(r"DISPLAY#([^#]+)#", dd.DeviceID or "", re.I)
            if m:
                out["pnp"] = m.group(1).upper()
        return out if out.get("hz") else None
    except Exception:
        log.exception("display lookup failed")
        return None


def primary():
    """{"hz", "width", "height"} of the main display, or None (no window needed)."""
    if not winapi.IS_WINDOWS:
        return None
    try:
        dm = DEVMODEW()
        dm.dmSize = ctypes.sizeof(DEVMODEW)
        if _u.EnumDisplaySettingsW(None, 0xFFFFFFFF, ctypes.byref(dm)) and dm.dmDisplayFrequency > 1:   # ENUM_CURRENT_SETTINGS
            return {"hz": int(dm.dmDisplayFrequency), "width": int(dm.dmPelsWidth), "height": int(dm.dmPelsHeight)}
    except Exception:
        log.debug("main display lookup failed", exc_info=True)
    return None


def friendly_name(disp):
    """Swap Windows' 'Generic PnP Monitor' for the model name the monitor reports (WMI). Run after the game."""
    global _names
    if not disp or not disp.get("pnp") or not winapi.IS_WINDOWS:
        return disp
    if _names is None:
        _names = {}
        ps = ("[Console]::OutputEncoding=(New-Object Text.UTF8Encoding $false); Get-CimInstance -Namespace root\\wmi -ClassName WmiMonitorID | ForEach-Object { "
              "$n = -join ($_.UserFriendlyName | Where-Object { $_ -ne 0 } | ForEach-Object { [char]$_ }); "
              "\"$($_.InstanceName)|$n\" }")
        try:
            rc, txt = winapi.run_quiet(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], timeout=20,
                                       encoding="utf-8")
            for line in (txt or "").splitlines():
                inst, _, name = line.strip().lstrip("\ufeff").partition("|")
                parts = inst.split("\\")
                if len(parts) >= 2 and name.strip():
                    _names[parts[1].upper()] = name.strip()
        except Exception:
            log.exception("monitor names lookup failed")
    name = _names.get(disp["pnp"])
    if name:
        disp = dict(disp, name=name)
    return disp
