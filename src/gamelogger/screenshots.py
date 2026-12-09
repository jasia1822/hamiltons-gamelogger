"""HDR & SDR screenshot capture, conversion via hdrfix.exe, browser-viewable HDR PNG, and Discord clipboard sharing.

Each screenshot lives in data/screenshots/<id>/:
  meta.json    game, session, FPS, HDR peak nits, display, hdrfix settings, note
  master.jxr   full-res 16-bit float scRGB JPEG XR (written via Windows WIC, opens in Windows Photos in HDR)
  hdr.png      full-res 16-bit BT.2020 PQ PNG with cICP chunk (renders in real HDR in Chrome/Edge)
  sdr.jpg      standard SDR JPEG converted by tools/hdrfix.exe (for Discord & sharing)
  thumb.jpg    640 px SDR thumbnail for fast gallery loading
"""
import ctypes
from ctypes import wintypes
import io
import json
import logging
import os
import re
import shutil
import struct
import subprocess
import threading
import time
import zlib

import numpy as np
from PIL import Image, ImageGrab

from . import display, hdr, hotkeys, paths, winapi

log = logging.getLogger("gamelogger.screenshots")

TONE_MAPS = ("hable", "aces", "uncharted2", "reinhard", "reinhard-rgb", "linear")
COLOR_MAPS = ("clip", "desaturate", "darken")

_capture_lock = threading.Lock()
_meta_lock = threading.Lock()


def _slug(s):
    return re.sub(r"[^A-Za-z0-9]+", "-", str(s or "")).strip("-").lower()[:40] or "desktop"


def find_hdrfix(cfg=None):
    """Locate hdrfix.exe (custom path in config, or tools/hdrfix.exe)."""
    cfg = cfg or {}
    custom = str(cfg.get("hdrfix_path") or "").strip().strip('"')
    if custom and os.path.isfile(custom):
        return custom
    p = paths.TOOLS / "hdrfix.exe"
    if p.is_file():
        return str(p)
    found = shutil.which("hdrfix.exe") or shutil.which("hdrfix")
    return found


# ------------------------------------------------------------------ WIC JPEG XR encoder (16-bit float scRGB)
if winapi.IS_WINDOWS:
    _ole32 = ctypes.WinDLL("ole32")
    _ole32.CoInitializeEx.argtypes = (ctypes.c_void_p, wintypes.DWORD)
    _ole32.CoInitializeEx.restype = ctypes.c_uint32
    _ole32.CoUninitialize.argtypes = ()
    _ole32.CoUninitialize.restype = None
    _ole32.CoCreateInstance.argtypes = (
        ctypes.POINTER(hdr.GUID), ctypes.c_void_p, wintypes.DWORD,
        ctypes.POINTER(hdr.GUID), ctypes.POINTER(ctypes.c_void_p),
    )
    _ole32.CoCreateInstance.restype = ctypes.c_uint32

    _CLSID_WICImagingFactory = hdr._guid("cacaf262-9370-4615-a13b-9f5539da4c0a")
    _IID_IWICImagingFactory = hdr._guid("ec5ec8a9-c395-4314-9c77-54d7a935ff70")
    _GUID_ContainerFormatWmp = hdr._guid("57a37caa-367a-4540-916b-f183c5093a4b")
    _GUID_WICPixelFormat64bppRGBAHalf = hdr._guid("6fddc324-4e03-4bfe-b185-3d77768dc93a")


def save_jxr_fp16(rgba_f16: np.ndarray, path: str):
    """Encode (H, W, 4) float16 scRGB pixels to a standard Windows JPEG XR (.jxr) via WIC."""
    if not winapi.IS_WINDOWS:
        raise OSError("JPEG XR encoding requires Windows WIC")
    hr_init = _ole32.CoInitializeEx(None, 2)  # COINIT_APARTMENTTHREADED (RPC_E_CHANGED_MODE is fine)
    co_inited = hr_init in (0, 1)
    factory = ctypes.c_void_p()
    hr = _ole32.CoCreateInstance(
        ctypes.byref(_CLSID_WICImagingFactory), None, 1,
        ctypes.byref(_IID_IWICImagingFactory), ctypes.byref(factory),
    )
    if hr != 0 or not factory.value:
        if co_inited:
            _ole32.CoUninitialize()
        raise OSError(f"WIC factory creation failed (0x{hr:08x})")
    stream = ctypes.c_void_p()
    encoder = ctypes.c_void_p()
    frame = ctypes.c_void_p()
    props = ctypes.c_void_p()
    try:
        hr = hdr._vt(factory.value, 14, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p))(
            factory.value, ctypes.byref(stream))
        if hr != 0:
            raise OSError(f"WIC CreateStream failed (0x{hr:08x})")
        hr = hdr._vt(stream.value, 15, ctypes.c_uint32, wintypes.LPCWSTR, wintypes.DWORD)(
            stream.value, str(path), 0x40000000)       # GENERIC_WRITE
        if hr != 0:
            raise OSError(f"WIC InitializeFromFilename failed (0x{hr:08x})")
        hr = hdr._vt(factory.value, 8, ctypes.c_uint32,
                     ctypes.POINTER(hdr.GUID), ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))(
            factory.value, ctypes.byref(_GUID_ContainerFormatWmp), None, ctypes.byref(encoder))
        if hr != 0:
            raise OSError(f"WIC CreateEncoder(WMP) failed (0x{hr:08x})")
        hr = hdr._vt(encoder.value, 3, ctypes.c_uint32, ctypes.c_void_p, wintypes.UINT)(
            encoder.value, stream.value, 2)            # WICBitmapEncoderNoCache
        if hr != 0:
            raise OSError(f"WIC Encoder::Initialize failed (0x{hr:08x})")
        hr = hdr._vt(encoder.value, 10, ctypes.c_uint32,
                     ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p))(
            encoder.value, ctypes.byref(frame), ctypes.byref(props))
        if hr != 0:
            raise OSError(f"WIC CreateNewFrame failed (0x{hr:08x})")
        hr = hdr._vt(frame.value, 3, ctypes.c_uint32, ctypes.c_void_p)(frame.value, props.value)
        if hr != 0:
            raise OSError(f"WIC Frame::Initialize failed (0x{hr:08x})")
        h, w, _ = rgba_f16.shape
        hr = hdr._vt(frame.value, 4, ctypes.c_uint32, wintypes.UINT, wintypes.UINT)(frame.value, w, h)
        if hr != 0:
            raise OSError(f"WIC SetSize failed (0x{hr:08x})")
        pf = hdr.GUID(
            _GUID_WICPixelFormat64bppRGBAHalf.Data1, _GUID_WICPixelFormat64bppRGBAHalf.Data2,
            _GUID_WICPixelFormat64bppRGBAHalf.Data3, _GUID_WICPixelFormat64bppRGBAHalf.Data4,
        )
        hr = hdr._vt(frame.value, 6, ctypes.c_uint32, ctypes.POINTER(hdr.GUID))(frame.value, ctypes.byref(pf))
        if hr != 0:
            raise OSError(f"WIC SetPixelFormat failed (0x{hr:08x})")
        buf = np.ascontiguousarray(rgba_f16, dtype=np.float16)
        hr = hdr._vt(frame.value, 10, ctypes.c_uint32,
                     wintypes.UINT, wintypes.UINT, wintypes.UINT, ctypes.c_void_p)(
            frame.value, h, w * 8, buf.nbytes, buf.ctypes.data)
        if hr != 0:
            raise OSError(f"WIC WritePixels failed (0x{hr:08x})")
        hr = hdr._vt(frame.value, 12, ctypes.c_uint32)(frame.value)
        if hr != 0:
            raise OSError(f"WIC Frame::Commit failed (0x{hr:08x})")
        hr = hdr._vt(encoder.value, 11, ctypes.c_uint32)(encoder.value)
        if hr != 0:
            raise OSError(f"WIC Encoder::Commit failed (0x{hr:08x})")
    finally:
        for p in (props.value, frame.value, encoder.value, stream.value, factory.value):
            hdr._release(p)
        if co_inited:
            _ole32.CoUninitialize()


# ------------------------------------------------------------------ Browser-viewable HDR PNG (BT.2020 PQ + cICP)
_M_709_TO_2020 = np.array([
    [0.6274040, 0.3292820, 0.0433136],
    [0.0690970, 0.9195400, 0.0113612],
    [0.0163916, 0.0880132, 0.8955950],
], dtype=np.float32)

_PQ_M1 = np.float32(2610.0 / 16384.0)
_PQ_M2 = np.float32(2523.0 / 4096.0 * 128.0)
_PQ_C1 = np.float32(3424.0 / 4096.0)
_PQ_C2 = np.float32(2413.0 / 4096.0 * 32.0)
_PQ_C3 = np.float32(2392.0 / 4096.0 * 32.0)


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(tag)
    crc = zlib.crc32(data, crc) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def save_hdr_pq_png(rgba_f16: np.ndarray, path: str):
    """Write a 16-bit BT.2020 ST.2084 PQ PNG with cICP chunk so Chrome/Edge displays it in true HDR."""
    h, w, _ = rgba_f16.shape
    rgb = np.nan_to_num(rgba_f16[:, :, :3].astype(np.float32, copy=False), nan=0.0, posinf=125.0, neginf=0.0)
    # Linear scRGB (Rec.709 primaries, 1.0 = 80 nits) -> Rec.2020 linear normalized to 10,000 nits
    r2020 = np.clip(rgb @ _M_709_TO_2020.T, 0.0, 125.0) * np.float32(80.0 / 10000.0)
    ym = np.power(r2020, _PQ_M1)
    pq = np.power((_PQ_C1 + _PQ_C2 * ym) / (np.float32(1.0) + _PQ_C3 * ym), _PQ_M2)
    # 12-bit precision expanded to 16-bit big-endian: zero banding on 10-bit OLEDs, much better PNG compression
    q12 = np.clip(np.rint(pq * np.float32(4095.0)), 0, 4095).astype(np.uint16)
    u16 = ((q12 << 4) | (q12 >> 8)).astype(">u2")
    raw = np.empty((h, 1 + w * 6), dtype=np.uint8)
    raw[:, 0] = 0       # filter: None (fast; 12-bit quantized rows compress very cleanly)
    raw[:, 1:] = u16.view(np.uint8).reshape(h, w * 6)
    idat = zlib.compress(raw.tobytes(), level=1)

    ihdr = struct.pack(">IIBBBBB", w, h, 16, 2, 0, 0, 0)       # 16-bit RGB
    cicp = struct.pack("BBBB", 9, 16, 0, 1)                    # BT.2020, ST.2084 PQ, Identity RGB, Full range
    tmp = str(path) + ".tmp"
    with open(tmp, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n")
        f.write(_png_chunk(b"IHDR", ihdr))
        f.write(_png_chunk(b"cICP", cicp))
        f.write(_png_chunk(b"IDAT", idat))
        f.write(_png_chunk(b"IEND", b""))
    os.replace(tmp, path)


# ------------------------------------------------------------------ hdrfix SDR conversion + thumbnails
def convert_with_hdrfix(jxr_path: str, out_path: str, opts: dict, cfg=None):
    """Run tools/hdrfix.exe on a .jxr file to produce an SDR .jpg or .png."""
    exe = find_hdrfix(cfg)
    if not exe:
        raise FileNotFoundError("hdrfix.exe was not found in GameLogger's tools folder")
    tm = str(opts.get("tone_map") or "hable").strip().lower()
    if tm not in TONE_MAPS:
        tm = "hable"
    cm = str(opts.get("color_map") or "clip").strip().lower()
    if cm not in COLOR_MAPS:
        cm = "clip"
    exp = float(opts.get("exposure") or 0.0)
    cmd = [exe, f"--tone-map={tm}", f"--color-map={cm}"]
    if abs(exp) >= 1e-4:
        cmd.append(f"--exposure={exp:+.2f}")
    if opts.get("auto_exposure") is not None:
        ae = float(opts["auto_exposure"])
        if abs(ae - 0.5) >= 1e-4:
            cmd.append(f"--auto-exposure={ae:.3f}")
    if opts.get("hdr_max") and tm in ("reinhard", "reinhard-rgb"):
        cmd.append(f"--hdr-max={opts['hdr_max']}")
    if opts.get("saturation") is not None:
        sat = float(opts["saturation"])
        if abs(sat - 1.0) >= 1e-4:
            cmd.append(f"--saturation={sat:.2f}")
    if opts.get("post_gamma") is not None:
        pg = float(opts["post_gamma"])
        if abs(pg - 1.0) >= 1e-4:
            cmd.append(f"--post-gamma={pg:.2f}")
    tmp = str(out_path) + ".tmp" + os.path.splitext(str(out_path))[1]
    cmd.extend([str(jxr_path), tmp])
    r = subprocess.run(cmd, capture_output=True, text=True, creationflags=winapi.CREATE_NO_WINDOW, timeout=30)
    if r.returncode != 0 or not os.path.isfile(tmp):
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        msg = (r.stderr or r.stdout or f"exit code {r.returncode}").strip()
        raise RuntimeError(f"hdrfix failed: {msg}")
    os.replace(tmp, out_path)


def _fallback_tonemap_sdr(rgba_f16: np.ndarray, out_path: str):
    """Simple Hable filmic fallback if hdrfix.exe is ever missing."""
    rgb = np.clip(np.nan_to_num(rgba_f16[:, :, :3].astype(np.float32), nan=0.0), 0.0, 125.0)
    # Hable / Uncharted 2 filmic curve
    A, B, C, D, E, F = 0.15, 0.50, 0.10, 0.20, 0.02, 0.30
    def _h(x):
        return ((x * (A * x + C * B) + D * E) / (x * (A * x + B) + D * F)) - E / F
    curr = _h(rgb * 2.0) / _h(11.2)
    curr = np.clip(curr, 0.0, 1.0)
    srgb = np.where(curr <= 0.0031308, curr * 12.92, 1.055 * np.power(curr, 1.0 / 2.4) - 0.055)
    u8 = np.clip(np.rint(srgb * 255.0), 0, 255).astype(np.uint8)
    Image.fromarray(u8, mode="RGB").save(out_path, format="JPEG", quality=93)


def make_thumb(src_path: str, thumb_path: str, max_w=640):
    with Image.open(src_path) as im:
        im = im.convert("RGB")
        if im.width > max_w:
            nh = max(1, int(round(im.height * (max_w / im.width))))
            im = im.resize((max_w, nh), Image.Resampling.LANCZOS)
        tmp = str(thumb_path) + ".tmp.jpg"
        im.save(tmp, format="JPEG", quality=84, optimize=True)
        os.replace(tmp, thumb_path)


# ------------------------------------------------------------------ metadata helpers
def _shot_dir(shot_id: str):
    clean_id = os.path.basename(str(shot_id or "").strip())
    if not clean_id or clean_id in (".", "..") or clean_id != shot_id:
        raise ValueError("Invalid screenshot id")
    return paths.SCREENSHOTS / clean_id


def _save_meta(folder, meta: dict):
    with _meta_lock:
        tmp = os.path.join(str(folder), "meta.json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(meta, f, indent=2)
        os.replace(tmp, os.path.join(str(folder), "meta.json"))


def _load_meta(folder):
    p = os.path.join(str(folder), "meta.json")
    if not os.path.isfile(p):
        return None
    try:
        with open(p, encoding="utf-8") as f:
            m = json.load(f)
    except Exception:
        return None
    if not isinstance(m, dict) or not m.get("id"):
        return None
    # Refresh file flags from disk so background HDR PNG completion shows up right away
    m["has_jxr"] = os.path.isfile(os.path.join(str(folder), "master.jxr"))
    m["has_hdr_png"] = os.path.isfile(os.path.join(str(folder), "hdr.png"))
    m["has_sdr"] = os.path.isfile(os.path.join(str(folder), "sdr.jpg"))
    m["has_thumb"] = os.path.isfile(os.path.join(str(folder), "thumb.jpg"))
    return m


def _active_context(watcher):
    """Return game/session/FPS/display details for the current moment."""
    now = time.time()
    ctx = {
        "game_key": "desktop", "game_name": "Desktop", "session_id": None, "session_t": None,
        "profile": None, "fps": None, "display": None, "device": None,
    }
    if watcher and getattr(watcher, "session", None):
        s = watcher.session
        ctx["game_key"] = s.game.key
        ctx["game_name"] = s.game.name
        ctx["session_id"] = s.id
        ctx["session_t"] = round(max(0.0, now - s.meta["start_ts"]), 1)
        ctx["profile"] = s.meta.get("profile")
        disp = s.meta.get("display") or {}
        ctx["display"] = disp.get("name") or disp.get("pnp") or None
        ctx["device"] = disp.get("device") or None
        try:
            snap = s.monitor.snapshot() if s.monitor else {}
            if snap.get("fps_now"):
                ctx["fps"] = round(float(snap["fps_now"]), 1)
        except Exception:
            pass
    else:
        ctx["device"] = hdr.device_for_foreground()
        if winapi.IS_WINDOWS:
            try:
                fg = winapi.foreground_pid()
                if fg:
                    titles = winapi.window_titles_for_pid(fg)
                    if titles:
                        t = titles[0].strip()
                        if t and "gamelogger" not in t.lower():
                            ctx["window_title"] = t[:80]
            except Exception:
                pass
    if not ctx["display"] and ctx["device"]:
        try:
            dinfo = display.friendly_name({"device": ctx["device"]})
            ctx["display"] = (dinfo or {}).get("name") or ctx["device"]
        except Exception:
            pass
    return ctx


# ------------------------------------------------------------------ capture pipeline
def capture(watcher=None, cfg=None, delay_s=0.0, source="hotkey", beep_kind="shot", compare_only=False):
    """Grab a live HDR (or SDR) screenshot, convert to SDR via hdrfix.exe, and save browser HDR PNG."""
    cfg = cfg or {}
    delay = max(0.0, min(10.0, float(delay_s or 0.0)))
    if delay > 0:
        time.sleep(delay)

    if not _capture_lock.acquire(timeout=1.5):
        return {"ok": False, "error": "Another screenshot is already being captured"}

    try:
        paths.ensure_dirs()
        ctx = _active_context(watcher)
        now = time.time()
        cap = hdr.capture_frame(ctx.get("device"))

        # Fallback to Pillow ImageGrab for static SDR desktops if DXGI had no frame
        pil_fallback = None
        if not cap.get("ok"):
            try:
                pil_fallback = ImageGrab.grab()
            except Exception as e:
                return {"ok": False, "error": cap.get("error") or f"Screen capture failed: {e}"}

        if cfg.get("screenshot_beeps", True) and beep_kind:
            hotkeys.beep(beep_kind)

        base_id = time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + "-" + _slug(ctx["game_name"])
        shot_id = base_id
        n = 1
        while (paths.SCREENSHOTS / shot_id).exists():
            n += 1
            shot_id = f"{base_id}-{n}"
        folder = paths.SCREENSHOTS / shot_id
        folder.mkdir(parents=True, exist_ok=True)

        tone_map = str(cfg.get("screenshot_tone_map") or "hable").lower()
        exposure = float(cfg.get("screenshot_exposure") or 0.0)
        color_map = str(cfg.get("screenshot_color_map") or "clip").lower()
        keep_hdr = bool(cfg.get("screenshot_keep_hdr", True))

        is_hdr = bool(cap.get("ok") and cap.get("hdr"))
        metrics = cap.get("metrics") or {}
        if pil_fallback is not None:
            w, h = pil_fallback.size
        else:
            w, h = int(cap["w"]), int(cap["h"])

        meta = {
            "id": shot_id,
            "ts": now,
            "game_key": ctx["game_key"],
            "game_name": ctx["game_name"],
            "session_id": ctx["session_id"],
            "session_t": ctx["session_t"],
            "profile": ctx["profile"],
            "window_title": ctx.get("window_title"),
            "hdr": is_hdr,
            "width": w,
            "height": h,
            "display": ctx.get("display"),
            "fps": ctx.get("fps"),
            "hdr_peak_nits": metrics.get("peak") if is_hdr else None,
            "hdr_p999_nits": metrics.get("p999") if is_hdr else None,
            "hdr_avg_nits": metrics.get("avg") if is_hdr else None,
            "tone_map": tone_map,
            "exposure": exposure,
            "color_map": color_map,
            "hdr_max": "100%",
            "auto_exposure": 0.5,
            "post_gamma": 1.0,
            "saturation": 1.0,
            "note": "",
            "source": source,
            "compare_only": bool(compare_only),
            "sdr_ver": 1,
            "hdr_png_pending": bool(is_hdr and keep_hdr),
        }

        sdr_path = str(folder / "sdr.jpg")
        thumb_path = str(folder / "thumb.jpg")
        jxr_path = str(folder / "master.jxr")
        hdr_png_path = str(folder / "hdr.png")

        if is_hdr:
            rgba_f16 = cap["rgba_f16"]
            save_jxr_fp16(rgba_f16, jxr_path)
            try:
                convert_with_hdrfix(jxr_path, sdr_path, meta, cfg)
            except Exception as e:
                log.warning("hdrfix conversion failed (%s); using built-in fallback", e)
                meta["hdrfix_error"] = str(e)
                _fallback_tonemap_sdr(rgba_f16, sdr_path)
            make_thumb(sdr_path, thumb_path)
            if not keep_hdr:
                try:
                    os.remove(jxr_path)
                except OSError:
                    pass
                meta["hdr_png_pending"] = False
            _save_meta(folder, meta)

            if keep_hdr:
                def _write_hdr_png(arr, out_p, fold, m):
                    try:
                        if not os.path.isdir(str(fold)):
                            return
                        save_hdr_pq_png(arr, out_p)
                    except Exception:
                        log.exception("HDR PNG encode failed for %s", m["id"])
                    finally:
                        with _meta_lock:
                            if os.path.isdir(str(fold)):
                                cur = _load_meta(fold) or dict(m)
                                cur["hdr_png_pending"] = False
                                tmp = os.path.join(str(fold), "meta.json.tmp")
                                with open(tmp, "w", encoding="utf-8") as mf:
                                    json.dump(cur, mf, indent=2)
                                os.replace(tmp, os.path.join(str(fold), "meta.json"))
                threading.Thread(
                    target=_write_hdr_png, args=(rgba_f16, hdr_png_path, folder, dict(meta)),
                    name="hdr-png", daemon=True,
                ).start()
        else:
            if pil_fallback is not None:
                pil_fallback.convert("RGB").save(sdr_path, format="JPEG", quality=93)
            else:
                bgra = cap["bgra_u8"]
                rgb = bgra[:, :, 2::-1]
                Image.fromarray(rgb, mode="RGB").save(sdr_path, format="JPEG", quality=93)
            make_thumb(sdr_path, thumb_path)
            _save_meta(folder, meta)

        loaded = _load_meta(folder) or meta
        log.info("screenshot saved: %s (%s, %dx%d, hdr=%s)", shot_id, ctx["game_name"], w, h, is_hdr)
        return {"ok": True, "shot": loaded}
    except Exception as e:
        log.exception("screenshot capture failed")
        return {"ok": False, "error": str(e)}
    finally:
        _capture_lock.release()


# ------------------------------------------------------------------ re-tone / query / manage
def reconvert(shot_id: str, opts: dict, cfg=None):
    folder = _shot_dir(shot_id)
    meta = _load_meta(folder)
    if not meta:
        raise KeyError("Screenshot not found")
    jxr_path = folder / "master.jxr"
    if not jxr_path.is_file():
        raise ValueError("This screenshot doesn't have an HDR master (.jxr) file to re-convert")

    tm = str(opts.get("tone_map", meta.get("tone_map", "hable"))).strip().lower()
    if tm not in TONE_MAPS:
        raise ValueError(f"Unknown tone-map: {tm}")
    cm = str(opts.get("color_map", meta.get("color_map", "clip"))).strip().lower()
    if cm not in COLOR_MAPS:
        raise ValueError(f"Unknown colour map: {cm}")
    exp = max(-4.0, min(4.0, float(opts.get("exposure", meta.get("exposure", 0.0)))))
    ae = max(0.05, min(0.95, float(opts.get("auto_exposure", meta.get("auto_exposure", 0.5)))))
    pg = max(0.4, min(2.5, float(opts.get("post_gamma", meta.get("post_gamma", 1.0)))))
    sat = max(0.1, min(2.5, float(opts.get("saturation", meta.get("saturation", 1.0)))))
    hmax = str(opts.get("hdr_max", meta.get("hdr_max", "100%"))).strip()[:16] or "100%"

    new_opts = {
        "tone_map": tm, "color_map": cm, "exposure": round(exp, 2),
        "auto_exposure": round(ae, 3), "post_gamma": round(pg, 2),
        "saturation": round(sat, 2), "hdr_max": hmax,
    }
    sdr_path = str(folder / "sdr.jpg")
    thumb_path = str(folder / "thumb.jpg")
    convert_with_hdrfix(str(jxr_path), sdr_path, new_opts, cfg)
    make_thumb(sdr_path, thumb_path)
    meta.update(new_opts)
    meta.pop("hdrfix_error", None)
    meta["sdr_ver"] = int(meta.get("sdr_ver") or 1) + 1
    _save_meta(folder, meta)
    return _load_meta(folder)


def list_shots(game_key=None, session_id=None, limit=500, include_compare=False):
    if not paths.SCREENSHOTS.is_dir():
        return []
    out = []
    for name in os.listdir(paths.SCREENSHOTS):
        folder = paths.SCREENSHOTS / name
        if not folder.is_dir():
            continue
        m = _load_meta(folder)
        if not m:
            continue
        if not include_compare and m.get("compare_only"):
            continue
        if game_key and m.get("game_key") != game_key:
            continue
        if session_id and m.get("session_id") != session_id:
            continue
        out.append(m)
    out.sort(key=lambda x: x.get("ts") or 0, reverse=True)
    return out[:max(1, int(limit or 500))]


def get_shot(shot_id: str):
    folder = _shot_dir(shot_id)
    return _load_meta(folder)


def update_shot(shot_id: str, note=None):
    folder = _shot_dir(shot_id)
    meta = _load_meta(folder)
    if not meta:
        raise KeyError("Screenshot not found")
    if note is not None:
        meta["note"] = str(note)[:500]
    _save_meta(folder, meta)
    return _load_meta(folder)


def delete_shot(shot_id: str):
    folder = _shot_dir(shot_id)
    if not folder.is_dir():
        raise KeyError("Screenshot not found")
    # Remove any comparison referencing this screenshot and clear pending if it matched
    _purge_shot_from_comparisons(shot_id)
    # Send to Windows Recycle Bin when possible so it's recoverable
    if winapi.IS_WINDOWS:
        try:
            r = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "Add-Type -AssemblyName Microsoft.VisualBasic; "
                 "[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory("
                 f"'{str(folder).replace(chr(39), chr(39)*2)}','OnlyErrorDialogs','SendToRecycleBin')"],
                capture_output=True, creationflags=winapi.CREATE_NO_WINDOW, timeout=15,
            )
            if r.returncode == 0 and not folder.exists():
                return True
        except Exception:
            log.debug("Recycle Bin delete failed; falling back to rmtree", exc_info=True)
    shutil.rmtree(folder, ignore_errors=False)
    return True


def file_path(shot_id: str, name: str):
    folder = _shot_dir(shot_id)
    if name not in ("sdr.jpg", "thumb.jpg", "hdr.png", "master.jxr"):
        raise ValueError("Unknown screenshot file")
    p = folder / name
    if not p.is_file():
        raise KeyError("File not found")
    return p


def download_filename(meta: dict, kind: str) -> str:
    game = _slug(meta.get("game_name") or "screenshot")
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(meta.get("ts") or time.time()))
    ext = {"sdr.jpg": "-sdr.jpg", "hdr.png": "-hdr.png", "master.jxr": "-hdr.jxr"}.get(kind, ".jpg")
    return f"{game}-{stamp}{ext}"


# ------------------------------------------------------------------ side-by-side comparisons
_cmp_lock = threading.Lock()
_cmp_cap_lock = threading.Lock()


def _cmp_file():
    return paths.SCREENSHOTS / "comparisons.json"


def _pending_file():
    return paths.SCREENSHOTS / "pending_compare.json"


def _read_json(p, default):
    try:
        if p.is_file():
            return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        pass
    return default


def _write_json(p, obj):
    paths.ensure_dirs()
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(obj, indent=2), encoding="utf-8")
    os.replace(str(tmp), str(p))


def _load_cmp_rows():
    rows = _read_json(_cmp_file(), [])
    return rows if isinstance(rows, list) else []


def _save_cmp_rows(rows):
    _write_json(_cmp_file(), rows)


def _hydrate_comparison(row):
    if not isinstance(row, dict):
        return None
    # Support both classic 2-way (before_id / after_id) and multi-way (shot_ids: 2..4)
    raw_ids = row.get("shot_ids") if isinstance(row.get("shot_ids"), list) and len(row.get("shot_ids")) >= 2 else [row.get("before_id"), row.get("after_id")]
    raw_ids = [sid for sid in raw_ids if sid]
    if len(raw_ids) < 2:
        return None
    shots = []
    for sid in raw_ids[:4]:
        try:
            sh = get_shot(sid)
        except Exception:
            sh = None
        if not sh:
            return None
        shots.append(sh)
    raw_labels = row.get("labels") if isinstance(row.get("labels"), list) else None
    if not raw_labels or len(raw_labels) != len(shots):
        defaults = [row.get("before_label") or "Before", row.get("after_label") or "After", "Shot C", "Shot D"]
        raw_labels = defaults[:len(shots)]
    out = dict(row)
    out["shot_ids"] = [s["id"] for s in shots]
    out["shots"] = shots
    out["labels"] = [str(x or f"Shot {i+1}") for i, x in enumerate(raw_labels)]
    out["before_id"] = shots[0]["id"]
    out["after_id"] = shots[1]["id"]
    out["before"] = shots[0]
    out["after"] = shots[1]
    out["before_label"] = out["labels"][0]
    out["after_label"] = out["labels"][1]
    out["hdr"] = any(bool(s.get("hdr")) for s in shots)
    out["game_key"] = out.get("game_key") or shots[0].get("game_key") or "desktop"
    out["game_name"] = out.get("game_name") or shots[0].get("game_name") or "Desktop"
    return out


def get_pending_compare():
    with _cmp_lock:
        raw = _read_json(_pending_file(), None)
        if not isinstance(raw, dict) or not raw.get("shot_id"):
            return None
        try:
            sh = get_shot(raw["shot_id"])
        except Exception:
            sh = None
        if not sh:
            try:
                _pending_file().unlink()
            except OSError:
                pass
            return None
        return {
            "shot_id": sh["id"],
            "ts": raw.get("ts") or sh.get("ts"),
            "game_key": raw.get("game_key") or sh.get("game_key") or "desktop",
            "game_name": raw.get("game_name") or sh.get("game_name") or "Desktop",
            "shot": sh,
        }


def cancel_pending_compare(delete_shot_file=True):
    shot_id = None
    with _cmp_lock:
        raw = _read_json(_pending_file(), None)
        if isinstance(raw, dict):
            shot_id = raw.get("shot_id")
        try:
            _pending_file().unlink()
        except OSError:
            pass
    if shot_id:
        if delete_shot_file:
            try:
                sh = get_shot(shot_id)
                if sh and sh.get("compare_only"):
                    delete_shot(shot_id)
            except Exception:
                pass
        else:
            try:
                folder = _shot_dir(shot_id)
                meta = _load_meta(folder)
                if meta and meta.get("compare_only"):
                    meta["compare_only"] = False
                    _save_meta(folder, meta)
            except Exception:
                pass
    return {"ok": True, "cancelled": shot_id}


def _purge_shot_from_comparisons(shot_id: str):
    with _cmp_lock:
        rows = _load_cmp_rows()
        kept = []
        changed = False
        for r in rows:
            sids = r.get("shot_ids") if isinstance(r.get("shot_ids"), list) else [r.get("before_id"), r.get("after_id")]
            if shot_id in sids:
                changed = True
                continue
            kept.append(r)
        if changed:
            _save_cmp_rows(kept)
        raw = _read_json(_pending_file(), None)
        if isinstance(raw, dict) and raw.get("shot_id") == shot_id:
            try:
                _pending_file().unlink()
            except OSError:
                pass


def list_comparisons(game_key=None, limit=300):
    with _cmp_lock:
        rows = _load_cmp_rows()
    out = []
    for r in rows:
        h = _hydrate_comparison(r)
        if not h:
            continue
        if game_key and h.get("game_key") != game_key:
            continue
        out.append(h)
    out.sort(key=lambda x: x.get("ts") or 0, reverse=True)
    return out[:max(1, int(limit or 300))]


def get_comparison(cmp_id: str):
    with _cmp_lock:
        rows = _load_cmp_rows()
    for r in rows:
        if r.get("id") == cmp_id:
            return _hydrate_comparison(r)
    return None


def create_comparison(before_id="", after_id="", title="", before_label="Before", after_label="After",
                      note="", source="manual", shot_ids=None, labels=None):
    if isinstance(shot_ids, list) and len(shot_ids) >= 2:
        clean_ids = []
        for sid in shot_ids[:4]:
            if sid and sid not in clean_ids:
                clean_ids.append(str(sid))
    else:
        if not before_id or not after_id:
            raise ValueError("Pick two screenshots to compare")
        if before_id == after_id:
            raise ValueError("Pick two different screenshots to compare")
        clean_ids = [str(before_id), str(after_id)]
    if len(clean_ids) < 2:
        raise ValueError("Pick at least two different screenshots to compare")
    loaded = []
    for sid in clean_ids:
        sh = get_shot(sid)
        if not sh:
            raise KeyError("One of those screenshots was not found")
        loaded.append(sh)
    defaults = [str(before_label or "Before").strip() or "Before",
                str(after_label or "After").strip() or "After", "Shot C", "Shot D"]
    if isinstance(labels, list) and len(labels) == len(clean_ids):
        lbls = [(str(x or "").strip() or defaults[i])[:48] for i, x in enumerate(labels)]
    else:
        lbls = [defaults[i][:48] for i in range(len(clean_ids))]

    now = time.time()
    gname = loaded[-1].get("game_name") or loaded[0].get("game_name") or "Desktop"
    gkey = loaded[-1].get("game_key") or loaded[0].get("game_key") or "desktop"
    base_id = "cmp-" + time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + "-" + _slug(gname)
    with _cmp_lock:
        rows = _load_cmp_rows()
        existing = {r.get("id") for r in rows}
        cid = base_id
        n = 1
        while cid in existing:
            n += 1
            cid = f"{base_id}-{n}"
        rec = {
            "id": cid,
            "ts": now,
            "game_key": gkey,
            "game_name": gname,
            "title": str(title or "").strip()[:120],
            "before_id": clean_ids[0],
            "after_id": clean_ids[1],
            "shot_ids": clean_ids,
            "before_label": lbls[0],
            "after_label": lbls[1],
            "labels": lbls,
            "note": str(note or "")[:500],
            "source": str(source or "manual"),
        }
        rows.append(rec)
        _save_cmp_rows(rows)
    return _hydrate_comparison(rec)


def update_comparison(cmp_id: str, title=None, before_label=None, after_label=None, note=None,
                      swap=False, labels=None, add_shot_id=None, add_label=None, remove_index=None):
    with _cmp_lock:
        rows = _load_cmp_rows()
        target = None
        for r in rows:
            if r.get("id") == cmp_id:
                target = r
                break
        if not target:
            raise KeyError("Comparison not found")
        sids = list(target.get("shot_ids") or [target.get("before_id"), target.get("after_id")])
        lbls = list(target.get("labels") or [target.get("before_label", "Before"), target.get("after_label", "After")])
        while len(lbls) < len(sids):
            lbls.append(f"Shot {chr(65 + len(lbls))}")
        if swap and len(sids) >= 2:
            sids[0], sids[1] = sids[1], sids[0]
            lbls[0], lbls[1] = lbls[1], lbls[0]
        if add_shot_id:
            if len(sids) >= 4:
                raise ValueError("A comparison can hold up to 4 screenshots")
            if add_shot_id in sids:
                raise ValueError("That screenshot is already in this comparison")
            if not get_shot(add_shot_id):
                raise KeyError("Screenshot not found")
            sids.append(str(add_shot_id))
            lbls.append((str(add_label or f"Shot {chr(65 + len(lbls))}").strip() or f"Shot {chr(65 + len(lbls))}")[:48])
        if remove_index is not None:
            ri = int(remove_index)
            if len(sids) <= 2:
                raise ValueError("A comparison needs at least 2 screenshots")
            if 0 <= ri < len(sids):
                sids.pop(ri)
                lbls.pop(ri)
        if isinstance(labels, list) and len(labels) == len(sids):
            lbls = [(str(x or "").strip() or f"Shot {chr(65 + i)}")[:48] for i, x in enumerate(labels)]
        else:
            if before_label is not None:
                lbls[0] = (str(before_label).strip() or "Before")[:48]
            if after_label is not None and len(lbls) > 1:
                lbls[1] = (str(after_label).strip() or "After")[:48]
        target["shot_ids"] = sids
        target["labels"] = lbls
        target["before_id"], target["after_id"] = sids[0], sids[1]
        target["before_label"], target["after_label"] = lbls[0], lbls[1]
        if title is not None:
            target["title"] = str(title).strip()[:120]
        if note is not None:
            target["note"] = str(note)[:500]
        _save_cmp_rows(rows)
    return _hydrate_comparison(target)


def delete_comparison(cmp_id: str, delete_shots=False):
    removed = None
    still_used = set()
    with _cmp_lock:
        rows = _load_cmp_rows()
        kept = []
        for r in rows:
            if r.get("id") == cmp_id and removed is None:
                removed = r
            else:
                kept.append(r)
                for sid in (r.get("shot_ids") or [r.get("before_id"), r.get("after_id")]):
                    still_used.add(sid)
        if not removed:
            raise KeyError("Comparison not found")
        _save_cmp_rows(kept)
    if delete_shots:
        for sid in (removed.get("shot_ids") or [removed.get("before_id"), removed.get("after_id")]):
            if not sid or sid in still_used:
                continue
            try:
                sh = get_shot(sid)
                if sh and sh.get("compare_only"):
                    delete_shot(sid)
            except Exception:
                pass
    return True


def capture_compare(watcher=None, cfg=None, delay_s=0.0, source="hotkey"):
    """Two-step comparison capture: 1st press saves Shot A (Before), 2nd press saves Shot B (After) and links them."""
    cfg = cfg or {}
    delay = max(0.0, min(10.0, float(delay_s or 0.0)))
    if delay > 0:
        time.sleep(delay)

    if not _cmp_cap_lock.acquire(timeout=2.0):
        return {"ok": False, "error": "Another comparison capture is already in progress"}
    try:
        return _capture_compare_inner(watcher, cfg, source)
    finally:
        _cmp_cap_lock.release()


def _capture_compare_inner(watcher, cfg, source):
    ctx = _active_context(watcher)
    pending = get_pending_compare()
    # If there's a pending Shot A for a different game, release it into the normal gallery and start fresh here.
    if pending and pending.get("game_key") != ctx["game_key"]:
        try:
            folder = _shot_dir(pending["shot_id"])
            meta = _load_meta(folder)
            if meta and meta.get("compare_only"):
                meta["compare_only"] = False
                _save_meta(folder, meta)
        except Exception:
            pass
        with _cmp_lock:
            try:
                _pending_file().unlink()
            except OSError:
                pass
        pending = None

    if not pending:
        r = capture(watcher, cfg, delay_s=0.0, source=source, beep_kind="compare_a", compare_only=True)
        if not r.get("ok"):
            return r
        sh = r["shot"]
        rec = {
            "shot_id": sh["id"],
            "ts": sh["ts"],
            "game_key": sh["game_key"],
            "game_name": sh["game_name"],
        }
        with _cmp_lock:
            _write_json(_pending_file(), rec)
        log.info("comparison shot A captured: %s (%s)", sh["id"], sh["game_name"])
        return {"ok": True, "stage": "before", "shot": sh, "pending": get_pending_compare()}

    r = capture(watcher, cfg, delay_s=0.0, source=source, beep_kind="compare_b", compare_only=True)
    if not r.get("ok"):
        return r
    sh_b = r["shot"]
    try:
        cmp_obj = create_comparison(
            pending["shot_id"], sh_b["id"],
            title="", before_label="Before", after_label="After", note="", source=source,
        )
    finally:
        with _cmp_lock:
            try:
                _pending_file().unlink()
            except OSError:
                pass
    log.info("comparison paired: %s (%s vs %s)", cmp_obj["id"], pending["shot_id"], sh_b["id"])
    return {"ok": True, "stage": "paired", "shot": sh_b, "comparison": cmp_obj}


# ------------------------------------------------------------------ Windows clipboard & open helpers
def copy_image_bytes_to_clipboard(raw_bytes: bytes):
    """Put raw PNG/JPEG/BMP bytes on the Windows clipboard as CF_DIB (paste straight into Discord with Ctrl+V)."""
    if not winapi.IS_WINDOWS:
        raise OSError("Clipboard copy is only supported on Windows")
    with Image.open(io.BytesIO(raw_bytes)) as im:
        buf = io.BytesIO()
        im.convert("RGB").save(buf, format="BMP")
        dib = buf.getvalue()[14:]       # strip 14-byte BITMAPFILEHEADER -> BITMAPINFOHEADER + pixels

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GlobalAlloc.argtypes = (wintypes.UINT, ctypes.c_size_t)
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = (wintypes.HGLOBAL,)
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = (wintypes.HGLOBAL,)
    kernel32.GlobalFree.argtypes = (wintypes.HGLOBAL,)
    user32.OpenClipboard.argtypes = (wintypes.HWND,)
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.SetClipboardData.argtypes = (wintypes.UINT, wintypes.HANDLE)
    user32.SetClipboardData.restype = wintypes.HANDLE
    user32.CloseClipboard.restype = wintypes.BOOL

    GMEM_MOVEABLE = 0x0002
    CF_DIB = 8
    hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(dib))
    if not hmem:
        raise OSError("GlobalAlloc failed")
    ptr = kernel32.GlobalLock(hmem)
    if not ptr:
        kernel32.GlobalFree(hmem)
        raise OSError("GlobalLock failed")
    ctypes.memmove(ptr, dib, len(dib))
    kernel32.GlobalUnlock(hmem)

    opened = False
    for _ in range(10):
        if user32.OpenClipboard(None):
            opened = True
            break
        time.sleep(0.03)
    if not opened:
        kernel32.GlobalFree(hmem)
        raise OSError("Windows clipboard is busy — try again")
    try:
        user32.EmptyClipboard()
        if not user32.SetClipboardData(CF_DIB, hmem):
            kernel32.GlobalFree(hmem)
            raise OSError("SetClipboardData failed")
    finally:
        user32.CloseClipboard()
    return True


def copy_sdr_to_clipboard(shot_id: str):
    """Put the SDR screenshot on the Windows clipboard as CF_DIB (paste straight into Discord with Ctrl+V)."""
    p = file_path(shot_id, "sdr.jpg")
    with open(p, "rb") as f:
        return copy_image_bytes_to_clipboard(f.read())


def render_split_sdr(cmp_id: str, split: float = 0.5, labels: bool = True, left_idx: int = 0, right_idx: int = 1) -> bytes:
    """Compose a full-res SDR split-screen JPEG from a comparison pair (with divider and optional A/B pills)."""
    from PIL import ImageDraw, ImageFont
    cmp_obj = get_comparison(cmp_id)
    if not cmp_obj:
        raise KeyError("Comparison not found")
    split = max(0.0, min(1.0, float(split)))
    shots = cmp_obj.get("shots") or [cmp_obj["before"], cmp_obj["after"]]
    lbls = cmp_obj.get("labels") or [cmp_obj.get("before_label") or "Before", cmp_obj.get("after_label") or "After"]
    li = max(0, min(len(shots) - 1, int(left_idx)))
    ri = max(0, min(len(shots) - 1, int(right_idx)))
    p_a = file_path(shots[li]["id"], "sdr.jpg")
    p_b = file_path(shots[ri]["id"], "sdr.jpg")
    lbl_a = lbls[li] if li < len(lbls) else "Before"
    lbl_b = lbls[ri] if ri < len(lbls) else "After"
    with Image.open(p_a) as ia, Image.open(p_b) as ib:
        ia = ia.convert("RGB")
        ib = ib.convert("RGB")
        w, h = ia.size
        if ib.size != (w, h):
            ib = ib.resize((w, h), Image.Resampling.LANCZOS)
        cut = int(round(w * split))
        out = ib.copy()
        if cut > 0:
            out.paste(ia.crop((0, 0, cut, h)), (0, 0))
        draw = ImageDraw.Draw(out, "RGBA")
        # Crisp divider line + subtle dark edge for contrast on bright scenes
        lw = max(2, int(round(w / 900)))
        if 0 < cut < w:
            draw.rectangle([cut - lw - 1, 0, cut + lw + 1, h], fill=(0, 0, 0, 150))
            draw.rectangle([cut - lw // 2, 0, cut + max(1, lw // 2), h], fill=(255, 255, 255, 235))
        if labels:
            pad = max(14, int(round(w / 100)))
            fsize = max(16, int(round(h / 42)))
            font = None
            for fp in (r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\arialbd.ttf", r"C:\Windows\Fonts\segoeui.ttf"):
                if os.path.isfile(fp):
                    try:
                        font = ImageFont.truetype(fp, fsize)
                        break
                    except Exception:
                        pass
            if font is None:
                font = ImageFont.load_default()

            def _pill(text, right=False):
                bb = draw.textbbox((0, 0), text, font=font)
                tw, th = bb[2] - bb[0], bb[3] - bb[1]
                px, py = max(12, fsize // 2), max(7, fsize // 3)
                bw, bh = tw + px * 2, th + py * 2
                x0 = (w - pad - bw) if right else pad
                y0 = pad
                draw.rounded_rectangle([x0, y0, x0 + bw, y0 + bh], radius=bh // 2,
                                       fill=(12, 16, 24, 195), outline=(255, 255, 255, 55), width=max(1, lw // 2))
                draw.text((x0 + px - bb[0], y0 + py - bb[1]), text, font=font, fill=(245, 248, 255, 255))

            _pill(lbl_a, right=False)
            _pill(lbl_b, right=True)
        buf = io.BytesIO()
        out.save(buf, format="JPEG", quality=93)
        return buf.getvalue()


def copy_split_to_clipboard(cmp_id: str, split: float = 0.5, labels: bool = True, left_idx: int = 0, right_idx: int = 1):
    jpg = render_split_sdr(cmp_id, split=split, labels=labels, left_idx=left_idx, right_idx=right_idx)
    return copy_image_bytes_to_clipboard(jpg)


def open_hdr_file(shot_id: str):
    if not winapi.IS_WINDOWS:
        raise OSError("Only supported on Windows")
    folder = _shot_dir(shot_id)
    target = folder / "master.jxr"
    if not target.is_file():
        target = folder / "hdr.png"
    if not target.is_file():
        target = folder / "sdr.jpg"
    if not target.is_file():
        raise KeyError("Screenshot file not found")
    ok, err = winapi.shell_open(str(target), str(folder), 1)
    if not ok:
        raise OSError(f"Couldn't open file: {err}")
    return True
