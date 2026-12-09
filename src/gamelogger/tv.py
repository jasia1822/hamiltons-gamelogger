"""Local Wi-Fi control for Samsung Tizen TVs (2016 and newer) with zero external dependencies.

Provides:
- Auto-discovery on the home LAN (SSDP + ARP table probe on port 8001)
- Wake-on-LAN power on (UDP magic packet to both active ARP MAC and Wi-Fi MAC)
- Live TV power state check via http://<ip>:8001/api/v2/
- Pure-Python RFC 6455 TLS WebSocket client for Samsung port 8002 (pairing token + remote keys)
- Windows display signal verification (checks that the TV - its PnP ID in pnp_hint, or one listed in Settings - is
  active, not the 1024x768 Basic Display stand-in)
- Coordinated "wake TV -> switch to PC HDMI -> wait for TV signal -> launch game" workflow with live status polling
"""
import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
import ctypes
from ctypes import wintypes
import json
import logging
import os
import re
import socket
import ssl
import struct
import threading
import time
import urllib.request

from . import audio, remote, store, winapi

log = logging.getLogger("gamelogger.tv")

SETTING_KEY = "remote_tv"
APP_NAME_B64 = base64.b64encode(b"GameLogger Remote").decode("ascii")

_job_lock = threading.Lock()
_job = None                 # active wake-and-launch job dict
_job_cancel = threading.Event()


# ------------------------------------------------------------------ persisted TV settings
DEFAULT_TV = {
    "ip": "",
    "mac": "",
    "wifi_mac": "",
    "name": "",
    "model": "",
    "token": "",
    "hdmi_port": 4,               # 1..4, or 0 = don't send HDMI key
    "auto_wake": True,            # launch-game toggle: wake TV & switch input before starting game
    "hdmi_power_fix": True,       # send extra discrete Power On after HDMI switch (some Samsung TVs power down on it)
    "switch_audio": False,        # also switch Windows audio output to the TV (or its soundbar) when waking it
    "pnp_hint": "",               # Windows monitor PnP ID for the TV ("" = recognise it by name or as the 4K display)
}


def load_config():
    cfg = dict(DEFAULT_TV)
    raw = store.get_setting(SETTING_KEY, "")
    if raw:
        try:
            d = json.loads(raw)
            if isinstance(d, dict):
                cfg.update({k: d[k] for k in DEFAULT_TV if k in d})
        except Exception:
            pass
    return cfg


def save_config(changes: dict):
    cfg = load_config()
    for k, v in (changes or {}).items():
        if k not in DEFAULT_TV:
            continue
        if k == "hdmi_port":
            v = max(0, min(4, int(v or 0)))
        elif k in ("auto_wake", "switch_audio", "hdmi_power_fix"):
            v = bool(v)
        elif k in ("mac", "wifi_mac"):
            v = _clean_mac(str(v or ""))
        else:
            v = str(v or "").strip()
        cfg[k] = v
    store.set_setting(SETTING_KEY, json.dumps(cfg))
    return cfg


def _clean_mac(s: str) -> str:
    hex_only = re.sub(r"[^0-9a-fA-F]", "", s or "")
    if len(hex_only) != 12:
        return ""
    return ":".join(hex_only[i:i + 2].upper() for i in range(0, 12, 2))


# ------------------------------------------------------------------ Windows display signal detection
def windows_tv_status(gl_cfg=None, pnp_hint=""):
    """Inspect active Windows displays to check whether the Samsung TV is attached and outputting a real signal."""
    out = {"tv_active": False, "basic_display": False, "displays": []}
    if not winapi.IS_WINDOWS:
        return out
    try:
        u = ctypes.WinDLL("user32", use_last_error=True)

        class DISPLAY_DEVICEW(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD), ("DeviceName", wintypes.WCHAR * 32),
                ("DeviceString", wintypes.WCHAR * 128), ("StateFlags", wintypes.DWORD),
                ("DeviceID", wintypes.WCHAR * 128), ("DeviceKey", wintypes.WCHAR * 128),
            ]

        class DEVMODEW(ctypes.Structure):
            _fields_ = [
                ("dmDeviceName", wintypes.WCHAR * 32), ("dmSpecVersion", wintypes.WORD),
                ("dmDriverVersion", wintypes.WORD), ("dmSize", wintypes.WORD), ("dmDriverExtra", wintypes.WORD),
                ("dmFields", wintypes.DWORD), ("dmUnion1", ctypes.c_byte * 16), ("dmColor", ctypes.c_short),
                ("dmDuplex", ctypes.c_short), ("dmYResolution", ctypes.c_short), ("dmTTOption", ctypes.c_short),
                ("dmCollate", ctypes.c_short), ("dmFormName", wintypes.WCHAR * 32), ("dmLogPixels", wintypes.WORD),
                ("dmBitsPerPel", wintypes.DWORD), ("dmPelsWidth", wintypes.DWORD), ("dmPelsHeight", wintypes.DWORD),
                ("dmDisplayFlags", wintypes.DWORD), ("dmDisplayFrequency", wintypes.DWORD),
                ("dmICMMethod", wintypes.DWORD), ("dmICMIntent", wintypes.DWORD), ("dmMediaType", wintypes.DWORD),
                ("dmDitherType", wintypes.DWORD), ("dmReserved1", wintypes.DWORD), ("dmReserved2", wintypes.DWORD),
                ("dmPanningWidth", wintypes.DWORD), ("dmPanningHeight", wintypes.DWORD),
            ]

        u.EnumDisplayDevicesW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(DISPLAY_DEVICEW), wintypes.DWORD)
        u.EnumDisplaySettingsW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(DEVMODEW))

        tv_pnps = {str(pnp_hint).strip().upper()} if str(pnp_hint or "").strip() else set()
        if isinstance(gl_cfg, dict):
            for x in (gl_cfg.get("fps_cap_tv_pnps") or []):
                if x:
                    tv_pnps.add(str(x).upper())

        ATTACHED = 0x1
        i = 0
        while True:
            ad = DISPLAY_DEVICEW()
            ad.cb = ctypes.sizeof(DISPLAY_DEVICEW)
            if not u.EnumDisplayDevicesW(None, i, ctypes.byref(ad), 0):
                break
            i += 1
            if not (ad.StateFlags & ATTACHED):
                continue
            adapter_str = ad.DeviceString or ""
            dm = DEVMODEW()
            dm.dmSize = ctypes.sizeof(DEVMODEW)
            w = h = hz = 0
            if u.EnumDisplaySettingsW(ad.DeviceName, 0xFFFFFFFF, ctypes.byref(dm)):
                w, h, hz = int(dm.dmPelsWidth), int(dm.dmPelsHeight), int(dm.dmDisplayFrequency)
            if "basic display" in adapter_str.lower() or (w == 1024 and h == 768):
                out["basic_display"] = True
            mon = DISPLAY_DEVICEW()
            mon.cb = ctypes.sizeof(DISPLAY_DEVICEW)
            pnp = ""
            mon_name = ""
            if u.EnumDisplayDevicesW(ad.DeviceName, 0, ctypes.byref(mon), 1):
                mon_name = mon.DeviceString or ""
                m = re.search(r"DISPLAY#([^#]+)#", mon.DeviceID or "", re.I)
                if m:
                    pnp = m.group(1).upper()
            is_tv = bool(
                (pnp and pnp in tv_pnps)
                or any(tok in mon_name.upper() for tok in ("SAMSUNG", "S90C", "S95C", "QCQ90"))
                or (w == 3840 and h == 2160)
            )
            if is_tv and not out["basic_display"]:
                out["tv_active"] = True
            out["displays"].append({
                "device": ad.DeviceName, "pnp": pnp, "name": mon_name or adapter_str,
                "width": w, "height": h, "hz": hz, "is_tv": is_tv,
            })
    except Exception:
        log.exception("windows_tv_status failed")
    return out


def _nudge_pc_display_awake():
    """Send a 0-pixel mouse move to wake PC monitors out of DPMS sleep without moving the cursor."""
    if not winapi.IS_WINDOWS:
        return
    try:
        inp = winapi.INPUT()
        inp.type = 0  # INPUT_MOUSE
        inp.u.mi = winapi.MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=0x0001, time=0, dwExtraInfo=0)
        winapi.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(winapi.INPUT))
    except Exception:
        pass


# ------------------------------------------------------------------ Samsung HTTP info & LAN discovery
def probe_tv(ip: str, timeout: float = 1.6):
    """Query Samsung Tizen's local info endpoint http://<ip>:8001/api/v2/ (no pairing required)."""
    ip = str(ip or "").strip()
    if not ip:
        return None
    url = f"http://{ip}:8001/api/v2/"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "GameLogger/2"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8", errors="replace"))
        dev = data.get("device") or {}
        if not dev and not data.get("name"):
            return None
        pstate = str(dev.get("PowerState") or data.get("PowerState") or "on").lower()
        return {
            "ip": ip,
            "name": str(dev.get("name") or data.get("name") or "Samsung TV").strip(),
            "model": str(dev.get("modelName") or "").strip(),
            "wifi_mac": _clean_mac(dev.get("wifiMac") or ""),
            "power": "on" if pstate == "on" else "standby",
            "token_auth": str(dev.get("TokenAuthSupport") or "true").lower() == "true",
        }
    except Exception:
        return None


def _arp_table():
    """Return {ip: mac} from Windows' ARP cache (fast, local, no admin required)."""
    out = {}
    if not winapi.IS_WINDOWS:
        return out
    rc, txt = winapi.run_quiet(["arp", "-a"], timeout=5)
    if rc != 0:
        return out
    for line in (txt or "").splitlines():
        m = re.match(r"^\s*(\d+\.\d+\.\d+\.\d+)\s+([0-9a-fA-F\-]{17})\s+", line)
        if m:
            ip, mac = m.group(1), _clean_mac(m.group(2))
            if mac and not ip.startswith(("224.", "239.", "255.")) and not ip.endswith(".255"):
                out[ip] = mac
    return out


def _ssdp_samsung_ips(timeout: float = 1.6):
    """Discover Samsung TVs via SSDP multicast (239.255.255.250:1900)."""
    ips = set()
    msg = (
        "M-SEARCH * HTTP/1.1\r\n"
        "HOST: 239.255.255.250:1900\r\n"
        "MAN: \"ssdp:discover\"\r\n"
        "MX: 1\r\n"
        "ST: urn:samsung.com:device:RemoteControlReceiver:1\r\n\r\n"
    ).encode("ascii")
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        sock.settimeout(timeout)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        sock.sendto(msg, ("239.255.255.250", 1900))
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                data, addr = sock.recvfrom(4096)
                ips.add(addr[0])
                m = re.search(rb"LOCATION:\s*http://([0-9.]+):", data, re.I)
                if m:
                    ips.add(m.group(1).decode("ascii"))
            except socket.timeout:
                break
        sock.close()
    except OSError:
        pass
    return ips


def discover():
    """Find Samsung Tizen TVs on the local network via SSDP + ARP table port-8001 probe."""
    arp = _arp_table()
    cand_ips = set(arp.keys()) | _ssdp_samsung_ips(1.4)
    # Filter to private RFC1918 LAN addresses only
    lan_ips = [
        ip for ip in cand_ips
        if ip.startswith(("192.168.", "10.", "172."))
    ]
    found = []
    if not lan_ips:
        return found
    with ThreadPoolExecutor(max_workers=min(24, len(lan_ips))) as ex:
        futs = {ex.submit(probe_tv, ip, 1.2): ip for ip in lan_ips}
        for f in as_completed(futs):
            info = f.result()
            if info:
                ip = info["ip"]
                arp_mac = arp.get(ip, "")
                info["mac"] = arp_mac or info.get("wifi_mac") or ""
                found.append(info)
    found.sort(key=lambda x: x["name"].lower())
    return found


# ------------------------------------------------------------------ Wake-on-LAN
def send_wol(mac: str, ip_hint: str = ""):
    mac = _clean_mac(mac)
    if not mac:
        return False
    raw = bytes.fromhex(mac.replace(":", ""))
    pkt = b"\xff" * 6 + raw * 16
    targets = ["255.255.255.255"]
    if ip_hint and ip_hint.count(".") == 3:
        parts = ip_hint.split(".")
        targets.append(f"{parts[0]}.{parts[1]}.{parts[2]}.255")
    sent = False
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for t in set(targets):
            for port in (9, 7):
                try:
                    sock.sendto(pkt, (t, port))
                    sent = True
                except OSError:
                    pass
        sock.close()
    except OSError:
        pass
    return sent


def wake_macs(cfg):
    macs = [m for m in {cfg.get("mac"), cfg.get("wifi_mac")} if m]
    if not macs:
        raise ValueError("TV MAC address isn't saved yet — click Find TV while the TV is on once.")
    ok = False
    for m in macs:
        if send_wol(m, cfg.get("ip", "")):
            ok = True
    return ok


# ------------------------------------------------------------------ Pure-Python TLS WebSocket for Samsung 8002
class _SamsungWS:
    def __init__(self, ip: str, token: str = "", timeout: float = 8.0):
        self.ip = ip
        self.token = token or ""
        self.timeout = timeout
        self.sock = None

    def connect(self):
        path = f"/api/v2/channels/samsung.remote.control?name={APP_NAME_B64}"
        if self.token:
            path += f"&token={self.token}"
        raw = socket.create_connection((self.ip, 8002), timeout=self.timeout)
        ctx = ssl._create_unverified_context()
        self.sock = ctx.wrap_socket(raw, server_hostname=self.ip)
        self.sock.settimeout(self.timeout)

        ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {self.ip}:8002\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {ws_key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        ).encode("ascii")
        self.sock.sendall(req)

        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("TV closed connection during handshake")
            buf += chunk
        head = buf.split(b"\r\n\r\n", 1)[0].decode("latin1", errors="replace")
        if " 101 " not in head.splitlines()[0]:
            raise ConnectionError(f"TV rejected WebSocket: {head.splitlines()[0]}")
        self._extra = buf.split(b"\r\n\r\n", 1)[1]

    def _read_exact(self, n: int) -> bytes:
        out = bytearray()
        if self._extra:
            take = min(n, len(self._extra))
            out.extend(self._extra[:take])
            self._extra = self._extra[take:]
        while len(out) < n:
            chunk = self.sock.recv(n - len(out))
            if not chunk:
                raise ConnectionError("TV disconnected")
            out.extend(chunk)
        return bytes(out)

    def recv_json(self, timeout: float = None):
        if timeout is not None:
            self.sock.settimeout(timeout)
        while True:
            hdr = self._read_exact(2)
            opcode = hdr[0] & 0x0F
            masked = bool(hdr[1] & 0x80)
            length = hdr[1] & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._read_exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._read_exact(8))[0]
            mask = self._read_exact(4) if masked else b""
            payload = self._read_exact(length) if length else b""
            if masked:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            if opcode == 0x9:          # ping -> pong
                self._send_frame(payload, opcode=0xA)
                continue
            if opcode == 0x8:          # close
                raise ConnectionError("TV closed remote channel")
            if opcode == 0x1:          # text
                return json.loads(payload.decode("utf-8", errors="replace"))

    def _send_frame(self, payload: bytes, opcode: int = 0x1):
        mask = os.urandom(4)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        n = len(payload)
        if n < 126:
            hdr = struct.pack("!BB", 0x80 | opcode, 0x80 | n)
        elif n < 65536:
            hdr = struct.pack("!BBH", 0x80 | opcode, 0x80 | 126, n)
        else:
            hdr = struct.pack("!BBQ", 0x80 | opcode, 0x80 | 127, n)
        self.sock.sendall(hdr + mask + masked)

    def send_json(self, obj: dict):
        self._send_frame(json.dumps(obj).encode("utf-8"), opcode=0x1)

    def close(self):
        if self.sock:
            try:
                self._send_frame(b"", opcode=0x8)
            except Exception:
                pass
            try:
                self.sock.close()
            except Exception:
                pass
            self.sock = None


def pair_tv(ip: str = "", timeout: float = 30.0):
    """Connect to the TV and wait up to `timeout`s for the user to press Allow on the TV popup. Saves token."""
    cfg = load_config()
    ip = (ip or cfg.get("ip") or "").strip()
    if not ip:
        raise ValueError("Enter or find your TV's IP address first")
    info = probe_tv(ip, timeout=2.0)
    if not info:
        raise RuntimeError(f"Couldn't reach TV at {ip}. Make sure the TV is turned on and on the same Wi-Fi.")
    ws = _SamsungWS(ip, token=cfg.get("token", ""), timeout=timeout)
    try:
        ws.connect()
        deadline = time.time() + timeout
        while time.time() < deadline:
            msg = ws.recv_json(timeout=max(1.0, deadline - time.time()))
            ev = msg.get("event")
            if ev == "ms.channel.connect":
                tok = str(((msg.get("data") or {}).get("token")) or cfg.get("token") or "").strip()
                arp = _arp_table()
                saved = save_config({
                    "ip": ip,
                    "mac": arp.get(ip) or cfg.get("mac") or info.get("wifi_mac") or "",
                    "wifi_mac": info.get("wifi_mac") or cfg.get("wifi_mac") or "",
                    "name": info.get("name") or cfg.get("name") or "Samsung TV",
                    "model": info.get("model") or cfg.get("model") or "",
                    "token": tok,
                })
                return {"ok": True, "paired": True, "token_saved": bool(tok), "tv": _public_cfg(saved)}
            if ev == "ms.channel.unauthorized":
                raise PermissionError("TV pairing was denied on the TV screen — try Pair TV again and choose Allow.")
            if ev == "ms.channel.timeOut":
                raise TimeoutError("TV pairing prompt timed out — press Allow on your TV remote within 30 seconds.")
        raise TimeoutError("TV didn't confirm pairing in time")
    finally:
        ws.close()


ALLOWED_KEYS = {
    "KEY_POWER", "KEY_POWEROFF",
    "KEY_HDMI", "KEY_HDMI1", "KEY_HDMI2", "KEY_HDMI3", "KEY_HDMI4", "KEY_SOURCE",
    "KEY_VOLUP", "KEY_VOLDOWN", "KEY_MUTE",
    "KEY_UP", "KEY_DOWN", "KEY_LEFT", "KEY_RIGHT", "KEY_ENTER", "KEY_RETURN", "KEY_HOME", "KEY_EXIT",
}


def send_keys(keys, cfg=None, delay_s: float = 0.35):
    """Send one or more Samsung remote key codes over wss://<ip>:8002."""
    cfg = cfg or load_config()
    ip = (cfg.get("ip") or "").strip()
    if not ip:
        raise ValueError("TV isn't set up yet")
    if isinstance(keys, str):
        keys = [keys]
    clean_keys = []
    for k in keys:
        ku = str(k or "").strip().upper()
        if ku not in ALLOWED_KEYS:
            raise ValueError(f"Unsupported TV key: {ku}")
        clean_keys.append(ku)

    ws = _SamsungWS(ip, token=cfg.get("token", ""), timeout=8.0)
    try:
        ws.connect()
        # Wait for ms.channel.connect (and refresh token if TV sends a new one)
        msg = ws.recv_json(timeout=6.0)
        ev = msg.get("event")
        if ev == "ms.channel.unauthorized":
            raise PermissionError("TV isn't paired yet — tap Pair TV and press Allow on the TV.")
        if ev == "ms.channel.connect":
            new_tok = str(((msg.get("data") or {}).get("token")) or "").strip()
            if new_tok and new_tok != cfg.get("token"):
                save_config({"token": new_tok})
        for idx, ku in enumerate(clean_keys):
            ws.send_json({
                "method": "ms.remote.control",
                "params": {
                    "Cmd": "Click",
                    "DataOfCmd": ku,
                    "Option": "false",
                    "TypeOfRemote": "SendRemoteKey",
                },
            })
            if idx + 1 < len(clean_keys):
                time.sleep(delay_s)
        time.sleep(0.15)
        return {"ok": True, "keys": clean_keys}
    finally:
        ws.close()


def switch_hdmi(port=None, cfg=None):
    cfg = cfg or load_config()
    p = int(cfg.get("hdmi_port", 1) if port is None else port)
    if p not in (1, 2, 3, 4):
        raise ValueError("Pick an HDMI port from 1 to 4")
    return send_keys(f"KEY_HDMI{p}", cfg=cfg)


def power_on(cfg=None):
    cfg = cfg or load_config()
    ip = cfg.get("ip", "")
    info = probe_tv(ip, timeout=1.2) if ip else None
    if info and info.get("power") == "on":
        return {"ok": True, "already_on": True}
    wake_macs(cfg)
    return {"ok": True, "already_on": False}


def power_off(cfg=None):
    cfg = cfg or load_config()
    ip = cfg.get("ip", "")
    info = probe_tv(ip, timeout=1.2) if ip else None
    if info and info.get("power") != "on":
        return {"ok": True, "already_off": True}
    return send_keys("KEY_POWER", cfg=cfg)


# ------------------------------------------------------------------ Public status snapshot
def _public_cfg(cfg):
    return {
        "configured": bool(cfg.get("ip")),
        "paired": bool(cfg.get("token")),
        "ip": cfg.get("ip", ""),
        "mac": cfg.get("mac", ""),
        "wifi_mac": cfg.get("wifi_mac", ""),
        "name": cfg.get("name", "") or "Samsung TV",
        "model": cfg.get("model", ""),
        "hdmi_port": int(cfg.get("hdmi_port", 4)),
        "auto_wake": bool(cfg.get("auto_wake", True)),
        "hdmi_power_fix": bool(cfg.get("hdmi_power_fix", True)),
        "switch_audio": bool(cfg.get("switch_audio", False)),
    }


def status(gl_cfg=None, check_tv=True):
    cfg = load_config()
    pub = _public_cfg(cfg)
    tv_power = "unknown"
    if check_tv and cfg.get("ip"):
        info = probe_tv(cfg["ip"], timeout=1.0)
        if info:
            tv_power = info["power"]
        else:
            tv_power = "off"
    win = windows_tv_status(gl_cfg, cfg.get("pnp_hint", ""))
    with _job_lock:
        job_copy = dict(_job) if _job else None
    from . import paths
    apk_path = paths.ROOT / "phone" / "GameLogger.apk"
    return {
        "tv": pub,
        "power": tv_power,
        "windows": win,
        "job": job_copy,
        "apk_ready": apk_path.is_file(),
    }


# ------------------------------------------------------------------ Coordinated Wake TV -> Switch HDMI -> Verify Signal -> Launch Game
def _set_job(state_name: str, step: int, total: int, message: str, game_name: str = "", key: str = "", error: str = ""):
    global _job
    with _job_lock:
        _job = {
            "state": state_name,      # running | done | error | cancelled
            "step": step,
            "total": total,
            "message": message,
            "game": game_name,
            "key": key,
            "error": error,
            "ts": time.time(),
        }


def cancel_job():
    _job_cancel.set()
    with _job_lock:
        if _job and _job.get("state") == "running":
            _job["state"] = "cancelled"
            _job["message"] = "Cancelled"
    return {"ok": True}


def _switch_audio_to_tv():
    try:
        st = audio.state()
        if not st.get("ok"):
            return
        for d in st.get("devices") or []:
            nm = (d.get("name") or "").upper()
            if any(tok in nm for tok in ("QCQ90", "SAMSUNG", "S90C", "S95C", "NVIDIA HIGH DEFINITION", "AMD HIGH DEFINITION")):
                if not d.get("default"):
                    audio.set_default_device(d["id"])
                return
    except Exception:
        log.exception("auto switch audio to TV failed")


def prepare_and_launch(gl_cfg, game_key: str, watcher=None):
    """Background workflow:
      1. Wake Samsung TV via WoL if off/standby and wait until PowerState == 'on'
      2. Switch TV to the configured PC HDMI input (and wake PC display / optional TV audio)
      3. Wait until Windows detects the Samsung TV display signal (not 1024x768 Basic Display)
      4. Launch the chosen game
    """
    cfg = load_config()
    if not cfg.get("ip"):
        raise ValueError("Set up your TV first in the Samsung TV card")

    items = remote.games_catalog(gl_cfg, watcher, include_hidden=True)
    game = next((x for x in items if x["key"] == game_key), None)
    if not game:
        raise KeyError("Game not found")
    gname = game["name"]

    _job_cancel.clear()
    _set_job("running", 1, 4, f"Checking {cfg.get('name') or 'TV'}…", gname, game_key)

    def _run():
        try:
            ip = cfg["ip"]
            tv_name = cfg.get("name") or "Samsung TV"
            hdmi = int(cfg.get("hdmi_port", 1) or 0)

            # Step 1: Power on TV if not already on
            info = probe_tv(ip, timeout=1.3)
            was_off = not (info and info.get("power") == "on")
            if was_off:
                _set_job("running", 1, 4, f"Turning on {tv_name}…", gname, game_key)
                wake_macs(cfg)
                deadline = time.time() + 26.0
                tv_on = False
                last_wol = time.time()
                while time.time() < deadline:
                    if _job_cancel.is_set():
                        return
                    info = probe_tv(ip, timeout=1.2)
                    if info and info.get("power") == "on":
                        tv_on = True
                        break
                    if time.time() - last_wol >= 2.2:
                        wake_macs(cfg)
                        last_wol = time.time()
                    time.sleep(0.8)
                if not tv_on:
                    _set_job("error", 1, 4, "TV didn't wake up", gname, game_key,
                             error="TV didn't respond. Check that 'Power On with Mobile' is enabled in TV Network Expert Settings.")
                    return
                # Give Tizen ~2s after power-on before sending remote commands
                time.sleep(2.0)

            if _job_cancel.is_set():
                return

            # Step 2: Switch TV to PC HDMI input & wake PC display
            _nudge_pc_display_awake()
            if hdmi in (1, 2, 3, 4):
                _set_job("running", 2, 4, f"Switching {tv_name} to HDMI {hdmi}…", gname, game_key)
                try:
                    send_keys(f"KEY_HDMI{hdmi}", cfg=cfg)
                except Exception as e:
                    log.warning("HDMI switch command warning: %s", e)
                # Send once more after 1.5s if the TV just woke up (cold wake sometimes drops the first key)
                if was_off:
                    time.sleep(1.5)
                    if _job_cancel.is_set():
                        return
                    try:
                        send_keys(f"KEY_HDMI{hdmi}", cfg=cfg)
                    except Exception:
                        pass
            else:
                _set_job("running", 2, 4, f"{tv_name} is on — waking PC display…", gname, game_key)

            if _job_cancel.is_set():
                return

            # Step 3: Wait until Windows detects the TV signal (and not 1024x768 Basic Display)
            _set_job("running", 3, 4, "Waiting for PC signal on TV…", gname, game_key)
            sig_deadline = time.time() + 22.0
            sig_ok = False
            while time.time() < sig_deadline:
                if _job_cancel.is_set():
                    return
                _nudge_pc_display_awake()
                ws = windows_tv_status(gl_cfg, cfg.get("pnp_hint", ""))
                if ws["tv_active"] and not ws["basic_display"]:
                    sig_ok = True
                    break
                time.sleep(1.0)

            if not sig_ok:
                _set_job("error", 3, 4, "PC signal not detected on TV", gname, game_key,
                         error=f"Windows didn't detect the TV signal after switching to HDMI {hdmi}. Check the HDMI port in TV setup.")
                return

            # Let HDR / 144 Hz Game Mode finish handshaking for 2 seconds before launching DirectX
            time.sleep(2.0)
            if _job_cancel.is_set():
                return

            if cfg.get("switch_audio"):
                _switch_audio_to_tv()

            # Step 4: Launch the game
            _set_job("running", 4, 4, f"TV ready — launching {gname}…", gname, game_key)
            r = remote.launch_game(gl_cfg, game_key, watcher)
            if not r.get("ok"):
                _set_job("error", 4, 4, f"Couldn't launch {gname}", gname, game_key, error=r.get("error") or "Launch failed")
                return
            _set_job("done", 4, 4, f"TV on & launching {gname}!", gname, game_key)
        except Exception as e:
            log.exception("prepare_and_launch failed")
            _set_job("error", 0, 4, "Something went wrong", gname, game_key, error=str(e))

    threading.Thread(target=_run, name="tv-wake-launch", daemon=True).start()
    return {"ok": True, "started": True, "game": gname}


def wait_signal_and_launch(gl_cfg, game_key: str, watcher=None, hdmi_port=None, switch_audio=None, power_fix=None):
    """Phone-IR workflow: the phone's IR blaster turns the TV on, switches HDMI, and (when power_fix is enabled)
    sends extra discrete Power On pulses to recover from the power-down-on-input-switch some Samsung TVs do, before launching."""
    cfg = load_config()
    items = remote.games_catalog(gl_cfg, watcher, include_hidden=True)
    game = next((x for x in items if x["key"] == game_key), None)
    if not game:
        raise KeyError("Game not found")
    gname = game["name"]
    use_audio = cfg.get("switch_audio", False) if switch_audio is None else bool(switch_audio)
    use_pfix = cfg.get("hdmi_power_fix", True) if power_fix is None else bool(power_fix)
    hdmi = int(cfg.get("hdmi_port", 4) if hdmi_port is None else (hdmi_port or 0))

    _job_cancel.clear()
    _set_job("running", 1, 4, f"Keep pointing phone at TV — switching to HDMI {hdmi or 'input'}…", gname, game_key)

    def _run():
        try:
            _nudge_pc_display_awake()
            # Phase 1: let phone send Power On + HDMI switch (~5.0s)
            t0 = time.time()
            while time.time() - t0 < 5.0:
                if _job_cancel.is_set():
                    return
                time.sleep(0.4)

            # Phase 2: if the power-down fix is enabled, let phone finish sending the recovery Power On pulses (~5.0s)
            if use_pfix:
                _set_job("running", 2, 4, "Keep aiming at the TV — sending an extra Power On…", gname, game_key)
                t1 = time.time()
                while time.time() - t1 < 5.0:
                    if _job_cancel.is_set():
                        return
                    time.sleep(0.4)

            _set_job("running", 3, 4, "Checking PC signal on Samsung TV…", gname, game_key)
            deadline = time.time() + 20.0
            sig_ok = False
            while time.time() < deadline:
                if _job_cancel.is_set():
                    return
                _nudge_pc_display_awake()
                ws = windows_tv_status(gl_cfg, cfg.get("pnp_hint", ""))
                if ws["tv_active"] and not ws["basic_display"]:
                    sig_ok = True
                    break
                time.sleep(0.9)

            if not sig_ok:
                _set_job("error", 3, 4, "TV signal not detected in Windows", gname, game_key,
                         error="Make sure your phone stayed aimed at the TV and the right HDMI port is selected.")
                return

            # Let HDR / 144 Hz Game Mode handshake settle before DirectX starts
            t2 = time.time()
            while time.time() - t2 < 2.0:
                if _job_cancel.is_set():
                    return
                time.sleep(0.3)

            if use_audio:
                _switch_audio_to_tv()

            _set_job("running", 4, 4, f"TV ready — launching {gname}…", gname, game_key)
            r = remote.launch_game(gl_cfg, game_key, watcher)
            if not r.get("ok"):
                _set_job("error", 4, 4, f"Couldn't launch {gname}", gname, game_key, error=r.get("error") or "Launch failed")
                return
            _set_job("done", 4, 4, f"TV ready & launching {gname}!", gname, game_key)
        except Exception as e:
            log.exception("wait_signal_and_launch failed")
            _set_job("error", 0, 4, "Something went wrong", gname, game_key, error=str(e))

    threading.Thread(target=_run, name="tv-ir-launch", daemon=True).start()
    return {"ok": True, "started": True, "game": gname}
