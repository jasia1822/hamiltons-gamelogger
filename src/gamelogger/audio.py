"""Windows Core Audio control via pure ctypes COM (no extra dependencies).

Provides:
- Active playback device listing and default playback device switching (IPolicyConfig)
- Master volume (0-100) and mute (IAudioEndpointVolume)
- Per-application volume and mute (IAudioSessionManager2 / ISimpleAudioVolume)
"""
import ctypes
from ctypes import wintypes
import logging
import os
import threading

from . import winapi

log = logging.getLogger("gamelogger.audio")
_lock = threading.Lock()

if winapi.IS_WINDOWS:
    ole32 = ctypes.OleDLL("ole32")
    ole32.CoInitializeEx.argtypes = (ctypes.c_void_p, wintypes.DWORD)
    ole32.CoInitializeEx.restype = ctypes.c_long
    ole32.CoUninitialize.argtypes = ()
    ole32.CoUninitialize.restype = None
    ole32.CoCreateInstance.argtypes = (ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))
    ole32.CoCreateInstance.restype = ctypes.c_long
    ole32.CoTaskMemFree.argtypes = (ctypes.c_void_p,)
    ole32.CoTaskMemFree.restype = None
    ole32.PropVariantClear.argtypes = (ctypes.c_void_p,)
    ole32.PropVariantClear.restype = ctypes.c_long

    CLSCTX_ALL = 0x17
    COINIT_MULTITHREADED = 0x0
    COINIT_APARTMENTTHREADED = 0x2
    E_RENDER = 0
    DEVICE_STATE_ACTIVE = 0x1
    STGM_READ = 0
    VT_LPWSTR = 31

    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    def _guid(s: str) -> GUID:
        s = s.strip("{}").replace("-", "")
        d1 = int(s[0:8], 16)
        d2 = int(s[8:12], 16)
        d3 = int(s[12:16], 16)
        d4 = (ctypes.c_ubyte * 8)(*[int(s[16 + i * 2:18 + i * 2], 16) for i in range(8)])
        return GUID(d1, d2, d3, d4)

    class PROPERTYKEY(ctypes.Structure):
        _fields_ = [("fmtid", GUID), ("pid", wintypes.DWORD)]

    class PROPVARIANT(ctypes.Structure):
        _fields_ = [
            ("vt", wintypes.WORD),
            ("wReserved1", wintypes.WORD),
            ("wReserved2", wintypes.WORD),
            ("wReserved3", wintypes.WORD),
            ("val", ctypes.c_void_p),
            ("extra", ctypes.c_void_p),
        ]

    CLSID_MMDeviceEnumerator = _guid("BCDE0395-E52F-467C-8E3D-C4579291692E")
    IID_IMMDeviceEnumerator = _guid("A95664D2-9614-4F35-A746-DE8DB63617E6")
    IID_IAudioEndpointVolume = _guid("5CDF2C82-841E-4546-9722-0CF74078229A")
    IID_IAudioSessionManager2 = _guid("77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F")
    IID_IAudioSessionControl2 = _guid("BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D")
    IID_ISimpleAudioVolume = _guid("87CE5498-68D6-44E5-9215-6DA47EF883D8")

    CLSID_PolicyConfigClient = _guid("870AF99C-171D-4F9E-AF0D-E63DF40C2BC9")
    IID_IPolicyConfig = _guid("F8679F50-850A-41CF-9C72-430F290290C8")
    IID_IPolicyConfigVista = _guid("568B9108-44BF-40B4-9006-86AFE5B5A620")

    PKEY_Device_FriendlyName = PROPERTYKEY(_guid("A45C254E-DF1C-4EFD-8020-67D146A850E0"), 14)

    def _vfn(ptr, index, restype, *argtypes):
        vtable = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        fn_type = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
        return fn_type(vtable[index])

    def _qi(ptr, iid):
        out = ctypes.c_void_p()
        hr = _vfn(ptr, 0, ctypes.c_long, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p))(
            ptr, ctypes.byref(iid), ctypes.byref(out)
        )
        return out if hr == 0 and out.value else None

    def _release(ptr):
        if ptr and getattr(ptr, "value", ptr):
            try:
                _vfn(ptr, 2, wintypes.ULONG)(ptr)
            except Exception:
                pass

    class _ComScope:
        def __enter__(self):
            hr = ole32.CoInitializeEx(None, COINIT_MULTITHREADED)
            # S_OK (0) or S_FALSE (1) means we must call CoUninitialize; RPC_E_CHANGED_MODE (-2147417850) means already init'd
            self._uninit = hr in (0, 1)
            return self

        def __exit__(self, *exc):
            if self._uninit:
                ole32.CoUninitialize()

    def _create_enumerator():
        enum = ctypes.c_void_p()
        hr = ole32.CoCreateInstance(
            ctypes.byref(CLSID_MMDeviceEnumerator), None, CLSCTX_ALL,
            ctypes.byref(IID_IMMDeviceEnumerator), ctypes.byref(enum)
        )
        if hr != 0 or not enum.value:
            raise OSError(f"CoCreateInstance(MMDeviceEnumerator) failed: 0x{hr & 0xFFFFFFFF:08X}")
        return enum

    def _device_id(dev) -> str:
        p = ctypes.c_void_p()
        hr = _vfn(dev, 5, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))(dev, ctypes.byref(p))
        if hr != 0 or not p.value:
            return ""
        try:
            return ctypes.wstring_at(p.value)
        finally:
            ole32.CoTaskMemFree(p)

    def _device_name(dev) -> str:
        store = ctypes.c_void_p()
        hr = _vfn(dev, 4, ctypes.c_long, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p))(
            dev, STGM_READ, ctypes.byref(store)
        )
        if hr != 0 or not store.value:
            return "Audio Device"
        try:
            pv = PROPVARIANT()
            hr = _vfn(store, 5, ctypes.c_long, ctypes.POINTER(PROPERTYKEY), ctypes.POINTER(PROPVARIANT))(
                store, ctypes.byref(PKEY_Device_FriendlyName), ctypes.byref(pv)
            )
            if hr != 0:
                return "Audio Device"
            try:
                if pv.vt == VT_LPWSTR and pv.val:
                    return ctypes.wstring_at(pv.val)
                return "Audio Device"
            finally:
                ole32.PropVariantClear(ctypes.byref(pv))
        finally:
            _release(store)

    def _default_render_device(enum):
        dev = ctypes.c_void_p()
        hr = _vfn(enum, 4, ctypes.c_long, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))(
            enum, E_RENDER, 0, ctypes.byref(dev)
        )
        if hr != 0 or not dev.value:
            return None
        return dev

    def _activate(dev, iid):
        out = ctypes.c_void_p()
        hr = _vfn(dev, 3, ctypes.c_long, ctypes.POINTER(GUID), wintypes.DWORD, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))(
            dev, ctypes.byref(iid), CLSCTX_ALL, None, ctypes.byref(out)
        )
        return out if hr == 0 and out.value else None


_PRETTY_EXE = {
    "chrome.exe": "Google Chrome",
    "msedge.exe": "Microsoft Edge",
    "firefox.exe": "Firefox",
    "brave.exe": "Brave",
    "discord.exe": "Discord",
    "spotify.exe": "Spotify",
    "steam.exe": "Steam",
    "steamwebhelper.exe": "Steam",
    "vlc.exe": "VLC",
    "mpv.exe": "mpv",
    "foobar2000.exe": "foobar2000",
    "obs64.exe": "OBS Studio",
    "nvidia broadcast.exe": "NVIDIA Broadcast",
    "python.exe": "Python",
    "pythonw.exe": "Python",
    "chatgpt.exe": "ChatGPT",
    "codex.exe": "Codex",
    "claude.exe": "Claude",
}


def _friendly_app(pid: int, display_name: str, is_sys: bool):
    if is_sys or pid == 0:
        return "system", "System Sounds", ""
    exe_name = ""
    exe_path = ""
    try:
        import psutil
        p = psutil.Process(pid)
        exe_name = p.name() or ""
        try:
            exe_path = p.exe() or ""
        except Exception:
            pass
    except Exception:
        pass
    key_exe = exe_name.lower()
    if key_exe:
        app_id = f"exe:{key_exe}"
    else:
        app_id = f"pid:{pid}"
    # Prefer clean display name if Windows gave a real one (not a DLL resource string like @%SystemRoot%...)
    clean_disp = (display_name or "").strip()
    if clean_disp.startswith("@") or not clean_disp:
        clean_disp = ""
    label = _PRETTY_EXE.get(key_exe) or clean_disp
    if not label and pid:
        try:
            titles = [t.strip() for t in winapi.window_titles_for_pid(pid) if t and len(t.strip()) >= 2]
            if titles:
                # Pick the shortest clean title (usually the app/game name rather than a long browser tab title)
                best = min(titles, key=len)
                if len(best) <= 48:
                    label = best
        except Exception:
            pass
    if not label and exe_name:
        base = os.path.splitext(exe_name)[0]
        # Clean up Shipping / Win64 suffixes common in UE games
        for suffix in ("-Win64-Shipping", "-WinGDK-Shipping", "_Win64", "Win64"):
            if base.endswith(suffix):
                base = base[:-len(suffix)]
        label = base.replace("_", " ").strip() or exe_name
    return app_id, (label or f"App ({pid})"), exe_name


def _enum_devices_raw(enum):
    default_id = ""
    def_dev = _default_render_device(enum)
    if def_dev:
        try:
            default_id = _device_id(def_dev)
        finally:
            _release(def_dev)
    coll = ctypes.c_void_p()
    hr = _vfn(enum, 3, ctypes.c_long, ctypes.c_int, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p))(
        enum, E_RENDER, DEVICE_STATE_ACTIVE, ctypes.byref(coll)
    )
    devices = []
    if hr == 0 and coll.value:
        try:
            cnt = wintypes.UINT(0)
            if _vfn(coll, 3, ctypes.c_long, ctypes.POINTER(wintypes.UINT))(coll, ctypes.byref(cnt)) == 0:
                for i in range(cnt.value):
                    dev = ctypes.c_void_p()
                    if _vfn(coll, 4, ctypes.c_long, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p))(
                        coll, i, ctypes.byref(dev)
                    ) == 0 and dev.value:
                        try:
                            did = _device_id(dev)
                            name = _device_name(dev)
                            devices.append({"id": did, "name": name, "default": bool(did and did == default_id)})
                        finally:
                            _release(dev)
        finally:
            _release(coll)
    return devices, default_id


def _master_info(dev):
    ep = _activate(dev, IID_IAudioEndpointVolume)
    if not ep:
        return {"volume": 0, "mute": False}
    try:
        vol = ctypes.c_float(0.0)
        mute = wintypes.BOOL(False)
        _vfn(ep, 9, ctypes.c_long, ctypes.POINTER(ctypes.c_float))(ep, ctypes.byref(vol))
        _vfn(ep, 15, ctypes.c_long, ctypes.POINTER(wintypes.BOOL))(ep, ctypes.byref(mute))
        return {"volume": int(round(max(0.0, min(1.0, vol.value)) * 100)), "mute": bool(mute.value)}
    finally:
        _release(ep)


def _iter_sessions(dev):
    """Yield (app_id, name, exe, pid, state, vol_0_100, mute, simple_vol_ptr) — caller must NOT release ptr."""
    mgr = _activate(dev, IID_IAudioSessionManager2)
    if not mgr:
        return
    try:
        senum = ctypes.c_void_p()
        hr = _vfn(mgr, 5, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))(mgr, ctypes.byref(senum))
        if hr != 0 or not senum.value:
            return
        try:
            cnt = ctypes.c_int(0)
            if _vfn(senum, 3, ctypes.c_long, ctypes.POINTER(ctypes.c_int))(senum, ctypes.byref(cnt)) != 0:
                return
            for i in range(cnt.value):
                ctl = ctypes.c_void_p()
                if _vfn(senum, 4, ctypes.c_long, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))(
                    senum, i, ctypes.byref(ctl)
                ) != 0 or not ctl.value:
                    continue
                ctl2 = None
                sv = None
                try:
                    st = ctypes.c_int(0)
                    _vfn(ctl, 3, ctypes.c_long, ctypes.POINTER(ctypes.c_int))(ctl, ctypes.byref(st))
                    if st.value == 2:   # AudioSessionStateExpired
                        continue
                    disp_ptr = ctypes.c_void_p()
                    disp = ""
                    if _vfn(ctl, 4, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))(ctl, ctypes.byref(disp_ptr)) == 0 and disp_ptr.value:
                        try:
                            disp = ctypes.wstring_at(disp_ptr.value)
                        finally:
                            ole32.CoTaskMemFree(disp_ptr)
                    ctl2 = _qi(ctl, IID_IAudioSessionControl2)
                    pid = 0
                    is_sys = False
                    if ctl2:
                        pid_v = wintypes.DWORD(0)
                        _vfn(ctl2, 14, ctypes.c_long, ctypes.POINTER(wintypes.DWORD))(ctl2, ctypes.byref(pid_v))
                        pid = int(pid_v.value)
                        is_sys = (_vfn(ctl2, 15, ctypes.c_long)(ctl2) == 0)
                    sv = _qi(ctl, IID_ISimpleAudioVolume)
                    if not sv:
                        continue
                    v = ctypes.c_float(1.0)
                    m = wintypes.BOOL(False)
                    _vfn(sv, 4, ctypes.c_long, ctypes.POINTER(ctypes.c_float))(sv, ctypes.byref(v))
                    _vfn(sv, 6, ctypes.c_long, ctypes.POINTER(wintypes.BOOL))(sv, ctypes.byref(m))
                    app_id, name, exe = _friendly_app(pid, disp, is_sys)
                    yield {
                        "id": app_id,
                        "name": name,
                        "exe": exe,
                        "pid": pid,
                        "active": st.value == 1,
                        "is_system": is_sys,
                        "volume": int(round(max(0.0, min(1.0, v.value)) * 100)),
                        "mute": bool(m.value),
                        "sv": sv,
                    }
                finally:
                    _release(sv)
                    _release(ctl2)
                    _release(ctl)
        finally:
            _release(senum)
    finally:
        _release(mgr)


def state():
    """Return playback devices, master volume/mute, and grouped per-app volume sessions."""
    if not winapi.IS_WINDOWS:
        return {"ok": False, "error": "Audio control is Windows-only", "devices": [], "master": {"volume": 0, "mute": False}, "apps": []}
    with _lock:
        try:
            with _ComScope():
                enum = _create_enumerator()
                try:
                    devices, default_id = _enum_devices_raw(enum)
                    def_dev = _default_render_device(enum)
                    master = {"volume": 0, "mute": False}
                    grouped = {}
                    if def_dev:
                        try:
                            master = _master_info(def_dev)
                            for s in _iter_sessions(def_dev):
                                aid = s["id"]
                                cur = grouped.get(aid)
                                if cur is None:
                                    grouped[aid] = {
                                        "id": aid,
                                        "name": s["name"],
                                        "exe": s["exe"],
                                        "pids": [s["pid"]] if s["pid"] else [],
                                        "volume": s["volume"],
                                        "mute": s["mute"],
                                        "active": s["active"],
                                        "is_system": s["is_system"],
                                        "sessions": 1,
                                    }
                                else:
                                    cur["sessions"] += 1
                                    if s["pid"] and s["pid"] not in cur["pids"]:
                                        cur["pids"].append(s["pid"])
                                    # Prefer active session's volume/mute if mixed
                                    if s["active"] and not cur["active"]:
                                        cur["volume"] = s["volume"]
                                        cur["mute"] = s["mute"]
                                    elif s["active"] == cur["active"]:
                                        cur["volume"] = max(cur["volume"], s["volume"])
                                        cur["mute"] = cur["mute"] and s["mute"]
                                    cur["active"] = cur["active"] or s["active"]
                        finally:
                            _release(def_dev)
                    apps = sorted(
                        grouped.values(),
                        key=lambda a: (a["is_system"], not a["active"], a["name"].lower()),
                    )
                    return {"ok": True, "default_id": default_id, "devices": devices, "master": master, "apps": apps}
                finally:
                    _release(enum)
        except Exception as e:
            log.exception("audio.state failed")
            return {"ok": False, "error": str(e), "devices": [], "master": {"volume": 0, "mute": False}, "apps": []}


def set_default_device(device_id: str):
    if not winapi.IS_WINDOWS:
        raise RuntimeError("Windows only")
    device_id = str(device_id or "").strip()
    if not device_id:
        raise ValueError("Missing audio device id")
    with _lock:
        with _ComScope():
            pc = ctypes.c_void_p()
            slot = 13
            hr = ole32.CoCreateInstance(
                ctypes.byref(CLSID_PolicyConfigClient), None, CLSCTX_ALL,
                ctypes.byref(IID_IPolicyConfig), ctypes.byref(pc)
            )
            if hr != 0 or not pc.value:
                slot = 12
                hr = ole32.CoCreateInstance(
                    ctypes.byref(CLSID_PolicyConfigClient), None, CLSCTX_ALL,
                    ctypes.byref(IID_IPolicyConfigVista), ctypes.byref(pc)
                )
            if hr != 0 or not pc.value:
                raise RuntimeError(f"Couldn't open Windows audio policy switcher (0x{hr & 0xFFFFFFFF:08X})")
            try:
                fn = _vfn(pc, slot, ctypes.c_long, wintypes.LPCWSTR, ctypes.c_int)
                for role in (0, 1, 2):     # eConsole, eMultimedia, eCommunications
                    hr = fn(pc, device_id, role)
                    if hr != 0:
                        raise RuntimeError(f"SetDefaultEndpoint failed (0x{hr & 0xFFFFFFFF:08X})")
            finally:
                _release(pc)
    return state()


def set_master(volume=None, mute=None):
    if not winapi.IS_WINDOWS:
        raise RuntimeError("Windows only")
    with _lock:
        with _ComScope():
            enum = _create_enumerator()
            try:
                dev = _default_render_device(enum)
                if not dev:
                    raise RuntimeError("No active playback device found")
                try:
                    ep = _activate(dev, IID_IAudioEndpointVolume)
                    if not ep:
                        raise RuntimeError("Couldn't open volume control")
                    try:
                        if volume is not None:
                            f = max(0.0, min(1.0, float(volume) / 100.0))
                            hr = _vfn(ep, 7, ctypes.c_long, ctypes.c_float, ctypes.c_void_p)(ep, f, None)
                            if hr != 0:
                                raise RuntimeError(f"SetMasterVolumeLevelScalar failed (0x{hr & 0xFFFFFFFF:08X})")
                        if mute is not None:
                            hr = _vfn(ep, 14, ctypes.c_long, wintypes.BOOL, ctypes.c_void_p)(ep, bool(mute), None)
                            if hr != 0:
                                raise RuntimeError(f"SetMute failed (0x{hr & 0xFFFFFFFF:08X})")
                        return _master_info(dev)
                    finally:
                        _release(ep)
                finally:
                    _release(dev)
            finally:
                _release(enum)


def set_app(app_id: str, volume=None, mute=None):
    if not winapi.IS_WINDOWS:
        raise RuntimeError("Windows only")
    app_id = str(app_id or "").strip()
    if not app_id:
        raise ValueError("Missing app id")
    with _lock:
        with _ComScope():
            enum = _create_enumerator()
            try:
                dev = _default_render_device(enum)
                if not dev:
                    raise RuntimeError("No active playback device found")
                try:
                    matched = 0
                    for s in _iter_sessions(dev):
                        if s["id"] != app_id:
                            continue
                        sv = s["sv"]
                        if volume is not None:
                            f = max(0.0, min(1.0, float(volume) / 100.0))
                            _vfn(sv, 3, ctypes.c_long, ctypes.c_float, ctypes.c_void_p)(sv, f, None)
                        if mute is not None:
                            _vfn(sv, 5, ctypes.c_long, wintypes.BOOL, ctypes.c_void_p)(sv, bool(mute), None)
                        matched += 1
                    if matched == 0:
                        raise KeyError("That app isn't in the audio mixer right now")
                    return {"ok": True, "id": app_id, "matched": matched}
                finally:
                    _release(dev)
            finally:
                _release(enum)
