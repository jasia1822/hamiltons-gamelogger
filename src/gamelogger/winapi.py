"""Small Windows helpers via ctypes (no pywin32 needed). Everything degrades gracefully off Windows."""
import os
import subprocess
import sys
import time

IS_WINDOWS = sys.platform == "win32"
CREATE_NO_WINDOW = 0x08000000 if IS_WINDOWS else 0

if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    INPUT_KEYBOARD = 1
    KEYEVENTF_KEYUP = 0x0002
    KEYEVENTF_EXTENDEDKEY = 0x0001
    ULONG_PTR = ctypes.c_size_t

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = (("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR))

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = (("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR))

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = (("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD))

    class _INPUTUNION(ctypes.Union):
        _fields_ = (("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT))

    class INPUT(ctypes.Structure):
        _fields_ = (("type", wintypes.DWORD), ("u", _INPUTUNION))

    user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
    user32.SendInput.restype = wintypes.UINT
    user32.MapVirtualKeyW.argtypes = (wintypes.UINT, wintypes.UINT)
    user32.MapVirtualKeyW.restype = wintypes.UINT

    EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = (EnumWindowsProc, wintypes.LPARAM)
    user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    user32.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
    user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.IsWindowVisible.argtypes = (wintypes.HWND,)
    user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
    user32.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    user32.GetClassNameW.restype = ctypes.c_int
    user32.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
    user32.GetWindowLongW.restype = wintypes.LONG
    user32.IsZoomed.argtypes = (wintypes.HWND,)
    user32.IsZoomed.restype = wintypes.BOOL


VK = {
    "CTRL": 0x11, "CONTROL": 0x11, "ALT": 0x12, "SHIFT": 0x10, "WIN": 0x5B,
    "HOME": 0x24, "END": 0x23, "INSERT": 0x2D, "INS": 0x2D, "DELETE": 0x2E, "DEL": 0x2E,
    "PAUSE": 0x13, "PAUSEBREAK": 0x13, "BREAK": 0x13, "SCROLLLOCK": 0x91, "NUMLOCK": 0x90, "PAGEUP": 0x21, "PAGEDOWN": 0x22,
    "PRINTSCREEN": 0x2C, "PRTSC": 0x2C, "SNAPSHOT": 0x2C,
}
for _i in range(1, 25):
    VK[f"F{_i}"] = 0x6F + _i
for _i in range(10):
    VK[f"NUMPAD{_i}"] = 0x60 + _i
    VK[str(_i)] = 0x30 + _i
for _c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
    VK[_c] = ord(_c)

MODIFIERS = {0x11, 0x12, 0x10, 0x5B}


SAFE_SOLO_KEYS = {"PAUSE", "PAUSEBREAK", "BREAK", "SCROLLLOCK", "NUMLOCK", "END", "PRINTSCREEN", "PRTSC", "SNAPSHOT"} | {f"F{i}" for i in range(13, 25)}
F_KEYS = {f"F{i}" for i in range(1, 25)}


def check_hotkey(combo: str):
    """Raise ValueError unless the combo is safe as a global hotkey (it must not swallow normal typing)."""
    mods, _ = parse_hotkey(combo)
    main = [p for p in combo.replace(" ", "").upper().split("+") if VK.get(p) not in MODIFIERS][0]
    if main in SAFE_SOLO_KEYS:
        return combo
    if main in F_KEYS and len(set(mods)) >= 1:
        return combo
    if len(set(mods)) < 2:
        raise ValueError(f"{combo} would stop that key combination working in every other program. "
                         "Use at least two of Ctrl, Alt and Shift with it (or Alt/Ctrl + an F-key), for example CTRL+ALT+SHIFT+S.")
    return combo


def parse_hotkey(combo: str):
    keys = []
    for part in combo.replace(" ", "").upper().split("+"):
        if part not in VK:
            raise ValueError(f"Unknown key '{part}' in hotkey '{combo}'")
        keys.append(VK[part])
    mods = [k for k in keys if k in MODIFIERS]
    main = [k for k in keys if k not in MODIFIERS]
    if len(main) != 1:
        raise ValueError(f"Hotkey '{combo}' needs exactly one non-modifier key")
    return mods, main[0]


EXTENDED_VKS = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B, 0x5C, 0x6F, 0x90}


def _key(vk, up=False):
    inp = INPUT()
    inp.type = INPUT_KEYBOARD
    flags = (KEYEVENTF_KEYUP if up else 0) | (KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0)
    inp.u.ki = KEYBDINPUT(wVk=vk, wScan=user32.MapVirtualKeyW(vk, 0), dwFlags=flags, time=0, dwExtraInfo=0)
    return inp


def send_hotkey(combo: str):
    """Simulate a key combo system-wide (HWiNFO registers its logging hotkey globally)."""
    if not IS_WINDOWS:
        raise RuntimeError("send_hotkey only works on Windows")
    mods, main = parse_hotkey(combo)
    seq = [_key(m) for m in mods] + [_key(main)]
    for inp in seq:
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
        time.sleep(0.03)
    time.sleep(0.05)
    for inp in [_key(main, True)] + [_key(m, True) for m in reversed(mods)]:
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
        time.sleep(0.03)


def window_titles_for_pid(pid: int):
    if not IS_WINDOWS:
        return []
    titles = []

    def cb(hwnd, _):
        p = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value == pid:
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                titles.append(buf.value)
        return True

    user32.EnumWindows(EnumWindowsProc(cb), 0)
    return titles


def minimise_windows(pid: int, title_contains: str = ""):
    """Minimise the visible top-level windows of a process (optionally only those whose title contains a word)."""
    if not IS_WINDOWS:
        return 0
    hits = []

    def cb(hwnd, _):
        p = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value == pid and user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            if title_contains.lower() in buf.value.lower():
                hits.append(hwnd)
        return True

    user32.EnumWindows(EnumWindowsProc(cb), 0)
    for h in hits:
        user32.ShowWindow(h, 6)       # SW_MINIMIZE
    return len(hits)


def browser_windows():
    """Return {hwnd: title} for visible top-level Chromium (Chrome/Edge) windows with a maximise button."""
    if not IS_WINDOWS:
        return {}
    GWL_STYLE = -16
    WS_CAPTION = 0x00C00000
    WS_MAXIMIZEBOX = 0x00010000
    found = {}
    cls_buf = ctypes.create_unicode_buffer(64)

    def cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        style = user32.GetWindowLongW(hwnd, GWL_STYLE)
        if (style & (WS_CAPTION | WS_MAXIMIZEBOX)) != (WS_CAPTION | WS_MAXIMIZEBOX):
            return True
        if user32.GetClassNameW(hwnd, cls_buf, 64) and cls_buf.value == "Chrome_WidgetWin_1":
            n = user32.GetWindowTextLengthW(hwnd)
            if n > 0:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                title = buf.value
            else:
                title = ""
            found[int(hwnd)] = title
        return True

    user32.EnumWindows(EnumWindowsProc(cb), 0)
    return found


def maximize_new_window(before, title_hints=("gamelogger", "127.0.0.1", "localhost"), timeout=8.0):
    """Wait for a newly opened Chrome/Edge app window (not in `before`) and maximise it."""
    if not IS_WINDOWS:
        return False
    SW_MAXIMIZE = 3
    deadline = time.time() + timeout
    hints = tuple(h.lower() for h in title_hints)
    while time.time() < deadline:
        for hwnd, title in browser_windows().items():
            if hwnd in before:
                continue
            tl = title.lower()
            if any(h in tl for h in hints):
                user32.ShowWindow(hwnd, SW_MAXIMIZE)
                time.sleep(0.25)
                if not user32.IsZoomed(hwnd):
                    user32.ShowWindow(hwnd, SW_MAXIMIZE)
                return True
        time.sleep(0.05)
    return False


def foreground_pid():
    if not IS_WINDOWS:
        return None
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    p = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
    return p.value


def is_admin() -> bool:
    if not IS_WINDOWS:
        return os.geteuid() == 0 if hasattr(os, "geteuid") else False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def shell_open(exe, cwd=None, show=7, args=None):
    """Start a program the way Explorer does (ShellExecute), not with CreateProcess. ShellExecute honours an app's
    manifest and its compatibility settings - such as "Run this program as an administrator" ticked on HWiNFO64.exe,
    which makes CreateProcess fail with "The requested operation requires elevation" even from an elevated process.
    show 7 = minimised without taking focus. Returns (ok, error text)."""
    if not IS_WINDOWS:
        return False, "not Windows"
    try:
        sh = ctypes.WinDLL("shell32", use_last_error=True)
        sh.ShellExecuteW.argtypes = (wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_int)
        sh.ShellExecuteW.restype = ctypes.c_void_p
        r = sh.ShellExecuteW(None, "open", exe, args or None, cwd or None, show)
        code = int(r or 0)
        if code > 32:
            return True, ""
        return False, f"ShellExecute error {code} ({ctypes.FormatError(ctypes.get_last_error()) if ctypes.get_last_error() else 'no detail'})"
    except Exception as e:  # noqa: BLE001
        return False, str(e)


def is_elevated() -> bool:
    """True when this process holds an elevated (full administrator) token, which is what HWiNFO needs."""
    if not IS_WINDOWS:
        return is_admin()
    try:
        adv = ctypes.WinDLL("advapi32", use_last_error=True)
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        tok = wintypes.HANDLE()
        if not adv.OpenProcessToken(k32.GetCurrentProcess(), 0x0008, ctypes.byref(tok)):   # TOKEN_QUERY
            return is_admin()
        elev, size = wintypes.DWORD(), wintypes.DWORD()
        ok = adv.GetTokenInformation(tok, 20, ctypes.byref(elev), ctypes.sizeof(elev), ctypes.byref(size))   # TokenElevation
        k32.CloseHandle(tok)
        return bool(elev.value) if ok else is_admin()
    except Exception:
        return is_admin()


_mutex_handle = None


def single_instance(name="Local\\GameLoggerWatcher") -> bool:
    """True if we are the only running watcher."""
    global _mutex_handle
    if not IS_WINDOWS:
        return True
    kernel32.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    _mutex_handle = kernel32.CreateMutexW(None, False, name)
    return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS


def file_version(path):
    """Windows file version string (e.g. '310.4.0.0') or None. Read-only."""
    if not IS_WINDOWS:
        return None
    try:
        ver = ctypes.WinDLL("version")
        ver.GetFileVersionInfoSizeW.argtypes = (wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD))
        ver.GetFileVersionInfoW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p)
        ver.VerQueryValueW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p),
                                       ctypes.POINTER(wintypes.UINT))
        size = ver.GetFileVersionInfoSizeW(str(path), None)
        if not size:
            return None
        buf = ctypes.create_string_buffer(size)
        if not ver.GetFileVersionInfoW(str(path), 0, size, buf):
            return None
        ptr = ctypes.c_void_p()
        ln = wintypes.UINT()
        if not ver.VerQueryValueW(buf, "\\", ctypes.byref(ptr), ctypes.byref(ln)):
            return None

        class VS_FIXEDFILEINFO(ctypes.Structure):
            _fields_ = [(n, wintypes.DWORD) for n in (
                "dwSignature", "dwStrucVersion", "dwFileVersionMS", "dwFileVersionLS",
                "dwProductVersionMS", "dwProductVersionLS", "dwFileFlagsMask", "dwFileFlags",
                "dwFileOS", "dwFileType", "dwFileSubtype", "dwFileDateMS", "dwFileDateLS")]

        ffi = ctypes.cast(ptr, ctypes.POINTER(VS_FIXEDFILEINFO)).contents
        ms, ls = ffi.dwFileVersionMS, ffi.dwFileVersionLS
        return f"{ms >> 16}.{ms & 0xFFFF}.{ls >> 16}.{ls & 0xFFFF}"
    except Exception:
        return None


def run_quiet(args, timeout=20, encoding=None):
    """Run a command without a console window and return (returncode, stdout). Pass encoding="utf-8" for PowerShell
    commands that set [Console]::OutputEncoding to UTF-8, so names and paths with accents come through intact."""
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                           creationflags=CREATE_NO_WINDOW, errors="replace", encoding=encoding)
        return r.returncode, r.stdout
    except Exception as e:
        return -1, str(e)
