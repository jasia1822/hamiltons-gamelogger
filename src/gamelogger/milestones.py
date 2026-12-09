"""Milestones worked out from the session history: play time, crash-free streaks per overclock profile, smooth
sessions, marathons and streaks of days. Nothing is stored - they're recomputed from the sessions, so deleting or
re-tagging a session moves them too. compute() also returns progress towards the next one in each line."""
from datetime import datetime, timedelta

HOURS = (1, 5, 10, 25, 50, 100, 250, 500, 1000, 2000)
GAME_HOURS = (5, 10, 25, 50, 100, 200, 500)
SESSIONS = (10, 25, 50, 100, 250, 500, 1000)
STABLE = (5, 10, 25, 50, 100, 250, 500)
EXCELLENT = (1, 10, 25, 50, 100, 250)
MARATHON = (2, 3, 4, 6)
STREAK = (3, 7, 14, 30, 60)


def _play_h(s):
    return max(0.0, (s.get("play_s") or s.get("duration_s") or 0)) / 3600.0


def _counts_as_crash(s):
    return s.get("crash_type") and s["crash_type"] not in ("interrupted", "mod_crash")


def _next(th, value):
    return next((t for t in th if t > value), None)


def compute(rows, now=None):
    rows = sorted(rows, key=lambda s: s["start_ts"])
    earned, nxt = [], []

    def add(key, title, detail, s, kind, game=True):
        earned.append({"key": key, "title": title, "detail": detail, "ts": s.get("end_ts") or s["start_ts"],
                       "session_id": s["id"], "kind": kind, "game_key": s.get("game_key") if game else None})

    total, n_sess, n_exc, longest = 0.0, 0, 0, 0.0
    per_game, game_exc = {}, set()
    streak = {}                                     # profile -> [hours crash-free, streak start ts]
    for s in rows:
        h = _play_h(s)
        longest = max(longest, h)
        n_sess += 1
        before = total
        total += h
        for t in HOURS:
            if before < t <= total:
                add(f"hours_{t}", f"{t} hour{'s' if t != 1 else ''} played", "Across all your games", s, "time", game=False)
        if n_sess in SESSIONS:
            add(f"sessions_{n_sess}", f"{n_sess} sessions recorded", "", s, "time", game=False)
        g = per_game.get(s["game_key"], 0.0)
        per_game[s["game_key"]] = g + h
        for t in GAME_HOURS:
            if g < t <= g + h:
                add(f"game_{s['game_key']}_{t}", f"{t} hours in {s.get('game_name')}", "", s, "game")
        for t in MARATHON:
            if h >= t and not any(e["key"] == f"marathon_{t}" for e in earned):
                add(f"marathon_{t}", f"A {t}-hour session", s.get("game_name") or "", s, "time")
        grade = ((s.get("summary") or {}).get("frames") or {}).get("grade")
        if grade == "Excellent" and not s.get("excluded"):
            n_exc += 1
            if n_exc in EXCELLENT:
                add(f"excellent_{n_exc}", "First Excellent session" if n_exc == 1 else f"{n_exc} Excellent sessions",
                    s.get("game_name") or "", s, "smooth")
            if s["game_key"] not in game_exc:
                game_exc.add(s["game_key"])
                if n_exc > 1:
                    add(f"excellent_game_{s['game_key']}", f"First Excellent session in {s.get('game_name')}", "", s, "smooth")
        p = s.get("profile") or "Default"
        st = streak.setdefault(p, [0.0, s["start_ts"]])
        if _counts_as_crash(s):
            streak[p] = [0.0, s.get("end_ts") or s["start_ts"]]
        else:
            b = st[0]
            st[0] += h
            for t in STABLE:
                if b < t <= st[0]:
                    add(f"stable_{p}_{t}_{int(st[1])}", f"{t} hours crash-free on {p}",
                        "Every game on this profile, without a crash", s, "stable", game=False)
    # days in a row
    days = sorted({datetime.fromtimestamp(s["start_ts"]).date() for s in rows})
    run, best_run = 0, 0
    for i, d in enumerate(days):
        run = run + 1 if i and d - days[i - 1] == timedelta(days=1) else 1
        for t in STREAK:
            if run == t:
                s = next(x for x in reversed(rows) if datetime.fromtimestamp(x["start_ts"]).date() == d)
                add(f"streak_{t}_{d.isoformat()}", f"Played {t} days in a row", "", s, "time", game=False)
        best_run = max(best_run, run)

    # what's next
    if _next(HOURS, total):
        nxt.append({"title": f"{_next(HOURS, total)} hours played", "value": round(total, 1), "goal": _next(HOURS, total), "unit": "h"})
    if _next(SESSIONS, n_sess):
        nxt.append({"title": f"{_next(SESSIONS, n_sess)} sessions recorded", "value": n_sess, "goal": _next(SESSIONS, n_sess), "unit": ""})
    for p, (hrs, _) in sorted(streak.items(), key=lambda kv: -kv[1][0])[:2]:
        if _next(STABLE, hrs):
            nxt.append({"title": f"{_next(STABLE, hrs)} hours crash-free on {p}", "value": round(hrs, 1),
                        "goal": _next(STABLE, hrs), "unit": "h"})
    if _next(EXCELLENT, n_exc):
        nxt.append({"title": "First Excellent session" if n_exc == 0 else f"{_next(EXCELLENT, n_exc)} Excellent sessions",
                    "value": n_exc, "goal": _next(EXCELLENT, n_exc), "unit": ""})
    earned.sort(key=lambda e: e["ts"], reverse=True)
    # current run of days: still alive if the last day played was today or yesterday
    today = (datetime.fromtimestamp(now) if now else datetime.now()).date()
    current_run = run if days and (today - days[-1]).days <= 1 else 0
    return {"earned": earned, "next": nxt,
            "totals": {"hours": round(total, 1), "sessions": n_sess, "excellent": n_exc, "best_streak_days": best_run,
                       "current_streak_days": current_run, "longest_h": round(longest, 2)},
            # extra detail for the trophy cabinet page (older dashboards simply ignore it)
            "games": [{"key": k, "hours": round(v, 2)} for k, v in sorted(per_game.items(), key=lambda kv: -kv[1])],
            "profiles": [{"profile": p, "hours": round(v[0], 2)} for p, v in sorted(streak.items(), key=lambda kv: -kv[1][0])],
            "ladders": {"hours": HOURS, "game_hours": GAME_HOURS, "sessions": SESSIONS, "stable": STABLE,
                        "excellent": EXCELLENT, "marathon": MARATHON, "streak": STREAK}}


def new_for(before_rows, after_rows):
    """Milestones the latest session brought (for the notification)."""
    old = {e["key"] for e in compute(before_rows)["earned"]}
    return [e for e in compute(after_rows)["earned"] if e["key"] not in old]
