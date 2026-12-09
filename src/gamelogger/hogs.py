"""Which other programs used CPU while you played.

Two snapshots of every process's total CPU time, one when the session starts and one when it ends; the difference is
what each program used during the game. Nothing is polled while you play."""
import logging
import os

log = logging.getLogger("gamelogger.hogs")

# programs worth a word of explanation when they show up
KNOWN = {
    "fossilize_replay.exe": "Steam pre-compiling shaders for your games in the background",
    "msmpeng.exe": "Windows Defender scanning", "mpdefendercoreservice.exe": "Windows Defender",
    "tiworker.exe": "Windows Update installing something", "trustedinstaller.exe": "Windows Update",
    "msiexec.exe": "an installer running", "searchindexer.exe": "Windows Search indexing files",
    "searchprotocolhost.exe": "Windows Search indexing files", "compattelrunner.exe": "Windows telemetry",
    "onedrive.exe": "OneDrive syncing", "dropbox.exe": "Dropbox syncing", "googledrivefs.exe": "Google Drive syncing",
    "chrome.exe": "Chrome", "msedge.exe": "Edge", "firefox.exe": "Firefox", "opera.exe": "Opera", "brave.exe": "Brave",
    "msedgewebview2.exe": "web content inside another app (WebView2)",
    "discord.exe": "Discord", "steamwebhelper.exe": "Steam's built-in browser (store, overlay, friends)",
    "steam.exe": "Steam", "epicgameslauncher.exe": "Epic Games Launcher", "galaxyclient.exe": "GOG Galaxy",
    "wallpaper64.exe": "Wallpaper Engine", "wallpaper32.exe": "Wallpaper Engine",
    "obs64.exe": "OBS", "nvcontainer.exe": "NVIDIA app / overlay", "nvidia overlay.exe": "NVIDIA overlay",
    "nvidia app.exe": "NVIDIA app", "icue.exe": "Corsair iCUE", "armourycrate.service.exe": "ASUS Armoury Crate",
    "armourycrate.usersessionhelper.exe": "ASUS Armoury Crate", "lightingservice.exe": "ASUS Aura lighting",
    "signalrgb.exe": "SignalRGB", "openrgb.exe": "OpenRGB", "lghub.exe": "Logitech G Hub",
    "lghub_agent.exe": "Logitech G Hub", "razer synapse service.exe": "Razer Synapse",
    "msiafterburner.exe": "MSI Afterburner", "rtss.exe": "RivaTuner (RTSS)", "simhub.exe": "SimHub",
    "hwinfo64.exe": "HWiNFO (GameLogger's sensor logging)", "spotify.exe": "Spotify",
    "memory compression": "Windows compressing RAM (memory is getting full)",
}
OURS = ("hwinfo64.exe", "presentmon")
SKIP = {"system idle process", "idle", "", "registry"}


def snapshot():
    """{pid: (name, cpu seconds so far, create_time)} for every process we can read."""
    import psutil
    out = {}
    for p in psutil.process_iter(["name", "cpu_times", "create_time"]):
        try:
            ct = p.info.get("cpu_times")
            if ct is None:
                continue
            out[p.pid] = ((p.info.get("name") or "").lower(), float(ct.user + ct.system), p.info.get("create_time") or 0)
        except Exception:
            continue
    return out


def compare(before, after, start_ts, end_ts, game_pids=(), cpu_count=None):
    """CPU each program used between the snapshots, as % of the whole CPU (all threads). -> [{name, pct, cpu_s, ...}]"""
    dur = max(1.0, end_ts - start_ts)
    n = cpu_count or os.cpu_count() or 1
    game = set(game_pids or ())
    me = os.getpid()
    used = {}
    for pid, (name, cpu, ct) in (after or {}).items():
        if pid in game or name in SKIP:
            continue
        b = (before or {}).get(pid)
        if b and abs(b[2] - ct) < 1:                  # same process at both ends
            d = cpu - b[1]
        elif ct >= start_ts - 1:                      # started during the session
            d = cpu
        else:
            continue
        if d <= 0:
            continue
        key = "gamelogger" if (pid == me or name.startswith("python")) else name
        used[key] = used.get(key, 0.0) + d
    rows = []
    for name, cpu_s in sorted(used.items(), key=lambda kv: -kv[1]):
        pct = cpu_s / (dur * n) * 100
        if pct < 0.2 and len(rows) >= 3:
            break
        what = "GameLogger itself" if name == "gamelogger" else KNOWN.get(name) or next(
            (v for k, v in KNOWN.items() if name.startswith(k.split(".")[0] + " ")), None)
        rows.append({"name": "GameLogger" if name == "gamelogger" else name, "pct": round(pct, 2),
                     "cpu_s": round(cpu_s, 1), "what": what, "ours": name == "gamelogger" or name.startswith(OURS)})
        if len(rows) >= 10:
            break
    return rows
