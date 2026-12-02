"""Post-processor settings: sender presets + formatting options, saved in FreeShapeoko
preferences and turned into the freeshapeoko_grbl PostProcessorArgs string.

SPDX-License-Identifier: LGPL-2.1-or-later
"""
import copy
import os
import shlex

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
    return s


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
