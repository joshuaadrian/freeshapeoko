"""Machine-control settings (port, jog, BitZero, BitSetter, last posted file), stored next to
the other FreeShapeoko preferences as FreeShapeoko/machine_control.json.

SPDX-License-Identifier: LGPL-2.1-or-later
"""
import copy
import json
import os
import tempfile

from machine.probing import BITSETTER, BITZERO_V2

DEFAULTS = {
    "port": "",
    "jog_step_index": 1,
    "jog_speed": "normal",
    "continuous_jog": False,
    "probe_type": "corner",
    "thickness": {"corner": BITZERO_V2["corner_thickness"],
                  "z": BITZERO_V2["z_only_thickness"],
                  "plate": 15.0},
    "probe_fast_feed": BITZERO_V2["fast_feed"],
    "probe_slow_feed": BITZERO_V2["slow_feed"],
    "bore_travel": BITZERO_V2["bore_travel"],
    "bitsetter_enabled": False,
    "bitsetter_x": None,
    "bitsetter_y": None,
    "bitsetter_safe_z": BITSETTER["safe_z"],
    "bitsetter_travel": BITSETTER["travel"],
    "bitsetter_fast_feed": BITSETTER["fast_feed"],
    "bitsetter_slow_feed": BITSETTER["slow_feed"],
    "toolchange_position": "bitsetter",     # bitsetter | front | stay
    "last_file": "",
    "show_job_lines": False,
    "saved_zeros": {},
    "show_3d": False,          # name -> machine/workzero.zero_entry()
}

JOG_FEEDS = {"slow": 500.0, "normal": 2000.0, "fast": 5000.0}   # mm/min (Z capped by $112)
JOG_STEPS_MM = [0.1, 1.0, 10.0]
JOG_STEPS_IN = [0.01, 0.1, 0.5]

_path = None


def path():
    global _path
    if _path:
        return _path
    try:
        import FreeCAD as App
        d = os.path.join(App.getUserConfigDir(), "FreeShapeoko")
    except Exception:
        d = os.path.join(tempfile.gettempdir(), "FreeShapeoko")
    os.makedirs(d, exist_ok=True)
    _path = os.path.join(d, "machine_control.json")
    return _path


def load():
    cfg = copy.deepcopy(DEFAULTS)
    try:
        with open(path(), encoding="utf-8") as f:
            data = json.load(f)
        for k, v in data.items():
            if k in cfg:
                if isinstance(cfg[k], dict) and isinstance(v, dict):
                    cfg[k].update(v)
                else:
                    cfg[k] = v
    except Exception:
        pass
    return cfg


def save(cfg):
    try:
        with open(path(), "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    except Exception:
        pass


def set_last_file(fname):
    cfg = load()
    cfg["last_file"] = fname or ""
    save(cfg)


def bitsetter_params(cfg):
    return {"x": cfg.get("bitsetter_x"), "y": cfg.get("bitsetter_y"),
            "safe_z": cfg.get("bitsetter_safe_z", BITSETTER["safe_z"]),
            "travel": cfg.get("bitsetter_travel", BITSETTER["travel"]),
            "fast_feed": cfg.get("bitsetter_fast_feed", BITSETTER["fast_feed"]),
            "slow_feed": cfg.get("bitsetter_slow_feed", BITSETTER["slow_feed"])}
