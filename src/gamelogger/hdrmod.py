"""Read-only RenoDX and Luma HDR mod detector & config parser.

Scans a game's install folder (never writes anything) to find:
  - RenoDX addons (renodx*.addon*) and [renodx] / [renodx-preset*] settings in ReShade.ini
  - Luma HDR addons (Luma*.addon*) and [Luma] settings in ReShade.ini
  - ReShade HDR overlay brightness & disabled addon status
"""
import logging
import os
import re

log = logging.getLogger("gamelogger.hdrmod")

TONEMAP_TYPES = {
    "0": "Vanilla / None",
    "1": "None (Clip)",
    "2": "ACES",
    "3": "RenoDRT",
    "4": "Reinhard / Hermite",
}


def _parse_ini_sections(path):
    """Loose INI reader tolerant of ReShade's commas/duplicate keys."""
    sections = {}
    cur = ""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith((";", "#")):
                    continue
                if line.startswith("[") and line.endswith("]"):
                    cur = line[1:-1].strip()
                    sections.setdefault(cur, {})
                elif "=" in line:
                    k, _, v = line.partition("=")
                    sections.setdefault(cur, {})[k.strip()] = v.strip()
    except OSError:
        return {}
    return sections


def _num(v):
    try:
        return round(float(v), 2)
    except (TypeError, ValueError):
        return None


def _find_mod_dirs(root):
    """Return candidate binary folders inside a game root where ReShade/RenoDX/Luma live."""
    if not root or not os.path.isdir(root):
        return []
    out = []
    seen = set()

    def _add(p):
        norm = os.path.normcase(os.path.abspath(p))
        if norm not in seen:
            seen.add(norm)
            out.append(p)

    # Fast check of common Unreal/RE/CDPR paths first
    for sub in ("", r"End\Binaries\Win64", r"bin\x64", r"SB\Binaries\Win64", r"Binaries\Win64", r"x64"):
        p = os.path.join(root, sub) if sub else root
        if os.path.isdir(p):
            _add(p)
    # Also scan up to depth 3 for ReShade.ini / *.addon*
    base = root.rstrip("\\/").count(os.sep)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [dn for dn in dirnames if not dn.lower().endswith("-host")]      # another tool's own host folder
        if dirpath.count(os.sep) - base >= 3:
            dirnames[:] = []
        if any(f.lower() == "reshade.ini" or ".addon" in f.lower() for f in filenames):
            _add(dirpath)
    return out


def _score_reshade_ini(path, secs, hdr_addon_dirs, root):
    """Prefer the active game binary ReShade.ini containing RenoDX / Luma config."""
    score = 0
    low_keys = {k.lower(): v for k, v in secs.items()}
    # Strongest signal: actual RenoDX or Luma peak/tonemap settings inside this INI
    for sl, kv in low_keys.items():
        if (sl == "renodx" or sl.startswith("renodx-preset")) and any(
            k in kv for k in ("ToneMapPeakNits", "PeakWhiteNits", "ToneMapGameNits", "ToneMapType")
        ):
            score += 100
            break
    if "luma" in low_keys and any(
        k in low_keys["luma"] for k in ("ScenePeakWhite", "ScenePaperWhite", "UIPaperWhite")
    ):
        score += 100
    if os.path.normcase(os.path.dirname(path)) in hdr_addon_dirs:
        score += 30
    rel = os.path.relpath(path, root).lower()
    if os.sep in rel:
        score += 10  # deeper than root (e.g. End\Binaries\Win64\ReShade.ini)
    if any(part.endswith("-host") for part in rel.split(os.sep)[:-1]):
        score -= 35
    return score


def scan(root):
    """Inspect a game folder for RenoDX, Luma HDR, and ReShade HDR config."""
    if not root or not os.path.isdir(root):
        return {"found": False, "known": False}

    addons = []
    seen_addons = set()
    reshade_inis = []

    for d in _find_mod_dirs(root):
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for fn in names:
            fl = fn.lower()
            if fl.endswith((".addon", ".addon64")):
                kind = ("renodx" if "renodx" in fl else
                        "luma" if "luma" in fl else "other")
                akey = (fl, os.path.normcase(os.path.abspath(d)))
                if akey not in seen_addons:
                    seen_addons.add(akey)
                    addons.append({"file": fn, "kind": kind, "dir": d})
            elif fl == "reshade.ini":
                reshade_inis.append(os.path.join(d, fn))

    if not addons and not reshade_inis:
        return {"found": False, "known": True}

    # Pick the best ReShade.ini (active Binaries\Win64 config with [Luma] / [renodx*] over stale root copies)
    hdr_addon_dirs = {os.path.normcase(a["dir"]) for a in addons if a["kind"] in ("renodx", "luma")}
    parsed_inis = [(p, _parse_ini_sections(p)) for p in reshade_inis]
    if parsed_inis:
        parsed_inis.sort(key=lambda item: _score_reshade_ini(item[0], item[1], hdr_addon_dirs, root), reverse=True)
        reshade_ini, secs = parsed_inis[0]
    else:
        reshade_ini, secs = None, {}

    disabled_raw = (secs.get("ADDON") or {}).get("DisabledAddons") or ""
    disabled_low = disabled_raw.lower()
    for a in addons:
        a["disabled"] = a["file"].lower() in disabled_low

    active_kinds = {a["kind"] for a in addons if not a["disabled"]}

    renodx_cfg = None
    # Prefer [renodx-preset1] / [renodx] sections that actually contain HDR nits / tonemap keys
    for sname, kv in secs.items():
        sl = sname.lower()
        if (sl == "renodx" or sl.startswith("renodx-preset")) and any(k.lower().startswith("tonemap") for k in kv):
            peak = _num(kv.get("ToneMapPeakNits") or kv.get("PeakWhiteNits"))
            game_nits = _num(kv.get("ToneMapGameNits") or kv.get("GameNits") or kv.get("PaperWhiteNits"))
            ui_nits = _num(kv.get("ToneMapUINits") or kv.get("UINits"))
            tm = kv.get("ToneMapType")
            if peak is None and game_nits is None and ui_nits is None and tm is None:
                continue
            renodx_cfg = {
                "section": sname,
                "peak_nits": peak,
                "game_nits": game_nits,
                "ui_nits": ui_nits,
                "tonemap_type": TONEMAP_TYPES.get(str(tm), f"Mode {tm}") if tm is not None else None,
            }
            if peak is not None:
                break

    luma_cfg = None
    luma_sec = next((kv for sn, kv in secs.items() if sn.lower() == "luma"), None)
    if luma_sec and any(k in luma_sec for k in ("ScenePeakWhite", "ScenePaperWhite", "UIPaperWhite", "EnableHDR")):
        luma_cfg = {
            "peak_nits": _num(luma_sec.get("ScenePeakWhite")),
            "paper_white_nits": _num(luma_sec.get("ScenePaperWhite")),
            "ui_nits": _num(luma_sec.get("UIPaperWhite")),
            "enable_hdr": luma_sec.get("EnableHDR") != "0" if "EnableHDR" in luma_sec else True,
        }

    # Determine primary HDR mod name and configured peak nits
    primary = None
    peak_target = None
    paper_white = None
    ui_nits = None
    if "renodx" in active_kinds and renodx_cfg:
        primary = "RenoDX"
        peak_target = renodx_cfg.get("peak_nits")
        paper_white = renodx_cfg.get("game_nits")
        ui_nits = renodx_cfg.get("ui_nits")
    elif "luma" in active_kinds and luma_cfg:
        primary = "Luma HDR"
        peak_target = luma_cfg.get("peak_nits")
        paper_white = luma_cfg.get("paper_white_nits")
        ui_nits = luma_cfg.get("ui_nits")
    elif renodx_cfg and renodx_cfg.get("peak_nits") is not None:
        primary = "RenoDX"
        peak_target = renodx_cfg.get("peak_nits")
        paper_white = renodx_cfg.get("game_nits")
        ui_nits = renodx_cfg.get("ui_nits")
    elif luma_cfg and luma_cfg.get("peak_nits") is not None:
        primary = "Luma HDR"
        peak_target = luma_cfg.get("peak_nits")
        paper_white = luma_cfg.get("paper_white_nits")
        ui_nits = luma_cfg.get("ui_nits")
    elif "renodx" in active_kinds:
        primary = "RenoDX"
    elif "luma" in active_kinds:
        primary = "Luma HDR"

    overlay_nits = _num((secs.get("STYLE") or {}).get("HdrOverlayBrightness"))

    return {
        "found": bool(primary or addons),
        "known": True,
        "primary": primary,
        "peak_nits": peak_target,
        "paper_white_nits": paper_white,
        "ui_nits": ui_nits,
        "overlay_nits": overlay_nits,
        "renodx": renodx_cfg,
        "luma": luma_cfg,
        "addons": [{"file": a["file"], "kind": a["kind"], "disabled": a["disabled"]} for a in addons],
        "reshade_ini": os.path.relpath(reshade_ini, root) if reshade_ini else None,
    }
