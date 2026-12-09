"""Native Win32 in-game HUD overlay for GameLogger (zero game injection, 100% click-through, OLED-safe).

Draws a 2x-supersampled, anti-aliased glassmorphic telemetry HUD via UpdateLayeredWindow (per-pixel premultiplied
BGRA DIB) over Borderless Fullscreen / Windowed games — never injects into any game process, so it cannot conflict
with game mods, ReShade addons, or anti-cheat.

Layouts (cycleable live with hotkey or dashboard/phone):
  - bar  : ultra-slim glass telemetry pill across top of screen
  - hud  : compact gaming HUD (hero FPS, 1% low, frametime area chart, the graphics card with a meter
           against its power limit, the 12V-2x6 pin bay when HWiNFO reports the pins, the CPU, live HDR peak meter,
           profile/cap/alert pills). The card and CPU are named from what this PC has (features.py).
  - full : expanded tuning HUD (adds hotspot/VRAM/fan, per-pin amps, whole-PC wall W and cost an hour, taller chart)

Themes:
  - obsidian : deep midnight glass + electric cyan accents
  - stealth  : pure-black OLED contrast + restrained borders (zero bloom on OLEDs)
  - emerald  : crisp emerald-mint telemetry
  - amber    : motorsport / telemetry-dash warm gold accents
"""
import ctypes
from ctypes import wintypes
import io
import logging
import math
import os
import re
import threading
import time

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from . import display, fpscap, hdr, hwlimits, power, winapi

log = logging.getLogger("gamelogger.overlay")

_tags = {"t": 0.0, "v": None}


def pc_tags(cfg=None):
    """Short names for the HUD from what features.py found: {'gpu': 'RTX 4070', 'gpu_bar': '4070', 'cpu': '7800X3D',
    'pins': True}. Worked out once an hour (the parts don't change while GameLogger runs)."""
    if _tags["v"] is not None and time.time() - _tags["t"] < 3600:
        return _tags["v"]
    info, pins = {}, False
    try:
        from . import features
        info = features.detail(cfg).get("pc") or {}
        pins = features.on("pins", cfg)
    except Exception:
        log.debug("couldn't name the PC's parts for the HUD", exc_info=True)
    gpu = str(info.get("gpu_short") or "").strip()
    cpu = str(info.get("cpu_short") or "").strip()
    toks = cpu.split()
    v = {"gpu": gpu or "GPU",
         "gpu_bar": re.sub(r"(?i)^(RTX|GTX|RX|Arc)\s+", "", gpu).strip() or "GPU",
         "cpu": (toks[-1] if toks and re.search(r"\d", toks[-1]) else cpu)[:16],
         "pins": bool(pins)}
    _tags.update(t=time.time(), v=v)
    return v

MODES = ("bar", "hud", "full")
THEMES = ("obsidian", "stealth", "emerald", "amber")
POSITIONS = ("top-right", "top-left", "top-center", "bottom-right", "bottom-left")
SCALES = ("auto", "small", "normal", "large", "tv", "xlarge")

# ------------------------------------------------------------------ Win32 layered window bindings
if winapi.IS_WINDOWS:
    _u32 = ctypes.WinDLL("user32", use_last_error=True)
    _g32 = ctypes.WinDLL("gdi32", use_last_error=True)
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    WS_POPUP = 0x80000000
    WS_EX_LAYERED = 0x00080000
    WS_EX_TRANSPARENT = 0x00000020
    WS_EX_TOPMOST = 0x00000008
    WS_EX_NOACTIVATE = 0x08000000
    WS_EX_TOOLWINDOW = 0x00000080
    SW_HIDE = 0
    HWND_TOPMOST = wintypes.HWND(-1)
    SWP_NOSIZE = 0x0001
    SWP_NOMOVE = 0x0002
    SWP_NOACTIVATE = 0x0010
    SWP_SHOWWINDOW = 0x0040
    ULW_ALPHA = 0x00000002
    AC_SRC_OVER = 0x00
    AC_SRC_ALPHA = 0x01
    DIB_RGB_COLORS = 0
    BI_RGB = 0
    PM_REMOVE = 0x0001

    WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

    class WNDCLASSEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.UINT), ("style", wintypes.UINT), ("lpfnWndProc", WNDPROC),
            ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON), ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR), ("hIconSm", wintypes.HICON),
        ]

    class POINT(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

    class SIZE(ctypes.Structure):
        _fields_ = [("cx", wintypes.LONG), ("cy", wintypes.LONG)]

    class BLENDFUNCTION(ctypes.Structure):
        _fields_ = [
            ("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
            ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte),
        ]

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD),
        ]

    class BITMAPINFO(ctypes.Structure):
        _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]

    _u32.DefWindowProcW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    _u32.DefWindowProcW.restype = ctypes.c_ssize_t
    _u32.RegisterClassExW.argtypes = (ctypes.POINTER(WNDCLASSEXW),)
    _u32.RegisterClassExW.restype = wintypes.ATOM
    _u32.CreateWindowExW.argtypes = (
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
    )
    _u32.CreateWindowExW.restype = wintypes.HWND
    _u32.DestroyWindow.argtypes = (wintypes.HWND,)
    _u32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
    _u32.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT)
    _u32.UpdateLayeredWindow.argtypes = (
        wintypes.HWND, wintypes.HDC, ctypes.POINTER(POINT), ctypes.POINTER(SIZE),
        wintypes.HDC, ctypes.POINTER(POINT), wintypes.COLORREF, ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD,
    )
    _u32.UpdateLayeredWindow.restype = wintypes.BOOL
    _u32.GetDC.argtypes = (wintypes.HWND,)
    _u32.GetDC.restype = wintypes.HDC
    _u32.ReleaseDC.argtypes = (wintypes.HWND, wintypes.HDC)
    _u32.PeekMessageW.argtypes = (ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT)
    _u32.TranslateMessage.argtypes = (ctypes.POINTER(wintypes.MSG),)
    _u32.DispatchMessageW.argtypes = (ctypes.POINTER(wintypes.MSG),)
    _u32.GetForegroundWindow.restype = wintypes.HWND
    _u32.MonitorFromWindow.argtypes = (wintypes.HWND, wintypes.DWORD)
    _u32.MonitorFromWindow.restype = wintypes.HMONITOR
    _u32.GetMonitorInfoW.argtypes = (wintypes.HMONITOR, ctypes.POINTER(display.MONITORINFOEXW))
    _u32.SetThreadDpiAwarenessContext.argtypes = (ctypes.c_void_p,)
    _u32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p

    _g32.CreateCompatibleDC.argtypes = (wintypes.HDC,)
    _g32.CreateCompatibleDC.restype = wintypes.HDC
    _g32.DeleteDC.argtypes = (wintypes.HDC,)
    _g32.CreateDIBSection.argtypes = (wintypes.HDC, ctypes.POINTER(BITMAPINFO), wintypes.UINT, ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD)
    _g32.CreateDIBSection.restype = wintypes.HBITMAP
    _g32.SelectObject.argtypes = (wintypes.HDC, wintypes.HGDIOBJ)
    _g32.SelectObject.restype = wintypes.HGDIOBJ
    _g32.DeleteObject.argtypes = (wintypes.HGDIOBJ,)
    _k32.GetModuleHandleW.argtypes = (wintypes.LPCWSTR,)
    _k32.GetModuleHandleW.restype = wintypes.HINSTANCE
    _k32.GetCurrentThread.restype = wintypes.HANDLE
    _k32.SetThreadPriority.argtypes = (wintypes.HANDLE, ctypes.c_int)
    _k32.SetThreadPriority.restype = wintypes.BOOL


# ------------------------------------------------------------------ Cached Glass & Shadow Backdrop
_glass_cache = {}
_GLASS_CACHE_MAX = 8


def _cached_shell(key, build_fn, sh_pad):
    """Cache the static glass card + pre-blurred drop shadow so live ticks only draw crisp text & sparkline."""
    hit = _glass_cache.get(key)
    if hit is not None:
        return hit[0].copy(), hit[1]
    card = build_fn()
    cw, ch = card.size
    out_w, out_h = cw + sh_pad * 2, ch + sh_pad * 2
    sh_alpha = card.split()[3].point(lambda a: int(a * 0.48))
    sh = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
    sh_layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 255))
    sh_layer.putalpha(sh_alpha)
    sh.paste(sh_layer, (sh_pad, sh_pad + max(2, sh_pad // 3)))
    sh = sh.filter(ImageFilter.GaussianBlur(radius=max(2, int(round(sh_pad * 0.56)))))
    if len(_glass_cache) >= _GLASS_CACHE_MAX:
        _glass_cache.pop(next(iter(_glass_cache)))
    _glass_cache[key] = (card, sh)
    return card.copy(), sh


# ------------------------------------------------------------------ Themes, Fonts & Colour Helpers
THEME_PALETTES = {
    "obsidian": {
        "bg_top": (14, 20, 32),
        "bg_bot": (7, 10, 17),
        "sub_top": (20, 28, 44),
        "sub_bot": (13, 19, 30),
        "accent": (72, 208, 255),
        "accent_soft": (22, 54, 82),
        "rim": (160, 224, 255),
        "hdr": (184, 144, 255),
        "good": (64, 232, 152),
    },
    "stealth": {
        "bg_top": (8, 10, 14),
        "bg_bot": (3, 4, 7),
        "sub_top": (14, 17, 23),
        "sub_bot": (9, 11, 16),
        "accent": (118, 200, 240),
        "accent_soft": (20, 34, 48),
        "rim": (140, 175, 205),
        "hdr": (164, 136, 236),
        "good": (74, 212, 142),
    },
    "emerald": {
        "bg_top": (11, 22, 20),
        "bg_bot": (6, 11, 11),
        "sub_top": (17, 32, 29),
        "sub_bot": (11, 21, 19),
        "accent": (76, 236, 154),
        "accent_soft": (18, 58, 42),
        "rim": (148, 248, 194),
        "hdr": (162, 166, 255),
        "good": (98, 242, 168),
    },
    "amber": {
        "bg_top": (22, 17, 13),
        "bg_bot": (11, 9, 7),
        "sub_top": (32, 25, 19),
        "sub_bot": (21, 16, 12),
        "accent": (255, 192, 72),
        "accent_soft": (72, 48, 18),
        "rim": (255, 216, 140),
        "hdr": (244, 144, 214),
        "good": (86, 228, 148),
    },
}

_font_cache = {}


def _font(size, bold=False, kind="ui"):
    """Load crisp Windows fonts. kind: 'ui' (Segoe UI), 'num' (Bahnschrift geometric DIN), 'mono' (Consolas)."""
    sz = max(10, int(round(size)))
    key = (sz, bool(bold), kind)
    f = _font_cache.get(key)
    if f is not None:
        return f
    if kind == "num":
        cands = [r"C:\Windows\Fonts\bahnschrift.ttf", r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\arialbd.ttf"]
    elif kind == "mono":
        cands = ([r"C:\Windows\Fonts\consolab.ttf", r"C:\Windows\Fonts\consola.ttf"] if bold
                 else [r"C:\Windows\Fonts\consola.ttf", r"C:\Windows\Fonts\seguisb.ttf"])
    else:
        cands = ([r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\seguisb.ttf", r"C:\Windows\Fonts\arialbd.ttf"] if bold
                 else [r"C:\Windows\Fonts\seguisb.ttf", r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\arial.ttf"])
    for fp in cands:
        if os.path.isfile(fp):
            try:
                f = ImageFont.truetype(fp, sz)
                if kind == "num" and fp.lower().endswith("bahnschrift.ttf"):
                    try:
                        # Bahnschrift is a variable font; pick crisp SemiBold / Bold weight axis
                        f.set_variation_by_axes([700 if bold else 600, 100])
                    except Exception:
                        pass
                _font_cache[key] = f
                return f
            except Exception:
                pass
    f = ImageFont.load_default()
    _font_cache[key] = f
    return f


def _dim(rgba, bright):
    r, g, b, a = rgba
    return (int(r * bright), int(g * bright), int(b * bright), int(a))


def _pin_color(amps, limit, bright):
    if amps is None:
        return _dim((118, 134, 156, 210), bright)
    if amps >= limit:
        return _dim((255, 72, 88, 255), bright)
    if amps >= limit - 0.7:
        return _dim((255, 184, 58, 255), bright)
    if amps >= limit - 1.8:
        return _dim((76, 208, 255, 255), bright)
    return _dim((68, 230, 150, 255), bright)


def _temp_color(t, warn, crit, bright):
    if t is None:
        return _dim((152, 168, 190, 220), bright)
    if t >= crit:
        return _dim((255, 78, 92, 255), bright)
    if t >= warn:
        return _dim((255, 188, 62, 255), bright)
    return _dim((224, 234, 248, 248), bright)


def _fps_color(fps, cap_fps, pal, bright):
    if fps is None:
        return _dim((176, 192, 214, 230), bright)
    if cap_fps and fps >= cap_fps * 0.94:
        return _dim((*pal["good"], 255), bright)
    if fps >= 90:
        return _dim((*pal["accent"], 255), bright)
    if fps >= 55:
        return _dim((255, 196, 68, 255), bright)
    return _dim((255, 84, 96, 255), bright)


def _fit_text(draw, text, font, max_w):
    """Truncate text cleanly with an ellipsis so it never clips mid-glyph or collides with pills."""
    if not text:
        return ""
    if draw.textbbox((0, 0), text, font=font)[2] <= max_w:
        return text
    s = text.strip()
    while len(s) > 1:
        s = s[:-1].rstrip()
        cand = s + "…"
        if draw.textbbox((0, 0), cand, font=font)[2] <= max_w:
            return cand
    return "…"


# ------------------------------------------------------------------ Glass Surface & Vector Primitives (2x SS)
def _make_glass_card(w, h, radius, top_rgb, bot_rgb, alpha, glow_rgb=None, glow_strength=0.22, border_rgba=None, specular_rgba=None):
    """Build a smooth vertical-gradient glassmorphic rounded card with top ambient aura & specular rim."""
    # Vertical gradient via numpy (blazing fast)
    t = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    r = top_rgb[0] * (1.0 - t) + bot_rgb[0] * t
    g = top_rgb[1] * (1.0 - t) + bot_rgb[1] * t
    b = top_rgb[2] * (1.0 - t) + bot_rgb[2] * t
    arr = np.zeros((h, w, 4), dtype=np.float32)
    arr[:, :, 0] = r
    arr[:, :, 1] = g
    arr[:, :, 2] = b
    arr[:, :, 3] = float(alpha)

    # Soft top ambient accent glow (subtle DLSS NR / luxury glass feel)
    if glow_rgb is not None and glow_strength > 0:
        gy = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
        gx = np.linspace(-1.0, 1.0, w, dtype=np.float32)[None, :]
        gmask = np.exp(-gy * 5.8) * np.exp(-(gx * gx) * 1.4) * glow_strength
        arr[:, :, 0] = np.clip(arr[:, :, 0] + glow_rgb[0] * gmask, 0, 255)
        arr[:, :, 1] = np.clip(arr[:, :, 1] + glow_rgb[1] * gmask, 0, 255)
        arr[:, :, 2] = np.clip(arr[:, :, 2] + glow_rgb[2] * gmask, 0, 255)

    card = Image.fromarray(arr.astype(np.uint8), "RGBA")

    # Rounded mask
    mask = Image.new("L", (w, h), 0)
    md = ImageDraw.Draw(mask)
    md.rounded_rectangle([0, 0, w - 1, h - 1], radius=radius, fill=255)
    card.putalpha(Image.fromarray((np.array(card)[:, :, 3].astype(np.uint16) * np.array(mask).astype(np.uint16) // 255).astype(np.uint8), "L"))

    # Crisp glass rim + top specular hairline
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov, "RGBA")
    if border_rgba:
        od.rounded_rectangle([0, 0, w - 1, h - 1], radius=radius, outline=border_rgba, width=2)
    if specular_rgba:
        od.line([(radius, 2), (w - radius, 2)], fill=specular_rgba, width=2)
    card.alpha_composite(ov)
    return card


def _make_lshape_glass_card(bar_w, bar_h, tab_w, tab_h, radius, top_rgb, bot_rgb, alpha, glow_rgb=None, glow_strength=0.20, border_rgba=None, specular_rgba=None, dock_tl=False):
    """Build ONE seamless L-shaped glass card (2-row top bar flowing smoothly into bottom-left frametime tab)."""
    w, h = bar_w, bar_h + tab_h
    t = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    arr = np.zeros((h, w, 4), dtype=np.float32)
    arr[:, :, 0] = top_rgb[0] * (1.0 - t) + bot_rgb[0] * t
    arr[:, :, 1] = top_rgb[1] * (1.0 - t) + bot_rgb[1] * t
    arr[:, :, 2] = top_rgb[2] * (1.0 - t) + bot_rgb[2] * t
    arr[:, :, 3] = float(alpha)

    if glow_rgb is not None and glow_strength > 0:
        gy = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
        gx = np.linspace(-1.0, 1.0, w, dtype=np.float32)[None, :]
        gmask = np.exp(-gy * 5.2) * np.exp(-(gx * gx) * 1.4) * glow_strength
        arr[:, :, 0] = np.clip(arr[:, :, 0] + glow_rgb[0] * gmask, 0, 255)
        arr[:, :, 1] = np.clip(arr[:, :, 1] + glow_rgb[1] * gmask, 0, 255)
        arr[:, :, 2] = np.clip(arr[:, :, 2] + glow_rgb[2] * gmask, 0, 255)

    card = Image.fromarray(arr.astype(np.uint8), "RGBA")

    # Continuous L-shaped silhouette mask with smooth concave inner fillet
    r = max(4, int(radius))
    r_in = max(4, min(r, tab_h - 4, bar_w - tab_w - r - 4))
    mask = Image.new("L", (w, h), 0)
    md = ImageDraw.Draw(mask)
    # 1. Top bar rounded rectangle
    md.rounded_rectangle([0, 0, bar_w - 1, bar_h - 1], radius=r, fill=255)
    # 2. Bottom-left tab seamlessly joined into top bar
    md.rounded_rectangle([0, max(0, bar_h - r), tab_w - 1, h - 1], radius=r, fill=255)
    # Square out top-right corner of the tab inside the top bar
    md.rectangle([0, max(0, bar_h - r), tab_w - 1, bar_h - 1], fill=255)
    # When docked flush into the top-left screen corner, square the edges touching top & left bezels (zero corner gap!)
    if dock_tl:
        md.rectangle([0, 0, bar_w - 1, r], fill=255)           # flush all along top screen edge
        md.rectangle([0, 0, r, h - 1], fill=255)               # flush all along left screen edge
    # 3. Smooth concave fillet bridging (tab_w, bar_h) -> (tab_w + r_in, bar_h) and (tab_w, bar_h + r_in)
    if r_in >= 4:
        md.rectangle([tab_w - 1, bar_h - 1, tab_w + r_in, bar_h + r_in], fill=255)
        md.ellipse([tab_w, bar_h, tab_w + r_in * 2, bar_h + r_in * 2], fill=0)

    m_np = np.array(mask, dtype=np.uint16)
    a_np = (np.array(card)[:, :, 3].astype(np.uint16) * m_np // 255).astype(np.uint8)
    card.putalpha(Image.fromarray(a_np, "L"))

    # Continuous seamless perimeter glass rim derived directly from mask edge (skipping bezel-flush top/left edges!)
    if border_rgba:
        inner = mask.filter(ImageFilter.MinFilter(5))
        edge = ImageChops.subtract(mask, inner)
        if dock_tl:
            ed = ImageDraw.Draw(edge)
            ed.rectangle([0, 0, w - 1, 2], fill=0)
            ed.rectangle([0, 0, 2, h - 1], fill=0)
        b_arr = np.zeros((h, w, 4), dtype=np.uint8)
        b_arr[:, :, 0] = border_rgba[0]
        b_arr[:, :, 1] = border_rgba[1]
        b_arr[:, :, 2] = border_rgba[2]
        b_arr[:, :, 3] = (np.array(edge, dtype=np.uint16) * border_rgba[3] // 255).astype(np.uint8)
        card.alpha_composite(Image.fromarray(b_arr, "RGBA"))

    # Crisp specular highlight along top edge (subtle when docked flush)
    if specular_rgba and not dock_tl:
        ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        ImageDraw.Draw(ov, "RGBA").line([(r, 2), (bar_w - r, 2)], fill=specular_rgba, width=2)
        card.alpha_composite(ov)
    return card


def _make_panel_box(canvas, x0, y0, x1, y1, radius, top_rgb, bot_rgb, alpha, border_rgba, top_line=None):
    bw, bh = max(2, x1 - x0), max(2, y1 - y0)
    box = _make_glass_card(bw, bh, radius, top_rgb, bot_rgb, alpha, glow_rgb=None, border_rgba=border_rgba, specular_rgba=top_line)
    canvas.alpha_composite(box, (x0, y0))


def _pill(draw, x, y, text, font, bg, fg, pad_x=12, pad_y=4, border=None, border_w=2):
    bb = draw.textbbox((0, 0), text, font=font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    w, h = tw + pad_x * 2, th + pad_y * 2
    draw.rounded_rectangle([x, y, x + w, y + h], radius=h // 2, fill=bg, outline=border, width=border_w if border else 0)
    draw.text((x + pad_x - bb[0], y + pad_y - bb[1]), text, font=font, fill=fg)
    return w, h


def _draw_dashed_h(draw, x0, x1, y, color, dash=8, gap=6, width=2):
    x = x0
    while x < x1:
        draw.line([(x, y), (min(x + dash, x1), y)], fill=color, width=width)
        x += dash + gap


def _draw_meter_bar(draw, x, y, w, h, frac, fg_rgba, bg_rgba=(8, 12, 20, 210)):
    r = max(2, h // 2)
    draw.rounded_rectangle([x, y, x + w, y + h], radius=r, fill=bg_rgba)
    fw = int(round(w * max(0.0, min(1.0, frac))))
    if fw >= max(4, h):
        draw.rounded_rectangle([x, y, x + fw, y + h], radius=r, fill=fg_rgba)
    elif fw > 0:
        draw.ellipse([x, y, x + h, y + h], fill=fg_rgba)


def _draw_sparkline_gradient(canvas, coords, gx0, gx1, gy0, gy1, accent_rgb, bright):
    """Draw a smooth vertical gradient polygon underneath the frametime sparkline."""
    w = max(2, int(math.ceil(gx1 - gx0)) + 2)
    h = max(2, int(math.ceil(gy1 - gy0)) + 2)
    local_poly = [(0, h - 1)] + [(cx - gx0, cy - gy0) for cx, cy in coords] + [(w - 1, h - 1)]
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).polygon(local_poly, fill=255)
    m_arr = np.array(mask, dtype=np.float32) / 255.0
    grad = np.linspace(0.36, 0.03, h, dtype=np.float32)[:, None]
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    rgba[:, :, 0] = int(accent_rgb[0] * bright)
    rgba[:, :, 1] = int(accent_rgb[1] * bright)
    rgba[:, :, 2] = int(accent_rgb[2] * bright)
    rgba[:, :, 3] = np.clip(m_arr * grad * 255.0, 0, 255).astype(np.uint8)
    canvas.alpha_composite(Image.fromarray(rgba, "RGBA"), (int(round(gx0)), int(round(gy0))))


# ------------------------------------------------------------------ Sample data for Preview mode
_temps = {"v": None}


def hw_temps():
    """Warning and serious temperatures for this PC's CPU and video memory (hwlimits.py), worked out once."""
    if _temps["v"] is None:
        try:
            g = hwlimits.gpu_info()
            cpu_lim, _ = hwlimits.cpu_limit()
            mem = hwlimits.MEM_LIMITS.get(g.get("memory") or "", (92, 98, 96))
        except Exception:
            log.debug("couldn't read this PC's temperature limits", exc_info=True)
            cpu_lim, mem = 95, (92, 98, 96)
        _temps["v"] = {"cpu_warn": max(75, cpu_lim - 10), "cpu_crit": max(82, cpu_lim - 3),
                       "mem_warn": mem[0], "mem_crit": mem[1]}
    return _temps["v"]


def preview_sample_data(live_hw=None, cfg=None):
    """Blend live real hardware sensors (if available) with crisp preview telemetry. The connector pin bay is only
    sampled on PCs whose HWiNFO reports the pins."""
    hw = live_hw or {}
    tags = pc_tags(cfg)
    demo_pins = bool(tags["pins"] or hw.get("pins"))
    return {
        "playing": False,
        "preview": True,
        "gpu_tag": tags["gpu"], "gpu_bar": tags["gpu_bar"], "cpu_tag": tags["cpu"],
        "game": "Sample Game",
        "profile_short": hw.get("profile_short") or None,
        "cap_fps": 144,
        "fg_label": None,
        "fps": 143.6,
        "p1_fps": 122.0,
        "pc_lat": 14.2,
        "score": 96,
        "hitches_pm": 0.4,
        "ft_trace": [
            6.9, 7.0, 6.9, 7.0, 7.1, 6.9, 7.0, 6.9, 7.0, 7.3, 7.0, 6.9, 7.0, 12.6, 7.1, 6.9,
            7.0, 6.9, 7.0, 6.9, 7.1, 7.0, 6.9, 7.0, 6.9, 7.0, 7.1, 6.9, 7.0, 6.9, 7.0, 9.8,
            7.0, 6.9, 7.0, 6.9, 7.0, 7.1, 6.9, 7.0, 6.9, 7.0, 6.9, 7.0, 6.9, 7.0, 7.1, 6.9,
        ] * 2,
        "gpu_busy": 92,
        "limiter": "CAP",
        "gpu_clock": hw.get("gpu_clock") if hw.get("gpu_clock") is not None else 2580.0,
        "gpu_volt": hw.get("gpu_volt") if hw.get("gpu_volt") is not None else 0.985,
        "gpu_power": hw.get("gpu_power") if hw.get("gpu_power") is not None else 285.0,
        "gpu_temp": hw.get("gpu_temp") if hw.get("gpu_temp") is not None else 62.0,
        "gpu_hotspot": hw.get("gpu_hotspot") if hw.get("gpu_hotspot") is not None else 74.0,
        "gpu_mem_temp": hw.get("gpu_mem_temp") if hw.get("gpu_mem_temp") is not None else 68.0,
        "gpu_load": hw.get("gpu_load") if hw.get("gpu_load") is not None else 97.0,
        "gpu_vram": hw.get("gpu_vram") if hw.get("gpu_vram") is not None else 10400.0,
        "gpu_fan": hw.get("gpu_fan") if hw.get("gpu_fan") is not None else 1520.0,
        "gpu_pwr_cap": hw.get("gpu_pwr_cap"),
        "gpu_pwr_lim": hw.get("gpu_pwr_lim") if hw.get("gpu_pwr_lim") is not None else False,
        "cpu_temp": hw.get("cpu_temp") if hw.get("cpu_temp") is not None else 64.0,
        "cpu_power": hw.get("cpu_power") if hw.get("cpu_power") is not None else 72.0,
        "cpu_usage": hw.get("cpu_usage") if hw.get("cpu_usage") is not None else 36.0,
        "ram_used": hw.get("ram_used") if hw.get("ram_used") is not None else 16400.0,
        "pins": hw.get("pins") if hw.get("pins") else ([
            ("Pin 1", 7.2), ("Pin 2", 7.4), ("Pin 3", 7.9), ("Pin 4", 7.3), ("Pin 5", 7.1), ("Pin 6", 7.6),
        ] if demo_pins else []),
        "pin_max": hw.get("pin_max") if hw.get("pin_max") is not None else (7.9 if demo_pins else None),
        "pin_bal": hw.get("pin_bal") if hw.get("pin_bal") is not None else (6.0 if demo_pins else None),
        "conn_temp": hw.get("conn_temp") if hw.get("conn_temp") is not None else (51.0 if demo_pins else None),
        "hdr_peak": 980.0 if (cfg or {}).get("overlay_show_hdr", True) else None,
        "hdr_avg": 210.0 if (cfg or {}).get("overlay_show_hdr", True) else None,
        "hdr_target": float(hdr.resolve_target({}, cfg or {})[0]),
        "segment": None,
        "compare_pending": False,
        "alert": None,
        "wall_w": hw.get("wall_w") if hw.get("wall_w") is not None else 415.0,
        "pence_ph": hw.get("pence_ph") if hw.get("pence_ph") is not None else 10.9,
    }


# ------------------------------------------------------------------ 2x Supersampled HUD Renderer
def render_hud(data: dict, cfg: dict, scale: float = 1.0) -> Image.Image:
    """Render the overlay at 2x supersampling and downscale with LANCZOS for Direct2D-crisp edges."""
    mode = cfg.get("overlay_mode") or "hud"
    if mode not in MODES:
        mode = "hud"
    theme_name = str(cfg.get("overlay_theme") or "obsidian").lower()
    pal = THEME_PALETTES.get(theme_name, THEME_PALETTES["obsidian"])
    opacity = max(0.35, min(1.0, float(cfg.get("overlay_opacity", 0.86) or 0.86)))
    bright = max(0.45, min(1.0, float(cfg.get("overlay_brightness", 0.90) or 0.90)))

    # Render with anti-aliased supersampling (2x up to 1.8x scale, 1.5x at TV sizes for fast + razor-sharp LANCZOS)
    final_s = max(0.75, min(3.5, float(scale)))
    SS = 2.0 if final_s < 1.8 else 1.5
    s = final_s * SS
    px = lambda v: int(round(v * s))

    bg_a = int(round(238 * opacity))
    sub_a = int(round(192 * opacity))
    c_border = (255, 255, 255, int(round((22 if theme_name == "stealth" else 34) * opacity)))
    c_sub_border = (255, 255, 255, int(round((16 if theme_name == "stealth" else 24) * opacity)))
    c_spec = (*pal["rim"], int(round((45 if theme_name == "stealth" else 88) * opacity)))
    c_sub_spec = (255, 255, 255, int(round(26 * opacity)))

    c_ink = _dim((242, 247, 254, 255), bright)
    c_ink2 = _dim((170, 185, 206, 244), bright)
    c_muted = _dim((122, 138, 162, 232), bright)
    c_accent = _dim((*pal["accent"], 255), bright)
    c_good = _dim((*pal["good"], 255), bright)
    c_warn = _dim((255, 190, 62, 255), bright)
    c_crit = _dim((255, 76, 92, 255), bright)
    c_hdr = _dim((*pal["hdr"], 255), bright)

    alert = data.get("alert")
    has_alert = bool(alert)
    p_lim = float(cfg.get("pin_alert_a", 9.8) or 9.8)
    t_lim = float(cfg.get("conn_temp_alert_c", 67.0) or 67.0)
    pin_warn = bool(
        (data.get("pin_max") is not None and data["pin_max"] >= p_lim - 0.6)
        or (data.get("conn_temp") is not None and data["conn_temp"] >= t_lim - 5)
        or (data.get("pin_bal") is not None and data["pin_bal"] >= 15)
    )
    pin_crit = bool(
        (data.get("pin_max") is not None and data["pin_max"] >= p_lim)
        or (data.get("conn_temp") is not None and data["conn_temp"] >= t_lim)
    )
    glow_rgb = (255, 64, 80) if has_alert else ((255, 186, 56) if data.get("compare_pending") else pal["accent"])
    accent_bar_c = c_crit if has_alert else (c_warn if data.get("compare_pending") else c_accent)

    # Outer drop-shadow padding (in SS space)
    sh_pad = px(8)

    def _finish_with_shadow(card_img, pre_shadow=None):
        cw, ch = card_img.size
        out_w, out_h = cw + sh_pad * 2, ch + sh_pad * 2
        if pre_shadow is not None:
            sh = pre_shadow.copy()
        else:
            sh_alpha = card_img.split()[3].point(lambda a: int(a * 0.48))
            sh = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
            sh_layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 255))
            sh_layer.putalpha(sh_alpha)
            sh.paste(sh_layer, (sh_pad, sh_pad + px(3)))
            sh = sh.filter(ImageFilter.GaussianBlur(radius=max(2, px(4.5))))
        sh.alpha_composite(card_img, (sh_pad, sh_pad))
        # Downscale supersampled canvas -> final pixel size with LANCZOS for razor-sharp anti-aliasing
        return sh.resize((max(1, int(round(out_w / SS))), max(1, int(round(out_h / SS)))), Image.Resampling.LANCZOS)

    # ================================================================== MINIMAL 2-ROW BAR + SLIM FRAMETIME GRAPH
    gpu_w_now = data.get("gpu_power")
    cap_real = data.get("gpu_pwr_cap")             # the card's power limit as HWiNFO reports it
    # without one, the meter is scaled to the most the card has drawn this run (and never claims a power limit)
    gpu_cap_w = float(cap_real or data.get("gpu_pwr_seen") or max(150.0, float(gpu_w_now or 0) * 1.15))
    pwr_limited = bool(data.get("gpu_pwr_lim")) or (cap_real is not None and gpu_w_now is not None
                                                     and gpu_w_now >= max(100.0, float(cap_real) - 8.0))
    gpu_tag = str(data.get("gpu_tag") or "GPU")
    cpu_lbl = ("CPU " + str(data["cpu_tag"])) if data.get("cpu_tag") else "CPU"

    if mode == "bar":
        show_graph = bool(cfg.get("overlay_show_graph", True))
        f_num = _font(px(14.5), bold=True, kind="num")
        f_num2 = _font(px(12.8), bold=True, kind="num")
        f_lbl = _font(px(10.2), bold=True, kind="ui")
        f_lbl2 = _font(px(9.6), bold=True, kind="ui")
        f_pill = _font(px(9.6), bold=True, kind="ui")

        # --- Row 1 (Order: FPS/1%/ft | GPU util/clock/V/W/temp | Avg System Latency | Hitch/m + PWR LIM) ---
        row1 = []
        if data.get("fps") is not None:
            ft_ms = 1000.0 / data["fps"] if data["fps"] > 0.1 else 0
            p1 = f" 1% {data['p1_fps']:.0f}" if data.get("p1_fps") else ""
            row1.append(("FPS", f"{data['fps']:.0f}{p1} · {ft_ms:.1f}ms", _fps_color(data["fps"], data.get("cap_fps"), pal, bright)))
        else:
            row1.append(("STATUS", "REC" if data.get("playing") else "IDLE", c_accent if data.get("playing") else c_muted))

        gpu_bits = []
        if data.get("gpu_load") is not None:
            gpu_bits.append(f"{data['gpu_load']:.0f}%")
        if data.get("gpu_clock") is not None:
            gpu_bits.append(f"{data['gpu_clock']:.0f}MHz")
        if data.get("gpu_volt") is not None:
            gpu_bits.append(f"{data['gpu_volt']:.3f}V")
        if data.get("gpu_power") is not None:
            gpu_bits.append(f"{data['gpu_power']:.0f}W")
        if data.get("gpu_temp") is not None:
            gpu_bits.append(f"{data['gpu_temp']:.0f}°C")
        if gpu_bits:
            row1.append((str(data.get("gpu_bar") or "GPU"), " · ".join(gpu_bits), c_ink))

        if data.get("pc_lat") is not None:
            lv = data["pc_lat"]
            lcol = c_good if lv <= 18 else (c_ink if lv <= 35 else c_warn)
            row1.append(("LAT", f"{lv:.1f}ms", lcol))

        if data.get("hitches_pm") is not None:
            hm = data["hitches_pm"]
            hcol = c_crit if hm >= 5.0 else (c_warn if hm >= 2.0 else c_ink2)
            row1.append(("HITCH", f"{hm:.1f}/m", hcol))

        row1_badges = []
        if pwr_limited:
            row1_badges.append(("PWR LIM", (112, 46, 14, 240), c_warn, c_warn))

        # --- Row 2 (Secondary: VRAM, 12V-2x6 connector, CPU, HDR + compact status pills) ---
        row2 = []
        vram = data.get("gpu_vram")
        if vram is not None:
            vgb = vram / 1024.0 if vram > 64 else vram
            row2.append(("VRAM", f"{vgb:.1f}GB", c_ink2))

        if data.get("pin_max") is not None or data.get("conn_temp") is not None:
            bits = []
            if data.get("pin_max") is not None:
                bits.append(f"{data['pin_max']:.2f}A")
            if data.get("conn_temp") is not None:
                bits.append(f"{data['conn_temp']:.0f}°C")
            row2.append(("12V", " / ".join(bits), _pin_color(data.get("pin_max"), p_lim, bright)))

        if data.get("cpu_temp") is not None or data.get("cpu_power") is not None:
            cbits = []
            if data.get("cpu_temp") is not None:
                cbits.append(f"{data['cpu_temp']:.0f}°C")
            if data.get("cpu_power") is not None:
                cbits.append(f"{data['cpu_power']:.0f}W")
            if data.get("cpu_usage") is not None:
                cbits.append(f"{data['cpu_usage']:.0f}%")
            row2.append(("CPU", " · ".join(cbits), _temp_color(data.get("cpu_temp"), hw_temps()["cpu_warn"], hw_temps()["cpu_crit"], bright)))

        if data.get("hdr_peak") is not None:
            row2.append(("HDR", f"{data['hdr_peak']:.0f}n", c_hdr))

        row2_badges = []
        if data.get("preview"):
            row2_badges.append(("PREVIEW", (30, 40, 60, 225), c_ink2, (120, 145, 180, 105)))
        if data.get("profile_short"):
            row2_badges.append((data["profile_short"], (*pal["accent_soft"], 230), c_accent, (*pal["accent"], 110)))
        if data.get("cap_fps"):
            row2_badges.append((f"CAP {data['cap_fps']}", (16, 54, 40, 230), c_good, (*pal["good"], 110)))
        if data.get("fg_label"):
            row2_badges.append((data["fg_label"], (48, 30, 82, 230), c_hdr, (*pal["hdr"], 115)))
        if data.get("segment"):
            row2_badges.append(("● BENCH", (94, 22, 32, 240), (255, 230, 234, 255), c_crit))
        if data.get("compare_pending"):
            row2_badges.append(("SHOT A · AGAIN→B", (88, 58, 16, 240), c_warn, c_warn))
        if has_alert:
            row2_badges.append((f"⚠ {alert[:26]}", (130, 20, 28, 248), (255, 242, 244, 255), c_crit))

        # Measure exact width of Row 1 & Row 2
        dummy = ImageDraw.Draw(Image.new("RGBA", (8, 8)))

        def _measure_row(segs, bdgs, fl, fn, start_x):
            cx_m = start_x
            for i, (lbl, val, _) in enumerate(segs):
                lb = dummy.textbbox((0, 0), lbl, font=fl)
                vb = dummy.textbbox((0, 0), val, font=fn)
                cx_m += (lb[2] - lb[0]) + px(5) + (vb[2] - vb[0]) + (px(18) if i < len(segs) - 1 else (px(10) if bdgs else 0))
            for i, (txt, _, _, _) in enumerate(bdgs):
                bb = dummy.textbbox((0, 0), txt, font=f_pill)
                cx_m += (bb[2] - bb[0]) + px(13) + (px(5) if i < len(bdgs) - 1 else 0)
            return cx_m

        left_pad = px(26)
        right_pad = px(12)
        w1 = _measure_row(row1, row1_badges, f_lbl, f_num, left_pad)
        w2 = _measure_row(row2, row2_badges, f_lbl2, f_num2, left_pad)
        bar_w = max(px(300), w1, w2) + right_pad

        row1_h = px(26)
        row2_h = px(24)
        pad_v = px(6)
        bar_h = pad_v + row1_h + px(2) + row2_h + pad_v

        # Frametime tab extends seamlessly from the bottom-left of the 2-row glass bar
        tab_w = min(bar_w - px(36), px(286)) if show_graph else 0
        tab_h = px(32) if show_graph else 0

        dock_tl = str(cfg.get("overlay_position") or "top-left").lower() == "top-left"
        shell_key = ("bar", bar_w, bar_h, tab_w, tab_h, theme_name, bg_a, dock_tl, pwr_limited, has_alert, sh_pad)
        if show_graph:
            card, pre_sh = _cached_shell(
                shell_key,
                lambda: _make_lshape_glass_card(
                    bar_w, bar_h, tab_w, tab_h, px(11), pal["bg_top"], pal["bg_bot"], bg_a,
                    glow_rgb=(255, 168, 48) if (pwr_limited and not has_alert) else glow_rgb,
                    glow_strength=0.20 if theme_name != "stealth" else 0.08,
                    border_rgba=c_crit if has_alert else c_border, specular_rgba=c_spec,
                    dock_tl=dock_tl,
                ),
                sh_pad,
            )
        else:
            card, pre_sh = _cached_shell(
                shell_key,
                lambda: _make_glass_card(
                    bar_w, bar_h, px(11), pal["bg_top"], pal["bg_bot"], bg_a,
                    glow_rgb=(255, 168, 48) if (pwr_limited and not has_alert) else glow_rgb,
                    glow_strength=0.20 if theme_name != "stealth" else 0.08,
                    border_rgba=c_crit if has_alert else c_border, specular_rgba=c_spec,
                ),
                sh_pad,
            )
        d = ImageDraw.Draw(card, "RGBA")

        # Glowing status LED aligned with Row 1
        dot_r = px(3.8)
        dcx, dcy = px(13), pad_v + row1_h // 2
        d.ellipse([dcx - dot_r - px(2), dcy - dot_r - px(2), dcx + dot_r + px(2), dcy + dot_r + px(2)],
                  fill=(accent_bar_c[0], accent_bar_c[1], accent_bar_c[2], 75))
        d.ellipse([dcx - dot_r, dcy - dot_r, dcx + dot_r, dcy + dot_r], fill=accent_bar_c)

        # Subtle horizontal hairline separating Row 1 and Row 2
        sep_y = pad_v + row1_h + px(1)
        d.line([(px(12), sep_y), (bar_w - px(12), sep_y)], fill=(255, 255, 255, 18), width=2)

        def _draw_row(segs, bdgs, fl, fn, y0, rh):
            x = left_pad
            for i, (lbl, val, col) in enumerate(segs):
                lbb = d.textbbox((0, 0), lbl, font=fl)
                vbb = d.textbbox((0, 0), val, font=fn)
                ly = y0 + (rh - (lbb[3] - lbb[1])) // 2 - lbb[1] + px(0.5)
                vy = y0 + (rh - (vbb[3] - vbb[1])) // 2 - vbb[1]
                d.text((x, ly), lbl, font=fl, fill=c_muted)
                x += (lbb[2] - lbb[0]) + px(5)
                d.text((x, vy), val, font=fn, fill=col)
                x += (vbb[2] - vbb[0]) + px(9)
                if i < len(segs) - 1:
                    d.line([(x, y0 + px(5)), (x, y0 + rh - px(5))], fill=(255, 255, 255, 30), width=2)
                    x += px(9)
            if bdgs and segs:
                x += px(1)
            for txt, bg, fg, bdr in bdgs:
                bb = d.textbbox((0, 0), txt, font=f_pill)
                ph = (bb[3] - bb[1]) + px(6)
                bw, _ = _pill(d, x, y0 + (rh - ph) // 2, txt, f_pill, bg, fg, pad_x=px(6.5), pad_y=px(3), border=bdr, border_w=2)
                x += bw + px(5)

        _draw_row(row1, row1_badges, f_lbl, f_num, pad_v, row1_h)
        _draw_row(row2, row2_badges, f_lbl2, f_num2, pad_v + row1_h + px(2), row2_h)

        # Draw the frametime sparkline directly on the seamless glass extension (no box-inside-a-box!)
        if show_graph:
            # Subtle hairline separating Row 2 from the frametime strip (matches Row 1/Row 2 hairline)
            d.line([(px(12), bar_h - px(1)), (tab_w - px(10), bar_h - px(1))], fill=(255, 255, 255, 16), width=2)
            trace = data.get("ft_trace") or []
            gx0, gx1 = px(12), tab_w - px(12)
            gy0, gy1 = bar_h + px(4), bar_h + tab_h - px(6)
            if len(trace) >= 4:
                pts = trace[-120:]
                med = sorted(pts)[len(pts) // 2]
                ymax = min(75.0, max(med * 2.2, max(pts) * 1.06, 16.7))
                ref_ms = (1000.0 / data["cap_fps"]) if data.get("cap_fps") else med
                yref = gy1 - (min(ymax, ref_ms) / ymax) * (gy1 - gy0)
                _draw_dashed_h(d, gx0, gx1, yref, (255, 255, 255, 32), dash=px(3.5), gap=px(3.5), width=2)
                coords = []
                npts = len(pts)
                for i, ft in enumerate(pts):
                    px_x = gx0 + (i / max(1, npts - 1)) * (gx1 - gx0)
                    px_y = gy1 - (max(0.0, min(ymax, ft)) / ymax) * (gy1 - gy0)
                    coords.append((px_x, px_y))
                _draw_sparkline_gradient(card, coords, gx0, gx1, gy0, gy1, pal["accent"], bright)
                d = ImageDraw.Draw(card, "RGBA")
                d.line(coords, fill=c_accent, width=max(2, px(1.5)), joint="curve")
                for i, ft in enumerate(pts):
                    if ft >= med * 2.0 and ft - med >= 4.0:
                        sx_p, sy_p = coords[i]
                        scol = c_crit if ft >= 32.0 else c_warn
                        d.line([(sx_p, gy1), (sx_p, sy_p)], fill=(scol[0], scol[1], scol[2], 210), width=max(2, px(1.3)))
                        dr = px(1.9)
                        d.ellipse([sx_p - dr, sy_p - dr, sx_p + dr, sy_p + dr], fill=scol)
                tx_p, ty_p = coords[-1]
                tr = px(2.1)
                d.ellipse([tx_p - tr - px(1.7), ty_p - tr - px(1.7), tx_p + tr + px(1.7), ty_p + tr + px(1.7)],
                          fill=(c_accent[0], c_accent[1], c_accent[2], 95))
                d.ellipse([tx_p - tr, ty_p - tr, tx_p + tr, ty_p + tr], fill=(255, 255, 255, 255))
            else:
                f_gt = _font(px(8.5), bold=True, kind="ui")
                t_msg = "FRAMETIME"
                tbb = d.textbbox((0, 0), t_msg, font=f_gt)
                d.text((gx0 + ((gx1 - gx0) - (tbb[2] - tbb[0])) // 2, gy0 + ((gy1 - gy0) - (tbb[3] - tbb[1])) // 2 - tbb[1]),
                       t_msg, font=f_gt, fill=c_muted)

        return _finish_with_shadow(card, pre_shadow=pre_sh)

    # ================================================================== GAMING HUD & FULL TUNING HUD
    is_full = (mode == "full")
    show_graph = bool(cfg.get("overlay_show_graph", True))
    show_pins = bool(cfg.get("overlay_show_pins", True))
    show_cpu = bool(cfg.get("overlay_show_cpu", True))
    show_hdr = bool(cfg.get("overlay_show_hdr", True))
    show_power = bool(cfg.get("overlay_show_power", True))

    w = px(416 if is_full else 358)
    pad = px(14)
    gap = px(8)
    inner_w = w - pad * 2
    box_r = px(10)

    f_title = _font(px(12.5), bold=True, kind="ui")
    f_pill = _font(px(9.8), bold=True, kind="ui")
    f_fps = _font(px(36 if is_full else 32), bold=True, kind="num")
    f_fps_u = _font(px(10.5), bold=True, kind="ui")
    f_sec = _font(px(9.5), bold=True, kind="ui")
    f_bigval = _font(px(15 if is_full else 14), bold=True, kind="num")
    f_val = _font(px(14), bold=True, kind="num")
    f_sm = _font(px(11.5), bold=False, kind="ui")
    f_mono = _font(px(11), bold=True, kind="mono")
    f_pinv = _font(px(10.5 if is_full else 10), bold=True, kind="mono")
    f_tiny = _font(px(9.2), bold=True, kind="ui")

    has_pins = show_pins and bool(data.get("pins") or data.get("pin_max") is not None or data.get("conn_temp") is not None)
    has_hdr = show_hdr and (data.get("hdr_peak") is not None)
    has_ctx = bool(data.get("segment") or data.get("compare_pending") or data.get("preview"))
    has_wall = bool(is_full and show_power and data.get("wall_w") is not None)

    # Dynamic height calculation (exact, zero overflow)
    h_hdr_row = px(24)
    h_ctx = px(24) if has_ctx else 0
    h_hero = px(52)
    h_graph = (px(68 if is_full else 56) + gap) if show_graph else 0
    h_gpu = px(70 if is_full else 56) + gap
    h_pins = (px(100 if is_full else 88) + gap) if has_pins else 0
    h_cpuhdr = (px(48) + gap) if (show_cpu or has_hdr) else 0
    h_wall = (px(30) + px(4)) if has_wall else 0
    h_alert = (px(32) + px(4)) if has_alert else 0

    total_h = pad + h_hdr_row + h_ctx + h_hero + h_graph + h_gpu + h_pins + h_cpuhdr + h_wall + h_alert + pad - px(2)

    card, pre_sh_hud = _cached_shell(
        (mode, w, total_h, theme_name, bg_a, has_alert, bool(data.get("compare_pending")), sh_pad),
        lambda: _make_glass_card(
            w, total_h, px(15), pal["bg_top"], pal["bg_bot"], bg_a,
            glow_rgb=glow_rgb, glow_strength=0.22 if theme_name != "stealth" else 0.08,
            border_rgba=c_crit if has_alert else c_border,
            specular_rgba=c_spec,
        ),
        sh_pad,
    )
    d = ImageDraw.Draw(card, "RGBA")

    # Crisp centered top accent jewel bar (sleeker than full-width stripe)
    bar_w = px(88)
    d.rounded_rectangle([(w - bar_w) // 2, 0, (w + bar_w) // 2, px(3)], radius=px(2), fill=accent_bar_c)

    y = pad

    # ------------------------------------------------- 1. HEADER ROW (Title + Right Pills)
    hpills = []
    if data.get("fg_label"):
        hpills.append((data["fg_label"], (50, 30, 84, 228), c_hdr, (*pal["hdr"], 110)))
    if data.get("cap_fps"):
        hpills.append((f"CAP {data['cap_fps']}", (16, 56, 40, 228), c_good, (*pal["good"], 110)))
    if data.get("profile_short"):
        hpills.append((data["profile_short"], (*pal["accent_soft"], 228), c_accent, (*pal["accent"], 115)))

    rx = w - pad
    for txt, bg, fg, bdr in reversed(hpills):
        bb = d.textbbox((0, 0), txt, font=f_pill)
        pw = (bb[2] - bb[0]) + px(13)
        rx -= pw
        _pill(d, rx, y, txt, f_pill, bg, fg, pad_x=px(6.5), pad_y=px(3), border=bdr, border_w=2)
        rx -= px(5)

    # Status LED + cleanly ellipsized game name in remaining left space
    dot_c = c_crit if has_alert else (c_good if data.get("playing") else c_accent)
    dot_r = px(3.8)
    dcx, dcy = pad + dot_r + px(1), y + px(9)
    d.ellipse([dcx - dot_r - px(2), dcy - dot_r - px(2), dcx + dot_r + px(2), dcy + dot_r + px(2)],
              fill=(dot_c[0], dot_c[1], dot_c[2], 75))
    d.ellipse([dcx - dot_r, dcy - dot_r, dcx + dot_r, dcy + dot_r], fill=dot_c)
    title_x = pad + px(14)
    title_max_w = max(px(60), rx - title_x - px(6))
    title_txt = _fit_text(d, data.get("game") or "GameLogger HUD", f_title, title_max_w)
    d.text((title_x, y + px(1)), title_txt, font=f_title, fill=c_ink)
    y += h_hdr_row

    # ------------------------------------------------- 1b. CONTEXTUAL PILL STRIP (Preview / Bench / Shot A)
    if has_ctx:
        sx = pad
        if data.get("preview"):
            bw, _ = _pill(d, sx, y, "LIVE DESKTOP PREVIEW · REAL SENSORS", f_pill,
                          (24, 34, 52, 230), c_ink2, pad_x=px(7.5), pad_y=px(3), border=(130, 155, 190, 95), border_w=2)
            sx += bw + px(6)
        if data.get("segment"):
            seg = data["segment"]
            el = int(seg.get("elapsed") or 0)
            bw, _ = _pill(d, sx, y, f"● {seg.get('name', 'Run')}  {el // 60}:{el % 60:02d}", f_pill,
                          (96, 22, 34, 240), (255, 232, 236, 255), pad_x=px(8), pad_y=px(3), border=c_crit, border_w=2)
            sx += bw + px(6)
        if data.get("compare_pending"):
            _pill(d, sx, y, "SHOT A SAVED · PRESS AGAIN FOR B", f_pill,
                  (88, 58, 16, 240), c_warn, pad_x=px(8), pad_y=px(3), border=c_warn, border_w=2)
        y += h_ctx

    # ------------------------------------------------- 2. HERO FPS & TIMING ROW
    fps = data.get("fps")
    fps_txt = f"{fps:.0f}" if fps is not None else "—"
    fps_col = _fps_color(fps, data.get("cap_fps"), pal, bright)
    d.text((pad, y + px(1)), fps_txt, font=f_fps, fill=fps_col)
    fbb = d.textbbox((0, 0), fps_txt, font=f_fps)
    fx = pad + (fbb[2] - fbb[0]) + px(6)
    d.text((fx, y + px(5)), "FPS", font=f_fps_u, fill=c_muted)
    if data.get("limiter"):
        lim = data["limiter"]
        lcol = c_good if lim == "CAP" else (c_accent if lim == "GPU" else c_warn)
        lbg = (16, 48, 38, 225) if lim == "CAP" else ((*pal["accent_soft"], 225) if lim == "GPU" else (68, 48, 16, 225))
        _pill(d, fx, y + px(21), lim, f_tiny, lbg, lcol, pad_x=px(6), pad_y=px(2), border=(lcol[0], lcol[1], lcol[2], 125), border_w=2)

    # Right metric columns: 1% Low · Frame · Latency/Smooth
    m_cols = [
        ("1% LOW", f"{data['p1_fps']:.0f}" if data.get("p1_fps") is not None else "—",
         _fps_color(data.get("p1_fps"), data.get("cap_fps"), pal, bright) if data.get("p1_fps") is not None else c_muted),
    ]
    ft_now = (1000.0 / fps) if (fps and fps > 0.1) else None
    m_cols.append(("FRAME", f"{ft_now:.1f}ms" if ft_now else "—", c_ink))
    if data.get("pc_lat") is not None:
        lat = data["pc_lat"]
        l_col = c_good if lat <= 18 else (c_ink if lat <= 35 else c_warn)
        m_cols.append(("LATENCY", f"{lat:.0f}ms", l_col))
    elif data.get("score") is not None:
        sc = data["score"]
        m_cols.append(("SMOOTH", f"{sc:.0f}", c_good if sc >= 85 else (c_warn if sc >= 65 else c_crit)))
    else:
        m_cols.append(("GPU BUSY", f"{data['gpu_busy']:.0f}%" if data.get("gpu_busy") is not None else "—", c_ink))

    col_w = px(68 if is_full else 58)
    mx = w - pad - col_w * len(m_cols)
    # Subtle vertical divider between FPS hero and stat columns
    div_x = mx - px(10)
    if div_x > fx + px(30):
        d.line([(div_x, y + px(6)), (div_x, y + px(42))], fill=(255, 255, 255, 28), width=2)
    for lbl, val, col in m_cols:
        d.text((mx, y + px(6)), lbl, font=f_sec, fill=c_muted)
        d.text((mx, y + px(21)), val, font=f_bigval, fill=col)
        mx += col_w
    y += h_hero

    # ------------------------------------------------- 3. LIVE FRAMETIME AREA CHART (DEDICATED HEADER)
    if show_graph:
        gh = px(68 if is_full else 56)
        _make_panel_box(card, pad, y, w - pad, y + gh, box_r, pal["sub_top"], pal["sub_bot"], sub_a, c_sub_border, c_sub_spec)
        d = ImageDraw.Draw(card, "RGBA")

        # Dedicated header line inside chart card (never collides with peaks!)
        head_y = y + px(5)
        d.text((pad + px(10), head_y), "FRAMETIME", font=f_sec, fill=c_muted)
        trace = data.get("ft_trace") or []
        if len(trace) >= 4:
            pts = trace[-140:]
            med = sorted(pts)[len(pts) // 2]
            right_txt = f"med {med:.1f}ms"
            if data.get("hitches_pm") is not None and (is_full or data["hitches_pm"] > 0):
                right_txt += f"  ·  {data['hitches_pm']:.1f} hitch/m"
            rbb = d.textbbox((0, 0), right_txt, font=f_tiny)
            rcol = c_warn if (data.get("hitches_pm") or 0) >= 2.0 else c_ink2
            d.text((w - pad - px(10) - (rbb[2] - rbb[0]), head_y), right_txt, font=f_tiny, fill=rcol)

            gx0, gx1 = pad + px(8), w - pad - px(8)
            gy0, gy1 = y + px(20), y + gh - px(6)
            ymax = min(75.0, max(med * 2.2, max(pts) * 1.06, 16.7))

            # Subtle dashed cap-target line (if capped) or median line
            ref_ms = (1000.0 / data["cap_fps"]) if data.get("cap_fps") else med
            yref = gy1 - (min(ymax, ref_ms) / ymax) * (gy1 - gy0)
            _draw_dashed_h(d, gx0, gx1, yref, (255, 255, 255, 36), dash=px(4), gap=px(4), width=2)

            coords = []
            npts = len(pts)
            for i, ft in enumerate(pts):
                px_x = gx0 + (i / max(1, npts - 1)) * (gx1 - gx0)
                clamped = max(0.0, min(ymax, ft))
                px_y = gy1 - (clamped / ymax) * (gy1 - gy0)
                coords.append((px_x, px_y))

            # Smooth vertical gradient under curve
            _draw_sparkline_gradient(card, coords, gx0, gx1, gy0, gy1, pal["accent"], bright)
            d = ImageDraw.Draw(card, "RGBA")
            # Crisp anti-aliased frametime line
            d.line(coords, fill=c_accent, width=max(2, px(1.6)), joint="curve")

            # Highlight hitch spikes (>2x med & >= +4ms)
            for i, ft in enumerate(pts):
                if ft >= med * 2.0 and ft - med >= 4.0:
                    sx_p, sy_p = coords[i]
                    scol = c_crit if ft >= 32.0 else c_warn
                    d.line([(sx_p, gy1), (sx_p, sy_p)], fill=(scol[0], scol[1], scol[2], 210), width=max(2, px(1.4)))
                    dr = px(2.4)
                    d.ellipse([sx_p - dr, sy_p - dr, sx_p + dr, sy_p + dr], fill=scol)

            # Glowing live tip dot at right end of graph
            tx_p, ty_p = coords[-1]
            tr = px(2.6)
            d.ellipse([tx_p - tr - px(2), ty_p - tr - px(2), tx_p + tr + px(2), ty_p + tr + px(2)],
                      fill=(c_accent[0], c_accent[1], c_accent[2], 95))
            d.ellipse([tx_p - tr, ty_p - tr, tx_p + tr, ty_p + tr], fill=(255, 255, 255, 255))
        else:
            d.text((pad + px(10), y + px(28)), "Waiting for frames…", font=f_tiny, fill=c_muted)
        y += gh + gap

    # ------------------------------------------------- 4. GRAPHICS CARD TUNING & POWER METER CARD
    bh = px(70 if is_full else 56)
    _make_panel_box(card, pad, y, w - pad, y + bh, box_r, pal["sub_top"], pal["sub_bot"], sub_a, c_sub_border, c_sub_spec)
    d = ImageDraw.Draw(card, "RGBA")
    gx = pad + px(10)
    gy = y + px(7)

    # Row 1: the card's name (+ PWR LIM badge when hitting power limit) + bold right-aligned MHz · V · W
    tw_tag, _ = _pill(d, gx, gy - px(1), gpu_tag[:18], f_tiny, (*pal["accent_soft"], 215), c_accent, pad_x=px(6), pad_y=px(2))
    if pwr_limited:
        _pill(d, gx + tw_tag + px(5), gy - px(1), "PWR LIM", f_tiny, (112, 46, 14, 240), c_warn, pad_x=px(5.5), pad_y=px(2), border=c_warn, border_w=2)
    gclk = f"{data['gpu_clock']:.0f} MHz" if data.get("gpu_clock") is not None else "— MHz"
    gvolt = f"{data['gpu_volt']:.3f} V" if data.get("gpu_volt") is not None else "— V"
    gw = f"{data['gpu_power']:.0f} W" if data.get("gpu_power") is not None else "— W"
    top_readout = f"{gclk}  ·  {gvolt}  ·  {gw}"
    tbb = d.textbbox((0, 0), top_readout, font=f_val)
    d.text((w - pad - px(10) - (tbb[2] - tbb[0]), gy - px(1)), top_readout, font=f_val, fill=c_ink)

    # Sleek GPU power progress bar (against the card's power limit) right beneath row 1
    bar_y = gy + px(19)
    gpu_w_val = float(data.get("gpu_power") or 0.0)
    w_frac = min(1.0, gpu_w_val / max(100.0, gpu_cap_w))
    w_col = c_crit if pwr_limited else (c_warn if gpu_w_val >= gpu_cap_w * 0.88 else c_accent)
    _draw_meter_bar(d, gx, bar_y, inner_w - px(20), px(4), w_frac, w_col)

    # Row 2: Temps, VRAM, Load (+ Fan in full)
    gy2 = bar_y + px(8)
    gt = data.get("gpu_temp")
    ghot = data.get("gpu_hotspot")
    gmem = data.get("gpu_mem_temp")
    vram = data.get("gpu_vram")
    gload = f"{data['gpu_load']:.0f}%" if data.get("gpu_load") is not None else "—"
    row2 = []
    if gt is not None:
        row2.append((f"Core {gt:.0f}°C", _temp_color(gt, 78, 85, bright)))
    if is_full and ghot is not None:
        row2.append((f"Hot {ghot:.0f}°C", _temp_color(ghot, 92, 100, bright)))
    if gmem is not None:
        row2.append((f"Mem {gmem:.0f}°C", _temp_color(gmem, hw_temps()["mem_warn"], hw_temps()["mem_crit"], bright)))
    if vram is not None:
        row2.append((f"VRAM {vram / 1024.0:.1f}G" if vram > 64 else f"VRAM {vram:.1f}G", c_ink2))
    row2.append((f"Load {gload}", c_ink2))
    rx2 = gx
    for txt, col in row2:
        d.text((rx2, gy2), txt, font=f_sm, fill=col)
        bb2 = d.textbbox((0, 0), txt, font=f_sm)
        rx2 += (bb2[2] - bb2[0]) + px(9.5)
    if is_full:
        extra_bits = []
        if data.get("gpu_fan") is not None:
            extra_bits.append(f"Fan {data['gpu_fan']:.0f} RPM")
        if gpu_w_val > 0 and cap_real:
            extra_bits.append(f"Power {gpu_w_val / max(1.0, float(cap_real)) * 100:.0f}% of {float(cap_real):.0f}W")
        if extra_bits:
            d.text((gx, gy2 + px(16)), "  ·  ".join(extra_bits), font=f_tiny, fill=c_muted)
    y += bh + gap

    # ------------------------------------------------- 5. 12V-2x6 CONNECTOR 6-PIN VERTICAL BAY (WireView or the card's own)
    pins = data.get("pins") or []
    if has_pins:
        ph = px(100 if is_full else 88)
        pin_bdr = (c_crit[0], c_crit[1], c_crit[2], 185) if pin_crit else ((c_warn[0], c_warn[1], c_warn[2], 145) if pin_warn else c_sub_border)
        _make_panel_box(card, pad, y, w - pad, y + ph, box_r, pal["sub_top"], pal["sub_bot"], sub_a, pin_bdr, c_sub_spec)
        d = ImageDraw.Draw(card, "RGBA")

        px0 = pad + px(10)
        py0 = y + px(7)
        d.text((px0, py0), "12V-2x6 WIREVIEW" if data.get("conn_temp") is not None else "12V-2x6 PINS", font=f_sec,
               fill=c_crit if pin_crit else (c_warn if pin_warn else c_muted))

        # Right-side summary: Max A · Balance % · Connector Temp
        sum_bits = []
        if data.get("pin_max") is not None:
            sum_bits.append((f"Max {data['pin_max']:.2f}A", _pin_color(data["pin_max"], p_lim, bright)))
        if data.get("pin_bal") is not None:
            bal = data["pin_bal"]
            sum_bits.append((f"±{bal:.0f}%", c_crit if bal >= 15 else (c_warn if bal >= 10 else c_ink2)))
        if data.get("conn_temp") is not None:
            sum_bits.append((f"{data['conn_temp']:.1f}°C", _temp_color(data["conn_temp"], t_lim - 7, t_lim, bright)))
        srx = w - pad - px(10)
        for txt, col in reversed(sum_bits):
            bb3 = d.textbbox((0, 0), txt, font=f_mono)
            srx -= (bb3[2] - bb3[0])
            d.text((srx, py0 - px(1)), txt, font=f_mono, fill=col)
            srx -= px(10)

        # Recessed vertical 6-pin instrument bay (bars completely unobstructed, crisp value + pin ID below!)
        if pins:
            n_p = min(6, len(pins))
            bay_x0, bay_x1 = px0, w - pad - px(10)
            bay_y0 = py0 + px(17)
            bar_h = px(38 if is_full else 30)
            bar_y1 = bay_y0 + bar_h
            col_gap = px(7)
            bw = (bay_x1 - bay_x0 - col_gap * (n_p - 1)) // max(1, n_p)
            max_scale_a = max(11.2, p_lim + 1.4)

            for i in range(n_p):
                _pname, amps = pins[i]
                bx = bay_x0 + i * (bw + col_gap)
                # Recessed track
                d.rounded_rectangle([bx, bay_y0, bx + bw, bar_y1], radius=px(5), fill=(7, 10, 17, 232), outline=(255, 255, 255, 18), width=2)
                frac = max(0.0, min(1.0, (amps or 0.0) / max_scale_a))
                fh = int(round((bar_h - px(4)) * frac))
                pcol = _pin_color(amps, p_lim, bright)
                if fh >= px(4):
                    fy0 = bar_y1 - px(2) - fh
                    d.rounded_rectangle([bx + px(2), fy0, bx + bw - px(2), bar_y1 - px(2)], radius=px(3.5), fill=pcol)
                    # Crisp specular highlight at top of liquid bar
                    d.line([(bx + px(5), fy0 + px(1.5)), (bx + bw - px(5), fy0 + px(1.5))], fill=(255, 255, 255, 165), width=2)

                # Live amps cleanly underneath bar (zero straddling of liquid edge!)
                atxt = f"{amps:.1f}A" if (is_full and amps is not None) else (f"{amps:.1f}" if amps is not None else "—")
                abb = d.textbbox((0, 0), atxt, font=f_pinv)
                d.text((bx + (bw - (abb[2] - abb[0])) // 2, bar_y1 + px(4)), atxt, font=f_pinv, fill=pcol)

                # Clean pin ID below amps
                plbl = f"P{i + 1}"
                pbb = d.textbbox((0, 0), plbl, font=f_tiny)
                d.text((bx + (bw - (pbb[2] - pbb[0])) // 2, bar_y1 + px(18 if is_full else 16.5)), plbl, font=f_tiny, fill=c_muted)

            # Continuous dashed red limit reference line across all 6 bars (e.g. 9.8A)
            lim_y = bar_y1 - px(2) - int(round((bar_h - px(4)) * (p_lim / max_scale_a)))
            _draw_dashed_h(d, bay_x0 - px(1), bay_x1 + px(1), lim_y, (255, 80, 96, 195), dash=px(5), gap=px(4), width=2)
        y += ph + gap

    # ------------------------------------------------- 6. CPU & LIVE HDR OUTPUT ROW
    if show_cpu or has_hdr:
        rh = px(48)
        if show_cpu and has_hdr:
            half_w = (inner_w - gap) // 2
            # Left box: the CPU + subtle usage meter
            _make_panel_box(card, pad, y, pad + half_w, y + rh, box_r, pal["sub_top"], pal["sub_bot"], sub_a, c_sub_border, c_sub_spec)
            d = ImageDraw.Draw(card, "RGBA")
            d.text((pad + px(10), y + px(6)), cpu_lbl, font=f_sec, fill=c_muted)
            ct, cw, cu = data.get("cpu_temp"), data.get("cpu_power"), data.get("cpu_usage")
            ctxt = " · ".join([x for x in (
                f"{ct:.0f}°C" if ct is not None else "",
                f"{cw:.0f}W" if cw is not None else "",
                f"{cu:.0f}%" if cu is not None else "",
            ) if x]) or "—"
            d.text((pad + px(10), y + px(19)), ctxt, font=f_sm, fill=_temp_color(ct, hw_temps()["cpu_warn"], hw_temps()["cpu_crit"], bright))
            _draw_meter_bar(d, pad + px(10), y + rh - px(9), half_w - px(20), px(3.5), (cu or 0.0) / 100.0, c_accent)

            # Right box: Live HDR Output + peak nits meter against target
            rx_h = pad + half_w + gap
            _make_panel_box(card, rx_h, y, w - pad, y + rh, box_r, pal["sub_top"], pal["sub_bot"], sub_a, c_sub_border, c_sub_spec)
            d = ImageDraw.Draw(card, "RGBA")
            d.text((rx_h + px(10), y + px(6)), "LIVE HDR", font=f_sec, fill=c_hdr)
            hp, ha, htgt = data.get("hdr_peak"), data.get("hdr_avg"), float(data.get("hdr_target") or 1000.0)
            over_hdr = bool(htgt and hp and hp > htgt * 1.08)
            hcol = c_warn if over_hdr else c_ink
            if htgt:
                t_lbl = f"/{htgt:.0f}n"
                tbb = d.textbbox((0, 0), t_lbl, font=f_tiny)
                d.text((w - pad - px(10) - (tbb[2] - tbb[0]), y + px(6)), t_lbl, font=f_tiny, fill=c_muted)
            htxt = f"{hp:.0f} nits" + (f" · avg {ha:.0f}" if ha is not None else "")
            d.text((rx_h + px(10), y + px(19)), htxt, font=f_sm, fill=hcol)
            _draw_meter_bar(d, rx_h + px(10), y + rh - px(9), (w - pad - rx_h) - px(20), px(3.5),
                            (hp or 0.0) / max(100.0, htgt), c_warn if over_hdr else c_hdr)
        elif show_cpu:
            _make_panel_box(card, pad, y, w - pad, y + rh, box_r, pal["sub_top"], pal["sub_bot"], sub_a, c_sub_border, c_sub_spec)
            d = ImageDraw.Draw(card, "RGBA")
            d.text((pad + px(10), y + px(6)), f"{cpu_lbl} & RAM", font=f_sec, fill=c_muted)
            bits = []
            if data.get("cpu_temp") is not None:
                bits.append(f"{data['cpu_temp']:.0f}°C")
            if data.get("cpu_power") is not None:
                bits.append(f"{data['cpu_power']:.0f}W")
            if data.get("cpu_usage") is not None:
                bits.append(f"{data['cpu_usage']:.0f}%")
            if data.get("ram_used") is not None:
                r_gb = data["ram_used"] / 1024.0 if data["ram_used"] > 128 else data["ram_used"]
                bits.append(f"RAM {r_gb:.1f} GB")
            d.text((pad + px(10), y + px(19)), "  ·  ".join(bits) or "—", font=f_sm, fill=_temp_color(data.get("cpu_temp"), hw_temps()["cpu_warn"], hw_temps()["cpu_crit"], bright))
            _draw_meter_bar(d, pad + px(10), y + rh - px(9), inner_w - px(20), px(3.5), (data.get("cpu_usage") or 0.0) / 100.0, c_accent)
        elif has_hdr:
            _make_panel_box(card, pad, y, w - pad, y + rh, box_r, pal["sub_top"], pal["sub_bot"], sub_a, c_sub_border, c_sub_spec)
            d = ImageDraw.Draw(card, "RGBA")
            d.text((pad + px(10), y + px(6)), "LIVE HDR OUTPUT", font=f_sec, fill=c_hdr)
            hp, ha, htgt = data.get("hdr_peak"), data.get("hdr_avg"), float(data.get("hdr_target") or 1000.0)
            htxt = f"Peak {hp:.0f} nits" + (f"  ·  Avg {ha:.0f} nits" if ha is not None else "")
            d.text((pad + px(10), y + px(19)), htxt, font=f_sm, fill=c_ink)
            _draw_meter_bar(d, pad + px(10), y + rh - px(9), inner_w - px(20), px(3.5), (hp or 0.0) / max(100.0, htgt), c_hdr)
        y += rh + gap

    # ------------------------------------------------- 7. FULL MODE FOOTER: WALL POWER & COST
    if has_wall:
        fh_w = px(28)
        _make_panel_box(card, pad, y, w - pad, y + fh_w, px(8), pal["sub_top"], pal["sub_bot"], int(sub_a * 0.88), c_sub_border)
        d = ImageDraw.Draw(card, "RGBA")
        items_w = [("WALL", f"{data['wall_w']:.0f} W"), ("COST", f"{power.money_small(data['pence_ph'], cfg)}/hr")]
        if data.get("ram_used") is not None:
            r_gb = data["ram_used"] / 1024.0 if data["ram_used"] > 128 else data["ram_used"]
            items_w.append(("RAM", f"{r_gb:.1f} GB"))
        wx = pad + px(11)
        for i, (kl, kv) in enumerate(items_w):
            lbb = d.textbbox((0, 0), kl, font=f_sec)
            vbb = d.textbbox((0, 0), kv, font=f_val)
            d.text((wx, y + (fh_w - (lbb[3] - lbb[1])) // 2 - lbb[1] + px(0.5)), kl, font=f_sec, fill=c_muted)
            wx += (lbb[2] - lbb[0]) + px(5)
            d.text((wx, y + (fh_w - (vbb[3] - vbb[1])) // 2 - vbb[1]), kv, font=f_val, fill=c_ink)
            wx += (vbb[2] - vbb[0]) + px(14)
            if i < len(items_w) - 1:
                d.line([(wx - px(7), y + px(7)), (wx - px(7), y + fh_w - px(7))], fill=(255, 255, 255, 26), width=2)
        y += fh_w + px(6)

    # ------------------------------------------------- 8. LIVE ALERT BANNER
    if has_alert:
        ah = px(30)
        d.rounded_rectangle([pad, y, w - pad, y + ah], radius=px(8), fill=(138, 20, 30, 245), outline=c_crit, width=2)
        d.text((pad + px(10), y + px(7)), f"⚠  {_fit_text(d, str(alert), f_pill, inner_w - px(28))}",
               font=f_pill, fill=(255, 244, 246, 255))

    return _finish_with_shadow(card, pre_shadow=pre_sh_hud)


def render_preview_png(cfg: dict, live_hw: dict = None) -> bytes:
    """Render a live PNG preview of the overlay (used by Settings -> Overlay & Display)."""
    data = preview_sample_data(live_hw, cfg)
    img = render_hud(data, cfg, scale=1.0)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# ------------------------------------------------------------------ Win32 Overlay Host Thread
class OverlayManager(threading.Thread):
    """Owns the native Win32 layered HUD window and refreshes it smoothly while visible."""

    def __init__(self, watcher):
        super().__init__(name="overlay", daemon=True)
        self.w = watcher
        self.stop_event = threading.Event()
        self.hwnd = None
        self.visible = False
        self.hidden_by_user = False
        self._wndproc_ref = None
        self._lock = threading.Lock()
        self._force_redraw = threading.Event()

    def toggle_visible(self):
        with self._lock:
            if not self.w.cfg.get("overlay_enabled", False) and not self.w.cfg.get("overlay_always_show", False):
                self.w.cfg["overlay_enabled"] = True
                self.hidden_by_user = False
            else:
                self.hidden_by_user = not self.hidden_by_user
            shown = not self.hidden_by_user
        self._force_redraw.set()
        return {"ok": True, "shown": shown, "mode": self.w.cfg.get("overlay_mode", "hud")}

    def cycle_mode(self):
        with self._lock:
            cur = self.w.cfg.get("overlay_mode", "hud")
            if self.hidden_by_user or (not self.w.cfg.get("overlay_enabled", False) and not self.w.cfg.get("overlay_always_show", False)):
                self.w.cfg["overlay_enabled"] = True
                self.hidden_by_user = False
                nxt = cur if cur in MODES else MODES[0]
                self.w.cfg["overlay_mode"] = nxt
            else:
                idx = MODES.index(cur) if cur in MODES else 0
                nxt = MODES[(idx + 1) % len(MODES)]
                self.w.cfg["overlay_mode"] = nxt
            shown = not self.hidden_by_user
        self._force_redraw.set()
        return {"ok": True, "shown": shown, "mode": nxt}

    def set_state(self, enabled=None, mode=None, always_show=None, theme=None):
        with self._lock:
            if enabled is not None:
                self.w.cfg["overlay_enabled"] = bool(enabled)
                self.hidden_by_user = not bool(enabled)
            if mode in MODES:
                self.w.cfg["overlay_mode"] = mode
            if theme in THEMES:
                self.w.cfg["overlay_theme"] = theme
            if always_show is not None:
                self.w.cfg["overlay_always_show"] = bool(always_show)
                if always_show:
                    self.hidden_by_user = False
        self._force_redraw.set()
        return self.state()

    def state(self):
        with self._lock:
            return {
                "enabled": bool(self.w.cfg.get("overlay_enabled", False)),
                "shown": bool(self.visible),
                "hidden_by_user": bool(self.hidden_by_user),
                "mode": self.w.cfg.get("overlay_mode", "hud"),
                "theme": self.w.cfg.get("overlay_theme", "obsidian"),
                "always_show": bool(self.w.cfg.get("overlay_always_show", False)),
                "position": self.w.cfg.get("overlay_position", "top-right"),
            }

    def stop(self):
        self.stop_event.set()
        self._force_redraw.set()

    def _should_show(self):
        cfg = self.w.cfg
        if self.hidden_by_user:
            return False
        # Desktop Preview works immediately even before turning on auto-in-game overlay!
        if cfg.get("overlay_always_show", False):
            return True
        if not cfg.get("overlay_enabled", False):
            return False
        s = self.w.session
        if not s:
            return False
        fg = winapi.foreground_pid()
        if fg is None:
            return True
        with s.lock:
            pids = set(s.meta.get("pids") or ())
        return fg in pids

    def _target_monitor_rect(self):
        """Return (left, top, right, bottom) of the monitor showing the game (or foreground window)."""
        hwnd = None
        s = self.w.session
        if s:
            with s.lock:
                pids = list(s.meta.get("pids") or ())
            hwnd = display._game_window(pids)
        if not hwnd:
            hwnd = _u32.GetForegroundWindow()
        mon = _u32.MonitorFromWindow(hwnd, 2) if hwnd else None
        if mon:
            mi = display.MONITORINFOEXW()
            mi.cbSize = ctypes.sizeof(display.MONITORINFOEXW)
            if _u32.GetMonitorInfoW(mon, ctypes.byref(mi)):
                r = mi.rcMonitor
                return (int(r.left), int(r.top), int(r.right), int(r.bottom))
        return (0, 0, 1920, 1080)

    def _collect_hw_snapshot(self):
        g_snap = self.w.guard.live_snapshot() if getattr(self.w, "guard", None) else {}
        out = {
            "gpu_clock": g_snap.get("gpu_clock"),
            "gpu_volt": g_snap.get("gpu_volt"),
            "gpu_power": g_snap.get("gpu_power"),
            "gpu_temp": g_snap.get("gpu_temp"),
            "gpu_hotspot": g_snap.get("gpu_hotspot"),
            "gpu_mem_temp": g_snap.get("gpu_mem_temp"),
            "gpu_load": g_snap.get("gpu_load"),
            "gpu_vram": g_snap.get("gpu_vram"),
            "gpu_fan": g_snap.get("gpu_fan"),
            "gpu_pwr_cap": g_snap.get("gpu_pwr_cap"),
            "gpu_pwr_lim": g_snap.get("gpu_pwr_lim"),
            "cpu_temp": g_snap.get("cpu_temp"),
            "cpu_power": g_snap.get("cpu_power"),
            "cpu_usage": g_snap.get("cpu_usage"),
            "ram_used": g_snap.get("ram_used"),
            "pins": g_snap.get("pins") or [],
            "pin_max": g_snap.get("pin_max"),
            "pin_bal": g_snap.get("pin_bal"),
            "conn_temp": g_snap.get("conn_temp"),
        }
        prof = self.w.status.get("profile")
        if prof:
            pl = str(prof).strip()
            out["profile_short"] = ("P" + pl.split()[-1]) if pl.lower().startswith("profile ") else pl[:10]
        try:            # the most the card has drawn this run scales its meter when HWiNFO shows no power limit
            gp = float(out.get("gpu_power")) if out.get("gpu_power") is not None else None
        except (TypeError, ValueError):
            gp = None
        if gp is not None and gp < 2000:
            self._gpu_w_peak = max(getattr(self, "_gpu_w_peak", 0.0), gp)
        if getattr(self, "_gpu_w_peak", 0.0) >= 50:
            out["gpu_pwr_seen"] = round(self._gpu_w_peak * 1.1)
        if out.get("gpu_power") is not None:
            try:
                est = power.estimate({"gpu_w": out["gpu_power"], "cpu_w": out.get("cpu_power")}, power.settings())
                if est:
                    out["wall_w"] = est["wall_w"]
                    out["pence_ph"] = est["pence_per_hour"]
            except Exception:
                pass
        return out

    def _collect_data(self):
        s = self.w.session
        st = self.w.status
        hw = self._collect_hw_snapshot()

        # In Desktop Preview mode (no active game), blend real HWiNFO hardware readings with clean sample game stats
        if s is None and self.w.cfg.get("overlay_always_show", False):
            data = preview_sample_data(hw, self.w.cfg)
            data["compare_pending"] = bool(st.get("compare_pending"))
            al = st.get("alert")
            if isinstance(al, dict) and time.time() - float(al.get("ts") or 0) < 25:
                data["alert"] = al.get("msg") or f"{al.get('where')}: {al.get('value')} {al.get('unit')}"
            return data

        data = {
            "playing": s is not None,
            "preview": False,
            "game": s.game.name if s else "Desktop",
            "profile_short": hw.get("profile_short"),
            "cap_fps": None,
            "fps": None, "p1_fps": None, "pc_lat": None, "score": None, "hitches_pm": None,
            "ft_trace": [], "gpu_busy": None, "limiter": None, "fg_label": None,
            **hw,
            "hdr_peak": None, "hdr_avg": None, "hdr_target": None,
            "segment": None,
            "compare_pending": bool(st.get("compare_pending")),
            "alert": None,
        }
        tags = pc_tags(self.w.cfg)
        data.update(gpu_tag=tags["gpu"], gpu_bar=tags["gpu_bar"], cpu_tag=tags["cpu"])

        if s and s.meta.get("profile"):
            pl = str(s.meta["profile"]).strip()
            data["profile_short"] = ("P" + pl.split()[-1]) if pl.lower().startswith("profile ") else pl[:10]

        cap_st = fpscap.active_state()
        if cap_st.get("fps"):
            data["cap_fps"] = cap_st["fps"]
        elif s:
            with s.lock:
                fa = s.meta.get("fps_cap_auto") or {}
            if fa.get("ok") and fa.get("fps"):
                data["cap_fps"] = fa["fps"]

        if s:
            if s.monitor:
                ms = s.monitor.snapshot()
                data["fps"] = ms.get("fps_now")
                data["gpu_busy"] = ms.get("gpu_busy_now")
                data["ft_trace"] = ms.get("ft_trace") or []
                st_now = ms.get("stats") or {}
                data["p1_fps"] = st_now.get("p1_low_fps")
                data["score"] = st_now.get("score")
                data["hitches_pm"] = st_now.get("hitches_per_min")
                data["pc_lat"] = ms.get("pc_latency_avg") if ms.get("pc_latency_avg") is not None else ms.get("pc_latency_now")
                if st_now.get("frame_gen"):
                    k = getattr(s.monitor, "fg_k", 2) or 2
                    data["fg_label"] = f"FG {k}×"
                if data["cap_fps"] and data["fps"] and data["fps"] >= data["cap_fps"] * 0.96:
                    data["limiter"] = "CAP"
                elif data["gpu_busy"] is not None:
                    data["limiter"] = "GPU" if data["gpu_busy"] >= 85 else "CPU"
                sens = ms.get("sensors") or {}
                for k in ("gpu_clock", "gpu_power", "gpu_temp", "gpu_mem_temp", "cpu_temp", "gpu_load", "cpu_usage", "pin_max"):
                    if data.get(k) is None and sens.get(k) is not None:
                        data[k] = sens[k]
            seg = s.open_segment()
            if seg:
                data["segment"] = {"name": seg["name"], "elapsed": max(0.0, time.time() - seg["start"])}
            if getattr(s, "hdr", None) and getattr(s.hdr, "latest", None):
                hl = s.hdr.latest
                if time.time() - (hl.get("ts") or 0) < 20 and hl.get("hdr"):
                    data["hdr_peak"] = hl.get("p999") or hl.get("peak")
                    data["hdr_avg"] = hl.get("avg")
                    disp = s.meta.get("display") or {}
                    try:            # Settings' target for this display, else what Windows reports for it
                        from . import hdr as _hdr
                        data["hdr_target"] = _hdr.resolve_target(disp, self.w.cfg, hl.get("win_max"))[0]
                    except Exception:
                        data["hdr_target"] = 1000

        al = st.get("alert")
        if isinstance(al, dict) and time.time() - float(al.get("ts") or 0) < 25:
            data["alert"] = al.get("msg") or f"{al.get('where')}: {al.get('value')} {al.get('unit')}"
        return data

    def _create_window(self):
        def wndproc(hwnd, msg, wparam, lparam):
            return _u32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._wndproc_ref = WNDPROC(wndproc)
        hinst = _k32.GetModuleHandleW(None)
        cls_name = f"GameLoggerHUD_{os.getpid()}"
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = hinst
        wc.lpszClassName = cls_name
        _u32.RegisterClassExW(ctypes.byref(wc))

        ex = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
        self.hwnd = _u32.CreateWindowExW(ex, cls_name, "GameLogger HUD", WS_POPUP, 0, 0, 10, 10, None, None, hinst, None)
        return bool(self.hwnd)

    def _push_image(self, img: Image.Image, x: int, y: int, raise_topmost: bool = False):
        w, h = img.size
        arr = np.array(img, dtype=np.uint8)
        a = arr[:, :, 3:4].astype(np.uint16)
        pre_rgb = ((arr[:, :, :3].astype(np.uint16) * a + 127) // 255).astype(np.uint8)
        bgra = np.empty((h, w, 4), dtype=np.uint8)
        bgra[:, :, 0] = pre_rgb[:, :, 2]
        bgra[:, :, 1] = pre_rgb[:, :, 1]
        bgra[:, :, 2] = pre_rgb[:, :, 0]
        bgra[:, :, 3] = arr[:, :, 3]

        hdc_scr = _u32.GetDC(None)
        hdc_mem = _g32.CreateCompatibleDC(hdc_scr)
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = w
        bmi.bmiHeader.biHeight = -h
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = BI_RGB
        bits = ctypes.c_void_p()
        hbmp = _g32.CreateDIBSection(hdc_mem, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(bits), None, 0)
        if not hbmp or not bits.value:
            _g32.DeleteDC(hdc_mem)
            _u32.ReleaseDC(None, hdc_scr)
            return
        old = _g32.SelectObject(hdc_mem, hbmp)
        try:
            ctypes.memmove(bits.value, bgra.ctypes.data, bgra.nbytes)
            pt_dst = POINT(x, y)
            sz = SIZE(w, h)
            pt_src = POINT(0, 0)
            blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
            _u32.UpdateLayeredWindow(
                self.hwnd, hdc_scr, ctypes.byref(pt_dst), ctypes.byref(sz),
                hdc_mem, ctypes.byref(pt_src), 0, ctypes.byref(blend), ULW_ALPHA,
            )
            if raise_topmost:
                _u32.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW)
        finally:
            _g32.SelectObject(hdc_mem, old)
            _g32.DeleteObject(hbmp)
            _g32.DeleteDC(hdc_mem)
            _u32.ReleaseDC(None, hdc_scr)

    def run(self):
        if not winapi.IS_WINDOWS:
            return
        try:
            _u32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
            # Keep overlay thread below-normal so it never preempts game threads
            _k32.SetThreadPriority(_k32.GetCurrentThread(), -1)
        except Exception:
            pass
        if not self._create_window():
            log.warning("overlay window creation failed")
            return
        msg = wintypes.MSG()
        last_topmost = 0.0
        try:
            while not self.stop_event.is_set():
                while _u32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
                    _u32.TranslateMessage(ctypes.byref(msg))
                    _u32.DispatchMessageW(ctypes.byref(msg))
                self._force_redraw.clear()
                show = False
                try:
                    show = self._should_show()
                except Exception:
                    log.debug("overlay visibility check failed", exc_info=True)
                if not show:
                    if self.visible:
                        _u32.ShowWindow(self.hwnd, SW_HIDE)
                        self.visible = False
                    self._force_redraw.wait(0.6)
                    continue
                try:
                    ml, mt, mr, mb = self._target_monitor_rect()
                    mw, mh = max(640, mr - ml), max(480, mb - mt)
                    # Automatically choose your saved TV size vs Monitor size based on the active screen!
                    # Only use the TV size on a display identified as a TV (never assume a 4K desk monitor is one)
                    is_tv = False
                    s_cur = self.w.session
                    if s_cur and s_cur.meta.get("display"):
                        is_tv = fpscap._is_tv_display(s_cur.meta["display"], self.w.cfg)
                    sc_tv = float(self.w.cfg.get("overlay_scale_tv", 2.0) or 2.0)
                    sc_mon = float(self.w.cfg.get("overlay_scale_monitor", 1.0) or 1.0)
                    if not is_tv and mh >= 2000 and sc_mon <= 1.05:
                        sc = sc_mon * 1.25          # gently keep a 4K desk monitor readable without blowing up to TV size
                    else:
                        sc = sc_tv if is_tv else sc_mon
                    sc = max(0.75, min(3.5, sc))
                    data = self._collect_data()
                    img = render_hud(data, self.w.cfg, scale=sc)
                    # Safety clamp: never exceed 94% of the active monitor width or height
                    max_w, max_h = int(mw * 0.94), int(mh * 0.92)
                    if img.width > max_w or img.height > max_h:
                        k = min(max_w / max(1, img.width), max_h / max(1, img.height))
                        img = img.resize((max(1, int(img.width * k)), max(1, int(img.height * k))), Image.Resampling.LANCZOS)
                    iw, ih = img.size
                    # Offset out the transparent drop-shadow apron (8 * sc px) so flush corners hug the exact screen edge!
                    sh_out = int(round(8 * sc))
                    margin = int(round(12 * min(sc, 2.0)))
                    pos = str(self.w.cfg.get("overlay_position") or "top-left").lower()
                    if pos == "top-left":
                        # 100% pixel-flush into the exact top-left corner (zero gap!)
                        x, y = ml - sh_out, mt - sh_out
                    elif pos == "top-center":
                        x, y = ml + (mw - iw) // 2, mt - sh_out
                    elif pos == "bottom-left":
                        x, y = ml - sh_out + 4, mb - ih + sh_out - 4
                    elif pos == "bottom-right":
                        x, y = mr - iw + sh_out - 4, mb - ih + sh_out - 4
                    else:
                        x, y = mr - iw + sh_out - margin, mt - sh_out + margin
                    now_m = time.monotonic()
                    need_top = (not self.visible) or (now_m - last_topmost >= 8.0)
                    self._push_image(img, x, y, raise_topmost=need_top)
                    if need_top:
                        last_topmost = now_m
                    self.visible = True
                except Exception:
                    log.exception("overlay render tick failed")
                self._force_redraw.wait(0.50)
        finally:
            if self.hwnd:
                try:
                    _u32.DestroyWindow(self.hwnd)
                except Exception:
                    pass
                self.hwnd = None
