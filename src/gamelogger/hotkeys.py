"""System-wide hotkey (RegisterHotKey) used to mark benchmark runs while playing, plus confirmation beeps."""
import logging
import threading

from . import winapi

log = logging.getLogger("gamelogger.hotkeys")

MOD = {0x12: 0x0001, 0x11: 0x0002, 0x10: 0x0004, 0x5B: 0x0008}   # ALT, CTRL, SHIFT, WIN -> MOD_*
MOD_NOREPEAT = 0x4000
WM_HOTKEY, WM_QUIT = 0x0312, 0x0012


class HotkeyListener(threading.Thread):
    def __init__(self, combo, callback):
        super().__init__(name="hotkey", daemon=True)
        self.combo, self.callback = combo, callback
        self.thread_id = None
        self.ok = None
        self.error = None
        self.ready = threading.Event()

    def run(self):
        if not winapi.IS_WINDOWS:
            self.ok, self.error = False, "not Windows"
            self.ready.set()
            return
        import ctypes
        from ctypes import wintypes
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        self.thread_id = kernel32.GetCurrentThreadId()
        try:
            mods, vk = winapi.parse_hotkey(self.combo)
        except ValueError as e:
            self.ok, self.error = False, str(e)
            self.ready.set()
            return
        flags = MOD_NOREPEAT
        for m in mods:
            flags |= MOD.get(m, 0)
        if not user32.RegisterHotKey(None, 1, flags, vk):
            self.ok, self.error = False, f"{self.combo} is already used by another program"
            log.warning("benchmark hotkey %s could not be registered", self.combo)
            self.ready.set()
            return
        self.ok = True
        self.ready.set()
        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY:
                    try:
                        self.callback()
                    except Exception:
                        log.exception("hotkey callback failed")
        finally:
            user32.UnregisterHotKey(None, 1)

    def stop(self):
        if self.thread_id and winapi.IS_WINDOWS:
            import ctypes
            ctypes.windll.user32.PostThreadMessageW(self.thread_id, WM_QUIT, 0, 0)
            # wait for it to let go of the key: a listener started straight after (a settings change) can't
            # register the same combination until then, and would report it as taken by another program
            if self.is_alive() and threading.current_thread() is not self:
                self.join(1.5)


def beep(kind):
    """Short tones you can hear in-game: rising = started, falling pair = stopped, low = nothing to do."""
    if not winapi.IS_WINDOWS:
        return
    import winsound

    def play():
        try:
            if kind == "start":
                winsound.Beep(880, 90)
                winsound.Beep(1320, 120)
            elif kind == "stop":
                winsound.Beep(1320, 90)
                winsound.Beep(880, 90)
                winsound.Beep(660, 120)
            elif kind == "shot":
                winsound.Beep(1480, 45)
                winsound.Beep(1975, 65)
            elif kind == "compare_a":
                winsound.Beep(1046, 55)
                winsound.Beep(1568, 85)
            elif kind == "compare_b":
                winsound.Beep(1046, 45)
                winsound.Beep(1318, 45)
                winsound.Beep(2093, 95)
            else:
                winsound.Beep(300, 180)
        except Exception:
            pass
    threading.Thread(target=play, daemon=True).start()
