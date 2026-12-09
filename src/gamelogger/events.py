"""Look in the Windows event logs for crashes, hangs, GPU driver resets and WHEA hardware errors during a session."""
import json
import logging
import re
from datetime import datetime

from . import winapi

log = logging.getLogger("gamelogger.events")

# The event text (Message) is in Windows' display language, so what decides things here is the event ID, the provider
# and the event's own data fields: for Application Error 1000 field 0 is the program and field 3 the faulting module,
# for Application Hang 1002 field 0 is the program. These are the same on every language of Windows.
PS = r"""
[Console]::OutputEncoding=(New-Object Text.UTF8Encoding $false)
$s=[datetime]::Parse('{start}'); $e=[datetime]::Parse('{end}'); $r=@()
$q=@(
 @{{LogName='Application'; Id=1000,1002; StartTime=$s; EndTime=$e}},
 @{{LogName='System'; ProviderName='nvlddmkm'; StartTime=$s; EndTime=$e}},
 @{{LogName='System'; Id=4101; StartTime=$s; EndTime=$e}},
 @{{LogName='System'; ProviderName='Microsoft-Windows-WHEA-Logger'; StartTime=$s; EndTime=$e}},
 @{{LogName='System'; ProviderName='Microsoft-Windows-Kernel-Power'; Id=41; StartTime=$s; EndTime=$e}}
)
foreach($f in $q){{ try {{ $r += Get-WinEvent -FilterHashtable $f -MaxEvents 200 -ErrorAction Stop }} catch {{}} }}
$r | ForEach-Object {{ $m=[string]$_.Message; if($m.Length -gt 500){{$m=$m.Substring(0,500)}}
  $a=$null; $mo=$null; $pp=$_.Properties
  if($_.LogName -eq 'Application' -and $pp){{ if($pp.Count -gt 0){{$a=[string]$pp[0].Value}}
    if($_.ProviderName -eq 'Application Error' -and $pp.Count -gt 3){{$mo=[string]$pp[3].Value}} }}
  [pscustomobject]@{{t=$_.TimeCreated.ToString('o'); id=$_.Id; p=$_.ProviderName; log=$_.LogName; m=$m; a=$a; mo=$mo}} }} | ConvertTo-Json -Compress
"""


def query(start_ts, end_ts, exe_names):
    """Returns {'events': [...], 'crash': None|{type, detail}, 'whea': n, 'driver_resets': n}"""
    out = {"events": [], "crash": None, "whea": 0, "driver_resets": 0}
    if not winapi.IS_WINDOWS:
        return out
    s = datetime.fromtimestamp(start_ts).strftime("%Y-%m-%dT%H:%M:%S")
    e = datetime.fromtimestamp(end_ts).strftime("%Y-%m-%dT%H:%M:%S")
    rc, txt = winapi.run_quiet(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                                PS.format(start=s, end=e)], timeout=60, encoding="utf-8")
    txt = (txt or "").lstrip("\ufeff").strip()
    if not txt:
        return out
    try:
        ev = json.loads(txt)
    except Exception:
        log.warning("could not parse event log output")
        return out
    if isinstance(ev, dict):
        ev = [ev]
    names = {n.lower() for n in exe_names}
    crash = None
    for x in ev:
        msg = (x.get("m") or "").lower()
        pid, prov = x.get("id"), (x.get("p") or "")
        item = {"time": x.get("t"), "id": pid, "source": prov, "message": (x.get("m") or "")[:300]}
        if x.get("log") == "Application":
            app = (x.get("a") or "").strip().lower()
            if not ((app and app in names) or any(n in msg for n in names)):
                continue                                   # some other app crashed
            item["kind"] = "game_crash" if pid == 1000 else "game_hang"
            if x.get("mo"):
                item["module"] = x["mo"].strip()
            crash = crash or {"type": item["kind"], "detail": item["message"][:200], "module": item.get("module")}
        elif prov == "nvlddmkm" or pid == 4101:
            item["kind"] = "gpu_driver_reset"
            out["driver_resets"] += 1
            crash = crash or {"type": "gpu_driver_reset", "detail": "NVIDIA driver error/TDR (nvlddmkm)" if prov == "nvlddmkm"
                              else "The graphics driver stopped responding and was reset (TDR)"}
        elif "WHEA" in prov:
            item["kind"] = "whea"
            out["whea"] += 1
        elif "Kernel-Power" in prov:
            item["kind"] = "system_crash"
            crash = {"type": "system_crash", "detail": "PC restarted unexpectedly (Kernel-Power 41)"}
        out["events"].append(item)
    out["crash"] = crash
    return out


# ------------------------------------------------------------------ who's to blame
MOD_SUFFIXES = (".addon", ".addon32", ".addon64", ".asi")
MOD_WORDS = ("reshade", "optiscaler", "ue4ss", "specialk", "special k", "dlssg-to-fsr3", "nukem", "renodx", "luma",
             "dxvk", "fsr3mod", "uniscaler", "enbseries", "d3d11-enb")
PROXY_DLLS = ("dxgi.dll", "d3d11.dll", "d3d12.dll", "d3d9.dll", "dinput8.dll", "version.dll", "winmm.dll", "winhttp.dll")
DRIVER_MODULES = ("nvwgf2umx.dll", "nvwgf2um.dll", "nvd3dumx.dll", "nvd3dum.dll", "nvoglv64.dll", "nvgpucomp64.dll",
                  "nvlddmkm.sys", "nvwgf2umx_cfg.dll", "nvldumdx.dll", "amdxx64.dll", "atidxx64.dll", "amdxc64.dll")
# the module name from the message text, for crashes recorded before the event's own fields were read (the text is in
# the language Windows is set to)
_MODULE_RE = re.compile(r"(?:Faulting module name|Nombre del m[óo]dulo con errores):\s*([^,\r\n]+)", re.I)


def faulting_module(detail):
    m = _MODULE_RE.search(detail or "")
    return m.group(1).strip() if m else None


def classify(crash, mods_detected=None):
    """Adds module / blame / counts to a crash. 'counts' is False when Windows blamed a mod (ReShade add-on, ASI
    plugin, proxy DLL...) - those crashes say nothing about the overclock, so they don't count against a profile."""
    if not crash:
        return crash
    c = dict(crash)
    if c["type"] in ("gpu_driver_reset", "system_crash"):
        c.update(blame="driver" if c["type"] == "gpu_driver_reset" else "system", counts=True)
        return c
    # the module from the event's data field (any Windows language), else read from English message text (older sessions)
    mod = c.get("module") or faulting_module(c.get("detail"))
    c["module"] = mod
    low = (mod or "").lower()
    proxies = " ".join(mods_detected or []).lower()
    if low and (low.endswith(MOD_SUFFIXES) or any(w in low for w in MOD_WORDS)
                or (low in PROXY_DLLS and low in proxies)):
        c.update(blame="mod", counts=False)
    elif low in DRIVER_MODULES:
        c.update(blame="driver", counts=True)
    elif low:
        c.update(blame="game", counts=True)
    else:
        c.update(blame="unknown", counts=True)
    return c


def event_ts(ev):
    """Epoch seconds of an event's ISO time (Windows gives 7 fractional digits; older Pythons want at most 6)."""
    t = (ev or {}).get("time") or ""
    t = re.sub(r"(\.\d{6})\d+", r"\1", t)
    try:
        return datetime.fromisoformat(t).timestamp()
    except ValueError:
        return None
