"""Keyboard / mouse input and window helpers for driving games during stability tests.

Keys are sent with SendInput as hardware scan codes, which games that read raw input or DirectInput see like real
key presses. Mouse turns are relative moves (what a game's camera reads). Nothing is ever sent unless the game's own
window is the one in front, so a stray key can't land in another program.
"""
import ctypes
import ctypes.wintypes as wt
import fnmatch
import time

user32 = ctypes.windll.user32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_SCANCODE = 0x1, 0x2, 0x8
MOUSEEVENTF_MOVE, MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x1, 0x2, 0x4
MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP = 0x8, 0x10
WM_CLOSE = 0x0010


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                ("dwExtraInfo", ctypes.c_size_t)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                ("dwExtraInfo", ctypes.c_size_t)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]


class _WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = [("length", wt.UINT), ("flags", wt.UINT), ("showCmd", wt.UINT),
                ("ptMinPosition", wt.POINT), ("ptMaxPosition", wt.POINT), ("rcNormalPosition", wt.RECT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]


user32.SendInput.argtypes = (wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
user32.SendInput.restype = wt.UINT
user32.MapVirtualKeyW.argtypes = (wt.UINT, wt.UINT)
user32.MapVirtualKeyW.restype = wt.UINT
user32.GetForegroundWindow.restype = wt.HWND
user32.IsHungAppWindow.argtypes = (wt.HWND,)
user32.IsIconic.argtypes = (wt.HWND,)
user32.PostMessageW.argtypes = (wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
user32.WindowFromPoint.argtypes = [wt.POINT]
user32.WindowFromPoint.restype = wt.HWND
user32.GetAncestor.argtypes = [wt.HWND, ctypes.c_uint]
user32.GetAncestor.restype = wt.HWND
user32.GetWindowThreadProcessId.argtypes = (wt.HWND, ctypes.POINTER(wt.DWORD))
user32.AttachThreadInput.argtypes = (wt.DWORD, wt.DWORD, wt.BOOL)
kernel32 = ctypes.windll.kernel32
kernel32.SetThreadExecutionState.argtypes = (wt.DWORD,)
kernel32.GetCurrentThreadId.restype = wt.DWORD

EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x6F, 0xA3, 0xA5, 0x5B, 0x5C, 0x5D}

KEY_NAMES = {0x08: "Backspace", 0x09: "Tab", 0x0D: "Enter", 0x10: "Shift", 0x11: "Ctrl", 0x12: "Alt", 0x1B: "Esc",
             0x20: "Space", 0x21: "Page Up", 0x22: "Page Down", 0x23: "End", 0x24: "Home", 0x25: "Left", 0x26: "Up",
             0x27: "Right", 0x28: "Down", 0x2D: "Insert", 0x2E: "Delete", 0xA0: "Left Shift", 0xA1: "Right Shift",
             0xA2: "Left Ctrl", 0xA3: "Right Ctrl", 0xA4: "Left Alt", 0xA5: "Right Alt"}
for _i in range(10):
    KEY_NAMES[0x30 + _i] = str(_i)
for _i in range(26):
    KEY_NAMES[0x41 + _i] = chr(0x41 + _i)
for _i in range(1, 9):
    KEY_NAMES[0x6F + _i] = "F%d" % _i                    # F1-F8 (F9/F10 are used to tell the recorder you're done)
KEY_NAMES[0x7A], KEY_NAMES[0x7B] = "F11", "F12"

# Keys the teach recorder listens for (the generic Shift/Ctrl/Alt codes are left out: the left/right ones cover them)
RECORD_KEYS = sorted(k for k in KEY_NAMES if k not in (0x10, 0x11, 0x12, 0xA4, 0xA5))   # no Alt: Alt+Tab is you, not the game
VK_F9, VK_F10, VK_END, VK_CTRL, VK_ALT = 0x78, 0x79, 0x23, 0x11, 0x12
VK = {"W": 0x57, "A": 0x41, "S": 0x53, "D": 0x44}


def key_name(vk):
    return KEY_NAMES.get(vk, "key %d" % vk)


# ---------------------------------------------------------------- sending input
def _send(*inputs):
    arr = (INPUT * len(inputs))(*inputs)
    return user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))


def _key_input(vk, up):
    scan = user32.MapVirtualKeyW(vk, 0) & 0xFF
    flags = KEYEVENTF_SCANCODE | (KEYEVENTF_KEYUP if up else 0) | (KEYEVENTF_EXTENDEDKEY if vk in EXTENDED else 0)
    i = INPUT(type=INPUT_KEYBOARD)
    i.u.ki = KEYBDINPUT(wVk=0 if scan else vk, wScan=scan, dwFlags=flags if scan else (KEYEVENTF_KEYUP if up else 0),
                        time=0, dwExtraInfo=0)
    return i


def key_down(vk):
    _send(_key_input(vk, False))


def key_up(vk):
    _send(_key_input(vk, True))


def tap(vk, hold=0.08):
    key_down(vk)
    time.sleep(max(0.03, min(3.0, hold or 0.08)))
    key_up(vk)


def mouse_move(dx, dy):
    i = INPUT(type=INPUT_MOUSE)
    i.u.mi = MOUSEINPUT(dx=int(dx), dy=int(dy), mouseData=0, dwFlags=MOUSEEVENTF_MOVE, time=0, dwExtraInfo=0)
    _send(i)


def click(x, y, button="left", hold=0.08):
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.05)
    mouse_move(1, 0)                                # nudge Raw Input / UE5 cursors after SetCursorPos
    time.sleep(0.10)
    down, up = (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP) if button == "right" else (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP)
    a, b = INPUT(type=INPUT_MOUSE), INPUT(type=INPUT_MOUSE)
    a.u.mi = MOUSEINPUT(0, 0, 0, down, 0, 0)
    b.u.mi = MOUSEINPUT(0, 0, 0, up, 0, 0)
    _send(a)
    try:
        time.sleep(max(0.05, min(10.0, float(hold or 0.08))))
    finally:
        _send(b)


def pressed(vk):
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def stop_keys():
    """Ctrl + Alt + End on the PC's keyboard: take back control and stop the test."""
    return pressed(VK_CTRL) and pressed(VK_ALT) and pressed(VK_END)


def clear_key_states(vks):
    for k in vks:
        user32.GetAsyncKeyState(k)


# ---------------------------------------------------------------- processes and windows
def game_procs(names, since=0.0):
    """Processes whose exe name matches one of names (case-insensitive, wildcards allowed), started after since."""
    import psutil
    pats = [n.lower() for n in names or []]
    out = []
    if not pats:
        return out
    for p in psutil.process_iter(["pid", "name", "create_time"]):
        try:
            n = (p.info["name"] or "").lower()
            if any(fnmatch.fnmatch(n, x) for x in pats) and (p.info["create_time"] or 0) >= since:
                out.append(p)
        except Exception:
            continue
    return out


def window_pid(hwnd):
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def _class(hwnd):
    buf = ctypes.create_unicode_buffer(128)
    user32.GetClassNameW(hwnd, buf, 128)
    return buf.value


def _title(hwnd):
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def windows(pids, min_w=0, min_h=0):
    """Visible top-level windows of these processes: list of (area, hwnd, class, title)."""
    want = set(pids)
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd) and window_pid(hwnd) in want:
            ttl = _title(hwnd)
            if user32.IsIconic(hwnd):
                wp = _WINDOWPLACEMENT()
                wp.length = ctypes.sizeof(wp)
                if user32.GetWindowPlacement(hwnd, ctypes.byref(wp)):
                    w = wp.rcNormalPosition.right - wp.rcNormalPosition.left
                    h = wp.rcNormalPosition.bottom - wp.rcNormalPosition.top
                else:
                    w = h = 0
                if (w <= 0 or h <= 0) and ttl:
                    w, h = 640, 360
            else:
                r = wt.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(r))
                w, h = r.right - r.left, r.bottom - r.top
            if w >= min_w and h >= min_h:
                found.append((w * h, hwnd, _class(hwnd), ttl))
        return True

    user32.EnumWindows(cb, 0)
    return found


def main_window(pids):
    """The game's biggest visible window (at least 640x360, which skips splash screens and dialogs)."""
    ws = [w for w in windows(pids, 640, 360) if w[2] != "#32770"]
    return max(ws)[1] if ws else None


def dialogs(pids):
    """Message boxes / error dialogs a game has open (window class #32770)."""
    return [w[3] or "(no title)" for w in windows(pids) if w[2] == "#32770"]


def rect(hwnd):
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def is_hung(hwnd):
    try:
        return bool(user32.IsHungAppWindow(hwnd))
    except Exception:
        return False


def foreground_pid():
    h = user32.GetForegroundWindow()
    return window_pid(h) if h else None


def is_front(pids):
    return foreground_pid() in set(pids)


def keep_awake(on=True):
    """Stop Windows from turning the monitor off or sleeping during unattended tests."""
    try:
        kernel32.SetThreadExecutionState(0x80000003 if on else 0x80000000)
    except Exception:
        pass


def is_iconic(hwnd):
    return bool(hwnd and user32.IsIconic(hwnd))


def focus(hwnd):
    """Bring the game to the front without un-maximising borderless windows."""
    iconic = bool(user32.IsIconic(hwnd))
    if user32.GetForegroundWindow() == hwnd and not iconic:
        return True
    if iconic:
        user32.ShowWindow(hwnd, 9)                 # SW_RESTORE only if minimised
        time.sleep(0.15)
    else:
        user32.ShowWindow(hwnd, 5)                 # SW_SHOW preserves borderless fullscreen
    fg = user32.GetForegroundWindow()
    fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    tgt_tid = user32.GetWindowThreadProcessId(hwnd, None)
    me_tid = kernel32.GetCurrentThreadId()
    att_fg = bool(fg_tid and fg_tid != me_tid and user32.AttachThreadInput(me_tid, fg_tid, True))
    att_tgt = bool(tgt_tid and tgt_tid not in (me_tid, fg_tid) and user32.AttachThreadInput(me_tid, tgt_tid, True))
    try:
        try:
            user32.AllowSetForegroundWindow(0xFFFFFFFF)
        except Exception:
            pass
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if att_tgt:
            user32.AttachThreadInput(me_tid, tgt_tid, False)
        if att_fg:
            user32.AttachThreadInput(me_tid, fg_tid, False)
    if user32.GetForegroundWindow() != hwnd or user32.IsIconic(hwnd):
        if user32.IsIconic(hwnd):
            user32.ShowWindowAsync(hwnd, 9)
        user32.keybd_event(0x12, 0, 0, 0)
        user32.keybd_event(0x12, 0, 2, 0)
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    time.sleep(0.45)
    return user32.GetForegroundWindow() == hwnd and not user32.IsIconic(hwnd)


def window_under_cursor_pid():
    pt = wt.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    h = user32.WindowFromPoint(pt)
    if not h:
        return None, pt
    root = user32.GetAncestor(h, 2) or h
    return window_pid(root), pt


def cursor():
    pt = wt.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def post_close(hwnd):
    try:
        user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        return True
    except Exception:
        return False


def screen_size():
    """The primary screen's size in pixels (1024x768 when Windows has no monitor switched on)."""
    try:
        return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    except Exception:
        return 0, 0
