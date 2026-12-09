"""Read/write NVIDIA driver (Control Panel) global settings through NVAPI DRS - the same store
nvidiaProfileInspector edits.

  python nvdrs.py status      show the sync-related global settings
  python nvdrs.py off         benchmark mode: save current values, then V-Sync off, G-SYNC off, frame limiter off
  python nvdrs.py on          put back exactly what was saved by 'off'
  python nvdrs.py caprestore  put the driver frame limiter back after a stability test's capped turns
Changing settings needs admin rights. Apps pick changes up when they next start.
"""
import ctypes
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SAVED = os.path.join(HERE, "sync_saved.json")
CAP_SAVED = os.path.join(HERE, "cap_saved.json")      # the frame limiter as it was before a stability test capped it

# setting id -> (label, value for benchmark mode)
VSYNC = 0x00A879CF
SETTINGS = {
    VSYNC: ("Vertical sync", 0x08416747),            # 0x08416747 = Force off
    0x1094F157: ("G-SYNC global feature", 0),        # 0 = off
    0x1094F1F7: ("G-SYNC requested state", 0),       # 0 = off, 1 = full screen, 2 = full screen + windowed
    0x1194F158: ("G-SYNC global mode", 0),
    0x10A879CF: ("G-SYNC (application)", None),      # saved and restored, not changed
    0x10835002: ("Max frame rate (FRL)", 0),          # 0 = off
}
VSYNC_NAMES = {0x08416747: "Force off", 0x47814940: "Force on", 0x60925292: "Use the 3D application setting",
               0x18888888: "Fast", 0x32610244: "Adaptive", 0x71271021: "Adaptive (half refresh rate)"}

FN = {"Initialize": 0x0150E828, "CreateSession": 0x0694D52E, "DestroySession": 0xDAD9CFF8, "LoadSettings": 0x375DBD6B,
      "SaveSettings": 0xFCBC7E14, "GetBaseProfile": 0xDA8466A0, "GetSetting": 0x73BF8338, "SetSetting": 0x577DD202,
      "DeleteProfileSetting": 0xE4A26362, "GetSettingNameFromId": 0xD61CBE6E}
NVAPI_SETTING_NOT_FOUND = -160


class Setting(ctypes.Structure):
    _fields_ = [("version", ctypes.c_uint32), ("settingName", ctypes.c_wchar * 2048), ("settingId", ctypes.c_uint32),
                ("settingType", ctypes.c_uint32), ("settingLocation", ctypes.c_uint32), ("isCurrentPredefined", ctypes.c_uint32),
                ("isPredefinedValid", ctypes.c_uint32), ("predefined", ctypes.c_uint8 * 4100), ("current", ctypes.c_uint8 * 4100)]


SETTING_VER = ctypes.sizeof(Setting) | (1 << 16)


class Drs:
    def __init__(self):
        dll = ctypes.WinDLL("nvapi64.dll")
        q = dll.nvapi_QueryInterface
        q.restype = ctypes.c_void_p
        q.argtypes = [ctypes.c_uint32]

        def fn(name, *args):
            p = q(FN[name])
            if not p:
                raise OSError("NVAPI function %s not available" % name)
            return ctypes.CFUNCTYPE(ctypes.c_int, *args)(p)

        vp, u32 = ctypes.c_void_p, ctypes.c_uint32
        self.f = {
            "Initialize": fn("Initialize"),
            "CreateSession": fn("CreateSession", ctypes.POINTER(vp)),
            "DestroySession": fn("DestroySession", vp),
            "LoadSettings": fn("LoadSettings", vp),
            "SaveSettings": fn("SaveSettings", vp),
            "GetBaseProfile": fn("GetBaseProfile", vp, ctypes.POINTER(vp)),
            "GetSetting": fn("GetSetting", vp, vp, u32, ctypes.POINTER(Setting)),
            "SetSetting": fn("SetSetting", vp, vp, ctypes.POINTER(Setting)),
            "DeleteProfileSetting": fn("DeleteProfileSetting", vp, vp, u32),
            "GetSettingNameFromId": fn("GetSettingNameFromId", u32, ctypes.c_wchar * 2048),
        }
        self._ok(self.f["Initialize"](), "Initialize")
        self.s = vp()
        self._ok(self.f["CreateSession"](ctypes.byref(self.s)), "CreateSession")
        self._ok(self.f["LoadSettings"](self.s), "LoadSettings")
        self.base = vp()
        self._ok(self.f["GetBaseProfile"](self.s, ctypes.byref(self.base)), "GetBaseProfile")

    @staticmethod
    def _ok(rc, what):
        if rc != 0:
            raise OSError("NVAPI %s failed (code %d)" % (what, rc))

    def name(self, sid):
        buf = (ctypes.c_wchar * 2048)()
        return buf.value if self.f["GetSettingNameFromId"](sid, buf) == 0 else ""

    def get(self, sid):
        st = Setting()
        st.version = SETTING_VER
        rc = self.f["GetSetting"](self.s, self.base, sid, ctypes.byref(st))
        if rc == NVAPI_SETTING_NOT_FOUND:
            return None
        self._ok(rc, "GetSetting(0x%08X)" % sid)
        if st.settingType != 0:                         # only DWORD settings are handled
            return {"type": st.settingType}
        cur = int.from_bytes(bytes(st.current[:4]), "little")
        return {"value": cur, "location": st.settingLocation}

    def set(self, sid, value):
        st = Setting()
        st.version = SETTING_VER
        st.settingId = sid
        st.settingType = 0
        ctypes.memmove(st.current, int(value).to_bytes(4, "little"), 4)
        self._ok(self.f["SetSetting"](self.s, self.base, ctypes.byref(st)), "SetSetting(0x%08X)" % sid)

    def delete(self, sid):
        rc = self.f["DeleteProfileSetting"](self.s, self.base, sid)
        if rc not in (0, NVAPI_SETTING_NOT_FOUND):
            self._ok(rc, "DeleteProfileSetting(0x%08X)" % sid)

    def save(self):
        self._ok(self.f["SaveSettings"](self.s), "SaveSettings")

    def close(self):
        self.f["DestroySession"](self.s)


def status():
    d = Drs()
    try:
        out = []
        for sid, (label, _) in SETTINGS.items():
            v = d.get(sid)
            val = None if v is None else v.get("value")
            text = "not set (driver default)" if v is None else (VSYNC_NAMES.get(val, hex(val)) if sid == VSYNC else str(val))
            out.append({"id": "0x%08X" % sid, "label": label, "driver_name": d.name(sid), "value": val, "text": text})
        return {"settings": out, "bench_mode": os.path.exists(SAVED)}
    finally:
        d.close()


def bench_off():
    if os.path.exists(SAVED):
        return {"ok": True, "already": True, "msg": "Already in benchmark mode."}
    d = Drs()
    wrote = False
    try:
        saved = {}
        for sid in SETTINGS:
            v = d.get(sid)
            saved["0x%08X" % sid] = None if v is None else v.get("value")
        tmp = SAVED + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"saved": saved, "when": time.strftime("%Y-%m-%d %H:%M")}, f, indent=1)
        os.replace(tmp, SAVED)
        wrote = True
        for sid, (_, val) in SETTINGS.items():
            if val is not None:
                d.set(sid, val)
        d.save()
        return {"ok": True, "msg": "V-Sync, G-SYNC and the frame limiter are off. Your previous settings are saved."}
    except Exception:
        if wrote:
            try:
                os.remove(SAVED)
            except OSError:
                pass
        raise
    finally:
        d.close()


def bench_on():
    if not os.path.exists(SAVED):
        return {"ok": True, "already": True, "msg": "Not in benchmark mode - nothing to restore."}
    with open(SAVED, encoding="utf-8") as f:
        saved = json.load(f)["saved"]
    d = Drs()
    try:
        for key, val in saved.items():
            sid = int(key, 16)
            if val is None:
                d.delete(sid)
            else:
                d.set(sid, val)
        d.save()
    finally:
        d.close()
    os.replace(SAVED, SAVED + ".last")
    return {"ok": True, "msg": "Your V-Sync, G-SYNC and frame limiter settings are back as they were."}


FRL = 0x10835002


def cap_set(fps):
    """Stability test capped turns: set the driver frame limiter to fps (None/0 = put back how it was). The value
    it had first is kept in cap_saved.json until cap_restore(), so a crash mid-test can't lose it. Games pick the
    change up when they next start."""
    d = Drs()
    try:
        if not os.path.exists(CAP_SAVED):
            orig = None
            if os.path.exists(SAVED):
                try:
                    with open(SAVED, encoding="utf-8") as sf:
                        orig = (json.load(sf).get("saved") or {}).get("0x%08X" % FRL)
                except Exception:
                    orig = None
            else:
                v = d.get(FRL)
                orig = None if v is None else v.get("value")
            tmp = CAP_SAVED + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"value": orig, "when": time.strftime("%Y-%m-%d %H:%M")}, f)
            os.replace(tmp, CAP_SAVED)
        if fps:
            d.set(FRL, int(fps))
        else:
            with open(CAP_SAVED, encoding="utf-8") as f:
                orig = json.load(f).get("value")
            if orig is None:
                d.delete(FRL)
            else:
                d.set(FRL, int(orig))
        d.save()
        return {"ok": True}
    finally:
        d.close()


def cap_restore():
    if not os.path.exists(CAP_SAVED):
        return {"ok": True, "already": True}
    cap_set(None)
    os.replace(CAP_SAVED, CAP_SAVED + ".last")
    return {"ok": True, "msg": "Frame limiter put back as it was."}


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    try:
        res = {"status": status, "off": bench_off, "on": bench_on, "caprestore": cap_restore}[cmd]()
    except Exception as e:
        res = {"ok": False, "error": str(e)}
    print(json.dumps(res, indent=1))
