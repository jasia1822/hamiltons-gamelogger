"""RTSS live framerate cap & FPS reader via RTSSHooks64.dll and RTSSSharedMemoryV2."""
from __future__ import annotations

import ctypes
import json
import mmap
import os
import struct
import subprocess
import sys
import threading
from pathlib import Path

DIR = Path(__file__).resolve().parent
SAVED_FILE = DIR / "rtss_saved.json"

_DLL_CANDIDATES = (
    Path(r"C:\Program Files (x86)\RivaTuner Statistics Server\RTSSHooks64.dll"),
    Path(r"C:\Program Files\RivaTuner Statistics Server\RTSSHooks64.dll"),
)

# C++ 'RTSS' multi-char literal is 0x52545353; accept either endian representation.
_RTSS_SIGS = (0x52545353, 0x53535452)

_lock = threading.Lock()
_dll_cache: ctypes.WinDLL | None = None


def _dll_path() -> Path | None:
    try:                                    # RTSS installed somewhere other than the usual folders
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if root not in sys.path:
            sys.path.append(root)
        from gamelogger import apps
        d = apps.rtss_dir()
        if d and (Path(d) / "RTSSHooks64.dll").is_file():
            return Path(d) / "RTSSHooks64.dll"
    except Exception:
        pass
    for p in _DLL_CANDIDATES:
        if p.is_file():
            return p
    return None


def _load_dll() -> ctypes.WinDLL | None:
    global _dll_cache
    if _dll_cache is not None:
        return _dll_cache
    p = _dll_path()
    if p is None:
        return None
    dll = ctypes.WinDLL(str(p))
    dll.LoadProfile.argtypes = [ctypes.c_char_p]
    dll.LoadProfile.restype = ctypes.c_int
    dll.SaveProfile.argtypes = [ctypes.c_char_p]
    dll.SaveProfile.restype = ctypes.c_int
    dll.GetProfileProperty.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.c_uint32]
    dll.GetProfileProperty.restype = ctypes.c_int
    dll.SetProfileProperty.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.c_uint32]
    dll.SetProfileProperty.restype = ctypes.c_int
    dll.UpdateProfiles.argtypes = []
    dll.UpdateProfiles.restype = ctypes.c_int
    _dll_cache = dll
    return dll


def _read_shm_header() -> tuple[int, int, int, int, int, int, int] | None:
    try:
        mm = mmap.mmap(-1, 64, "RTSSSharedMemoryV2", access=mmap.ACCESS_READ)
    except OSError:
        return None
    try:
        hdr = struct.unpack_from("<7I", mm, 0)
    finally:
        mm.close()
    if hdr[0] not in _RTSS_SIGS:
        return None
    return hdr


def running() -> bool:
    """Return True when RTSS is running (shared memory active or RTSS.exe present)."""
    if _read_shm_header() is not None:
        return True
    try:
        r = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq RTSS.exe", "/NH"],
            capture_output=True, text=True, timeout=3,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return "RTSS.exe" in (r.stdout or "")
    except Exception:
        return False


def available() -> bool:
    """Return True when RTSSHooks64.dll exists and RTSS is running."""
    return _dll_path() is not None and running()


def get_limit() -> int | None:
    """Read the current RTSS Global FramerateLimit (0 = unlimited)."""
    with _lock:
        dll = _load_dll()
        if dll is None:
            return None
        dll.LoadProfile(b"")
        val = ctypes.c_uint32(0)
        ok = dll.GetProfileProperty(b"FramerateLimit", ctypes.byref(val), 4)
        return int(val.value) if ok else None


def _save_backup_if_needed(prev_limit: int) -> None:
    if SAVED_FILE.is_file():
        return
    tmp = SAVED_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"limit": int(prev_limit)}), encoding="utf-8")
    os.replace(tmp, SAVED_FILE)


def set_limit(fps: int) -> int:
    """Set the RTSS Global FramerateLimit live (0 = unlimited), backing up original once."""
    target = max(0, min(1000, int(round(fps))))
    with _lock:
        dll = _load_dll()
        if dll is None:
            raise RuntimeError("RTSSHooks64.dll not found")
        if not SAVED_FILE.is_file():
            dll.LoadProfile(b"")
            cur = ctypes.c_uint32(0)
            ok = dll.GetProfileProperty(b"FramerateLimit", ctypes.byref(cur), 4)
            _save_backup_if_needed(int(cur.value) if ok else 0)
        dll.LoadProfile(b"")
        val = ctypes.c_uint32(target)
        ok = dll.SetProfileProperty(b"FramerateLimit", ctypes.byref(val), 4)
        if not ok:
            raise RuntimeError("RTSS SetProfileProperty(FramerateLimit) failed")
        dll.SaveProfile(b"")
        dll.UpdateProfiles()
    return target


def restore() -> bool:
    """Restore Global FramerateLimit from rtss_saved.json if present."""
    if not SAVED_FILE.is_file():
        return False
    try:
        data = json.loads(SAVED_FILE.read_text(encoding="utf-8"))
        prev = int(data.get("limit", 0))
    except Exception:
        prev = 0
    with _lock:
        dll = _load_dll()
        if dll is None:
            return False
        dll.LoadProfile(b"")
        val = ctypes.c_uint32(max(0, min(1000, prev)))
        ok = dll.SetProfileProperty(b"FramerateLimit", ctypes.byref(val), 4)
        if ok:
            dll.SaveProfile(b"")
            dll.UpdateProfiles()
    try:
        SAVED_FILE.unlink()
    except OSError:
        pass
    return True


def current_fps(pids: set[int] | list[int] | tuple[int, ...] | None = None) -> float | None:
    """Read live FPS from RTSSSharedMemoryV2 for the matching PID (or foreground app)."""
    hdr = _read_shm_header()
    if hdr is None:
        return None
    _sig, ver, app_entry_size, app_arr_off, app_arr_size, _osd_es, _osd_ao = hdr
    if app_entry_size < 284 or app_arr_size == 0:
        return None
    need = app_arr_off + app_arr_size * app_entry_size
    try:
        mm = mmap.mmap(-1, need, "RTSSSharedMemoryV2", access=mmap.ACCESS_READ)
    except OSError:
        return None
    pid_filter = {int(p) for p in pids} if pids else None
    fg_pid = 0
    try:
        # In RTSSSharedMemory v2.x, dwLastForegroundAppProcessID sits near the end of header if offset >= 436.
        if app_arr_off >= 436:
            # Scan standard slots; ignore dwLastForegroundAppProcessID offset guesswork if not needed,
            # pick active entry matching pid_filter (or highest recent dwTime1 with frames > 0).
            fg_pid = 0
        best: tuple[int, float] | None = None
        for i in range(app_arr_size):
            base = app_arr_off + i * app_entry_size
            (pid,) = struct.unpack_from("<I", mm, base)
            if pid == 0:
                continue
            if pid_filter is not None and pid not in pid_filter:
                continue
            _flags, t0, t1, frames, frametime = struct.unpack_from("<5I", mm, base + 264)
            fps: float | None = None
            if frametime > 0:
                fps = 1_000_000.0 / frametime
            elif t1 > t0 and frames > 0:
                fps = 1000.0 * frames / (t1 - t0)
            if fps is not None and 0.1 < fps < 5000.0:
                score = (1 << 32 if pid == fg_pid else 0) + int(t1)
                if best is None or score > best[0]:
                    best = (score, fps)
        return round(best[1], 1) if best is not None else None
    finally:
        mm.close()


def _main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "status"
    if cmd == "status":
        hdr = _read_shm_header()
        out = {
            "available": available(),
            "running": running(),
            "limit": get_limit(),
            "fps": current_fps(),
            "saved_backup": SAVED_FILE.is_file(),
            "shm_sig": hex(hdr[0]) if hdr else None,
            "shm_ver": hex(hdr[1]) if hdr else None,
        }
        print(json.dumps(out, indent=2))
        return 0
    if cmd == "restore":
        ok = restore()
        print(json.dumps({"restored": ok, "limit": get_limit()}))
        return 0
    print(f"Usage: {Path(argv[0]).name} [status|restore]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv))
