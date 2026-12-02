"""Shapeoko accessories: BitSetter (tool length sensor) and BitRunner (router on/off relay).

Stored per machine profile (machine_profiles.MachineProfile.bitsetter / .bitrunner, persisted in
the profiles file) so a second machine can differ. Used by Post Settings (post flags), New
Project / Manage Profiles (checkboxes) and the Shapeoko Control panel.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

DEFAULTS = {"bitsetter": False, "bitrunner": False}


def load():
    try:
        from machine_profiles import get_profile_manager
        p = get_profile_manager().get_active_profile()
        if p is not None:
            return {"bitsetter": bool(getattr(p, "bitsetter", False)),
                    "bitrunner": bool(getattr(p, "bitrunner", False))}
    except Exception:
        pass
    return dict(DEFAULTS)


def save(bitsetter=None, bitrunner=None):
    """Update the active profile's accessories (None = leave unchanged)."""
    try:
        from machine_profiles import get_profile_manager
        pm = get_profile_manager()
        p = pm.get_active_profile()
        if p is None:
            return False
        if bitsetter is not None:
            p.bitsetter = bool(bitsetter)
        if bitrunner is not None:
            p.bitrunner = bool(bitrunner)
        pm.save()
        return True
    except Exception:
        return False


def post_flags(acc, spindle_dwell_s=3.0):
    """Post-processor flags for the accessories."""
    acc = acc or DEFAULTS
    flags = []
    if acc.get("bitrunner"):
        flags += ["--bitrunner", "--spindle-wait={}".format(round(float(spindle_dwell_s), 2))]
    else:
        flags.append("--manual-router")
    if acc.get("bitsetter"):
        flags.append("--bitsetter-installed")
    return flags


def describe(acc):
    acc = acc or DEFAULTS
    return "{}, {}".format("BitSetter" if acc.get("bitsetter") else "no BitSetter",
                           "BitRunner" if acc.get("bitrunner") else "manual router")
