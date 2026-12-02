"""Modal G-code state ($G) in plain words, and saved work-zero positions.

Saved zeros are the machine-coordinate offsets of a work coordinate system (what GRBL reports
for G54..G59 in $#). They only mean something on a homed machine (machine coordinates are
only repeatable after homing). Restoring one writes it back with G10 L2 P<n>, optionally X/Y
only, because Z zero depends on the bit in the collet.

SPDX-License-Identifier: LGPL-2.1-or-later
"""
import time

from machine.grbl import fmt

WCS_NAMES = ["G54", "G55", "G56", "G57", "G58", "G59"]

_GROUPS = {
    "G0": ("motion", "rapid (G0)"), "G1": ("motion", "feed (G1)"), "G2": ("motion", "arc CW (G2)"),
    "G3": ("motion", "arc CCW (G3)"), "G38.2": ("motion", "probe"), "G38.3": ("motion", "probe"),
    "G38.4": ("motion", "probe"), "G38.5": ("motion", "probe"), "G80": ("motion", "no motion (G80)"),
    "G17": ("plane", "XY plane"), "G18": ("plane", "XZ plane"), "G19": ("plane", "YZ plane"),
    "G20": ("units", "inches (G20)"), "G21": ("units", "mm (G21)"),
    "G90": ("distance", "absolute (G90)"), "G91": ("distance", "incremental (G91)"),
    "G93": ("feed_mode", "inverse time feed (G93)"), "G94": ("feed_mode", "units/min feed (G94)"),
    "M3": ("spindle", "spindle CW (M3)"), "M4": ("spindle", "spindle CCW (M4)"),
    "M5": ("spindle", "spindle off (M5)"),
    "M7": ("coolant", "mist (M7)"), "M8": ("coolant", "flood (M8)"), "M9": ("coolant", "coolant off (M9)"),
    "M0": ("program", "paused (M0)"), "M1": ("program", "optional stop (M1)"),
    "M2": ("program", "program end (M2)"), "M30": ("program", "program end (M30)"),
}


def parse_modal(gc):
    """'G0 G54 G17 G21 G90 G94 M5 M9 T0 F0 S0' -> dict of group -> word (+ wcs, tool, feed, speed)."""
    out = {}
    for w in (gc or "").split():
        w = w.strip().upper()
        if not w:
            continue
        if w in WCS_NAMES:
            out["wcs"] = w
        elif w in _GROUPS:
            out[_GROUPS[w][0]] = w
        elif w[0] in "TFS":
            try:
                out[{"T": "tool", "F": "feed", "S": "speed"}[w[0]]] = float(w[1:])
            except ValueError:
                pass
    return out


def describe_modal(gc):
    """One short line for the panel, e.g. 'G54 | mm (G21) | absolute (G90) | spindle off (M5) | T0 F0 S0'."""
    m = parse_modal(gc)
    if not m:
        return ""
    parts = []
    if "wcs" in m:
        parts.append(m["wcs"])
    for key in ("units", "distance", "motion", "plane", "feed_mode", "spindle", "coolant", "program"):
        if key in m:
            parts.append(_GROUPS[m[key]][1])
    tfs = []
    for key, letter in (("tool", "T"), ("feed", "F"), ("speed", "S")):
        if key in m:
            tfs.append(letter + fmt(m[key], 1))
    if tfs:
        parts.append(" ".join(tfs))
    return " | ".join(parts)


def modal_warnings(gc):
    """Things worth flagging before jogging / running: inches, incremental, inverse time."""
    m = parse_modal(gc)
    w = []
    if m.get("units") == "G20":
        w.append("GRBL is in inches (G20); posted FreeShapeoko files set G21 themselves.")
    if m.get("distance") == "G91":
        w.append("Incremental distance mode (G91) is active.")
    if m.get("feed_mode") == "G93":
        w.append("Inverse time feed (G93) is active.")
    return w


# ---- saved zeros ---------------------------------------------------------------------------

def wcs_index(name):
    return WCS_NAMES.index(name.upper()) + 1


def zero_entry(offset, wcs="G54", note=""):
    """Saved-zero record from a machine-coordinate offset (x, y, z)."""
    return {"wcs": wcs.upper(), "x": float(offset[0]), "y": float(offset[1]), "z": float(offset[2]),
            "note": note, "saved": time.strftime("%Y-%m-%d %H:%M")}


def save_zero(cfg, name, entry):
    name = (name or "").strip()
    if not name:
        raise ValueError("Give the zero position a name")
    zeros = dict(cfg.get("saved_zeros") or {})
    zeros[name] = entry
    cfg["saved_zeros"] = zeros
    return cfg


def delete_zero(cfg, name):
    zeros = dict(cfg.get("saved_zeros") or {})
    zeros.pop(name, None)
    cfg["saved_zeros"] = zeros
    return cfg


def restore_command(entry, wcs=None, axes="XYZ"):
    """'G10 L2 P1 X-200 Y-300 Z-50': write a saved zero into a WCS (default: the one it was
    saved from). axes='XY' keeps the current Z zero (a different bit is in the collet)."""
    target = (wcs or entry.get("wcs") or "G54").upper()
    words = []
    for ax in axes.upper():
        if ax not in "XYZ":
            raise ValueError("bad axis " + ax)
        words.append(ax + fmt(entry[ax.lower()], 4))
    if not words:
        raise ValueError("no axes")
    return "G10 L2 P{} {}".format(wcs_index(target), " ".join(words))


def describe_zero(name, entry, to_display=None, unit=" mm"):
    conv = to_display or (lambda v: v)
    return "{}: {} X{} Y{} Z{}{} (machine){}".format(
        name, entry.get("wcs", "G54"), fmt(conv(entry["x"]), 3), fmt(conv(entry["y"]), 3),
        fmt(conv(entry["z"]), 3), unit, "  saved " + entry["saved"] if entry.get("saved") else "")
