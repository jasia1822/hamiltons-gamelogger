"""Game artwork for the dashboard, fetched once from Steam's public store API and cached in data/art.
Non-Steam games are matched by name. Purely cosmetic - everything works without it (or offline)."""
import difflib
import json
import logging
import re
import threading
import time
import urllib.parse
import urllib.request

from . import paths

log = logging.getLogger("gamelogger.art")
UA = {"User-Agent": "GameLogger/2 (personal performance dashboard)"}
_busy = set()
_lock = threading.Lock()


def slug(key):
    return re.sub(r"[^a-z0-9]+", "-", key.lower()).strip("-")[:80] or "game"


def files(key):
    s = slug(key)
    return {"header": paths.ART / f"{s}-header.jpg", "hero": paths.ART / f"{s}-hero.jpg", "meta": paths.ART / f"{s}.json"}


def urls(key):
    f = files(key)
    out = {}
    if f["header"].exists():
        out["header"] = f"/art/{f['header'].name}"
    if f["hero"].exists():
        out["hero"] = f"/art/{f['hero'].name}"
    return out


def _get(url, timeout=8):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _norm(s):
    return re.sub(r"[^a-z0-9]+", " ", s.lower().replace("™", "").replace("®", "")).strip()


def find_appid(name):
    q = urllib.parse.urlencode({"term": name, "l": "english", "cc": "GB"})
    data = json.loads(_get(f"https://store.steampowered.com/api/storesearch/?{q}"))
    best, best_r = None, 0.0
    for it in data.get("items", [])[:10]:
        r = difflib.SequenceMatcher(None, _norm(name), _norm(it.get("name", ""))).ratio()
        if r > best_r:
            best, best_r = it, r
    return str(best["id"]) if best and best_r >= 0.82 else None


def fetch(key, name, appid=None):
    f = files(key)
    try:
        meta = json.loads(f["meta"].read_text()) if f["meta"].exists() else {}
    except Exception:
        meta = {}
    if f["header"].exists() or (meta.get("failed_at") and time.time() - meta["failed_at"] < 7 * 86400):
        return
    paths.ART.mkdir(parents=True, exist_ok=True)
    try:
        appid = appid or find_appid(name)
        if not appid:
            raise ValueError("no Steam match")
        det = json.loads(_get(f"https://store.steampowered.com/api/appdetails?appids={appid}&filters=basic"))
        header = ((det.get(str(appid)) or {}).get("data") or {}).get("header_image")
        if not header:
            raise ValueError("no header image")
        f["header"].write_bytes(_get(header))
        for hero in (f"https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/{appid}/library_hero.jpg",
                     f"https://cdn.cloudflare.steamstatic.com/steam/apps/{appid}/library_hero.jpg"):
            try:
                f["hero"].write_bytes(_get(hero))
                break
            except Exception:
                continue
        f["meta"].write_text(json.dumps({"appid": appid, "name": name, "ts": time.time()}))
        log.info("artwork saved for %s (Steam app %s)", name, appid)
    except Exception as e:
        f["meta"].write_text(json.dumps({"failed_at": time.time(), "error": str(e)[:200], "name": name}))
        log.info("no artwork for %s: %s", name, e)


def ensure(key, name, source="", appid=None, cfg=None):
    if cfg is not None and not cfg.get("fetch_art", True):
        return
    if files(key)["header"].exists():
        return
    with _lock:
        if key in _busy:
            return
        _busy.add(key)

    def run():
        try:
            fetch(key, name, appid if source == "steam" else None)
        finally:
            with _lock:
                _busy.discard(key)
    threading.Thread(target=run, name="art", daemon=True).start()
