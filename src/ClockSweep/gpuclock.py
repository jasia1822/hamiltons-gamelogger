"""Live GPU clock ceiling helper via nvidia-smi -lgc / -rgc with crash recovery."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

DIR = Path(__file__).resolve().parent
SAVED_FILE = DIR / "lgc_saved.json"
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def lock_max(max_mhz: int) -> int:
    """Cap maximum GPU graphics clock at `max_mhz` MHz (0..max_mhz) live without restarting apps."""
    mhz = max(600, min(4000, int(round(max_mhz))))
    tmp = SAVED_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"max_mhz": mhz}), encoding="utf-8")
    os.replace(tmp, SAVED_FILE)
    r = subprocess.run(
        ["nvidia-smi", "-lgc", f"0,{mhz}"],
        capture_output=True, text=True, timeout=6, creationflags=NOWIN,
    )
    if r.returncode != 0:
        try:
            SAVED_FILE.unlink()
        except OSError:
            pass
        msg = (r.stderr or r.stdout or "nvidia-smi -lgc failed").strip()
        raise RuntimeError(msg)
    return mhz


def reset() -> bool:
    """Clear any GPU clock lock (-rgc) and remove lgc_saved.json."""
    r = subprocess.run(
        ["nvidia-smi", "-rgc"],
        capture_output=True, text=True, timeout=6, creationflags=NOWIN,
    )
    try:
        SAVED_FILE.unlink()
    except OSError:
        pass
    return r.returncode == 0


def restore_if_needed() -> bool:
    """Reset GPU clocks if lgc_saved.json indicates an active/crashed lock."""
    if not SAVED_FILE.is_file():
        return False
    return reset()
