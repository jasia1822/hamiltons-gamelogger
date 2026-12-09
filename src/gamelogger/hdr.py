"""Sample the real HDR signal Windows sends to the game's display, once every few seconds while you play.

Uses DXGI Desktop Duplication (IDXGIOutput5::DuplicateOutput1 with DXGI_FORMAT_R16G16B16A16_FLOAT) — the exact same
Windows composited scRGB signal that HDRScopes reads, with no game injection and virtually zero FPS impact (one fast
strided snapshot every 5 seconds, only while the game is the active foreground window).

Samples go to <session>/hdr.csv as you play (tiny — a few KB per hour), so they survive a crash. After the session,
processor.py runs hdr.analyse() over the counted gameplay stretches (ignoring menus, loading and alt-tabs) and writes
plain-English peak brightness and black-floor advice into summary['hdr'] and Insights."""
import ctypes
from ctypes import wintypes
import gzip
import logging
import os
import threading
import time

import numpy as np

from . import winapi

log = logging.getLogger("gamelogger.hdr")

INTERVAL_S = 5.0
FLUSH_S = 30.0
STRIDE = 4                              # 1 in 16 pixels (960x540 on 4K -> ~3-5 ms in NumPy, catches speculars)
SCRGB_WHITE_NITS = 80.0                 # in Windows scRGB FP16, 1.0 == 80 nits
MAX_VALID_NITS = 10000.0                # SMPTE ST.2084 ceiling

# Per-display peak brightness targets come from Settings (config 'hdr_targets', keyed by PnP ID or part of the
# monitor's name). Without one, the peak Windows reports for the display is used, else 1000 nits.
DEFAULT_TARGETS = {}
DEFAULT_FALLBACK_NITS = 1000

# DXGI / D3D11 constants
DXGI_FORMAT_R16G16B16A16_FLOAT = 10
DXGI_FORMAT_B8G8R8A8_UNORM = 87
DXGI_COLOR_SPACE_RGB_FULL_G10_NONE_P709 = 10
DXGI_COLOR_SPACE_RGB_FULL_G2084_NONE_P2020 = 12
DXGI_ERROR_NOT_FOUND = 0x887A0002
DXGI_ERROR_ACCESS_LOST = 0x887A0026
DXGI_ERROR_WAIT_TIMEOUT = 0x887A0027
D3D_DRIVER_TYPE_UNKNOWN = 0
D3D11_SDK_VERSION = 7
D3D11_USAGE_STAGING = 3
D3D11_CPU_ACCESS_READ = 0x20000
D3D11_MAP_READ = 1


if winapi.IS_WINDOWS:
    class GUID(ctypes.Structure):
        _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                    ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

    def _guid(s):
        s = s.strip("{}").replace("-", "")
        d1 = int(s[0:8], 16)
        d2 = int(s[8:12], 16)
        d3 = int(s[12:16], 16)
        d4 = (ctypes.c_ubyte * 8)(*[int(s[16 + i * 2:18 + i * 2], 16) for i in range(8)])
        return GUID(d1, d2, d3, d4)

    IID_IDXGIFactory1 = _guid("770aae78-f26f-4dba-a829-253c83d1b387")
    IID_IDXGIOutput5 = _guid("80a07424-ab52-42eb-833c-0c42fd282d98")
    IID_IDXGIOutput6 = _guid("068346e8-aaec-4b84-add7-137f513f77a1")
    IID_ID3D11Texture2D = _guid("6f15aaf2-d208-4e89-9ab4-489535d34f9c")

    class RECT(ctypes.Structure):
        _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                    ("right", wintypes.LONG), ("bottom", wintypes.LONG)]

    class POINT(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

    class DXGI_OUTPUT_DESC(ctypes.Structure):
        _fields_ = [("DeviceName", wintypes.WCHAR * 32), ("DesktopCoordinates", RECT),
                    ("AttachedToDesktop", wintypes.BOOL), ("Rotation", wintypes.UINT),
                    ("Monitor", wintypes.HMONITOR)]

    class DXGI_OUTPUT_DESC1(ctypes.Structure):
        _fields_ = [("DeviceName", wintypes.WCHAR * 32), ("DesktopCoordinates", RECT),
                    ("AttachedToDesktop", wintypes.BOOL), ("Rotation", wintypes.UINT),
                    ("Monitor", wintypes.HMONITOR), ("BitsPerColor", wintypes.UINT),
                    ("ColorSpace", wintypes.UINT), ("RedPrimary", ctypes.c_float * 2),
                    ("GreenPrimary", ctypes.c_float * 2), ("BluePrimary", ctypes.c_float * 2),
                    ("WhitePoint", ctypes.c_float * 2), ("MinLuminance", ctypes.c_float),
                    ("MaxLuminance", ctypes.c_float), ("MaxFullFrameLuminance", ctypes.c_float)]

    class DXGI_OUTDUPL_POINTER_POSITION(ctypes.Structure):
        _fields_ = [("Position", POINT), ("Visible", wintypes.BOOL)]

    class DXGI_OUTDUPL_FRAME_INFO(ctypes.Structure):
        _fields_ = [("LastPresentTime", ctypes.c_int64), ("LastMouseUpdateTime", ctypes.c_int64),
                    ("AccumulatedFrames", wintypes.UINT), ("RectsCoalesced", wintypes.BOOL),
                    ("ProtectedContentMaskedOut", wintypes.BOOL),
                    ("PointerPosition", DXGI_OUTDUPL_POINTER_POSITION),
                    ("TotalMetadataBufferSize", wintypes.UINT),
                    ("PointerShapeBufferSize", wintypes.UINT)]

    class DXGI_SAMPLE_DESC(ctypes.Structure):
        _fields_ = [("Count", wintypes.UINT), ("Quality", wintypes.UINT)]

    class D3D11_TEXTURE2D_DESC(ctypes.Structure):
        _fields_ = [("Width", wintypes.UINT), ("Height", wintypes.UINT),
                    ("MipLevels", wintypes.UINT), ("ArraySize", wintypes.UINT),
                    ("Format", wintypes.UINT), ("SampleDesc", DXGI_SAMPLE_DESC),
                    ("Usage", wintypes.UINT), ("BindFlags", wintypes.UINT),
                    ("CPUAccessFlags", wintypes.UINT), ("MiscFlags", wintypes.UINT)]

    class D3D11_MAPPED_SUBRESOURCE(ctypes.Structure):
        _fields_ = [("pData", ctypes.c_void_p), ("RowPitch", wintypes.UINT), ("DepthPitch", wintypes.UINT)]

    _dxgi = ctypes.WinDLL("dxgi")
    _d3d11 = ctypes.WinDLL("d3d11")
    _user32 = ctypes.WinDLL("user32")

    _dxgi.CreateDXGIFactory1.argtypes = (ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p))
    _dxgi.CreateDXGIFactory1.restype = ctypes.c_uint32

    _d3d11.D3D11CreateDevice.argtypes = (
        ctypes.c_void_p, wintypes.UINT, wintypes.HMODULE, wintypes.UINT,
        ctypes.c_void_p, wintypes.UINT, wintypes.UINT,
        ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.UINT), ctypes.POINTER(ctypes.c_void_p),
    )
    _d3d11.D3D11CreateDevice.restype = ctypes.c_uint32

    try:
        _user32.SetThreadDpiAwarenessContext.argtypes = (ctypes.c_void_p,)
        _user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
    except AttributeError:
        pass

    def _vt(ptr, index, restype, *argtypes):
        vtable = ctypes.cast(ptr, ctypes.POINTER(ctypes.c_void_p))[0]
        fn_ptr = ctypes.cast(vtable, ctypes.POINTER(ctypes.c_void_p))[index]
        return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(fn_ptr)

    def _release(ptr):
        if ptr:
            try:
                _vt(ptr, 2, wintypes.ULONG)(ptr)
            except Exception:
                pass

    def _qi(ptr, iid):
        out = ctypes.c_void_p()
        hr = _vt(ptr, 0, ctypes.c_uint32, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p))(
            ptr, ctypes.byref(iid), ctypes.byref(out))
        return out.value if hr == 0 else None


class _DXGICapture:
    """DXGI Desktop Duplication reader for one Windows monitor (captures scRGB FP16 when HDR is active)."""

    def __init__(self, device_name=None):
        self.wanted_device = (device_name or "").upper() or None
        self.device = None
        self.ctx = None
        self.dupl = None
        self.staging = None
        self.staging_key = None
        self.output_info = {}

    def close(self):
        for attr in ("staging", "dupl", "ctx", "device"):
            _release(getattr(self, attr, None))
            setattr(self, attr, None)
        self.staging_key = None

    def open(self, device_name=None):
        if device_name:
            self.wanted_device = device_name.upper()
        self.close()
        if not winapi.IS_WINDOWS:
            return False
        try:
            _user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))   # PER_MONITOR_AWARE_V2 (required by DuplicateOutput1)
        except Exception:
            pass
        factory = ctypes.c_void_p()
        hr = _dxgi.CreateDXGIFactory1(ctypes.byref(IID_IDXGIFactory1), ctypes.byref(factory))
        if hr != 0 or not factory.value:
            return False
        chosen = None       # (adapter_ptr, output_ptr, info_dict)
        fallback = None
        try:
            enum_adapters = _vt(factory.value, 12, ctypes.c_uint32, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p))
            ai = 0
            while True:
                ap = ctypes.c_void_p()
                hr = enum_adapters(factory.value, ai, ctypes.byref(ap))
                if hr != 0 or not ap.value:
                    break
                ai += 1
                enum_outputs = _vt(ap.value, 7, ctypes.c_uint32, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p))
                oi = 0
                keep_adapter = False
                while True:
                    op = ctypes.c_void_p()
                    hr = enum_outputs(ap.value, oi, ctypes.byref(op))
                    if hr != 0 or not op.value:
                        break
                    oi += 1
                    desc = DXGI_OUTPUT_DESC()
                    if _vt(op.value, 7, ctypes.c_uint32, ctypes.POINTER(DXGI_OUTPUT_DESC))(op.value, ctypes.byref(desc)) != 0:
                        _release(op.value)
                        continue
                    if not desc.AttachedToDesktop:
                        _release(op.value)
                        continue
                    dev_nm = (desc.DeviceName or "").upper()
                    info = {"device": dev_nm, "hdr_active": False, "win_max_nits": None, "win_min_nits": None}
                    out6 = _qi(op.value, IID_IDXGIOutput6)
                    if out6:
                        d1 = DXGI_OUTPUT_DESC1()
                        if _vt(out6, 27, ctypes.c_uint32, ctypes.POINTER(DXGI_OUTPUT_DESC1))(out6, ctypes.byref(d1)) == 0:
                            info["hdr_active"] = d1.ColorSpace in (
                                DXGI_COLOR_SPACE_RGB_FULL_G10_NONE_P709,
                                DXGI_COLOR_SPACE_RGB_FULL_G2084_NONE_P2020,
                            )
                            info["color_space"] = int(d1.ColorSpace)
                            info["bits_per_color"] = int(d1.BitsPerColor)
                            if d1.MaxLuminance > 0:
                                info["win_max_nits"] = round(float(d1.MaxLuminance), 1)
                            if d1.MinLuminance >= 0:
                                info["win_min_nits"] = round(float(d1.MinLuminance), 4)
                        _release(out6)
                    if self.wanted_device and dev_nm == self.wanted_device:
                        chosen = (ap.value, op.value, info)
                        keep_adapter = True
                        break
                    if fallback is None:
                        fallback = (ap.value, op.value, info)
                        keep_adapter = True
                    else:
                        _release(op.value)
                if chosen:
                    if fallback and fallback[0] != chosen[0]:
                        _release(fallback[1])
                        _release(fallback[0])
                        fallback = None
                    elif fallback and fallback[1] != chosen[1]:
                        _release(fallback[1])
                        fallback = None
                    break
                if not keep_adapter:
                    _release(ap.value)
        finally:
            _release(factory.value)

        pick = chosen or fallback
        if not pick:
            return False
        adapter_ptr, output_ptr, info = pick
        self.output_info = info
        try:
            dev = ctypes.c_void_p()
            ctx = ctypes.c_void_p()
            fl = wintypes.UINT()
            hr = _d3d11.D3D11CreateDevice(
                adapter_ptr, D3D_DRIVER_TYPE_UNKNOWN, None, 0,
                None, 0, D3D11_SDK_VERSION,
                ctypes.byref(dev), ctypes.byref(fl), ctypes.byref(ctx),
            )
            if hr != 0 or not dev.value:
                return False
            self.device, self.ctx = dev.value, ctx.value
            out5 = _qi(output_ptr, IID_IDXGIOutput5)
            if not out5:
                self.close()
                return False
            try:
                fmts = (wintypes.UINT * 2)(DXGI_FORMAT_R16G16B16A16_FLOAT, DXGI_FORMAT_B8G8R8A8_UNORM)
                dup = ctypes.c_void_p()
                hr = _vt(out5, 26, ctypes.c_uint32,
                         ctypes.c_void_p, wintypes.UINT, wintypes.UINT,
                         ctypes.POINTER(wintypes.UINT), ctypes.POINTER(ctypes.c_void_p))(
                    out5, self.device, 0, 2, fmts, ctypes.byref(dup))
                if hr != 0 or not dup.value:
                    self.close()
                    return False
                self.dupl = dup.value
            finally:
                _release(out5)
            return True
        finally:
            _release(output_ptr)
            _release(adapter_ptr)

    def _ensure_staging(self, w, h, fmt):
        key = (w, h, fmt)
        if self.staging and self.staging_key == key:
            return True
        _release(self.staging)
        self.staging = None
        desc = D3D11_TEXTURE2D_DESC(
            Width=w, Height=h, MipLevels=1, ArraySize=1, Format=fmt,
            SampleDesc=DXGI_SAMPLE_DESC(Count=1, Quality=0),
            Usage=D3D11_USAGE_STAGING, BindFlags=0, CPUAccessFlags=D3D11_CPU_ACCESS_READ, MiscFlags=0,
        )
        tex = ctypes.c_void_p()
        hr = _vt(self.device, 5, ctypes.c_uint32,
                 ctypes.POINTER(D3D11_TEXTURE2D_DESC), ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))(
            self.device, ctypes.byref(desc), None, ctypes.byref(tex))
        if hr != 0 or not tex.value:
            return False
        self.staging = tex.value
        self.staging_key = key
        return True

    def grab(self, timeout_ms=150):
        """Capture one frame and return metrics dict, None on timeout (static frame), or False if access lost."""
        if not self.dupl:
            return False
        info = DXGI_OUTDUPL_FRAME_INFO()
        res = ctypes.c_void_p()
        hr = _vt(self.dupl, 8, ctypes.c_uint32,
                 wintypes.UINT, ctypes.POINTER(DXGI_OUTDUPL_FRAME_INFO), ctypes.POINTER(ctypes.c_void_p))(
            self.dupl, timeout_ms, ctypes.byref(info), ctypes.byref(res))
        if hr == DXGI_ERROR_WAIT_TIMEOUT:
            return None
        if hr != 0:
            return False
        if not res.value:
            return None
        if info.AccumulatedFrames == 0 and info.LastPresentTime == 0:
            _release(res.value)
            _vt(self.dupl, 14, ctypes.c_uint32)(self.dupl)       # ReleaseFrame (initial empty mailbox frame)
            return None
        try:
            tex = _qi(res.value, IID_ID3D11Texture2D)
            if not tex:
                return None
            try:
                desc = D3D11_TEXTURE2D_DESC()
                _vt(tex, 10, None, ctypes.POINTER(D3D11_TEXTURE2D_DESC))(tex, ctypes.byref(desc))
                if desc.Format != DXGI_FORMAT_R16G16B16A16_FLOAT:
                    return {"hdr": 0, "w": int(desc.Width), "h": int(desc.Height), "format": int(desc.Format)}
                if not self._ensure_staging(desc.Width, desc.Height, desc.Format):
                    return None
                _vt(self.ctx, 47, None, ctypes.c_void_p, ctypes.c_void_p)(self.ctx, self.staging, tex)
            finally:
                _release(tex)
        finally:
            _release(res.value)
            _vt(self.dupl, 14, ctypes.c_uint32)(self.dupl)       # ReleaseFrame

        mapped = D3D11_MAPPED_SUBRESOURCE()
        hr = _vt(self.ctx, 14, ctypes.c_uint32,
                 ctypes.c_void_p, wintypes.UINT, wintypes.UINT, wintypes.UINT,
                 ctypes.POINTER(D3D11_MAPPED_SUBRESOURCE))(
            self.ctx, self.staging, 0, D3D11_MAP_READ, 0, ctypes.byref(mapped))
        if hr != 0 or not mapped.pData:
            return None
        try:
            w, h = self.staging_key[0], self.staging_key[1]
            row_f16 = mapped.RowPitch // 2
            buf = (ctypes.c_uint16 * (h * row_f16)).from_address(mapped.pData)
            raw = np.frombuffer(buf, dtype=np.float16).reshape(h, row_f16 // 4, 4)
            # strided sample in float32 (exact Rec.709 / scRGB luminance, matches HDRScopes peak_cs.hlsl)
            rgb = raw[::STRIDE, :w:STRIDE, :3].astype(np.float32, copy=False)
            return _measure_rgb(rgb, w, h)
        finally:
            _vt(self.ctx, 15, None, ctypes.c_void_p, wintypes.UINT)(self.ctx, self.staging, 0)

    def grab_full(self, timeout_ms=250, accept_initial=False):
        """Capture one full-resolution frame for screenshots.

        Returns:
          - dict {'hdr': True, 'w', 'h', 'rgba_f16': (H,W,4) float16, 'metrics': dict} for HDR scRGB
          - dict {'hdr': False, 'w', 'h', 'bgra_u8': (H,W,4) uint8} for SDR
          - None on timeout (static screen)
          - False if DXGI access lost
        """
        if not self.dupl:
            return False
        info = DXGI_OUTDUPL_FRAME_INFO()
        res = ctypes.c_void_p()
        hr = _vt(self.dupl, 8, ctypes.c_uint32,
                 wintypes.UINT, ctypes.POINTER(DXGI_OUTDUPL_FRAME_INFO), ctypes.POINTER(ctypes.c_void_p))(
            self.dupl, timeout_ms, ctypes.byref(info), ctypes.byref(res))
        if hr == DXGI_ERROR_WAIT_TIMEOUT:
            return None
        if hr != 0:
            return False
        if not res.value:
            return None
        if not accept_initial and info.AccumulatedFrames == 0 and info.LastPresentTime == 0:
            _release(res.value)
            _vt(self.dupl, 14, ctypes.c_uint32)(self.dupl)
            return None
        try:
            tex = _qi(res.value, IID_ID3D11Texture2D)
            if not tex:
                return None
            try:
                desc = D3D11_TEXTURE2D_DESC()
                _vt(tex, 10, None, ctypes.POINTER(D3D11_TEXTURE2D_DESC))(tex, ctypes.byref(desc))
                fmt = int(desc.Format)
                if fmt not in (DXGI_FORMAT_R16G16B16A16_FLOAT, DXGI_FORMAT_B8G8R8A8_UNORM):
                    return None
                if not self._ensure_staging(desc.Width, desc.Height, fmt):
                    return None
                _vt(self.ctx, 47, None, ctypes.c_void_p, ctypes.c_void_p)(self.ctx, self.staging, tex)
            finally:
                _release(tex)
        finally:
            _release(res.value)
            _vt(self.dupl, 14, ctypes.c_uint32)(self.dupl)

        mapped = D3D11_MAPPED_SUBRESOURCE()
        hr = _vt(self.ctx, 14, ctypes.c_uint32,
                 ctypes.c_void_p, wintypes.UINT, wintypes.UINT, wintypes.UINT,
                 ctypes.POINTER(D3D11_MAPPED_SUBRESOURCE))(
            self.ctx, self.staging, 0, D3D11_MAP_READ, 0, ctypes.byref(mapped))
        if hr != 0 or not mapped.pData:
            return None
        try:
            w, h, fmt = self.staging_key
            if fmt == DXGI_FORMAT_R16G16B16A16_FLOAT:
                row_f16 = mapped.RowPitch // 2
                buf = (ctypes.c_uint16 * (h * row_f16)).from_address(mapped.pData)
                raw = np.frombuffer(buf, dtype=np.float16).reshape(h, row_f16 // 4, 4)
                rgba = np.ascontiguousarray(raw[:, :w, :])
                rgb_sample = rgba[::STRIDE, ::STRIDE, :3].astype(np.float32, copy=False)
                metrics = _measure_rgb(rgb_sample, w, h)
                return {"hdr": True, "w": int(w), "h": int(h), "rgba_f16": rgba, "metrics": metrics}
            row_u8 = mapped.RowPitch
            buf = (ctypes.c_uint8 * (h * row_u8)).from_address(mapped.pData)
            raw = np.frombuffer(buf, dtype=np.uint8).reshape(h, row_u8)
            bgra = np.ascontiguousarray(raw[:, :w * 4].reshape(h, w, 4))
            return {"hdr": False, "w": int(w), "h": int(h), "bgra_u8": bgra, "metrics": None}
        finally:
            _vt(self.ctx, 15, None, ctypes.c_void_p, wintypes.UINT)(self.ctx, self.staging, 0)


def device_for_foreground():
    """Windows display device name (e.g. '\\\\.\\DISPLAY1') for the active foreground window."""
    if not winapi.IS_WINDOWS:
        return None
    try:
        hwnd = _user32.GetForegroundWindow()
        if not hwnd:
            return None
        _user32.MonitorFromWindow.argtypes = (wintypes.HWND, wintypes.DWORD)
        _user32.MonitorFromWindow.restype = wintypes.HMONITOR
        hmon = _user32.MonitorFromWindow(hwnd, 2)       # MONITOR_DEFAULTTONEAREST
        if not hmon:
            return None

        class MONITORINFOEXW(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", RECT), ("rcWork", RECT),
                        ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32)]

        mi = MONITORINFOEXW()
        mi.cbSize = ctypes.sizeof(MONITORINFOEXW)
        _user32.GetMonitorInfoW.argtypes = (wintypes.HMONITOR, ctypes.POINTER(MONITORINFOEXW))
        _user32.GetMonitorInfoW.restype = wintypes.BOOL
        if _user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            return (mi.szDevice or "").upper() or None
    except Exception:
        pass
    return None


def capture_frame(device_name=None):
    """Grab one full-resolution HDR or SDR frame right now for screenshot saving."""
    if not winapi.IS_WINDOWS:
        return {"ok": False, "error": "Only supported on Windows"}
    try:
        _user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))   # PER_MONITOR_AWARE_V2
    except Exception:
        pass
    want = device_name or device_for_foreground()
    cap = _DXGICapture(want)
    try:
        if not cap.open(want):
            return {"ok": False, "error": "Could not open DXGI Desktop Duplication"}
        info = dict(cap.output_info)
        res = None
        # Try first for a fresh presented frame (instant in games), then allow static desktop/paused frame
        for i in range(6):
            res = cap.grab_full(timeout_ms=120, accept_initial=(i >= 2))
            if isinstance(res, dict):
                break
            if res is False:
                break
            time.sleep(0.03)
        if not isinstance(res, dict):
            return {"ok": False, "error": "No desktop frame arrived (screen may be asleep or completely static)", "output": info}
        return {"ok": True, "output": info, **res}
    finally:
        cap.close()


def _measure_rgb(rgb, w=0, h=0):
    """Compute HDR luminance, black-floor and gamut metrics from linear scRGB float32 pixels."""
    finite = np.isfinite(rgb).all(axis=-1)
    if not finite.any():
        return None
    if not finite.all():
        rgb = rgb[finite]
    else:
        rgb = rgb.reshape(-1, 3)
    # Match HDRScopes peak_cs.hlsl: Rec.709 Y from unclamped scRGB, then clamp >= 0 and scale by 80 nits
    lum = np.clip(rgb[:, 0] * 0.2126390 + rgb[:, 1] * 0.7151686 + rgb[:, 2] * 0.0721923, 0.0, MAX_VALID_NITS / SCRGB_WHITE_NITS) * SCRGB_WHITE_NITS
    max_c = np.clip(np.max(rgb, axis=-1), 0.0, MAX_VALID_NITS / SCRGB_WHITE_NITS) * SCRGB_WHITE_NITS
    p01, med, p99, p999 = np.percentile(lum, [1.0, 50.0, 99.0, 99.9])
    max_rgb_999 = float(np.percentile(max_c, 99.9))
    zero_pct = float(np.mean(lum <= 0.05) * 100.0)
    wide_pct = float(np.mean((rgb[:, 0] < -0.005) | (rgb[:, 1] < -0.005) | (rgb[:, 2] < -0.005)) * 100.0)
    return {
        "hdr": 1, "w": int(w), "h": int(h),
        "peak": round(float(np.max(lum)), 1),
        "max_rgb": round(max_rgb_999, 1),
        "p999": round(float(p999), 1),
        "p99": round(float(p99), 1),
        "avg": round(float(np.mean(lum)), 2),
        "med": round(float(med), 2),
        "p01": round(float(p01), 3),
        "min_nits": round(float(np.min(lum)), 3),
        "zero_pct": round(zero_pct, 2),
        "wide_pct": round(wide_pct, 2),
    }


def probe(device_name=None):
    """Grab one live sample right now (for diagnostics / testing)."""
    if winapi.IS_WINDOWS:
        try:
            _user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))   # PER_MONITOR_AWARE_V2
        except Exception:
            pass
    cap = _DXGICapture(device_name)
    try:
        if not cap.open(device_name):
            return {"ok": False, "error": "Could not open DXGI Desktop Duplication"}
        info = dict(cap.output_info)
        t0 = time.perf_counter()
        res = None
        for _ in range(12):
            res = cap.grab(timeout_ms=250)
            if isinstance(res, dict):
                break
            time.sleep(0.05)
        ms = round((time.perf_counter() - t0) * 1000.0, 1)
        if not isinstance(res, dict):
            return {"ok": True, "ms": ms, "output": info, "frame": None,
                    "note": "Screen was completely static (no new desktop frame during the test) — try moving the mouse or opening a game."}
        return {"ok": True, "ms": ms, "output": info, "frame": res}
    finally:
        cap.close()


# ------------------------------------------------------------------ display target resolution
def resolve_target(disp, cfg=None, win_max=None):
    """Target peak brightness (nits) for the monitor the game ran on -> (target_nits, source_label)."""
    cfg = cfg or {}
    targets = dict(DEFAULT_TARGETS)
    user = cfg.get("hdr_targets")
    if isinstance(user, dict):
        for k, v in user.items():
            try:
                nv = float(v)
                if 100 <= nv <= 10000:
                    targets[str(k).strip().upper()] = int(round(nv))
            except (TypeError, ValueError):
                pass
    disp = disp or {}
    pnp = (disp.get("pnp") or "").strip().upper()
    name = (disp.get("name") or "").strip().upper()
    if pnp and pnp in targets:
        return int(targets[pnp]), "display"
    if name:
        if name in targets:
            return int(targets[name]), "display"
        for k, v in targets.items():
            if k and (k in name or name in k):
                return int(v), "display"
    # fallback to user default (when explicitly set > 0), otherwise Windows' reported display peak, else 1000 nits
    default = cfg.get("hdr_target_default")
    if default:
        try:
            dv = float(default)
            if 100 <= dv <= 10000:
                return int(round(dv)), "default"
        except (TypeError, ValueError):
            pass
    if win_max and 100 <= float(win_max) <= 10000:
        return int(round(float(win_max))), "windows"
    return DEFAULT_FALLBACK_NITS, "default"


# ------------------------------------------------------------------ background session sampler
class Sampler(threading.Thread):
    def __init__(self, path, start_ts, session):
        super().__init__(name="hdr", daemon=True)
        self.path = path
        self.start_ts = start_ts
        self.session = session
        self.stop_event = threading.Event()
        self.ok = False

    def run(self):
        if not winapi.IS_WINDOWS:
            return
        try:
            _user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))   # PER_MONITOR_AWARE_V2
        except Exception:
            pass
        # wait briefly so the game window opens and display.for_pids() settles
        if self.stop_event.wait(12.0):
            return
        cap = _DXGICapture()
        f = None
        cur_dev = None
        hdr_written = False
        last_flush = time.time()
        try:
            while not self.stop_event.is_set():
                try:
                    pids = set(self.session.meta.get("pids") or ())
                    fg = winapi.foreground_pid()
                    if fg is None or fg not in pids:
                        if self.stop_event.wait(INTERVAL_S):
                            break
                        continue
                    disp = self.session.meta.get("display") or {}
                    want_dev = (disp.get("device") or "").upper() or (device_for_foreground() or "").upper() or None
                    if not cap.dupl or (want_dev and cur_dev and want_dev != cur_dev):
                        if cap.open(want_dev):
                            cur_dev = (cap.output_info.get("device") or "").upper() or want_dev
                            self.ok = True
                        else:
                            if self.stop_event.wait(INTERVAL_S * 2):
                                break
                            continue
                    res = cap.grab(timeout_ms=150)
                    if res is False:
                        cap.close()
                        cur_dev = None
                        if self.stop_event.wait(INTERVAL_S):
                            break
                        continue
                    if isinstance(res, dict):
                        if f is None:
                            f = open(self.path, "w", encoding="ascii", buffering=1 << 14)
                        if not hdr_written:
                            oi = cap.output_info
                            wmax = oi.get("win_max_nits") or ""
                            dev = oi.get("device") or ""
                            f.write(f"# device={dev} win_max={wmax} interval={INTERVAL_S:g}\n")
                            f.write("t,hdr,peak,max_rgb,p999,p99,avg,med,p01,min_nits,zero_pct,wide_pct\n")
                            hdr_written = True
                        now = time.time()
                        t = now - self.start_ts
                        self.latest = {
                            "ts": now, "hdr": bool(res["hdr"]),
                            "peak": res.get("peak"), "p999": res.get("p999"), "avg": res.get("avg"),
                            "win_max": (cap.output_info or {}).get("win_max_nits"),
                        }
                        if res["hdr"]:
                            f.write(
                                f"{t:.1f},1,{res['peak']:.1f},{res['max_rgb']:.1f},{res['p999']:.1f},"
                                f"{res['p99']:.1f},{res['avg']:.2f},{res['med']:.2f},{res['p01']:.3f},"
                                f"{res['min_nits']:.3f},{res['zero_pct']:.2f},{res['wide_pct']:.2f}\n"
                            )
                        else:
                            f.write(f"{t:.1f},0,0,0,0,0,0,0,0,0,0,0\n")
                        if now - last_flush > FLUSH_S:
                            f.flush()
                            last_flush = now
                except Exception:
                    log.debug("HDR sample failed", exc_info=True)
                    cap.close()
                    cur_dev = None
                if self.stop_event.wait(INTERVAL_S):
                    break
        finally:
            cap.close()
            if f is not None:
                try:
                    f.close()
                except Exception:
                    pass

    def stop(self):
        self.stop_event.set()
        self.join(timeout=4)


# ------------------------------------------------------------------ after the session
def load(folder):
    """hdr.csv (or hdr.csv.gz) -> dict of numpy arrays + metadata, or None."""
    p = os.path.join(folder, "hdr.csv")
    opener = open
    if not os.path.exists(p):
        p += ".gz"
        opener = gzip.open
        if not os.path.exists(p):
            return None
    meta = {}
    rows = []
    try:
        with opener(p, "rt", encoding="ascii", errors="replace") as f:
            for ln in f:
                if ln.startswith("#"):
                    for part in ln[1:].split():
                        if "=" in part:
                            k, _, v = part.partition("=")
                            meta[k.strip()] = v.strip()
                    continue
                if not ln[:1].isdigit():
                    continue
                bits = ln.strip().split(",")
                if len(bits) >= 12:
                    try:
                        rows.append([float(x) for x in bits[:12]])
                    except ValueError:
                        pass
    except OSError:
        return None
    if len(rows) < 3:
        return None
    a = np.array(rows, dtype=float)
    win_max = None
    try:
        if meta.get("win_max"):
            win_max = float(meta["win_max"])
    except ValueError:
        pass
    return {
        "t": a[:, 0], "hdr": a[:, 1], "peak": a[:, 2], "max_rgb": a[:, 3],
        "p999": a[:, 4], "p99": a[:, 5], "avg": a[:, 6], "med": a[:, 7],
        "p01": a[:, 8], "min_nits": a[:, 9], "zero_pct": a[:, 10], "wide_pct": a[:, 11],
        "device": meta.get("device") or None, "win_max_nits": win_max,
    }


def _gameplay_mask(t, w0, w1, excl):
    m = (t >= w0) & (t <= w1)
    if excl:
        for e in excl:
            try:
                a, b = float(e["t0"]), float(e["t1"])
            except (KeyError, TypeError, ValueError):
                continue
            if b > a:
                m &= ~((t >= a) & (t <= b))
    if m.sum() < 4:
        m = (t >= w0) & (t <= w1)
    if m.sum() < 4:
        m = np.ones_like(t, dtype=bool)
    return m


def analyse(d, w0, w1, excl=None, disp=None, cfg=None):
    """Turn HDR samples into a plain-English session summary and brightness verdict."""
    if not d:
        return None
    m = _gameplay_mask(d["t"], w0, w1, excl)
    total = int(m.sum())
    if total < 3:
        return None
    hdr_mask = m & (d["hdr"] >= 0.5)
    hdr_n = int(hdr_mask.sum())
    hdr_pct = round(hdr_n / total * 100.0, 1)
    target, target_src = resolve_target(disp, cfg, d.get("win_max_nits"))
    out = {
        "samples": total,
        "hdr_samples": hdr_n,
        "hdr_pct": hdr_pct,
        "target_nits": target,
        "target_source": target_src,
        "win_max_nits": d.get("win_max_nits"),
        "display_name": (disp or {}).get("name"),
    }
    if hdr_pct < 20.0 or hdr_n < 3:
        out.update(status="sdr", verdict="SDR output",
                   advice="Windows HDR wasn't active for this game, so HDR brightness wasn't checked.")
        return out

    p999 = d["p999"][hdr_mask]
    p99 = d["p99"][hdr_mask]
    peak = d["peak"][hdr_mask]
    mrgb = d["max_rgb"][hdr_mask]
    avg = d["avg"][hdr_mask]
    med = d["med"][hdr_mask]
    p01 = d["p01"][hdr_mask]
    mn = d["min_nits"][hdr_mask]
    zero = d["zero_pct"][hdr_mask]
    wide = d["wide_pct"][hdr_mask]

    # Representative highlight ceiling: 95th percentile of frame p999 (ignores single-frame flashes),
    # plus absolute max p999 and max pixel peak for reference.
    peak_p95 = float(np.percentile(p999, 95))
    peak_max = float(np.max(p999))
    abs_peak = float(np.max(peak))
    rgb_p95 = float(np.percentile(mrgb, 95))
    avg_nits = float(np.median(avg))
    avg_max_nits = float(np.max(avg))
    med_nits = float(np.median(med))
    p99_med_nits = float(np.median(p99))
    p99_max_nits = float(np.max(p99))
    over_target_pct = float(np.mean(p999 > target * 1.12) * 100.0)
    wide_med = float(np.median(wide))

    # Black-floor check on dark gameplay scenes (median < 40 nits, or darkest 25% of frames if mostly bright)
    dark = (med < 40.0) & (avg < 80.0)
    if dark.sum() < 5:
        q25 = float(np.percentile(med, 25))
        dark = med <= max(q25, 25.0)
    dark_n = int(dark.sum())
    dark_p01 = float(np.median(p01[dark])) if dark_n else float(np.median(p01))
    dark_min = float(np.percentile(mn[dark], 25)) if dark_n else float(np.percentile(mn, 25))
    dark_zero = float(np.median(zero[dark])) if dark_n else float(np.median(zero))
    black_raised = bool(dark_n >= 4 and dark_min >= 0.35 and dark_p01 >= 0.8 and dark_zero < 0.5)

    # Calibration ceiling: use the true single-pixel peak unless a stray glitched pixel spikes >1.6x above the 0.1% area max
    stray_spike = bool(peak_max > 0 and abs_peak > peak_max * 1.6)
    cal_peak = float(max(peak_max, np.percentile(peak, 95))) if stray_spike else abs_peak
    ratio = cal_peak / max(float(target), 1.0)
    diff = int(round(abs(target - cal_peak)))

    # Peak brightness calibration verdict against target_nits
    if hdr_n < 6:
        status = "short"
        slider_action = "Need more data"
        verdict = "Too short to judge"
        advice = "Play a few minutes in HDR so GameLogger sees both bright and dark scenes."
    elif ratio > 1.25:
        status = "high"
        slider_action = "Turn down"
        verdict = "Turn down"
        advice = (f"Pixel peak hit {abs_peak:,.0f} nits (0.1% area max {peak_max:,.0f}) vs your {target:,}-nit target — "
                  f"turn the game's HDR peak brightness slider down (roughly −{diff:,} nits) so bright highlights don't clip.")
    elif ratio > 1.10:
        status = "slightly_high"
        slider_action = "Down a tiny bit"
        verdict = "Down a tiny bit"
        advice = (f"Pixel peak hit {abs_peak:,.0f} nits (0.1% area max {peak_max:,.0f}) vs your {target:,}-nit target — "
                  f"nudge HDR peak brightness down a tiny bit (roughly −{diff:,} nits) to keep highlights from clipping.")
    elif ratio < 0.78 and rgb_p95 < target * 0.85:
        status = "low"
        slider_action = "Turn up"
        verdict = "Turn up"
        dark_note = (" This session stayed quite dark overall though, so check an outdoor or brightly lit scene first."
                     if avg_max_nits < 35.0 else "")
        advice = (f"Pixel peak only reached {abs_peak:,.0f} nits (0.1% area max {peak_max:,.0f}) vs your {target:,}-nit target — "
                  f"turn the game's HDR peak brightness slider up (roughly +{diff:,} nits).{dark_note}")
    elif ratio < 0.90 and rgb_p95 < target * 0.92:
        status = "slightly_low"
        slider_action = "Up a tiny bit"
        verdict = "Up a tiny bit"
        dark_note = (" (Check a bright scene first if this run was mostly dark.)" if avg_max_nits < 35.0 else "")
        advice = (f"Pixel peak reached {abs_peak:,.0f} nits (0.1% area max {peak_max:,.0f}) vs your {target:,}-nit target — "
                  f"nudge HDR peak brightness up a tiny bit (roughly +{diff:,} nits).{dark_note}")
    else:
        status = "good"
        slider_action = "Don't touch"
        verdict = "Don't touch"
        advice = (f"Pixel peak hit {abs_peak:,.0f} nits (0.1% area max {peak_max:,.0f}) vs your {target:,}-nit target — "
                  f"right on the money, leave the slider where it is.")

    out.update(
        status=status,
        slider_action=slider_action,
        verdict=verdict,
        advice=advice,
        peak_nits=round(peak_p95, 1),
        peak_max_nits=round(peak_max, 1),
        abs_peak_nits=round(abs_peak, 1),
        cal_peak_nits=round(cal_peak, 1),
        max_rgb_nits=round(rgb_p95, 1),
        avg_nits=round(avg_nits, 1),
        avg_max_nits=round(avg_max_nits, 1),
        med_nits=round(med_nits, 1),
        p99_med_nits=round(p99_med_nits, 1),
        p99_max_nits=round(p99_max_nits, 1),
        over_target_pct=round(over_target_pct, 1),
        black_floor="raised" if black_raised else "good",
        black_nits=round(dark_p01, 2),
        black_min_nits=round(dark_min, 2),
        dark_zero_pct=round(dark_zero, 1),
        wide_gamut_pct=round(wide_med, 1),
    )
    return out


def timeseries(d, max_points=800):
    """Chart data: highlight peak (p999) and scene average (avg) in nits over the session."""
    if not d:
        return None
    hdr = d["hdr"] >= 0.5
    if not hdr.any():
        return None
    n = d["t"].size
    step = max(1, int(np.ceil(n / max_points)))
    pad = (-n) % step

    def agg(v, fn):
        vv = np.where(hdr, v, np.nan)
        vv = np.concatenate([vv, np.full(pad, np.nan)]).reshape(-1, step)
        with np.errstate(all="ignore"):
            return fn(vv, axis=1)

    tt = d["t"][::step]
    ap = agg(d["peak"], np.nanmax)
    pk = agg(d["p999"], np.nanmax)
    av = agg(d["avg"], np.nanmean)
    bl = agg(d["p01"], np.nanmin)
    r = lambda v, dec: [None if not np.isfinite(x) else round(float(x), dec) for x in v]   # noqa: E731
    return {"t": r(tt, 1), "abs_peak": r(ap, 1), "peak": r(pk, 1), "avg": r(av, 1), "black": r(bl, 2)}
