"""Aggregations for the dashboard: overview, games, overclock lab (profiles), health trends and comparisons."""
import math
import statistics
import time
from collections import defaultdict
from datetime import datetime, timedelta

from . import art, fingerprint, gamesettings, power, store
from .context import DRIVER_LABELS

HOUR = 3600.0
_pc_cache = {}


def pc_power(s):
    """Whole-PC power from the wall for one session (power.py), with the current price and estimates:
    {"play": estimate over the counted part, "whole_w", "kwh", "pence", "hours"} or None."""
    sm = s.get("summary") or {}
    p = sm.get("power")
    if not p or p.get("gpu_w") is None:
        return None
    cfg = power.settings()
    key = (s["id"], s.get("duration_s"), p.get("gpu_w"), p.get("cpu_w"), cfg.get("_ver"))
    hit = _pc_cache.get(key)
    if hit is not None:
        return hit
    play = power.estimate(p, cfg)
    pa = {k: v for k, v in (sm.get("power_all") or {}).items() if v is not None}
    whole = power.estimate(dict(p, **pa), cfg) if pa else play
    hours = (s.get("duration_s") or 0) / HOUR
    kwh = whole["wall_w"] * hours / 1000.0
    out = {"play": play, "whole_w": whole["wall_w"], "kwh": round(kwh, 4), "pence": round(kwh * play["price"], 2),
           "hours": hours, "price": play["price"]}
    if len(_pc_cache) > 4000:
        _pc_cache.clear()
    _pc_cache[key] = out
    return out


def km(s):
    """Flatten the key numbers of a session row."""
    sm = s.get("summary") or {}
    f = sm.get("frames") or {}
    m = (sm.get("sensors") or {}).get("metrics", {})
    ev = sm.get("events") or {}

    def g(k, field="avg"):
        return (m.get(k) or {}).get(field)

    out = {
        "avg_fps": f.get("avg_fps"), "p1_fps": f.get("p1_low_fps"), "p01_fps": f.get("p01_low_fps"),
        "score": f.get("score"), "grade": f.get("grade"),
        "smooth_pct": f.get("smooth_pct"), "pace_pct": f.get("pace10_pct"), "hitches_pm": f.get("hitches_per_min"),
        "big_hitches": f.get("big_hitches"), "limiter": f.get("limiter"), "cap_fps": f.get("cap_fps"),
        "gpu_bound_pct": f.get("gpu_bound_pct"), "displayed_fps": f.get("displayed_fps"),
        "pc_latency_ms": f.get("pc_latency_ms"),
        "gpu_power": g("gpu_power", "load_avg") or g("gpu_power"), "gpu_power_max": g("gpu_power", "max"),
        "gpu_clock_load": g("gpu_clock", "load_avg") or g("gpu_eff_clock", "load_avg") or g("gpu_clock") or g("gpu_eff_clock"),
        "gpu_voltage_load": g("gpu_voltage", "load_avg"),
        "gpu_temp_max": g("gpu_temp", "max"), "gpu_mem_temp_max": g("gpu_mem_temp", "max"),
        "gpu_temp_load": g("gpu_temp", "load_avg"), "gpu_mem_temp_load": g("gpu_mem_temp", "load_avg"),
        "gpu_hotspot_max": g("gpu_hotspot", "max"),
        "cpu_temp_max": g("cpu_temp", "max"), "cpu_temp_load": g("cpu_temp", "load_avg"),
        "cpu_power": g("cpu_power"), "cpu_clock": g("cpu_eff_clock"),
        "vram_max": g("gpu_vram", "max"), "ram_max": g("ram_used", "max"),
        "pin_max": g("conn_pin_max", "max"), "pin_spread": g("conn_pin_spread", "max"), "conn_temp_max": g("conn_temp", "max"),
        "v16_min": g("gpu_16pin_v", "min"),
        "lim_power": (m.get("lim_power") or {}).get("pct"),
        "lim_volt": max([(m.get(k) or {}).get("pct") or 0 for k in ("lim_rel_volt", "lim_max_volt")])
        if any(k in m for k in ("lim_rel_volt", "lim_max_volt")) else None,
        "whea": ev.get("whea", 0) or 0, "driver_resets": ev.get("driver_resets", 0) or 0,
        "crash": s.get("crash_type"),
        "warns": sum(1 for i in (s.get("insights") or []) if i.get("level") in ("warning", "serious", "critical")),
        "records": len(sm.get("records") or []),
        "segments": len(sm.get("segments") or []),
        "play_h": (s.get("play_s") or s.get("duration_s") or 0) / HOUR,
        "latency_ms": (f.get("latency") or {}).get("render_ms"), "frame_gen": bool(f.get("frame_gen")),
        "composed_pct": (f.get("present") or {}).get("composed_pct"),
        "warmup": bool(sm.get("warmup")) and not sm.get("warmup_counted"), "settings_changed": len(sm.get("settings_changes") or []),
        "short": short(s), "active_s": f.get("active_s"),
        # System / PC latency (average, like NVIDIA's overlay): only directly measured Reflex/PC latency,
        # never falling back to frame-timing display latency
        "pc_lat": f.get("pc_latency_avg_ms") or f.get("pc_latency_ms"),
        "pc_lat_src": "reflex" if (f.get("pc_latency_avg_ms") or f.get("pc_latency_ms")) else None,
        "fgx": _fg_factor(s), "mods": list(_mods(s)),
        # long-term health: gaps that grow as paste and pads age, and fan effort for the power
        "hotspot_delta": (g("gpu_hotspot", "load_avg") - g("gpu_temp", "load_avg"))
        if g("gpu_hotspot", "load_avg") is not None and g("gpu_temp", "load_avg") is not None else None,
        "mem_delta": (g("gpu_mem_temp", "load_avg") - g("gpu_temp", "load_avg"))
        if g("gpu_mem_temp", "load_avg") is not None and g("gpu_temp", "load_avg") is not None else None,
        "fan_per_100w": g("gpu_fan", "load_avg") / (g("gpu_power", "load_avg") / 100)
        if g("gpu_fan", "load_avg") and (g("gpu_power", "load_avg") or 0) > 50 else None,
        # the gap while the pins carry real current, for the power while busy (both under load, so menus and loading
        # screens don't make a session look better balanced than it was)
        "spread_per_100w": (g("conn_pin_spread", "load_avg") or g("conn_pin_spread", "avg")) / (g("gpu_power", "load_avg") / 100)
        if g("conn_pin_spread", "avg") is not None and (g("gpu_power", "load_avg") or 0) > 50 else None,
        "pin_balance": g("conn_pin_balance", "avg"),
    }
    out["fps_per_w"] = out["j_per_frame"] = None              # no fps or no GPU power reading: leave blank
    if out["avg_fps"] and out["gpu_power"]:
        out["fps_per_w"] = out["avg_fps"] / out["gpu_power"]
        out["j_per_frame"] = out["gpu_power"] / out["avg_fps"]          # energy per frame shown
    out["capped"] = f.get("limiter") == "fps_cap"
    ct = f.get("cap_time") or {}
    out["at_cap_pct"] = ct.get("at_cap_pct")
    out["cap_time_fps"] = ct.get("cap_fps")
    out["below_cap_gpu_pct"] = ct.get("below_cap_gpu_pct")
    out["active_s"] = f.get("active_s")
    out["gpu_busy_pct"] = f.get("gpu_busy_ratio")                         # how much of each frame the GPU was working
    out["fg_factor"] = (f.get("frame_gen") or {}).get("factor") if f.get("frame_gen") else None
    pc = pc_power(s)
    out["pc_w"] = pc["play"]["wall_w"] if pc else None                    # whole PC from the wall, while playing
    out["pence_ph"] = pc["play"]["pence_per_hour"] if pc else None
    out["cost_p"] = pc["pence"] if pc else None                           # the whole session
    out["kwh"] = pc["kwh"] if pc else None
    su = sm.get("setup") or {}
    out["setup_key"] = su.get("key")
    out["setup"] = su.get("label") or []
    out["mixed_settings"] = bool(sm.get("settings_mid"))
    k = sm.get("kernel") or {}
    out["dpc_bursts_pm"] = k.get("bursts_per_min")
    return out


def brief(s):
    return {"id": s["id"], "game_key": s["game_key"], "game_name": s["game_name"], "start_ts": s["start_ts"],
            "duration_s": s["duration_s"], "profile": s["profile"], "profile_source": s.get("profile_source") or "active",
            "excluded": bool(s["excluded"]), "notes": s.get("notes") or "", "m": km(s), "art": art.urls(s["game_key"]),
            "headline": (s.get("summary") or {}).get("headline", "")}


def _med(vals):
    v = [x for x in vals if x is not None]
    return statistics.median(v) if v else None


def counted(s):
    """Sessions that count towards averages, records and the Overclock lab: not left out by you, and not the first
    session after a driver or game update (shader caches being rebuilt) unless you've said it should count."""
    if s.get("excluded"):
        return False
    return not (((s.get("summary") or {}).get("warmup")) and not (s.get("summary") or {}).get("warmup_counted"))


MIN_PERF_S = 180.0       # config min_perf_s: less counted gameplay than this and a session is 'short'


def short(s):
    """Under MIN_PERF_S of counted gameplay (a quick launch to test a mod, a crash in the first minutes): too little
    to say how the game runs. Short sessions still count for crashes, stability and play time."""
    a = ((s.get("summary") or {}).get("frames") or {}).get("active_s")
    return a is not None and MIN_PERF_S > 0 and a < MIN_PERF_S


def perf(rows):
    """Counted sessions fit for typical / best / efficiency numbers: the short ones are dropped while at least two
    longer ones are left, so a game you've only ever played briefly still shows numbers."""
    longer = [s for s in rows if not short(s)]
    return longer if len(longer) >= 2 else list(rows)


def perf_by_game(rows):
    by = defaultdict(list)
    for s in rows:
        by[s["game_key"]].append(s)
    keep = {id(s) for ss in by.values() for s in perf(ss)}
    return [s for s in rows if id(s) in keep]


def _crash_ignored(s):
    return bool((s.get("summary") or {}).get("crash_ignored"))


def _sessions(game_key=None):
    return store.list_sessions(game_key)


LIKE_FOR_LIKE = 3


def baseline(game_key, exclude_id=None, before_ts=None, profile=None, setup_key=None):
    """Medians of this game's earlier sessions. With setup_key, only sessions with the same setup (resolution,
    upscaler, frame generation, HDR, monitor) once there are at least three of them, so a 4K session isn't measured
    against 1440p ones. 'like_for_like' says which was used."""
    rows = [s for s in _sessions(game_key) if counted(s) and s["id"] != exclude_id
            and (before_ts is None or s["start_ts"] < before_ts) and (profile is None or s["profile"] == profile)]
    rows = perf(rows)
    lfl = False
    if setup_key:
        same = [s for s in rows if ((s.get("summary") or {}).get("setup") or {}).get("key") == setup_key]
        if len(same) >= LIKE_FOR_LIKE:
            rows, lfl = same, True
    if len(rows) < 2:
        return None
    ms = [km(s) for s in rows]
    return {"n": len(rows), "like_for_like": lfl, **{k: _med([m[k] for m in ms]) for k in
                               ("avg_fps", "p1_fps", "p01_fps", "score", "smooth_pct", "hitches_pm", "at_cap_pct", "gpu_power",
                                "gpu_temp_max", "gpu_mem_temp_max", "cpu_temp_max", "gpu_clock_load", "pc_w")}}


# ------------------------------------------------------------------ overview
def _week_bounds(now):
    d = datetime.fromtimestamp(now)
    monday = (d - timedelta(days=d.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return monday.timestamp()


def feed(rows, limit=8):
    """The few things worth looking at across recent sessions, grouped so one repeating issue is one item."""
    now = time.time()
    rank = ["critical", "serious", "warning", "record"]
    recent = [s for s in rows if s["start_ts"] > now - 14 * 86400][-30:]
    groups = {}
    for s in recent:
        for i in s.get("insights") or []:
            if i["level"] not in rank:
                continue
            k = i.get("key") or i["title"]
            if i["level"] == "record":
                k = ("record", s["game_key"], k)
            groups.setdefault(k, []).append((i, s))
    items = []
    for k, lst in groups.items():
        lst.sort(key=lambda x: x[1]["start_ts"])
        level = min((x[0]["level"] for x in lst), key=rank.index)
        i, s = [x for x in lst if x[0]["level"] == level][-1]      # newest example of the worst case
        games = sorted({x[1]["game_name"] for x in lst})
        items.append({"level": level, "title": i["title"], "detail": i.get("detail", ""), "count": len(lst),
                      "game": s["game_name"] if len(games) == 1 else f"{len(games)} games", "games": games,
                      "session_id": s["id"], "ts": s["start_ts"], "key": i.get("key")})
    # trend: 1% lows of the last 3 sessions vs the ones before, per game
    games_ = defaultdict(list)
    for s in rows:
        if counted(s):
            games_[s["game_key"]].append(s)
    for key, ss in games_.items():
        ss = perf(ss)
        if len(ss) >= 6:
            last = _med([km(s)["p1_fps"] for s in ss[-3:]])
            before = _med([km(s)["p1_fps"] for s in ss[-12:-3]])
            if last and before:
                d = (last / before - 1) * 100
                if d <= -10:
                    items.append({"level": "warning", "title": f"{ss[-1]['game_name']}: 1% lows down {abs(d):.0f}% lately",
                                  "detail": f"Last 3 sessions {last:.0f} fps vs {before:.0f} before. The game page shows what changed.",
                                  "game": ss[-1]["game_name"], "game_key": key, "ts": ss[-1]["start_ts"], "key": "trend", "count": 3})
    items.sort(key=lambda x: (rank.index(x["level"]), -x["ts"]))
    return items[:limit]


def _game_card(key, ss):
    ok = perf([s for s in ss if counted(s)]) or ss
    last = ss[-1]
    ms = [km(s) for s in ok]
    return {"key": key, "name": last["game_name"], "sessions": len(ss),
            "hours": sum(km(s)["play_h"] for s in ss), "last_ts": last["start_ts"], "last": km(last),
            "last_id": last["id"], "median_fps": _med([m["avg_fps"] for m in ms]), "median_p1": _med([m["p1_fps"] for m in ms]),
            "median_score": _med([m["score"] for m in ms]),
            "trend": [None if m["avg_fps"] is None else round(m["avg_fps"], 1) for m in ms[-12:]],
            "best_avg": max([m["avg_fps"] for m in ms if m["avg_fps"] is not None], default=None),
            "best_p1": max([m["p1_fps"] for m in ms if m["p1_fps"] is not None], default=None),
            "crashes": sum(1 for s in ss if s["crash_type"] and s["crash_type"] not in ("interrupted", "mod_crash")),
            "art": art.urls(key)}


def overview():
    rows = _sessions()
    now = time.time()
    games = defaultdict(list)
    for s in rows:
        games[s["game_key"]].append(s)
    month = [s for s in rows if s["start_ts"] > now - 30 * 86400]
    wk = _week_bounds(now)
    this_week = [s for s in rows if s["start_ts"] >= wk]
    last_week = [s for s in rows if wk - 7 * 86400 <= s["start_ts"] < wk]
    days = []
    for i in range(13, -1, -1):
        d0 = (datetime.fromtimestamp(now) - timedelta(days=i)).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        h = sum(km(s)["play_h"] for s in rows if d0 <= s["start_ts"] < d0 + 86400)
        days.append({"ts": d0, "hours": round(h, 2)})
    game_list = sorted((_game_card(k, ss) for k, ss in games.items()), key=lambda g: g["last_ts"], reverse=True)
    fortnight = defaultdict(float)
    for s in rows:
        if s["start_ts"] >= days[0]["ts"]:
            fortnight[s["game_key"]] += km(s)["play_h"]
    names = {g["key"]: g["name"] for g in game_list}
    by_game = [{"key": k, "name": names.get(k, k), "hours": round(h, 2)} for k, h in sorted(fortnight.items(), key=lambda x: -x[1])]
    latest = None
    if rows:
        s = rows[-1]
        latest = brief(s)
        latest["insights"] = (s.get("insights") or [])[:4]
        latest["score_parts"] = ((s.get("summary") or {}).get("frames") or {}).get("score_parts")
        latest["baseline"] = baseline(s["game_key"], exclude_id=s["id"])
        latest["records"] = (s.get("summary") or {}).get("records") or []
    return {
        "totals": {"sessions": len(rows), "hours": sum(km(s)["play_h"] for s in rows), "games": len(games),
                   "crashes_30d": sum(1 for s in month if s["crash_type"] and s["crash_type"] not in ("interrupted", "mod_crash")),
                   "mod_crashes_30d": sum(1 for s in month if s["crash_type"] == "mod_crash"),
                   "whea_30d": sum(km(s)["whea"] for s in month)},
        "week": {"hours": sum(km(s)["play_h"] for s in this_week), "sessions": len(this_week),
                 "prev_hours": sum(km(s)["play_h"] for s in last_week), "prev_sessions": len(last_week), "days": days,
                 "by_game": by_game},
        "latest": latest,
        "feed": feed(rows),
        "trends": [t for t in trends(rows) if t["level"] != "good"],
        "milestones": (lambda m: {"recent": m["earned"][:4], "next": m["next"][:3]})(milestones_view()),
        "cost": {"week": running_cost(this_week), "last_week": running_cost(last_week), "month": running_cost(month),
                 "d90": running_cost([s for s in rows if s["start_ts"] > now - 90 * 86400]),
                 "year": running_cost([s for s in rows if s["start_ts"] > now - 365 * 86400]),
                 "all": running_cost(rows)},
        "games": game_list,
        "recent": [brief(s) for s in reversed(rows[-30:])],
    }


def games_list():
    games = defaultdict(list)
    for s in _sessions():
        games[s["game_key"]].append(s)
    return sorted((_game_card(k, ss) for k, ss in games.items()), key=lambda g: g["last_ts"], reverse=True)


def sessions_list(game=None, profile=None, q=None, limit=500):
    rows = _sessions(game)
    if profile:
        rows = [s for s in rows if s["profile"] == profile]
    if q:
        ql = q.lower()
        rows = [s for s in rows if ql in s["game_name"].lower() or ql in (s.get("notes") or "").lower()
                or ql in (s["profile"] or "").lower()]
    return [brief(s) for s in reversed(rows[-limit:])]


# ------------------------------------------------------------------ profiles
def _profile_rows(rows):
    by = defaultdict(list)
    for s in rows:
        by[s["profile"] or "Default"].append(s)
    out = []
    for p, ss in by.items():
        ms = [km(s) for s in ss if counted(s)]
        hours = sum(km(s)["play_h"] for s in ss)
        crash_hits = [s for s in ss if _real_crash(s.get("crash_type")) or (counted(s) and km(s)["driver_resets"] > 0)]
        active_hits = [s for s in crash_hits if not _crash_ignored(s)]
        crashes = [s for s in ss if _real_crash(s.get("crash_type")) and not _crash_ignored(s)]
        last_crash = max((s["start_ts"] for s in active_hits), default=None)
        clean_h = sum(km(s)["play_h"] for s in ss if last_crash is None or s["start_ts"] > last_crash)
        driver_resets = sum(km(s)["driver_resets"] for s in ss if counted(s) and not _crash_ignored(s))

        def _crash_ref(s):
            return {"id": s["id"], "game": s["game_name"], "ts": s["start_ts"],
                    "crash_type": s.get("crash_type") or "gpu_driver_reset"}

        out.append({
            "profile": p, "sessions": len(ss), "hours": hours, "last_ts": ss[-1]["start_ts"], "crashes": len(crashes),
            "crashes_per_10h": len(crashes) / hours * 10 if hours > 0 else None,
            "crash_free_h": clean_h, "last_crash_ts": last_crash,
            "whea": sum(m["whea"] for m in ms), "driver_resets": driver_resets,
            "crash_sessions": [_crash_ref(s) for s in reversed(crash_hits) if not _crash_ignored(s)],
            "ignored_crashes": [_crash_ref(s) for s in reversed(crash_hits) if _crash_ignored(s)],
            "games": len({s["game_key"] for s in ss}),
            **{k: _med([m[k] for m in ms]) for k in ("avg_fps", "p1_fps", "p01_fps", "score", "smooth_pct", "hitches_pm",
                                                       "gpu_power", "gpu_clock_load", "gpu_voltage_load", "gpu_temp_max",
                                                       "gpu_mem_temp_max", "cpu_temp_max", "fps_per_w", "lim_power", "lim_volt")},
            "gpu_temp_peak": max((m["gpu_temp_max"] for m in ms if m["gpu_temp_max"] is not None), default=None),
            "conn_temp_peak": max((m["conn_temp_max"] for m in ms if m["conn_temp_max"] is not None), default=None),
            "pin_peak": max((m["pin_max"] for m in ms if m["pin_max"] is not None), default=None),
        })
    out.sort(key=lambda r: -r["sessions"])
    return out


def game_detail(key):
    rows = _sessions(key)
    if not rows:
        return None
    briefs = [brief(s) for s in rows]
    for b, s in zip(briefs, rows):
        b["changes"] = (s.get("summary") or {}).get("changes") or []
    ok = [s for s in rows if counted(s)]
    best = {}
    for k, label in (("avg_fps", "Best average"), ("p1_fps", "Best 1% low"), ("score", "Best smoothness")):
        cands = [(km(s)[k], s) for s in perf(ok) if km(s)[k] is not None]
        if cands:
            v, s = max(cands, key=lambda x: x[0])
            best[k] = {"label": label, "value": v, "id": s["id"], "ts": s["start_ts"], "profile": s["profile"]}
    return {"key": key, "name": rows[-1]["game_name"], "sessions": briefs, "art": art.urls(key),
            "hours": sum(km(s)["play_h"] for s in rows), "profiles": _profile_rows(rows), "baseline": baseline(key),
            "best": best, "exe": rows[-1].get("exe"), "latency": _latency_split(ok),
            "vf_residency": _vf_mix(ok), "setups": setups(ok), "cost": running_cost(rows),
            "settings_cost": settings_cost(rows)}


# ------------------------------------------------------------------ running cost
def running_cost(rows):
    """Electricity for a set of sessions: kWh, pence, and pence an hour while playing."""
    pcs = [(s, pc_power(s)) for s in rows]
    pcs = [(s, p) for s, p in pcs if p]
    if not pcs:
        return None
    hours = sum(p["hours"] for _, p in pcs)
    kwh = sum(p["kwh"] for _, p in pcs)
    pence = sum(p["pence"] for _, p in pcs)
    return {"sessions": len(pcs), "hours": round(hours, 2), "kwh": round(kwh, 3), "pence": round(pence, 1),
            "pence_ph": round(pence / hours, 2) if hours else None, "avg_w": round(kwh * 1000 / hours) if hours else None,
            "price": pcs[-1][1]["price"]}


# ------------------------------------------------------------------ setups (resolution, upscaler, FG, HDR, monitor)
def _wmean(pairs):
    """Play-time weighted mean of (value, hours) pairs, ignoring missing values."""
    v = [(x, h) for x, h in pairs if x is not None and h]
    tot = sum(h for _, h in v)
    return sum(x * h for x, h in v) / tot if tot else None


def setups(rows):
    """Each setup this game has been played with, and how it ran (play-time weighted)."""
    by = defaultdict(list)
    for s in rows:
        su = (s.get("summary") or {}).get("setup") or {}
        if su.get("key"):
            by[su["key"]].append(s)
    out = []
    for k, ss in by.items():
        ms = [km(s) for s in ss]
        hs = [m["play_h"] for m in ms]
        out.append({"key": k, "label": (ss[-1]["summary"].get("setup") or {}).get("label") or [],
                    "items": (ss[-1]["summary"].get("setup") or {}).get("items") or {},
                    "sessions": len(ss), "hours": round(sum(hs), 2), "last_ts": ss[-1]["start_ts"], "last_id": ss[-1]["id"],
                    **{f: (round(_wmean(zip([m[f] for m in ms], hs)), 2) if _wmean(zip([m[f] for m in ms], hs)) is not None else None)
                       for f in ("avg_fps", "p1_fps", "gpu_power", "gpu_busy_pct", "pc_w", "pence_ph", "latency_ms")},
                    "capped": sum(1 for m in ms if m["capped"]) > len(ms) / 2,
                    "cap": _med([m["cap_fps"] for m in ms if m["capped"]])})
    out.sort(key=lambda r: -r["last_ts"])
    return out


# ------------------------------------------------------------------ what each settings change cost
SIDE = 5
COST_KEYS = ("avg_fps", "p1_fps", "gpu_power", "gpu_busy_pct", "pc_w", "pc_lat", "hitches_pm")


def _side(ss):
    ms = [km(s) for s in ss]
    hs = [max(m["play_h"], 0.01) for m in ms]
    r = {"n": len(ss), "hours": round(sum(m["play_h"] for m in ms), 2), "ids": [s["id"] for s in ss],
         "ts0": min(s["start_ts"] for s in ss), "ts1": max(s["start_ts"] for s in ss)}
    for k in COST_KEYS:
        v = _wmean(zip([m[k] for m in ms], hs))
        r[k] = round(v, 2) if v is not None else None
    caps = [m["cap_fps"] for m in ms if m["capped"] and m["cap_fps"]]
    r["capped"] = len(caps) > len(ms) / 2
    r["cap"] = _med(caps)
    r["fg"] = sum(1 for m in ms if m["frame_gen"]) > len(ms) / 2
    r["fg_factors"] = sorted({m["fgx"] for m in ms})
    r["profiles"] = sorted({s["profile"] or "Default" for s in ss})
    r["setups"] = sorted({m["setup_key"] or "" for m in ms})
    r["mods"] = sorted({tuple(m["mods"]) for m in ms})
    r["latency_measured"] = sum(1 for m in ms if m["pc_lat_src"] == "reflex")
    return r


def _deltas(a, b):
    d = {}
    for k in COST_KEYS:
        if a.get(k) is None or b.get(k) is None:
            d[k] = None
        elif k in ("avg_fps", "p1_fps"):
            d[k] = round((b[k] / a[k] - 1) * 100, 1) if a[k] else None
        else:
            d[k] = round(b[k] - a[k], 1)
    return d


def _like(s, ref):
    """Same profile, same frame generation, same cap (within 3%) or both uncapped: a fair pair for a settings test."""
    a, b = km(s), km(ref)
    if (s["profile"] or "Default") != (ref["profile"] or "Default") or a["fgx"] != b["fgx"]:
        return False
    if bool(a["capped"]) != bool(b["capped"]):
        return False
    if a["capped"] and a["cap_fps"] and b["cap_fps"] and abs(a["cap_fps"] - b["cap_fps"]) > max(2, b["cap_fps"] * 0.03):
        return False
    return True


def _cost_verdict(e, before, after):
    """real / same / few / muddied, judged on the number that matters: GPU power when both sides are capped (the
    frame rate can't move), otherwise the average frame rate. Noise is how much the sessions on each side vary."""
    capped = e["capped"]
    key = "gpu_power" if capped else "avg_fps"
    a, b = e["before"].get(key), e["after"].get(key)
    if not a or not b:
        e["verdict"] = "few"
        return
    change = (b / a - 1) * 100
    cva, cvb = _cv([km(s)[key] for s in before]), _cv([km(s)[key] for s in after])
    noise = math.sqrt(((cva if cva is not None else ASSUMED_CV) ** 2) / len(before)
                      + ((cvb if cvb is not None else ASSUMED_CV) ** 2) / len(after)) * 100
    e.update(metric=key, metric_change_pct=round(change, 1), noise_pct=round(noise, 1))
    if e["confounders"]:
        e["verdict"] = "muddied"
    elif len(before) < 2 or len(after) < 2:
        e["verdict"] = "few"
    elif abs(change) < max(2.0, 2.0 * noise):
        e["verdict"] = "same"
    else:
        better = change < 0 if capped else change > 0
        e["verdict"] = "better" if better else "worse"


def settings_cost(rows):
    """For each time you changed the game's graphics settings: the sessions either side that are a fair match
    (same overclock profile, frame generation and frame cap), what changed in plain words, and a verdict on whether
    the difference is bigger than your sessions normally vary. Accessibility, input, audio, gameplay and other
    non-graphics changes never start a comparison; brightness / paper white changes are listed but don't count."""
    from .gamesettings import graphics_only, describe
    rows = sorted(rows, key=lambda s: s["start_ts"])
    runs = []                        # [(graphics changes, display changes, first session, [sessions])]
    for s in rows:
        sm = s.get("summary") or {}
        if not sm.get("settings_files"):
            continue                 # no settings on record for this one
        allch = [c if "cat" in c else describe(dict(c)) for c in (sm.get("settings_changes") or [])]
        g = [c for c in allch if c["cat"] == "graphics"]
        if g or not runs:
            runs.append((g, [c for c in allch if c["cat"] == "display"], s, []))
        runs[-1][3].append(s)

    def usable(ss):
        ok = [s for s in ss if not graphics_only((s.get("summary") or {}).get("settings_mid"))
              and not s.get("excluded") and counted(s)]
        return perf(ok)

    events = []
    for i in range(1, len(runs)):
        ch, disp, first, after_all = runs[i]
        if not ch:
            continue
        before_all, after_ok = usable(runs[i - 1][3]), usable(after_all)
        if not before_all or not after_ok:
            continue
        ref = after_ok[0]
        after = [s for s in after_ok if _like(s, ref)][:SIDE]
        before = [s for s in before_all if _like(s, ref)][-SIDE:]
        matched = bool(before)
        if not matched:
            before, after = before_all[-SIDE:], after_ok[:SIDE]
        a, b = _side(before), _side(after)
        conf = []
        if a["profiles"] != b["profiles"]:
            conf.append("the overclock profile was different")
        if a["capped"] != b["capped"] or (a["cap"] and b["cap"] and abs(a["cap"] - b["cap"]) > max(2, a["cap"] * 0.03)):
            conf.append("the frame cap was different")
        if a["fg_factors"] != b["fg_factors"]:
            fa = "/".join("off" if x == 1 else f"{x}x" for x in a["fg_factors"])
            fb = "/".join("off" if x == 1 else f"{x}x" for x in b["fg_factors"])
            conf.append(f"frame generation was {fa} before and {fb} after")
        if a["mods"] != b["mods"]:
            conf.append("the mods in the game folder changed")
        for s in after[:1] + [first]:
            for c in (s.get("summary") or {}).get("changes") or []:
                if (c["what"] in DRIVER_LABELS or c["what"] == "Game version") and f"{c['what']} updated" not in conf:
                    conf.append(f"{c['what']} updated")
        mon_a = {k.split("|")[-1] for k in a["setups"]}
        mon_b = {k.split("|")[-1] for k in b["setups"]}
        if mon_a and mon_b and mon_a != mon_b and "" not in mon_a | mon_b:
            conf.append("a different monitor or refresh rate")
        e = {"ts": first["start_ts"], "id": first["id"],
             "changes": [{k: c.get(k) for k in ("key", "name", "file", "from", "to", "from_txt", "to_txt")} for c in ch[:12]],
             "more": max(0, len(ch) - 12),
             "also": [{k: c.get(k) for k in ("name", "from_txt", "to_txt")} for c in disp[:6]],
             "before": a, "after": b, "delta": _deltas(a, b), "matched": matched,
             "confounders": conf, "capped": a["capped"] and b["capped"], "few": a["n"] < 2 or b["n"] < 2}
        _cost_verdict(e, before, after)
        events.append(e)
    # one setting at a time: the same clean change (either way round) seen more than once is averaged
    single = defaultdict(list)
    for e in events:
        if len(e["changes"]) == 1 and not e["confounders"]:
            c = e["changes"][0]
            k = (c["key"], tuple(sorted((c["from"], c["to"]))))
            flip = (c["from"], c["to"]) != tuple(sorted((c["from"], c["to"])))
            single[k].append((e, flip))
    per = []
    for (key, (lo, hi)), lst in single.items():
        ds = defaultdict(list)
        for e, flip in lst:
            for k, v in e["delta"].items():
                if v is not None:
                    ds[k].append(-v if flip else v)
        c0 = lst[0][0]["changes"][0]
        lo_t, hi_t = (c0["from_txt"], c0["to_txt"]) if (c0["from"], c0["to"]) == (lo, hi) else (c0["to_txt"], c0["from_txt"])
        per.append({"key": key, "name": c0.get("name") or key, "from": lo_t, "to": hi_t, "times": len(lst),
                    "capped": all(e["capped"] for e, _ in lst),
                    **{k: round(statistics.mean(v), 1) if v else None for k, v in ((k, ds.get(k)) for k in COST_KEYS)}})
    per.sort(key=lambda r: -(abs(r["gpu_power"] or 0) if r["capped"] else abs(r["avg_fps"] or 0)))
    return {"events": list(reversed(events))[:20], "per_setting": per, "side": SIDE} if events else None


DELTA_KEYS = ("avg_fps", "p1_fps", "score", "gpu_power", "fps_per_w", "gpu_clock_load", "hitches_pm")


def _vf_mix(ss):
    """V/F residency over several sessions, weighted by play time: [{v, pct, clk}]"""
    acc = defaultdict(lambda: [0.0, 0.0])        # v -> [weight, weight * clock]
    for s in ss:
        res = ((s.get("summary") or {}).get("sensors") or {}).get("vf_residency") or []
        w = km(s)["play_h"]
        for p in res:
            a = acc[p["v"]]
            a[0] += p["pct"] * w
            a[1] += p["pct"] * w * p["clk"]
    tot = sum(a[0] for a in acc.values())
    if not tot:
        return None
    pts = [{"v": v, "pct": round(a[0] / tot * 100, 1), "clk": round(a[1] / a[0]) if a[0] else None}
           for v, a in sorted(acc.items())]
    return [p for p in pts if p["pct"] >= 0.5]


def _latency_split(ss):
    """Average system/PC latency with and without frame generation, weighted by play time. Uses only sessions
    with directly measured PC latency (Reflex markers) — never frame-timing estimates."""
    ss = perf(ss)

    def side(lst):
        use = [s for s in lst if km(s)["pc_lat_src"] == "reflex" and km(s)["pc_lat"]]
        if not use:
            return None
        hu = [max(km(s)["play_h"], 0.01) for s in use]
        fx = sorted({km(s)["fgx"] for s in use})
        return {"ms": round(_wmean(zip([km(s)["pc_lat"] for s in use], hu)), 1), "n": len(use), "n_all": len(use),
                "measured": len(use), "fg_factors": fx,
                "hours": round(sum(hu), 1)}
    on = side([s for s in ss if km(s)["frame_gen"]])
    off = side([s for s in ss if not km(s)["frame_gen"]])
    if not on and not off:
        return None
    return {"on": on, "off": off, "fg_on_ms": on and on["ms"], "fg_off_ms": off and off["ms"],
            "n_on": on["n"] if on else 0, "n_off": off["n"] if off else 0,
            "cost_ms": round(on["ms"] - off["ms"], 1) if on and off else None}
PROVEN_HOURS = 10.0


def lab():
    """Overclock lab: every profile compared against each game's typical result, plus stability."""
    all_rows = _sessions()
    rows = perf_by_game([s for s in all_rows if counted(s)])       # performance deltas; stability uses all_rows
    games = defaultdict(list)
    for s in rows:
        games[s["game_key"]].append(s)
    base = {g: {k: _med([km(s)[k] for s in ss]) for k in DELTA_KEYS} for g, ss in games.items()}
    acc = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))   # profile -> game -> key -> [delta%]
    for s in rows:
        m, b = km(s), base[s["game_key"]]
        for k in DELTA_KEYS:
            if m[k] is not None and b[k]:
                if k == "score":
                    acc[s["profile"] or "Default"][s["game_key"]][k].append(m[k] - b[k])     # points, not %
                else:
                    acc[s["profile"] or "Default"][s["game_key"]][k].append((m[k] / b[k] - 1) * 100)
    table = _profile_rows(all_rows)
    known = {p["name"]: p for p in store.profiles()}
    sigs = fingerprint.signatures(all_rows)
    for r in table:
        per_game = acc.get(r["profile"], {})
        for k in DELTA_KEYS:
            gm = [statistics.mean(v[k]) for v in per_game.values() if v.get(k)]
            r[f"d_{k}"] = statistics.mean(gm) if gm else None
        r["description"] = (known.get(r["profile"]) or {}).get("description", "")
        r["vf_residency"] = _vf_mix([s for s in rows if (s["profile"] or "Default") == r["profile"]])
        sg = sigs.get(r["profile"])
        r["fingerprint"] = sg["sig"] if sg else None
        r["fingerprint_text"] = fingerprint.describe(sg["sig"]) if sg else ""
        unstable = r["crashes"] and (r["crash_free_h"] < PROVEN_HOURS)
        r["status"] = "unstable" if unstable or r["driver_resets"] else ("proven" if r["crash_free_h"] >= PROVEN_HOURS else "testing")
    for name, p in known.items():   # profiles with no sessions yet
        if not any(r["profile"] == name for r in table):
            table.append({"profile": name, "sessions": 0, "hours": 0, "crashes": 0, "crash_free_h": 0, "whea": 0,
                          "driver_resets": 0, "crash_sessions": [], "ignored_crashes": [], "games": 0,
                          "description": p.get("description", ""), "status": "new",
                          "fingerprint": None, "fingerprint_text": ""})
    # verdicts
    cands = [r for r in table if r.get("sessions") and r.get("d_avg_fps") is not None and r["status"] != "unstable"]
    verdict = None
    if cands:
        fastest = max(cands, key=lambda r: r["d_avg_fps"])
        for r in table:
            r["badges"] = []
        fastest["badges"].append("Fastest stable" if fastest["status"] == "proven" else "Fastest so far")
        eff = [r for r in cands if r.get("d_fps_per_w") is not None]
        if eff:
            max(eff, key=lambda r: r["d_fps_per_w"])["badges"].append("Most efficient")
        smooth = [r for r in cands if r.get("d_score") is not None]
        if smooth:
            max(smooth, key=lambda r: r["d_score"])["badges"].append("Smoothest")
        proven = [r for r in cands if r["status"] == "proven"]
        pick = max(proven, key=lambda r: r["d_avg_fps"]) if proven else fastest
        verdict = {"profile": pick["profile"], "proven": pick["status"] == "proven", "d_avg_fps": pick["d_avg_fps"],
                   "crash_free_h": pick["crash_free_h"], "hours": pick["hours"]}
    for r in table:
        r.setdefault("badges", [])
    # matrix: profile x game average FPS vs that game's typical
    gnames = {g: ss[-1]["game_name"] for g, ss in games.items()}
    matrix = {"games": [{"key": g, "name": gnames[g]} for g in sorted(games, key=lambda g: gnames[g].lower())],
              "profiles": [r["profile"] for r in table if r.get("sessions")], "cells": []}
    for p in matrix["profiles"]:
        for g in matrix["games"]:
            pg = acc.get(p, {}).get(g["key"], {})
            v = pg.get("avg_fps")
            cell = {"profile": p, "game": g["key"], "d": statistics.mean(v) if v else None, "n": len(v) if v else 0}
            # the same comparison for the lab's other views: 1% low, GPU power (what a frame cap shows), smoothness, hitches
            for k, out in (("p1_fps", "d_p1"), ("gpu_power", "d_w"), ("score", "d_score"), ("hitches_pm", "d_hitch")):
                vv = pg.get(k)
                cell[out] = statistics.mean(vv) if vv else None
            matrix["cells"].append(cell)
    # per-game profile usage and time since the last driver crash
    all_by_game = defaultdict(list)
    for s in all_rows:
        all_by_game[s["game_key"]].append(s)

    def _game_profile_summary(p, pss):
        hours = sum(km(s)["play_h"] for s in pss)
        dr_hits = [s for s in pss if not _crash_ignored(s)
                   and (s.get("crash_type") == "gpu_driver_reset" or (counted(s) and km(s)["driver_resets"] > 0))]
        last_dr = max((s["start_ts"] for s in dr_hits), default=None)
        clean_driver_h = sum(km(s)["play_h"] for s in pss if last_dr is None or s["start_ts"] > last_dr)
        driver_resets = sum(km(s)["driver_resets"] for s in pss if counted(s) and not _crash_ignored(s))
        other_crashes = sum(1 for s in pss if _real_crash(s.get("crash_type"))
                            and s.get("crash_type") != "gpu_driver_reset" and not _crash_ignored(s))
        return {
            "profile": p, "sessions": len(pss), "hours": hours, "last_ts": pss[-1]["start_ts"],
            "clean_driver_h": clean_driver_h, "last_dr_ts": last_dr,
            "driver_resets": driver_resets, "driver_reset_sessions": len(dr_hits),
            "other_crashes": other_crashes,
        }

    by_game = []
    for gk, ss in sorted(all_by_game.items(), key=lambda x: -x[1][-1]["start_ts"]):
        by_p = defaultdict(list)
        for s in ss:
            by_p[s["profile"] or "Default"].append(s)
        last_p = ss[-1]["profile"] or "Default"
        plist = [_game_profile_summary(p, pss) for p, pss in by_p.items()]
        plist.sort(key=lambda r: (0 if r["profile"] == last_p else 1, -r["hours"]))
        by_game.append({
            "key": gk, "name": ss[-1]["game_name"], "art": art.urls(gk),
            "last_ts": ss[-1]["start_ts"], "last_profile": last_p,
            "current": plist[0], "others": plist[1:],
        })

    # detailed log of real crashes and driver resets (newest first) with exact GPU state at crash
    crash_log = []
    for s in reversed(all_rows):
        m = km(s)
        is_crash = _real_crash(s.get("crash_type"))
        dr = m["driver_resets"] if counted(s) else 0
        if not is_crash and dr <= 0:
            continue
        cv = (s.get("summary") or {}).get("crash_vf") or {}
        crash_log.append({
            "id": s["id"], "ts": s["start_ts"], "game_key": s["game_key"], "game": s["game_name"],
            "art": art.urls(s["game_key"]), "profile": s["profile"] or "Default",
            "crash_type": s.get("crash_type") or "gpu_driver_reset",
            "driver_resets": dr, "ignored": _crash_ignored(s),
            "into_s": cv.get("t") if cv.get("t") is not None else s.get("duration_s"),
            "v": cv.get("v"), "clk": cv.get("clk"), "w": cv.get("w"), "load": cv.get("load"),
            "peak_v": cv.get("peak_v"), "peak_clk": cv.get("peak_clk"),
        })
        if len(crash_log) >= 30:
            break

    return {"profiles": table, "verdict": verdict, "matrix": matrix, "by_game": by_game,
            "crash_log": crash_log, "proven_hours": PROVEN_HOURS,
            "active": store.get_setting("active_profile", "Default")}


def vf_points(profile_names, load_timeseries, per_session=250, total=1500):
    """V/F scatter data for up to three profiles, sampled across their sessions."""
    out = {}
    rows = _sessions()
    for p in profile_names[:3]:
        pts = []
        for s in [x for x in rows if x["profile"] == p and counted(x)][-12:]:
            ts = load_timeseries(s) or {}
            vf = ts.get("vf") or {}
            v, c = vf.get("v") or [], vf.get("clk") or []
            step = max(1, len(v) // per_session)
            pts += [[v[i], c[i]] for i in range(0, len(v), step) if v[i] is not None and c[i] is not None]
        if len(pts) > total:
            step = len(pts) / total
            pts = [pts[int(i * step)] for i in range(total)]
        out[p] = pts
    return out


def vf_crashes(profile_names=None):
    """Crashes and driver resets during play, each at the voltage and clock the GPU was running when it went down."""
    out = []
    for s in _sessions():
        if _crash_ignored(s):
            continue
        cv = (s.get("summary") or {}).get("crash_vf")
        if not cv or cv.get("v") is None or cv.get("clk") is None:
            continue
        if profile_names and (s["profile"] or "Default") not in profile_names:
            continue
        out.append({"id": s["id"], "ts": s["start_ts"], "game": s["game_name"], "profile": s["profile"] or "Default",
                    **{k: cv.get(k) for k in ("kind", "v", "clk", "w", "load", "peak_v", "peak_clk", "t", "blame", "module")}})
    return out[-60:]


# ------------------------------------------------------------------ health
def health():
    rows = _sessions()
    pts = []
    for s in rows[-120:]:
        m = km(s)
        pts.append({"id": s["id"], "ts": s["start_ts"], "game": s["game_name"], "profile": s["profile"],
                    **{k: m[k] for k in ("gpu_temp_max", "gpu_mem_temp_max", "gpu_hotspot_max", "cpu_temp_max", "cpu_temp_load",
                                         "gpu_temp_load", "gpu_mem_temp_load", "gpu_power", "pin_max", "pin_spread", "pin_balance",
                                         "conn_temp_max", "v16_min", "whea", "driver_resets", "crash", "vram_max", "ram_max",
                                         "hotspot_delta", "mem_delta", "fan_per_100w", "spread_per_100w", "latency_ms")}})
    events = []
    for s in rows:
        ev = ((s.get("summary") or {}).get("events")) or {}
        if s["crash_type"] and s["crash_type"] != "interrupted":
            events.append({"ts": s["start_ts"], "kind": s["crash_type"], "game": s["game_name"], "profile": s["profile"], "id": s["id"]})
        if ev.get("whea"):
            events.append({"ts": s["start_ts"], "kind": "whea", "count": ev["whea"], "game": s["game_name"],
                           "profile": s["profile"], "id": s["id"]})
    vram = next(((s.get("context") or {}).get("vram_total_mb") for s in reversed(rows)
                 if (s.get("context") or {}).get("vram_total_mb")), None)
    return {"sessions": pts, "events": events[-60:], "trends": trends(rows), "vram_total_mb": vram}


# what drifts as hardware ages (needs a few weeks of sessions); thresholds are for the change in the median
TREND_KEYS = [
    ("hotspot_delta", "GPU hot spot above core", "°C", 3.0, "warning",
     "The hot spot is pulling away from the core temperature: a classic sign of thermal paste pumping out. "
     "Worth a repaste if it keeps growing."),
    ("mem_delta", "GPU memory above core", "°C", 4.0, "warning",
     "The memory is running hotter relative to the core than it used to: thermal pads ageing or dust on the "
     "memory side of the cooler."),
    ("fan_per_100w", "Fan speed for each 100 W", "RPM", None, "info",
     "The fans spin faster for the same power than they did: dust building up in the cooler or case filters."),
    ("spread_per_100w", "12V pin imbalance for each 100 W", "A", None, "warning",
     "One pin is carrying more than its share compared with earlier sessions: the cable or connector contacts may "
     "be wearing. Reseat both ends, and replace the cable if it keeps growing."),
    ("conn_temp_max", "Connector temperature", "°C", 5.0, "warning",
     "The 12V-2x6 connector is running hotter than it used to."),
]


def trends(rows, min_sessions=10, min_days=14):
    """Compare the first sessions with the most recent ones: [{key, label, unit, first, last, change, level, advice}]."""
    out = []
    rows = perf_by_game([s for s in rows if counted(s)])
    if len(rows) < min_sessions or rows[-1]["start_ts"] - rows[0]["start_ts"] < min_days * 86400:
        return out
    n = max(4, len(rows) // 4)
    for key, label, unit, abs_thr, level, advice in TREND_KEYS:
        vals = [(s["start_ts"], km(s)[key]) for s in rows if km(s)[key] is not None]
        if len(vals) < min_sessions:
            continue
        first, last = _med([v for _, v in vals[:n]]), _med([v for _, v in vals[-n:]])
        if first is None or last is None:
            continue
        change = last - first
        rel = change / abs(first) if first else 0
        worse = change >= abs_thr if abs_thr is not None else (rel >= 0.15 and change > 0)
        out.append({"key": key, "label": label, "unit": unit, "first": round(first, 2), "last": round(last, 2),
                    "change": round(change, 2), "pct": round(rel * 100, 1), "since": vals[0][0],
                    "level": level if worse else "good", "advice": advice if worse else ""})
    return out


# ------------------------------------------------------------------ calendar, milestones
def calendar():
    """Play time per day for the heatmap: {date: {hours, sessions, crashes, records, games}}."""
    days = {}
    for s in _sessions():
        d = datetime.fromtimestamp(s["start_ts"]).date().isoformat()
        e = days.setdefault(d, {"hours": 0.0, "sessions": 0, "crashes": 0, "records": 0, "games": []})
        m = km(s)
        e["hours"] += m["play_h"]
        e["sessions"] += 1
        if s.get("crash_type") and s["crash_type"] not in ("interrupted", "mod_crash"):
            e["crashes"] += 1
        e["records"] += m["records"]
        if s["game_name"] not in e["games"]:
            e["games"].append(s["game_name"])
    for e in days.values():
        e["hours"] = round(e["hours"], 2)
    return {"days": days}


# ------------------------------------------------------------------ play time: a period or one day, summed up
PT_PERIODS = (7, 30, 90, 365, 0)          # days; 0 = everything on record
PT_RANK = ["critical", "serious", "warning", "record"]


def grade_of(score):
    if score is None:
        return None
    return "Excellent" if score >= 90 else "Good" if score >= 75 else "Fair" if score >= 60 else "Rough"


def _pt_row(s):
    """One session, cut down to what the play-time summary needs."""
    m = km(s)
    sm = s.get("summary") or {}
    dur = float(s.get("duration_s") or 0)
    return {"id": s["id"], "game_key": s["game_key"], "game": s["game_name"], "start_ts": s["start_ts"],
            "end_ts": s["start_ts"] + dur, "duration_s": dur, "play_h": m["play_h"], "profile": s["profile"] or "Default",
            "score": m["score"], "grade": m["grade"], "avg_fps": m["avg_fps"], "p1_fps": m["p1_fps"],
            "cap": m["cap_fps"] if m["capped"] else None, "fg": m["fg_factor"], "cost_p": m["cost_p"], "kwh": m["kwh"],
            "crash": s.get("crash_type"), "records": m["records"], "whea": m["whea"], "warmup": m["warmup"],
            "excluded": bool(s.get("excluded")), "counted": counted(s), "setup": m["setup"],
            "headline": sm.get("headline") or ""}


def _real_crash(c):
    return bool(c) and c not in ("interrupted", "mod_crash")


def _smooth(rows, every=False):
    """Smoothness over sessions that count (every=True: all of them, for a single day), weighted by play time, and
    how the play time split between grades."""
    ok = [r for r in rows if (every or r["counted"]) and r["score"] is not None and r["play_h"] > 0]
    tot = sum(r["play_h"] for r in ok)
    if not tot:
        return None, None
    mix = {g: 0.0 for g in ("Excellent", "Good", "Fair", "Rough")}
    for r in ok:
        mix[r["grade"] or grade_of(r["score"])] += r["play_h"]
    score = sum(r["score"] * r["play_h"] for r in ok) / tot
    return round(score, 1), {g: round(h / tot * 100, 1) for g, h in mix.items()}


def _pt_games(rows, every=False):
    by = {}
    for r in rows:
        g = by.setdefault(r["game_key"], {"key": r["game_key"], "name": r["game"], "hours": 0.0, "sessions": 0,
                                          "crashes": 0, "pence": None, "_w": 0.0, "_s": 0.0, "_f": 0.0, "_p": 0.0,
                                          "_wf": 0.0, "last_id": r["id"], "last_ts": r["start_ts"]})
        g["hours"] += r["play_h"]
        g["sessions"] += 1
        g["crashes"] += _real_crash(r["crash"])
        if r["cost_p"] is not None:
            g["pence"] = (g["pence"] or 0.0) + r["cost_p"]
        if r["start_ts"] >= g["last_ts"]:
            g["last_id"], g["last_ts"] = r["id"], r["start_ts"]
        use = every or r["counted"]
        if use and r["score"] is not None and r["play_h"] > 0:
            g["_w"] += r["play_h"]
            g["_s"] += r["score"] * r["play_h"]
        if use and r["avg_fps"] and r["play_h"] > 0:
            g["_wf"] += r["play_h"]
            g["_f"] += r["avg_fps"] * r["play_h"]
            g["_p"] += (r["p1_fps"] or 0) * r["play_h"]
    out = []
    for g in sorted(by.values(), key=lambda x: -x["hours"]):
        sc = g["_s"] / g["_w"] if g["_w"] else None
        out.append({"key": g["key"], "name": g["name"], "art": art.urls(g["key"]), "hours": round(g["hours"], 3),
                    "sessions": g["sessions"], "crashes": g["crashes"],
                    "pence": round(g["pence"], 2) if g["pence"] is not None else None,
                    "score": round(sc, 1) if sc is not None else None, "grade": grade_of(sc),
                    "avg_fps": round(g["_f"] / g["_wf"], 1) if g["_wf"] else None,
                    "p1_fps": round(g["_p"] / g["_wf"], 1) if g["_wf"] else None,
                    "last_id": g["last_id"], "last_ts": g["last_ts"]})
    return out


def _spread(rows):
    """Play time by hour of the day and by day of the week (local time). Each session is split across the clock
    hours it ran through, scaled so it adds up to its play time (idle gaps out)."""
    by_hour, by_wd = [0.0] * 24, [0.0] * 7
    for r in rows:
        t0, t1 = r["start_ts"], r["end_ts"]
        if t1 <= t0:
            continue
        k = min(1.5, r["play_h"] * 3600.0 / (t1 - t0))
        t = t0
        while t < t1:
            d = datetime.fromtimestamp(t)
            nxt = (d.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)).timestamp()
            if nxt <= t:
                nxt = t + 3600
            seg = (min(t1, nxt) - t) / 3600.0 * k
            by_hour[d.hour] += seg
            by_wd[d.weekday()] += seg
            t = min(t1, nxt)
    tot = sum(by_hour)
    habit = None
    if tot > 0:
        for L in range(1, 25):                  # the shortest stretch of the day holding half your play time
            best = max(range(24), key=lambda h: sum(by_hour[(h + i) % 24] for i in range(L)))
            share = sum(by_hour[(best + i) % 24] for i in range(L)) / tot
            if share >= 0.5:
                habit = {"start": best, "hours": L, "share": round(share * 100)}
                break
    return {"by_hour": [round(x, 3) for x in by_hour], "by_weekday": [round(x, 3) for x in by_wd],
            "habit": habit, "weekend_share": round((by_wd[5] + by_wd[6]) / tot * 100) if tot else None}


def _streaks(all_dates, period_dates):
    """Days in a row: the run you're on now (today or ending yesterday), and the longest inside the period."""
    today = datetime.now().date()
    played_today = today in all_dates
    cur, d = 0, today if played_today else today - timedelta(days=1)
    while d in all_dates:
        cur += 1
        d -= timedelta(days=1)
    since = (d + timedelta(days=1)).isoformat() if cur else None
    best, run, prev = 0, 0, None
    for d in sorted(period_dates):
        run = run + 1 if prev and d - prev == timedelta(days=1) else 1
        best, prev = max(best, run), d
    return {"current": cur, "best": best, "today": played_today, "since": since}


def _pt_brief(r):
    return {k: r[k] for k in ("id", "game", "game_key", "start_ts", "duration_s", "play_h", "score", "grade")}


def playtime(day=None, days=30):
    """Summary for the Sessions page: a period counted back from now (days=7/30/90/365, 0 = everything), or one
    calendar day (day='YYYY-MM-DD')."""
    allrows = [_pt_row(s) for s in _sessions()]
    date_of = lambda r: datetime.fromtimestamp(r["start_ts"]).date()        # noqa: E731
    all_dates = sorted({date_of(r) for r in allrows})
    now = time.time()
    if day:
        try:
            dd = datetime.strptime(day, "%Y-%m-%d").date()
        except ValueError:
            return None
        rows = sorted([r for r in allrows if date_of(r) == dd], key=lambda r: r["start_ts"])
        score, mix = _smooth(rows, every=True)      # one day: how it ran, warm-ups included
        notes, seen = [], set()
        for s in _sessions():
            if datetime.fromtimestamp(s["start_ts"]).date() != dd:
                continue
            for i in s.get("insights") or []:
                if i.get("level") not in PT_RANK:
                    continue
                k = (i.get("key") or i["title"], s["game_key"])
                if k in seen:
                    continue
                seen.add(k)
                notes.append({"level": i["level"], "title": i["title"], "detail": i.get("detail", ""),
                              "session_id": s["id"], "game": s["game_name"], "ts": s["start_ts"]})
        notes.sort(key=lambda n: (PT_RANK.index(n["level"]), n["ts"]))
        before = [d for d in all_dates if d < dd]
        after = [d for d in all_dates if d > dd]
        return {"kind": "day", "date": dd.isoformat(), "weekday": dd.weekday(),
                "hours": round(sum(r["play_h"] for r in rows), 3), "sessions": rows, "count": len(rows),
                "games": _pt_games(rows, every=True), "cost": running_cost([s for s in _sessions() if datetime.fromtimestamp(s["start_ts"]).date() == dd]),
                "score": score, "grade": grade_of(score), "mix": mix,
                "first_ts": rows[0]["start_ts"] if rows else None, "last_ts": max(r["end_ts"] for r in rows) if rows else None,
                "notes": notes[:8], "more_notes": max(0, len(notes) - 8),
                "prev_day": before[-1].isoformat() if before else None, "next_day": after[0].isoformat() if after else None,
                "crashes": sum(_real_crash(r["crash"]) for r in rows), "records": sum(r["records"] for r in rows)}
    days = int(days or 0)
    t0 = now - days * 86400 if days else 0
    rows = [r for r in allrows if r["start_ts"] >= t0]
    sess = [s for s in _sessions() if s["start_ts"] >= t0]
    first = allrows[0]["start_ts"] if allrows else None
    span = days or ((datetime.now().date() - date_of(allrows[0])).days + 1 if allrows else 0)
    pdates = {date_of(r) for r in rows}
    score, mix = _smooth(rows)
    prev = None
    if days and first is not None and first <= now - 2 * days * 86400 + 2 * 86400:
        pr = [r for r in allrows if now - 2 * days * 86400 <= r["start_ts"] < t0]
        pc = running_cost([s for s in _sessions() if now - 2 * days * 86400 <= s["start_ts"] < t0])
        prev = {"hours": round(sum(r["play_h"] for r in pr), 3), "sessions": len(pr), "pence": pc["pence"] if pc else None,
                "days_played": len({date_of(r) for r in pr})}
    by_day = defaultdict(lambda: [0.0, 0])
    for r in rows:
        e = by_day[date_of(r)]
        e[0] += r["play_h"]
        e[1] += 1
    busiest = max(by_day.items(), key=lambda kv: kv[1][0]) if by_day else None
    long_ok = [r for r in rows if r["duration_s"] > 0]
    judged = [r for r in rows if r["counted"] and r["score"] is not None and r["play_h"] * 60 >= 5]
    smooth = max(judged, key=lambda r: (r["score"], r["play_h"])) if judged else None
    rough = min(judged, key=lambda r: (r["score"], -r["play_h"])) if len(judged) >= 2 else None
    crashes = [r for r in rows if _real_crash(r["crash"])]
    rec = []
    for s in sess:
        for x in (s.get("summary") or {}).get("records") or []:
            rec.append({"id": s["id"], "game": s["game_name"], "ts": s["start_ts"], "label": x.get("label"),
                        "value": x.get("value")})
    return {
        "kind": "period", "days": days, "span_days": span, "from_ts": t0 or first, "to_ts": now,
        # how much of the period your history actually covers (habits need a couple of weeks to mean anything)
        "covered_days": min(span, (datetime.now().date() - date_of(allrows[0])).days + 1) if allrows else 0,
        "hours": round(sum(r["play_h"] for r in rows), 3), "count": len(rows), "days_played": len(pdates),
        "prev": prev, "cost": running_cost(sess), "score": score, "grade": grade_of(score), "mix": mix,
        "games": _pt_games(rows), "when": _spread(rows), "streak": _streaks(set(all_dates), pdates),
        "longest": _pt_brief(max(long_ok, key=lambda r: r["duration_s"])) if long_ok else None,
        "smoothest": _pt_brief(smooth) if smooth else None,
        "roughest": _pt_brief(rough) if rough and rough["score"] < 75 and rough is not smooth else None,
        "busiest": {"date": busiest[0].isoformat(), "hours": round(busiest[1][0], 3), "sessions": busiest[1][1]} if busiest else None,
        "crashes": len(crashes), "driver_resets": sum(1 for r in crashes if r["crash"] == "gpu_driver_reset"),
        "mod_crashes": sum(1 for r in rows if r["crash"] == "mod_crash"), "whea": sum(r["whea"] for r in rows),
        "last_crash": _pt_brief(crashes[-1]) | {"crash": crashes[-1]["crash"]} if crashes else None,
        "records": len(rec), "last_record": rec[-1] if rec else None,
        "periods": list(PT_PERIODS), "has_history": bool(allrows),
    }


def milestones_view():
    from . import milestones
    rows = _sessions()
    res = milestones.compute(rows)
    names = {s["game_key"]: s["game_name"] for s in rows}
    for e in res["earned"]:
        if e.get("game_key"):
            e["art"] = art.urls(e["game_key"])
            e["game"] = names.get(e["game_key"])
    for g in res.get("games", []):
        g["name"] = names.get(g["key"])
        g["art"] = art.urls(g["key"])
    return res


# ------------------------------------------------------------------ compare
def _slice_series(t_arr, v_arr, t0, t1, max_pts=360):
    """Slice a (t, v) time series to [t0, t1], shift to start at 0, and downsample cleanly to <= max_pts."""
    if not t_arr or not v_arr:
        return None
    n = min(len(t_arr), len(v_arr))
    pts = [(t_arr[i] - t0, v_arr[i]) for i in range(n) if t0 <= t_arr[i] <= t1 and v_arr[i] is not None]
    if len(pts) < 2:
        return None
    if len(pts) > max_pts:
        step = len(pts) / max_pts
        out = []
        for k in range(max_pts):
            i0 = int(k * step)
            i1 = max(i0 + 1, int((k + 1) * step))
            seg = pts[i0:i1]
            out.append((round(sum(p[0] for p in seg) / len(seg), 2),
                        round(sum(p[1] for p in seg) / len(seg), 2)))
        pts = out
    else:
        pts = [(round(t, 2), round(v, 2) if isinstance(v, float) else v) for t, v in pts]
    return {"t": [p[0] for p in pts], "v": [p[1] for p in pts]}


def _compare_series(ts, t0, t1):
    """Compact overlaid channels for the Compare page, aligned to start at t=0."""
    out = {}
    fr = (ts or {}).get("frames") or {}
    se = (ts or {}).get("sensors") or {}
    if fr.get("t"):
        for k, src in (("fps", "fps"), ("ft", "ft_med")):
            s = _slice_series(fr["t"], fr.get(src), t0, t1)
            if s:
                out[k] = s
    if se.get("t"):
        clk_key = "gpu_clock" if (se.get("gpu_clock") and any(v is not None for v in se["gpu_clock"])) else "gpu_eff_clock"
        for k, src in (("gpu_clock", clk_key), ("gpu_power", "gpu_power"),
                       ("gpu_temp", "gpu_temp"), ("gpu_mem_temp", "gpu_mem_temp"), ("cpu_temp", "cpu_temp")):
            s = _slice_series(se["t"], se.get(src), t0, t1)
            if s:
                out[k] = s
    return out or None


def compare(ids, load_timeseries):
    items = []
    for raw in ids[:4]:
        sid, _, seg = raw.partition("#")
        s = store.get_session(sid)
        if not s:
            continue
        sm = s.get("summary") or {}
        ts = load_timeseries(s) or {}
        fr = ts.get("frames") or {}
        win = sm.get("window") or {}
        disp = sm.get("display") or {}
        it = {"id": raw, "session_id": sid, "game": s["game_name"], "game_key": s["game_key"], "profile": s["profile"],
              "start_ts": s["start_ts"], "duration_s": s["duration_s"], "art": art.urls(s["game_key"]),
              "m": km(s), "pct_curve": fr.get("pct_curve"), "hist": fr.get("hist"),
              "fingerprint": sm.get("fingerprint"), "context": s.get("context") or {}, "label": None,
              "display_hz": disp.get("hz")}
        if seg != "":
            segs = sm.get("segments") or []
            try:
                sg = segs[int(seg)]
            except (ValueError, IndexError):
                continue
            f = sg.get("frames") or {}
            it["label"] = sg.get("name")
            it["segment"] = sg
            it["m"] = dict(it["m"], avg_fps=f.get("avg_fps"), p1_fps=f.get("p1_low_fps"), p01_fps=f.get("p01_low_fps"),
                           score=f.get("score"), hitches_pm=f.get("hitches_per_min"), big_hitches=f.get("big_hitches"),
                           gpu_bound_pct=f.get("gpu_bound_pct"),
                           gpu_power=((sg.get("sensors") or {}).get("gpu_power") or {}).get("avg"),
                           gpu_clock_load=((sg.get("sensors") or {}).get("gpu_clock") or (sg.get("sensors") or {}).get("gpu_eff_clock") or {}).get("avg"))
            it["pct_curve"] = None
            it["hist"] = None
            s0, s1 = float(sg.get("t0", 0)), float(sg.get("t1", 0))
            it["series"] = _compare_series(ts, s0, s1)
            it["series_duration_s"] = round(max(0.0, s1 - s0), 1)
        else:
            s0 = float(win.get("t0", 0) or 0)
            s1 = float(win.get("t1") or s.get("duration_s") or 0)
            if s1 <= s0:
                s0, s1 = 0.0, float(s.get("duration_s") or 0)
            it["series"] = _compare_series(ts, s0, s1)
            it["series_duration_s"] = round(max(0.0, s1 - s0), 1)
        items.append(it)
    return {"items": items}


# ------------------------------------------------------------------ efficiency: power to hold a frame cap
EFF_KEYS = ("gpu_power", "cpu_power", "gpu_clock_load", "gpu_voltage_load", "gpu_busy_pct", "p1_fps", "avg_fps", "score",
            "fps_per_w", "j_per_frame", "gpu_temp_load", "pc_w", "pence_ph")


def _cap_clusters(items):
    """Group (cap, session) pairs whose caps are within 3% of each other (138 and 139 fps are the same cap)."""
    out = []
    for cap, s in sorted(items, key=lambda x: x[0]):
        if out and cap <= out[-1]["lo"] * 1.03 + 0.5:
            out[-1]["ss"].append(s)
            out[-1]["caps"].append(cap)
        else:
            out.append({"lo": cap, "ss": [s], "caps": [cap]})
    return out


def _fg_factor(s):
    """1 = no frame generation, else 2/3/4 (frames shown per frame rendered)."""
    fg = ((s.get("summary") or {}).get("frames") or {}).get("frame_gen") or {}
    if not fg:
        return 1
    try:
        return max(2, int(round(float(fg.get("factor") or 2))))
    except (TypeError, ValueError):
        return 2


def _mods(s):
    return tuple(sorted((s.get("context") or {}).get("mods_detected") or []))


def _cv(vals):
    v = [x for x in vals if x]
    if len(v) < 2:
        return None
    return statistics.stdev(v) / statistics.mean(v)


ASSUMED_CV = 0.08      # session-to-session spread assumed for a profile with one session (seen: 5-10% in one game)


def _confidence(g, best, ref, per):
    """Is the head-to-head gap something the profiles can cause? Compares the measured gap with (a) what the two
    profiles' load voltages predict (GPU power goes with voltage squared, so a lower-voltage profile does more frames
    per watt, or holds a cap for fewer watts) and (b) how much this game's sessions vary on their own.
    verdict: real / same (within the noise) / unexplained (bigger or the other way round from what the profiles can
    do: the sessions differ in scene, settings or mods) / few (fewer than 2 sessions on one of them)."""
    capped = g["capped"]
    measured = g.get("saving_pct") if capped else g.get("eff_gain_pct")
    if measured is None:
        return
    key = "gpu_power" if capped else "fps_per_w"
    nb, nr = len(per[best["profile"]]), len(per[ref["profile"]])
    cvb = _cv([km(s)[key] for s in per[best["profile"]]])
    cvr = _cv([km(s)[key] for s in per[ref["profile"]]])
    noise = math.sqrt(((cvb if cvb is not None else ASSUMED_CV) ** 2) / nb
                      + ((cvr if cvr is not None else ASSUMED_CV) ** 2) / nr) * 100
    vb, vr = best.get("gpu_voltage_load"), ref.get("gpu_voltage_load")
    expected = None
    if vb and vr:
        expected = ((vr / vb) ** 2 - 1) * 100 if not capped else (1 - (vb / vr) ** 2) * 100
    if min(nb, nr) < 2:
        verdict = "few"
    elif expected is not None and abs(measured - expected) > max(4.0, 2.5 * noise):
        verdict = "unexplained"
    elif abs(measured) < max(2.0, 2.0 * noise):
        verdict = "same"
    else:
        verdict = "real"
    g.update(verdict=verdict, measured_pct=round(measured, 1), noise_pct=round(noise, 1),
             expected_pct=round(expected, 1) if expected is not None else None,
             clk_diff_pct=round(((best.get("gpu_clock_load") or 0) / ref["gpu_clock_load"] - 1) * 100, 1)
             if ref.get("gpu_clock_load") else None)


def efficiency(game_key=None):
    """Most of your games run at a frame cap, so the useful number is the power each profile needs to hold it.
    Groups: game x frame generation (off / 2x / 3x / 4x) x mods found x cap (or uncapped), so only like-for-like
    sessions are compared. Uncapped, only sessions where the GPU set the frame rate count: when the CPU or the scene
    did, fps per watt measures where you were, not the profile. Within a group each profile gets medians of its
    sessions; 'best' is the lowest GPU power among profiles whose 1% lows held up (within 3% of the best), and the
    head-to-head carries a verdict on whether the profiles can explain the gap (_confidence)."""
    rows = perf_by_game([s for s in _sessions(game_key) if counted(s)])
    by = defaultdict(list)
    for s in rows:
        m = km(s)
        if m["gpu_power"] and m["avg_fps"]:
            by[(s["game_key"], _fg_factor(s), _mods(s))].append((s, m))
    groups, skipped = [], []
    for (gk, fgx, mods), items in by.items():
        fg = fgx > 1
        capped = [(m["cap_fps"], s) for s, m in items if m["capped"] and m["cap_fps"]]
        loose_all = [(s, m) for s, m in items if not (m["capped"] and m["cap_fps"])]
        loose = [s for s, m in loose_all if m["limiter"] == "gpu"]
        not_gpu = len(loose_all) - len(loose)
        if not_gpu and not loose:
            skipped.append({"game_key": gk, "game": loose_all[-1][0]["game_name"], "frame_gen": fg, "fg_factor": fgx,
                            "mods": list(mods), "sessions": not_gpu, "reason": "not_gpu_bound"})
        parts = [(round(statistics.median(c["caps"])), c["ss"]) for c in _cap_clusters(capped)]
        if loose:
            parts.append((None, loose))
        for cap, ss in parts:
            per = defaultdict(list)
            for s in ss:
                per[s["profile"] or "Default"].append(s)
            profs = []
            for p, pss in per.items():
                ms = [km(s) for s in pss]
                r = {"profile": p, "sessions": len(pss), "hours": round(sum(m["play_h"] for m in ms), 2),
                     "ids": [s["id"] for s in pss][-6:]}
                for k in EFF_KEYS:
                    r[k] = _med([m[k] for m in ms])
                profs.append(r)
            if cap is not None:
                best_p1 = max((r["p1_fps"] or 0) for r in profs)
                ok = [r for r in profs if r["gpu_power"] and (r["p1_fps"] or 0) >= best_p1 * 0.97]
                best = min(ok, key=lambda r: r["gpu_power"]) if ok else None
                profs.sort(key=lambda r: r["gpu_power"] or 1e9)
            else:
                ok = [r for r in profs if r["fps_per_w"]]
                best = max(ok, key=lambda r: r["fps_per_w"]) if ok else None
                profs.sort(key=lambda r: -(r["fps_per_w"] or 0))
            ref = None
            if best and len(profs) > 1:
                stock = [r for r in profs if "stock" in r["profile"].lower() and r is not best]
                ref = stock[0] if stock else max((r for r in profs if r is not best and r["gpu_power"]),
                                                 key=lambda r: r["gpu_power"], default=None)
            g = {"game_key": gk, "game": ss[-1]["game_name"], "frame_gen": fg, "fg_factor": fgx, "mods": list(mods),
                 "cap": cap, "capped": cap is not None, "sessions": len(ss), "profiles": profs,
                 "best": best["profile"] if best else None, "last_ts": max(s["start_ts"] for s in ss)}
            if cap is None and not_gpu:
                g["left_out_not_gpu"] = not_gpu
            if best and ref and best["gpu_power"] and ref["gpu_power"]:
                g["vs"] = ref["profile"]
                g["p1_change_pct"] = round(((best["p1_fps"] or 0) / ref["p1_fps"] - 1) * 100, 1) if ref.get("p1_fps") else None
                if cap is not None:
                    g["saving_w"] = round(ref["gpu_power"] - best["gpu_power"], 1)
                    g["saving_pct"] = round((1 - best["gpu_power"] / ref["gpu_power"]) * 100, 1)
                elif ref.get("fps_per_w"):
                    g["eff_gain_pct"] = round((best["fps_per_w"] / ref["fps_per_w"] - 1) * 100, 1)
                per_p = defaultdict(list)
                for s in ss:
                    per_p[s["profile"] or "Default"].append(s)
                try:
                    _confidence(g, best, ref, per_p)
                except Exception:
                    pass
            groups.append(g)
    groups.sort(key=lambda g: (len(g["profiles"]) < 2, not g["capped"], -g["last_ts"]))
    return {"groups": groups, "skipped": skipped}


def cap_context(s):
    """For one session: the power it needed at its cap, against the other sessions at the same cap in this game."""
    m = km(s)
    if not (m["capped"] and m["cap_fps"] and m["gpu_power"]):
        return None
    for g in efficiency(s["game_key"])["groups"]:
        if (g["capped"] and g.get("fg_factor", 2 if g["frame_gen"] else 1) == _fg_factor(s)
                and tuple(g.get("mods") or []) == _mods(s) and abs(g["cap"] - m["cap_fps"]) <= max(2, g["cap"] * 0.03)):
            allw = [r["gpu_power"] for r in g["profiles"] if r["gpu_power"]]
            best = next((r for r in g["profiles"] if r["profile"] == g["best"]), None)
            return {"cap": g["cap"], "gpu_power": round(m["gpu_power"]), "gpu_busy_pct": m["gpu_busy_pct"],
                    "j_per_frame": m["j_per_frame"], "group_sessions": g["sessions"], "profiles": len(g["profiles"]),
                    "best_profile": g["best"], "best_w": round(best["gpu_power"]) if best and best["gpu_power"] else None,
                    "median_w": round(statistics.median(allw)) if allw else None}
    return None
