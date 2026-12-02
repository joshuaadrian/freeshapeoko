"""Post-processor settings: sender presets + formatting options, saved in FreeShapeoko
preferences and turned into the freeshapeoko_grbl PostProcessorArgs string.

SPDX-License-Identifier: LGPL-2.1-or-later
"""
import base64
import copy
import json
import os
import re
import shlex

import corner_feed
import load_feed

TOOL_CHANGE_MODES = {
    "m6": "M6 (sender pauses for the tool change)",
    "m6_bitsetter": "M6 + M0 pause (manual BitSetter confirm)",
    "pause": "M0 pause instead of M6",
    "none": "Omit tool changes (single-tool jobs)",
}

SENDERS = {
    "carbide_motion": {
        "label": "Carbide Motion",
        "tool_change": "m6", "extension": ".nc", "line_numbers": False, "comments": True,
        "note": "Carbide Motion pauses on M6 and runs the BitSetter itself if one is installed.",
    },
    "gsender": {
        "label": "gSender",
        "tool_change": "m6", "extension": ".gcode", "line_numbers": False, "comments": True,
        "note": "gSender intercepts M6 using its Tool Change setting (Pause, Ignore, Code, Fixed tool sensor).",
    },
    "ugs": {
        "label": "Universal G-code Sender (UGS)",
        "tool_change": "pause", "extension": ".gcode", "line_numbers": False, "comments": True,
        "note": "Plain GRBL rejects M6 (error:20), so tool changes become M0 pauses.",
    },
    "cncjs": {
        "label": "CNCjs",
        "tool_change": "pause", "extension": ".gcode", "line_numbers": False, "comments": True,
        "note": "CNCjs passes M6 to GRBL unless a tool-change macro is set up; M0 pauses are the safe default.",
    },
    "generic": {
        "label": "Other GRBL sender",
        "tool_change": "pause", "extension": ".gcode", "line_numbers": False, "comments": True,
        "note": "Safe GRBL output: M0 pauses for tool changes.",
    },
}

EXTENSIONS = [".nc", ".gcode", ".tap"]

DEFAULTS = {
    "sender": "carbide_motion",
    "tool_change": "m6",
    "line_numbers": False,
    "comments": True,
    "precision": 4,
    "extension": ".nc",
    "safe_z_mm": 10.0,
    "header": "",
    "return_home": True,
    "spindle_dwell_s": 3.0,      # BitRunner spin-up dwell (G4 P) after M3
    "startup": "",               # G-code lines after the setup block (one per line)
    "footer": "",                # G-code lines at the very end, before M2
    "tool_blocks": [],           # [{"match": "*" | "1,2" | "name", "before": text, "after": text}]
    "corner_feed": dict(corner_feed.DEFAULTS),
    "load_feed": dict(load_feed.DEFAULTS),       # load-based adaptive feed (load_feed.py)   # adaptive corner feed (corner_feed.py)
}

# Machine start-up sequences offered in the dialog (text goes into the "Startup" box).
STARTUP_PRESETS = [
    ("None", ""),
    ("Safe modal reset (cancel cutter comp, tool length, canned cycles)", "G40\nG49\nG80"),
    ("Select work offset G54", "G54"),
    ("Safe reset + G54", "G40\nG49\nG80\nG54"),
    ("Dust shoe / vacuum on (M8 coolant output)", "M8 ; Dust collection on"),
    ("Conditional: G54, dust on only for multi-tool jobs", "G54\n#if tool_count > 1\nM8 ; Dust collection on\n#endif"),
]
FOOTER_PRESETS = [
    ("None", ""),
    ("Dust shoe / vacuum off", "M9 ; Dust collection off"),
    ("Park at the front (G53 X0 Y0 after homing)", "G53 G0 Z0\nG53 G0 X0 Y0"),
]

# {name} placeholders usable in the header, startup, footer and tool blocks.
PLACEHOLDERS = {
    "job": "job name",
    "date": "date (YYYY-MM-DD)",
    "time": "time (HH:MM)",
    "units": "mm or in",
    "safe_z": "safe Z in output units",
    "tool_count": "number of tool changes in the job",
    "metric": "true for mm output (use in #if lines)",
    "imperial": "true for inch output",
    "router": "legacy, manual or bitrunner",
    "bitsetter": "true when a BitSetter is installed",
    "material": "the job's material id (e.g. softwood)",
}
TOOL_PLACEHOLDERS = {
    "tool": "tool number (T#)",
    "tool_name": "tool name",
    "tool_dia": "tool diameter in output units",
    "rpm": "spindle speed",
    "feed": "cutting feed",
    "plunge": "plunge feed",
    "tool_index": "1 for the first tool change, 2 for the next ...",
    "first_tool": "true at the job's first tool change",
    "last_tool": "true at the job's last tool change",
    "prev_tool": "the previous tool number (0 at the first)",
    "tool_changed": "true when this tool differs from the previous one",
    "tool_type": "endmill, vbit, ballend, chamfer, surfacing or drill",
}


def preset(sender_id, base=None):
    """Settings for a sender: its flags applied over *base* (or the defaults)."""
    s = copy.deepcopy(base or DEFAULTS)
    s["sender"] = sender_id if sender_id in SENDERS else "generic"
    for k in ("tool_change", "extension", "line_numbers", "comments"):
        s[k] = SENDERS[s["sender"]][k]
    return s


def normalized(settings):
    s = copy.deepcopy(DEFAULTS)
    s.update({k: v for k, v in (settings or {}).items() if k in DEFAULTS})
    if s["tool_change"] not in TOOL_CHANGE_MODES:
        s["tool_change"] = "m6"
    if s["extension"] not in EXTENSIONS:
        s["extension"] = ".nc"
    s["precision"] = max(1, min(6, int(s["precision"])))
    s["safe_z_mm"] = float(s["safe_z_mm"])
    s["spindle_dwell_s"] = max(0.0, min(30.0, float(s["spindle_dwell_s"])))
    s["startup"] = _clean_block(s["startup"])
    s["footer"] = _clean_block(s["footer"])
    rules = []
    for r in (s["tool_blocks"] or []):
        if not isinstance(r, dict):
            continue
        rule = {"match": str(r.get("match", "*")).strip() or "*",
                "before": _clean_block(r.get("before", "")), "after": _clean_block(r.get("after", ""))}
        if rule["before"] or rule["after"]:
            rules.append(rule)
    s["tool_blocks"] = rules
    s["corner_feed"] = corner_feed.normalized(s["corner_feed"] if isinstance(s["corner_feed"], dict) else None)
    s["load_feed"] = load_feed.normalized(s.get("load_feed") if isinstance(s.get("load_feed"), dict) else None)
    return s


def _clean_block(text):
    """Block text -> trimmed lines joined by newlines (no blank lines, no '|' - it separates args)."""
    lines = [ln.strip() for ln in str(text or "").replace("|", "\n").splitlines()]
    return "\n".join(ln for ln in lines if ln)


def tool_rule_matches(match, number, name=""):
    """'*' = every tool; '1,3' = those tool numbers; anything else = text in the tool name."""
    m = (match or "*").strip()
    if m == "*":
        return True
    parts = [p.strip() for p in m.split(",") if p.strip()]
    if parts and all(p.isdigit() for p in parts):
        return str(number) in [str(int(p)) for p in parts]
    return m.lower() in (name or "").lower()


def expand(text, ctx):
    """Replace {placeholders} from *ctx*; unknown names and stray braces are left as written.
    #if / #elif / #else / #endif lines are applied first (post_template.py)."""
    import post_template
    out, err = post_template.safe_render(text, ctx)
    if not err:
        return out
    return re.sub(r"\{(\w+)\}", lambda m: str(ctx[m.group(1)]) if m.group(1) in ctx else m.group(0),
                  str(text or ""))


def block_warnings(settings):
    """Plain-words problems in the custom G-code blocks (empty list when fine)."""
    s = normalized(settings)
    blocks = [("Startup", s["startup"]), ("Footer", s["footer"])]
    for r in s["tool_blocks"]:
        blocks.append(("Tool %s (before)" % r["match"], r["before"]))
        blocks.append(("Tool %s (after)" % r["match"], r["after"]))
    known = set(PLACEHOLDERS) | set(TOOL_PLACEHOLDERS)
    out = []
    import post_template
    for label, text in blocks:
        names = set(PLACEHOLDERS) if label.split()[0] in ("Startup", "Footer") else known
        for prob in post_template.validate(text, names):
            out.append("%s: %s" % (label, prob))
        text = "\n".join(ln for ln in text.split("\n") if not post_template.DIRECTIVE.match(ln))
        code = "\n".join(re.sub(r"\([^)]*\)", "", ln).split(";", 1)[0] for ln in text.split("\n"))
        up = code.upper()
        if re.search(r"\bG91\b", up):
            out.append("%s: G91 (relative moves) will break the rest of the file - use G90." % label)
        if re.search(r"\bG2[01]\b", up):
            out.append("%s: changes units (G20/G21); set units in the options above instead." % label)
        if re.search(r"\bM(2|30)\b", up):
            out.append("%s: M2/M30 ends the program early." % label)
        if re.search(r"\bM[345]\b", up) and label.split()[0] != "Footer":
            out.append("%s: spindle commands here can fight the post's own M3/M5 handling." % label)
        if re.search(r"\bG5[3-9]\b|\bG10\b", up) and label.startswith("Tool"):
            out.append("%s: work offsets should not change mid-job." % label)
        for ph in re.findall(r"\{(\w+)\}", text):
            if ph not in known:
                out.append("%s: unknown placeholder {%s}." % (label, ph))
        if label.startswith("Startup") or label.startswith("Footer"):
            for ph in re.findall(r"\{(\w+)\}", text):
                if ph in TOOL_PLACEHOLDERS:
                    out.append("%s: {%s} only works in tool blocks." % (label, ph))
    seen, uniq = set(), []
    for w in out:
        if w not in seen:
            seen.add(w)
            uniq.append(w)
    return uniq


def encode_blocks(settings):
    """base64 JSON for the post's --blocks argument ('' when no custom blocks)."""
    s = normalized(settings)
    data = {k: s[k] for k in ("startup", "footer", "tool_blocks") if s[k]}
    if not data:
        return ""
    return base64.urlsafe_b64encode(json.dumps(data, sort_keys=True).encode("utf-8")).decode("ascii")


def load():
    try:
        from preferences_manager import get_preferences_manager
        pm = get_preferences_manager()
        pm.load()
        return normalized(pm._preferences.get("post_settings"))
    except Exception:
        return normalized(None)


def save(settings):
    from preferences_manager import get_preferences_manager
    pm = get_preferences_manager()
    pm.load()
    pm._preferences["post_settings"] = normalized(settings)
    pm.save()


def build_args(settings, imperial=False, accessories=None):
    """PostProcessorArgs for freeshapeoko_grbl. Safe Z is stored in mm; the post expects inches
    with --imperial. accessories: {"bitsetter": bool, "bitrunner": bool} (None = no flags)."""
    s = normalized(settings)
    safe = s["safe_z_mm"] / 25.4 if imperial else s["safe_z_mm"]
    args = ["--precision={}".format(s["precision"]),
            "--safe-z={}".format(round(safe, 4)),
            "--imperial" if imperial else "--metric"]
    args.append("--line-numbers" if s["line_numbers"] else "--no-line-numbers")
    if not s["comments"]:
        args.append("--no-comments")
    tc = s["tool_change"]
    if tc == "m6_bitsetter":
        args.append("--bitsetter")
    elif tc == "pause":
        args.append("--m6-as-pause")
    elif tc == "none":
        args.append("--no-tool-change")
    if s["header"].strip():
        args.append("--header=" + shlex.quote(s["header"].strip()))
    if not s["return_home"]:
        args.append("--no-return-home")
    cf = s["corner_feed"]
    if cf["enabled"]:
        args.append("--corner-feed={:g},{:g},{:g},{:g}".format(cf["min_pct"], cf["angle"], cf["distance"],
                                                               cf["radius"]))
    lf = s["load_feed"]
    if lf["enabled"]:
        args.append("--load-feed={:g},{:g},{:g},{:g}".format(lf["min_pct"], lf["max_pct"], lf["nominal"],
                                                             lf["step"]))
    blocks = encode_blocks(s)
    if blocks:
        args.append("--blocks=" + blocks)
    if accessories is not None:
        import accessories as acc_mod
        args += acc_mod.post_flags(accessories, s["spindle_dwell_s"])
    return " ".join(args)


def bitsetter_warning(settings, accessories):
    """Text when the tool-change mode cannot drive a BitSetter (or '' when fine)."""
    if not (accessories or {}).get("bitsetter"):
        return ""
    tc = normalized(settings)["tool_change"]
    if tc == "pause":
        return ("BitSetter: M0 pauses can't trigger a measurement. Use a sender with an M6 "
                "BitSetter cycle (Carbide Motion, gSender, or FreeShapeoko's Shapeoko Control).")
    if tc == "none":
        return "BitSetter: tool changes are omitted, so only single-tool jobs are safe."
    return ""


def job_is_imperial(job):
    return "--imperial" in (getattr(job, "PostProcessorArgs", "") or "")


def with_extension(path, ext):
    if not path:
        return path
    root, old = os.path.splitext(path)
    return root + ext if old.lower() in EXTENSIONS or not old else path


def apply_to_job(job, settings=None, accessories=None):
    """Write the settings into the job (args + output file extension); keeps the job's units.
    Accessories default to the active machine profile's BitSetter / BitRunner."""
    s = normalized(settings if settings is not None else load())
    if accessories is None:
        import accessories as acc_mod
        accessories = acc_mod.load()
    job.PostProcessorArgs = build_args(s, job_is_imperial(job), accessories)
    if getattr(job, "PostProcessorOutputFile", ""):
        job.PostProcessorOutputFile = with_extension(job.PostProcessorOutputFile, s["extension"])
    return job.PostProcessorArgs
