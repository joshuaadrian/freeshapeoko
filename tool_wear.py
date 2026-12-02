# -*- coding: utf-8 -*-
"""Tool wear tracking: cutting distance and cutting time per bit, recorded when a job finishes in
Shapeoko Control (or when you record a G-code file you ran elsewhere), with an optional life limit per
bit and warnings when a bit nears or passes it. Pure Python apart from the config folder lookup."""

import datetime
import json
import os
import re

FILE_NAME = "tool_wear.json"
WARN_FRACTION = 0.8
HISTORY = 200


def wear_path():
    try:
        import FreeCAD as App
        base = App.getUserConfigDir()
        if not isinstance(base, str):
            raise TypeError
    except Exception:
        base = os.path.join(os.path.expanduser("~"), ".freeshapeoko")
    return os.path.join(base, "FreeShapeoko", FILE_NAME)


def load(path=None):
    path = path or wear_path()
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and isinstance(data.get("tools"), dict):
            data.setdefault("history", [])
            return data
    except Exception:
        pass
    return {"tools": {}, "history": []}


def save(data, path=None):
    path = path or wear_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)
    return path


def key_for(name):
    """Stable key for a bit: its Carbide 3D part number (#201, 201) when the name has one, else the name."""
    name = str(name or "").strip()
    if name.startswith("TC: "):
        name = name[4:]
    m = re.match(r"#?\s*([0-9]{3,4}[A-Za-z]?)\b", name)
    return ("#" + m.group(1)) if m else name.lower()


_TC_RE = re.compile(r"TC:\s*(.+?)\s*\)?\s*$")


def tool_names(lines):
    """{tool number: name} from the post's comments ('... TC: name') next to each M6."""
    from machine.stream import split_comment, words
    names, pending, last = {}, None, None
    for raw in lines:
        code, comment = split_comment(raw.rstrip("\r\n"))
        code = "".join(code.split()).upper()
        m = _TC_RE.search(comment) if comment else None
        if m:
            last = m.group(1).strip()
            if pending is not None and pending not in names:
                names[pending] = last
        if code:
            for l, v in words(code):
                if l == "T":
                    pending = int(v)
                    if last and pending not in names:
                        names[pending] = last
                    last = None
    return names


def usage_from_toolpaths(toolpaths, top=0.0, names=None):
    """{tool number: {"name", "cut_mm", "seconds"}}: feed moves that reach below *top* (the stock top)."""
    names = names or {}
    out = {}
    for tp in toolpaths:
        num = int(tp.tool_number or 0)
        e = out.setdefault(num, {"name": names.get(num) or tp.tool_name or ("T%d" % num if num else "Bit"),
                                 "cut_mm": 0.0, "seconds": 0.0})
        for m in tp.moves:
            if m.rapid:
                continue
            z0, z1 = m.p0[2], m.p1[2]
            lo, hi = min(z0, z1), max(z0, z1)
            if lo >= top - 1e-6:
                continue
            ln = m.length()
            if hi > top:                       # only the part of an entry/exit move that is in the stock
                ln *= (top - lo) / (hi - lo)
            e["cut_mm"] += ln
            if m.feed and m.feed > 0:
                e["seconds"] += ln / m.feed * 60.0
            e["seconds"] += m.dwell or 0.0
    return {k: v for k, v in out.items() if v["cut_mm"] > 0}


def usage_from_gcode(lines, job=None):
    """Cut distance and time per tool for a G-code program (mm or inch). The stock top is the job's when
    the cuts fit in it, otherwise Z0."""
    import collisions
    lines = list(lines)
    tps = collisions.gcode_toolpaths(lines)
    box = collisions.stock_for_gcode(tps, job)
    top = box[4] if box else 0.0
    names = tool_names(lines)
    if job is not None:
        try:
            for tc in job.Tools.Group:
                names.setdefault(int(tc.ToolNumber), str(tc.Label))
        except Exception:
            pass
    return usage_from_toolpaths(tps, top, names)


def usage_from_simulation(simulation):
    return usage_from_toolpaths(simulation.toolpaths, simulation.top)


def record(usage, job_name="", path=None, when=None):
    """Add a finished job's usage to the log. Returns the updated data."""
    data = load(path)
    when = when or datetime.datetime.now().isoformat(timespec="seconds")
    for num, u in usage.items():
        k = key_for(u["name"])
        t = data["tools"].setdefault(k, {"name": u["name"], "cut_mm": 0.0, "seconds": 0.0, "jobs": 0,
                                         "life_minutes": 0.0, "since": when})
        t["name"] = u["name"]
        t["cut_mm"] = round(t.get("cut_mm", 0.0) + u["cut_mm"], 3)
        t["seconds"] = round(t.get("seconds", 0.0) + u["seconds"], 3)
        t["jobs"] = int(t.get("jobs", 0)) + 1
        t["last_used"] = when
        data["history"].append({"when": when, "job": job_name, "tool": k,
                                "cut_mm": round(u["cut_mm"], 3), "seconds": round(u["seconds"], 3)})
    data["history"] = data["history"][-HISTORY:]
    save(data, path)
    return data


def reset(key, path=None, when=None):
    data = load(path)
    t = data["tools"].get(key)
    if t is not None:
        t.update(cut_mm=0.0, seconds=0.0, jobs=0,
                 since=when or datetime.datetime.now().isoformat(timespec="seconds"))
        save(data, path)
    return data


def set_life(key, minutes, path=None):
    data = load(path)
    if key in data["tools"]:
        data["tools"][key]["life_minutes"] = max(0.0, float(minutes or 0.0))
        save(data, path)
    return data


def remove(key, path=None):
    data = load(path)
    data["tools"].pop(key, None)
    save(data, path)
    return data


def used_fraction(entry):
    life = float(entry.get("life_minutes") or 0.0)
    if life <= 0:
        return None
    return entry.get("seconds", 0.0) / 60.0 / life


def warnings(data=None, names=None, path=None):
    """Messages for bits at or past WARN_FRACTION of their life. *names*: only these bits (job's tools)."""
    data = data or load(path)
    keys = None if names is None else {key_for(n) for n in names}
    out = []
    for k, t in sorted(data["tools"].items()):
        if keys is not None and k not in keys:
            continue
        f = used_fraction(t)
        if f is None or f < WARN_FRACTION:
            continue
        what = "is past its" if f >= 1.0 else "is near its"
        out.append("{} {} life: {} of {} cutting ({:.0f}%). Check or replace it, then reset it in "
                   "Tool Wear.".format(t["name"], what, format_minutes(t["seconds"]),
                                       format_minutes(t["life_minutes"] * 60.0), f * 100))
    return out


def format_minutes(seconds):
    m = seconds / 60.0
    return "{:.0f} min".format(m) if m >= 10 else "{:.1f} min".format(m)
