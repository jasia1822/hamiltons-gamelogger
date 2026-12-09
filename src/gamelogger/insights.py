"""Plain-English findings for one session, plus a one-paragraph headline.
Levels: critical, serious, warning, record, good, info."""
from . import hwlimits

ORDER = {"critical": 0, "serious": 1, "warning": 2, "record": 3, "good": 4, "info": 5}


def _pct(a, b):
    return (a / b - 1) * 100 if a is not None and b else None


def build(summary, base=None, profile_base=None, ctx=None):
    out = []
    ctx = ctx or {}
    f = summary.get("frames") or {}
    m = (summary.get("sensors") or {}).get("metrics", {})
    ev = summary.get("events") or {}

    def add(level, title, detail="", key=None):
        out.append({"level": level, "title": title, "detail": detail, "key": key or title})

    def mv(k, field="max"):
        return (m.get(k) or {}).get(field)

    # ---- stability
    crash = ev.get("crash")
    if crash:
        names = {"game_crash": "Game crashed", "game_hang": "Game stopped responding",
                 "gpu_driver_reset": "GPU driver crashed and reset", "system_crash": "PC crashed or lost power",
                 "crash_reporter": "The game's crash reporter opened"}
        mod, blame = crash.get("module"), crash.get("blame")
        when = " while it was closing" if crash.get("on_exit") else ""
        if blame == "mod":
            add("serious", f"Game crashed{when}, in a mod ({mod})",
                f"Windows logged the crash in {mod}, which belongs to a mod (ReShade add-on, plugin or proxy DLL), "
                "not to the game or the graphics driver. It isn't counted against your overclock profile. "
                "If it keeps happening, update or remove that mod.", "crash")
        else:
            hint = ""
            if crash["type"] in ("gpu_driver_reset", "system_crash") or blame == "driver":
                hint = " That's the classic sign of an unstable GPU core/memory offset or undervolt point."
            elif crash["type"] in ("game_crash", "crash_reporter"):
                hint = " Could be the game itself, but if it keeps happening on one profile only, suspect the overclock."
            if mod:
                det = f"Windows logged the crash in {mod}{' (the graphics driver)' if blame == 'driver' else ''}."
            else:
                det = (crash.get("detail") or "").strip().split("\r\n")[0].split("\n")[0]
                if det and not det.endswith((".", "!", "?")):
                    det += "."
            title = names.get(crash["type"], "Crash") + (when if crash["type"] in ("game_crash", "crash_reporter") else "")
            cv = summary.get("crash_vf")
            if cv and cv.get("v"):
                det += (f" The GPU was running {cv['clk']:,.0f} MHz at {cv['v']:.3f} V" +
                        (f" ({cv['w']:.0f} W)" if cv.get("w") else "") + " just before: that point is marked on the "
                        "voltage and clock charts in the Overclock lab.")
            add("critical", title, (det + hint).strip(), "crash")
    if ev.get("interrupted") and not crash:
        add("info", "Session was cut short",
            "GameLogger stopped before the game closed (turned off, sign-out, restart or power loss). Everything up to that point is kept.")
    live = summary.get("alerts") or []
    live_whea = sum(int(a.get("value") or 0) for a in live if a.get("kind") == "whea")
    if ev.get("whea") or live_whea:
        n = max(ev.get("whea") or 0, live_whea)
        when = [a for a in live if a.get("kind") == "whea" and a.get("t") is not None]
        at = (f" The first was at {int(when[0]['t'] // 60)}:{int(when[0]['t'] % 60):02d}." if when else "")
        add("serious", f"{n} WHEA hardware error{'s' if n > 1 else ''} while playing",
            "Corrected or uncorrected CPU, memory or PCIe errors. With an overclock, undervolt or tight RAM timings, "
            "these usually mean a core or memory setting is on the edge." + at, "whea")
    mine = [a for a in live if a.get("kind") == "custom"]
    if mine:
        by = {}
        for a in mine:
            by.setdefault(a.get("rule") or a.get("sensor"), []).append(a)
        for lst in by.values():
            a = max(lst, key=lambda x: x["value"]) if lst[0].get("op", ">") == ">" else min(lst, key=lambda x: x["value"])
            t = lst[0].get("t")
            word = "above" if a.get("op", ">") == ">" else "below"
            add("warning", f"Your alert: {a['sensor']} went {word} {a['limit']:g} {a['unit']}" + (f" ({len(lst)} times)" if len(lst) > 1 else ""),
                f"{'Peaked' if word == 'above' else 'Dropped'} at {a['value']:g} {a['unit']}" +
                (f", first at {int(t // 60)}:{int(t % 60):02d}" if t is not None else "") + ". You set this limit in Settings, Alerts.",
                "alert_" + str(a.get("rule")))

    # ---- profile recognition
    pa = summary.get("profile_auto")
    if pa:
        add("info", f"Tagged as “{pa['to']}” automatically",
            f"The active profile was “{pa['from']}”, but the hardware behaved like “{pa['to']}” ({pa['why']}). "
            "Change it on this page if that's wrong.", "profile_auto")
    pm = summary.get("profile_mismatch")
    if pm:
        add("warning", f"Settings don't look like “{pm['profile']}”",
            f"Measured {pm['why']}, which matches none of your saved profiles. If you changed your overclock, "
            "save it as a new profile and re-tag this session.", "profile_mismatch")

    # ---- records
    for r in summary.get("records") or []:
        add("record", f"Personal best {r['label']} for this game",
            f"{r['value']:.0f} vs your previous best of {r['previous']:.0f}.", f"record_{r['key']}")

    # ---- frame generation
    fg = (f or {}).get("frame_gen")
    if fg:
        add("info", f"Frame generation was on ({fg['factor']:.0f}x)",
            f"The game rendered about {fg['render_fps']:.0f} fps and showed {f['avg_fps']:.0f}. Lows, hitches and "
            "smoothness are measured on the real rendered frames, so they show how the game itself ran.", "frame_gen")

    # ---- smoothness
    if f:
        hpm, big = f.get("hitches_per_min") or 0, f.get("big_hitches") or 0
        sc = f.get("score")
        if sc is not None and sc >= 90:
            add("good", "Very smooth run", f"Smoothness {sc:.0f}/100: steady frame pacing and almost no hitches.")
        if hpm >= 5:
            add("warning", f"Noticeable stutter: {hpm:.1f} hitches a minute",
                "Frames regularly took twice as long as the ones around them. " + (
                    "See below for what was behind it." if (f.get("stutter") or {}).get("main") not in (None, "mixed")
                    else "Usual causes: shader compilation, streaming while moving through the world, or something "
                         "running in the background."), "stutter")
        elif hpm >= 1.5:
            add("info", f"Some stutter: {hpm:.1f} hitches a minute", key="stutter")
        if big >= 10:
            add("warning", f"{big} frames took 50 ms or longer", "Those are visible freezes, not just micro-stutter.", "freezes")
        # did the hitches keep time with something? (frames.rhythm)
        rh = f.get("rhythm") or {}
        pl, bt = rh.get("poll") or {}, rh.get("scan") or {}
        poll_s = f"{pl['period']:.0f} s" if pl.get("period", 0) >= 0.95 and abs(pl["period"] - round(pl["period"])) < 0.05 \
            else f"{pl.get('period', 0):.1f} s"
        other_beat = bt.get("beat") and bt.get("r", 0) > pl.get("r", 0) and pl.get("period") \
            and abs(bt["period"] / pl["period"] - 1) > 0.03
        if pl.get("beat") and not other_beat:
            add("warning", "Hitches lined up with HWiNFO's sensor polling",
                f"Many of the {pl['events']} stutter moments fell at the same point in HWiNFO's polling cycle (every {poll_s}), "
                "so reading one of its sensors is briefly freezing the game. Usual culprits: drive S.M.A.R.T., "
                "DIMM/SPD, the motherboard EC and USB devices. Disable those in HWiNFO's sensor settings or poll less "
                "often; Check setup lists the risky ones it can see.", "rhythm")
        elif bt.get("beat"):
            mult = pl.get("period") and bt["period"] / pl["period"]
            also = (f" It's a multiple of HWiNFO's {poll_s} polling, so a sensor HWiNFO reads every few cycles is "
                    "a suspect too." if mult and mult > 1.5 and abs(mult - round(mult)) < 0.03 else "")
            add("warning", f"Hitches came at a steady beat, about every {bt['period']:.1f} s",
                "Something running on a timer is the likely cause: RGB, fan-control or monitoring software, or a "
                "background task in the game. Closing background apps one at a time will find it." + also, "rhythm")
        elif hpm >= 1.5 and pl.get("events", 0) >= 20 and pl.get("p", 0) > 0.1:
            add("info", "The hitches weren't caused by sensor logging",
                f"Checked {pl['events']} stutter moments against HWiNFO's polling (every {poll_s}): they fell at random "
                "points in the cycle, so they came from somewhere else.", "rhythm")
        lim = f.get("limiter")
        if lim == "gpu":
            add("info", f"GPU-bound ({f.get('gpu_bound_pct', 0):.0f}% of frames)",
                "The GPU set the pace. GPU overclocks, the upscaler mode (DLSS, FSR or XeSS) and graphics settings move FPS here.", "limiter")
        elif lim == "cpu":
            add("info", f"CPU-limited (the GPU was fully busy on only {f.get('gpu_bound_pct', 0):.0f}% of frames)",
                "The GPU kept waiting for the game's CPU work, so GPU overclocking won't help much. Frame generation, "
                "CPU/RAM tuning or lowering CPU-heavy settings (crowds, draw distance) will.", "limiter")
        elif lim == "fps_cap":
            add("info", f"Frame rate capped at about {f.get('cap_fps')} fps",
                "A limiter (in-game, Reflex or V-Sync) held the frame rate, so compare power, temperatures and "
                "smoothness rather than FPS.", "limiter")
        if (f.get("dropped_pct") or 0) > 10:
            add("info", f"{f['dropped_pct']:.0f}% of frames never reached the screen",
                "Usually means the frame rate is above the refresh rate with V-Sync off.", "dropped")

    # ---- against history
    if base and f.get("avg_fps"):
        d_avg, d_p1 = _pct(f.get("avg_fps"), base.get("avg_fps")), _pct(f.get("p1_low_fps"), base.get("p1_fps"))
        if d_p1 is not None and d_p1 <= -10:
            add("warning", f"1% lows {abs(d_p1):.0f}% below your usual for this game",
                f"Your typical 1% low is {base['p1_fps']:.0f} fps over {base['n']} sessions" +
                (" with this same setup." if base.get("like_for_like") else "."), "vs_usual_p1")
        elif d_p1 is not None and d_p1 >= 10 and not summary.get("records"):
            add("good", f"1% lows {d_p1:.0f}% better than your usual for this game", key="vs_usual_p1")
        if d_avg is not None and abs(d_avg) >= 8:
            add("good" if d_avg > 0 else "info", f"Average FPS {abs(d_avg):.0f}% {'above' if d_avg > 0 else 'below'} your usual",
                "Different areas of a game or different settings change this a lot - check the notes and profile "
                "before reading into it.", "vs_usual_avg")
    if profile_base and f.get("avg_fps") and profile_base.get("n", 0) >= 2:
        d = _pct(f.get("avg_fps"), profile_base.get("avg_fps"))
        if d is not None and abs(d) >= 10:
            add("info", f"{abs(d):.0f}% {'faster' if d > 0 else 'slower'} than this profile's other runs of the game",
                key="vs_profile")
    ch = summary.get("changes") or []
    vp = summary.get("vs_prev") or {}
    if ch and vp.get("p1_low_fps") is not None and abs(vp["p1_low_fps"]) >= 5:
        what = ", ".join(c["what"] for c in ch[:3])
        add("info", f"1% lows {'up' if vp['p1_low_fps'] > 0 else 'down'} {abs(vp['p1_low_fps']):.0f}% since last time",
            f"Changed since the previous session: {what}.", "changes")

    # ---- GPU limits
    lp = (m.get("lim_power") or {}).get("pct")
    lv = max((m.get("lim_rel_volt") or {}).get("pct") or 0, (m.get("lim_max_volt") or {}).get("pct") or 0)
    lt = (m.get("lim_thermal") or {}).get("pct")
    pw = mv("gpu_power", "avg")
    if lp is not None and lp >= 40:
        add("info", f"GPU at its power limit {lp:.0f}% of the time",
            (f"Averaging {pw:.0f} W. " if pw else "") + "Here the clock is set by watts, not by your offset: a better "
            "V/F curve (more MHz at the same voltage) or a higher power limit gains FPS; more offset won't.", "power_limit")
    if lv >= 40:
        add("info", f"Voltage-limited {lv:.0f}% of the time",
            "The GPU sat at the top of its voltage curve, so the clock comes straight from your offset at max voltage. "
            "This is where your offset's stability limit matters most.", "volt_limit")
    if lt is not None and lt >= 5:
        add("warning", f"GPU thermal limit active {lt:.0f}% of the time", "Clocks were pulled back because of temperature.", "thermal")

    # ---- temperatures
    gt, mt, hs, ct = mv("gpu_temp"), mv("gpu_mem_temp"), mv("gpu_hotspot"), mv("cpu_temp")
    if gt is not None and gt >= 85:
        add("warning", f"GPU core reached {gt:.0f} °C", key="gpu_temp")
    hw_gpu = (ctx or {}).get("gpu_name") if isinstance(ctx, dict) else None
    adv = hwlimits.mem_temp_advice(mt, hw_gpu) if mt is not None else None   # limits for this card's memory type
    if adv:
        add(adv[0], adv[1], adv[2] or "", "mem_temp")
    if hs is not None and hs >= 100:
        add("warning", f"GPU hot spot reached {hs:.0f} °C", key="hotspot")
    adv = hwlimits.cpu_temp_advice(ct) if ct is not None else None           # limits for this PC's CPU
    if adv:
        add(adv[0], adv[1], adv[2] or "", "cpu_temp")
    thr = (m.get("cpu_throttle") or {}).get("pct")
    if thr:
        add("serious", f"CPU thermal throttling flagged {thr:.1f}% of the time", key="cpu_throttle")

    # ---- power delivery / connector
    al = summary.get("conn_alerts") or []
    if al:
        def at(a):
            t = a.get("t")
            return f" at {int(t // 60)}:{int(t % 60):02d}" if t is not None else ""
        worst = {}
        for a in al:
            k = a["kind"] + (":" + a["side"] if a.get("side") else "")
            if k not in worst or a["value"] > worst[k]["value"]:
                worst[k] = a
        bits = [f"{a['where']} averaged {a['value']:g}% {a.get('side', 'above')} the average pin for {a.get('for_s', 60)} s{at(a)} "
                f"(limit {a['limit']:g}%)" if a["kind"] == "balance" else
                f"{a['where']} reached {a['value']:g} {a['unit']}{at(a)} (limit {a['limit']:g} {a['unit']})" for a in worst.values()]
        add("critical", f"Connector alert{'s' if len(al) > 1 else ''} while you played ({len(al)})",
            "; ".join(bits) + ". Check the 12V-2x6 cable is fully seated at both ends and not bent sharply near the plug, "
            "and look at the per-pin currents below.", "conn_alert")
    pin = mv("conn_pin_max")
    if pin is not None:
        over = mv("conn_pin_max", "over_rating_s") or 0
        if pin >= 9.8:
            add("critical", f"A 12V-2x6 pin carried {pin:.2f} A",
                "That's well over the 9.2 A per-pin rating. Check the connector is fully seated and look at the pin balance.", "pin")
        elif pin > 9.2 and over > 60:
            add("warning", f"A pin spent {over:.0f} s over the 9.2 A rating (peak {pin:.2f} A)",
                "More than a minute in total over the per-pin rating. Fine for a short benchmark; for gaming, a slightly lower "
                "power limit keeps it under.", "pin")
        elif pin > 9.2:
            add("info", f"Highest pin {pin:.2f} A, just over the 9.2 A rating for {over:.0f} s",
                "Brief peaks like this are expected on cards near their power limit and aren't a concern on their own.", "pin")
    bal = mv("conn_pin_balance", "avg")
    if bal is not None and bal >= 12:
        add("warning", f"Busiest pin averaged {bal:.1f}% above the average pin",
            "A healthy cable keeps it within a few percent. Reseat both ends of the 12V-2x6 cable; if it stays high, "
            "the cable or a contact may be wearing.", "pin_balance")
    faults = (summary.get("sensors") or {}).get("conn_faults")
    if faults:
        add("critical", "WireView raised an alarm: " + ", ".join(faults).lower(),
            "The WireView flagged this itself during the session. Check the 12V-2x6 cable is fully seated at both ends "
            "and look at the per-pin currents on the session page.", "conn_fault")
    spread = mv("conn_pin_spread")
    if spread is not None and spread >= 3:
        add("warning", f"Pin current imbalance up to {spread:.1f} A",
            "One wire carrying much more than the others can mean a poor contact. Reseat the cable.", "pin_spread")
    v16 = mv("gpu_16pin_v", "min")
    if v16 is not None and 0 < v16 < 11.6:
        add("warning", f"The graphics card's 12 V input sagged to {v16:.2f} V",
            "Under 11.6 V at the card can come from a tired or overloaded power supply, or a loose power cable.", "v16")
    cot = mv("conn_temp")
    if cot is not None and cot >= 60:
        add("warning", f"Connector temperature reached {cot:.0f} °C", key="conn_temp")

    # ---- PCIe / ReBAR
    wn, wm = ctx.get("pcie_width_now"), ctx.get("pcie_width_max")
    if wn and wm and wn < wm:
        add("serious", f"GPU running at PCIe x{wn:.0f} instead of x{wm:.0f}",
            "Half the lanes - usually a slot setting, riser or reseating issue.", "pcie_width")
    gn, gm, util = ctx.get("pcie_gen_now"), ctx.get("pcie_gen_max"), ctx.get("gpu_util_at_probe")
    if gn and gm and gn < gm and (ctx.get("pcie_under_load") or (util or 0) >= 50):
        add("warning", f"PCIe link at Gen {gn:.0f} while the GPU was busy (supports Gen {gm:.0f})",
            "Check the BIOS PCIe setting for the GPU slot.", "pcie_gen")
    if ctx.get("rebar") is False:
        add("info", "Resizable BAR is off", "Some games run a little faster with it on (BIOS: Above 4G Decoding + Re-Size BAR).", "rebar")

    # ---- what was behind the stutter (gameplay.stutter_causes)
    st = (f or {}).get("stutter") or {}
    if st and (f.get("hitches_per_min") or 0) >= 1.5 and st.get("main") not in (None, "mixed"):
        sh = st.get("shares") or {}
        warm = summary.get("warmup")
        text = {
            "streaming": ("Most stutter came with heavy disk reads",
                          f"{sh.get('disk', 0):.0f}% of the stutter moments happened while the game was reading from disk: "
                          "it's loading the world in as you move (streaming or traversal stutter). That's down to the "
                          "game engine; a faster NVMe drive helps a little, overclocks don't."),
            "cpu": ("Most stutter started on the CPU side",
                    f"In {sh.get('cpu', 0):.0f}% of the stutter moments the game thread took the extra time (the GPU "
                    "wasn't the hold-up). " + ("It's the first session since an update, so shader compilation is the "
                    "likely cause and it should fade." if warm else "Typical of shader compilation or the game loading "
                    "things in. It often fades the second time you pass through an area.")),
            "gpu": ("Most stutter was the GPU taking longer",
                    f"In {sh.get('gpu', 0):.0f}% of the stutter moments the GPU took the extra time: certain frames were "
                    "much heavier (effects, ray tracing, or memory being shuffled). If it lines up with an unstable "
                    "overclock you'd see crashes too."),
            "wait": ("Stutter came from the CPU waiting",
                     f"In {sh.get('wait', 0):.0f}% of the stutter moments the CPU was waiting rather than working: "
                     "usually the driver, the OS, or another program getting in the way. Check the background apps below."),
            "driver": ("Most stutter came with a burst of driver activity",
                       f"{sh.get('driver', 0):.0f}% of the stutter moments lined up with a CPU core being tied up by "
                       "drivers (DPCs and interrupts). Network, audio, USB and storage drivers are the usual culprits. "
                       "LatencyMon (free) names the driver; see the Driver interruptions chart below."),
        }[st["main"]]
        add("warning" if (f.get("hitches_per_min") or 0) >= 5 else "info", text[0], text[1], "stutter_cause")

    # ---- drivers holding up a CPU core (kernel.py)
    kn = summary.get("kernel") or {}
    if kn.get("bursts_per_min") is not None and (kn["bursts_per_min"] >= 1.0 or (kn.get("core_avg") or 0) >= 6):
        core = kn.get("burst_core")
        add("warning" if kn["bursts_per_min"] >= 3 else "info",
            f"Driver bursts {kn['bursts_per_min']:.1f} times a minute" + (f", mostly on core {core}" if core is not None else ""),
            f"A CPU core was tied up by drivers (DPCs and interrupts) for over {kn['threshold']:.0f}% of a quarter second "
            f"{kn['bursts']} times; the worst took {kn['core_max']:.0f}%. Usually network, audio, USB or storage drivers. "
            "If it lines up with stutter, run LatencyMon while playing to see which driver it is.", "dpc")

    # ---- first session after an update
    wu = summary.get("warmup")
    if wu and not summary.get("warmup_counted"):
        add("info", f"First session after the {wu['what'] if wu['what'].startswith(('NVIDIA', 'AMD', 'Intel')) else wu['what'].lower()} changed",
            f"{wu['what']} {wu['from']} to {wu['to']}. Games rebuild their shader caches after an update, so extra "
            "stutter here is expected. This session is left out of your averages, records and the Overclock lab "
            "(you can count it anyway from the session page).", "warmup")

    # ---- how frames reached the screen
    pres = (f or {}).get("present") or {}
    if (pres.get("composed_pct") or 0) >= 5:
        add("warning", f"Windows composited {pres['composed_pct']:.0f}% of the frames",
            "Those frames went through the desktop compositor (Composed: Flip) instead of straight to the screen, which "
            "adds about a frame of latency and can upset pacing. Usual causes: an overlay drawing on top, HDR or "
            "colour settings being switched, or the game not being in true fullscreen or optimised borderless. In "
            "Windows Settings > Display > Graphics, turn on 'Optimisations for windowed games'.", "present_mode")

    # ---- latency
    lat = (f or {}).get("latency") or {}
    if lat.get("render_ms"):
        fgx = (f or {}).get("frame_gen")
        if lat["render_ms"] >= 60:
            add("warning", f"High display latency: {lat['render_ms']:.0f} ms",
                "From the game starting a frame to it appearing on screen. " + (
                    "Frame generation adds to it; at a low base frame rate it can feel floaty." if fgx else
                    "A frame-rate cap a little below your refresh rate, or Reflex if the game has it, brings it down."),
                "latency")

    # ---- HDR brightness (hdr.py)
    h = summary.get("hdr") or {}
    hst = h.get("status")
    act = h.get("slider_action") or h.get("verdict") or ""
    px = h.get("abs_peak_nits") if h.get("abs_peak_nits") is not None else h.get("peak_max_nits")
    ar = h.get("peak_max_nits") if h.get("peak_max_nits") is not None else h.get("peak_nits")
    if hst in ("high", "low"):
        add("warning", f"HDR brightness: {act} ({px:,.0f} peak / {ar:,.0f} 0.1% vs {h['target_nits']:,} nits)",
            h.get("advice", ""), "hdr_peak")
    elif hst in ("slightly_high", "slightly_low"):
        add("info", f"HDR brightness: {act} ({px:,.0f} peak / {ar:,.0f} 0.1% vs {h['target_nits']:,} nits)",
            h.get("advice", ""), "hdr_peak")
    elif hst == "good":
        add("good", f"HDR brightness: {act} ({px:,.0f} peak / {ar:,.0f} 0.1% vs {h['target_nits']:,} nits)",
            h.get("advice", ""), "hdr_peak")
    if h.get("black_floor") == "raised":
        add("warning", f"Raised HDR black floor (~{h.get('black_nits', 0):g} nits in dark scenes)",
            "Dark scenes never reached true 0-nit black, which can make shadows look grey or washed out. "
            "Try lowering the game's HDR black-level/gamma slider or using a RenoDX/Luma HDR mod.", "hdr_black")

    # ---- the monitor and refresh rate
    disp = summary.get("display") or {}
    hz, avg = disp.get("hz"), (f or {}).get("avg_fps")
    if hz and avg and (f or {}).get("limiter") != "fps_cap" and not (f or {}).get("frame_gen") and avg > hz * 1.03:
        add("info", f"Running above your {hz} Hz refresh rate",
            f"{avg:.0f} fps on a {hz} Hz screen: frames beyond the refresh rate are never fully shown. With G-Sync/VRR, "
            f"cap at about {round(hz * 0.95)} fps to stay inside the VRR range and cut latency.", "refresh")

    # ---- other programs using the CPU while you played (hogs.compare)
    hogs_ = [h for h in summary.get("hogs") or [] if not h.get("ours")]
    total = sum(h["pct"] for h in hogs_)
    busy = {"fossilize_replay.exe": ("Steam was compiling shaders in the background",
                                     " Steam does this after a game or driver update and stops by itself. To stop it running while you play, turn off "
                                     "'Allow background processing of Vulkan shaders' in Steam, Settings, Downloads."),
            "msmpeng.exe": ("Windows Defender was scanning while you played",
                            " Adding your game library folders as Defender exclusions stops it scanning game files as they load."),
            "tiworker.exe": ("Windows Update was installing while you played", ""),
            "searchindexer.exe": ("Windows Search was indexing files while you played",
                                  " Taking your game drives out of the index (Settings, Privacy, Searching Windows) stops it."),
            "msiexec.exe": ("An installer was running while you played", ""),
            "memory compression": ("Windows was compressing RAM while you played", " That happens when memory is nearly full: close what you don't need.")}
    bad = sorted((h for h in hogs_ if h["name"] in busy and h["pct"] >= 0.5), key=lambda h: -h["pct"])
    if bad or total >= 5:
        others = [h for h in sorted(hogs_, key=lambda h: -h["pct"]) if not bad or h is not bad[0]][:3]
        if bad:
            title, tip = busy[bad[0]["name"]]
            also = ", ".join("%s %.1f%%" % (h.get("what") or h["name"], h["pct"]) for h in others[:2])
            detail = (f"It used {bad[0]['pct']:.1f}% of the whole CPU" + (f" (also busy: {also})" if also else "") +
                      ". Background work like this can cause stutter." + tip)
            add("warning", title, detail, "hogs")
        else:
            add("info", f"Other programs used {total:.0f}% of your CPU while you played",
                ", ".join(f"{h.get('what') or h['name']} {h['pct']:.1f}%" for h in others) +
                ". Background work like this can cause stutter: see Background apps below.", "hogs")

    # ---- graphics settings changed since last time
    from .gamesettings import graphics_only
    mid = graphics_only(summary.get("settings_mid"))
    if mid:
        add("info", "Graphics settings changed while you played",
            ", ".join(f"{c['name']}: {c['from_txt']} to {c['to_txt']}" for c in mid[:3]) +
            (f" and {len(mid) - 3} more" if len(mid) > 3 else "") + ". The session is a mix of both, so it's left out of "
            "the settings comparison on the game page.", "settings_mid")
    sc = graphics_only(summary.get("settings_changes"))
    if sc:
        add("info", f"{len(sc)} graphics setting{'s' if len(sc) != 1 else ''} changed since last time",
            ", ".join(f"{c['name']}: {c['from_txt']} to {c['to_txt']}" for c in sc[:4]) +
            (f" and {len(sc) - 4} more" if len(sc) > 4 else "") + ". So this session isn't a like-for-like comparison with the last one.",
            "settings")

    # ---- memory
    vram, vtot = mv("gpu_vram"), ctx.get("vram_total_mb")
    if vram is not None and vtot and vram >= vtot * 0.94:
        add("warning", f"VRAM nearly full ({vram / 1024:.1f} of {vtot / 1024:.0f} GB)",
            "Running out of video memory causes hitching. Lower the texture setting or trim mod packs.", "vram")
    rl = mv("ram_load")
    if rl is not None and rl >= 90:
        add("warning", f"System RAM {rl:.0f}% full", "The game may be paging to disk. Close background apps.", "ram")

    out.sort(key=lambda i: ORDER.get(i["level"], 9))
    return out


def headline(summary, ctx=None, game=None):
    f = summary.get("frames") or {}
    m = (summary.get("sensors") or {}).get("metrics", {})
    ev = summary.get("events") or {}
    crash = ev.get("crash")
    parts = []
    if f.get("avg_fps"):
        feel = {"Excellent": "Very smooth", "Good": "Smooth", "Fair": "Slightly uneven", "Rough": "Stuttery"}.get(f.get("grade"), "")
        lim = {"gpu": "GPU-bound", "cpu": "CPU-limited", "fps_cap": f"capped at {f.get('cap_fps')} fps",
               "mixed": "mixed CPU/GPU-bound"}.get(f.get("limiter"), "")
        desc = ", ".join(x for x in (feel, lim) if x)
        parts.append(f"{desc[:1].upper() + desc[1:] if desc else 'Session'}: {f['avg_fps']:.0f} fps average, 1% lows {f['p1_low_fps']:.0f}.")
    if crash and crash.get("blame") == "mod":
        parts.append(f"A mod ({crash.get('module')}) crashed the game{' as it closed' if crash.get('on_exit') else ''}.")
    elif crash and crash.get("on_exit") and crash.get("type") in ("game_crash", "crash_reporter"):
        parts.append("It crashed as it closed.")
    elif crash and crash.get("type") in ("game_crash", "gpu_driver_reset", "system_crash", "crash_reporter", "game_hang"):
        parts.append({"game_crash": "It ended in a crash.", "gpu_driver_reset": "The GPU driver crashed during the session.",
                      "system_crash": "The PC went down during the session.", "crash_reporter": "It ended in a crash.",
                      "game_hang": "The game stopped responding."}[crash["type"]])
    hpm = f.get("hitches_per_min") or 0
    lp = (m.get("lim_power") or {}).get("pct") or 0
    lv = max((m.get("lim_rel_volt") or {}).get("pct") or 0, (m.get("lim_max_volt") or {}).get("pct") or 0)
    clk = (m.get("gpu_clock") or m.get("gpu_eff_clock") or {}).get("load_avg")
    pl = (ctx or {}).get("power_limit_w")
    if hpm >= 3 and f.get("grade") in ("Fair", "Rough"):
        parts.append(f"Stutter was the main issue, with {hpm:.1f} hitches a minute.")
    elif hpm >= 3:
        parts.append(f"There was some stutter ({hpm:.1f} hitches a minute).")
    elif f.get("limiter") == "cpu":
        parts.append("The GPU was often waiting on the CPU, so GPU tuning won't change much here.")
    elif lp >= 40 and clk:
        parts.append(f"The GPU sat at its {f'{pl:.0f} W ' if pl else ''}power limit {lp:.0f}% of the time, averaging {clk:,.0f} MHz.")
    elif lv >= 40 and clk:
        parts.append(f"The GPU ran at the top of its voltage curve {lv:.0f}% of the time, averaging {clk:,.0f} MHz.")
    temps = [(lab, (m.get(k) or {}).get("max")) for lab, k in (("GPU", "gpu_temp"), ("memory", "gpu_mem_temp"), ("CPU", "cpu_temp"))]
    temps = [(lab, v) for lab, v in temps if v is not None]
    if temps and len(parts) < 3:
        hot = ((m.get("gpu_mem_temp") or {}).get("max") or 0) >= 94 or ((m.get("cpu_temp") or {}).get("max") or 0) >= 88 or \
              ((m.get("gpu_temp") or {}).get("max") or 0) >= 83
        listing = ", ".join(f"{lab} {v:.0f} °C" for lab, v in temps)
        parts.append(f"{'Temperatures ran warm' if hot else 'Temperatures stayed comfortable'} (peaks: {listing}).")
    if not parts:
        parts.append("Sensor data logged for this session.")
    return " ".join(parts)
