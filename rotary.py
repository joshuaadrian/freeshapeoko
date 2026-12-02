"""Rotary (4th axis) jobs: design flat, wrap one axis around a cylinder when posting.

Like Carbide Create Pro / VCarve's wrapped jobs: the stock is a cylinder of *diameter* x *length* laid out
flat as a box of *length* x circumference (pi x diameter) x radius, with the rotation axis along X (Y is
wrapped) or along Y (X is wrapped). Toolpaths are made on that flat stock as usual (Simulate shows the
flat layout); the post turns the wrapped coordinate into degrees: angle = coordinate / circumference x 360.

* **output** "A": a real A axis (grblHAL, gSender rotary mode, 4-axis GRBL builds).
  "port": the degrees are written on the wrapped axis' own letter (Y or X), for a rotary plugged into
  that axis' motor port (the Shapeoko way on stock GRBL); the controller must be set to degrees per unit.
* **zero** "axis": Z0 at the centre of rotation (recommended - it does not depend on the stock being
  round); "surface": Z0 on top of the stock.

Arcs are turned into short lines and drill cycles into plunges before wrapping, and each feed is scaled
so the controller (which treats degrees like millimetres) runs at the programmed surface speed.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import json
import math

PROP = "FreeShapeokoRotary"
DEFAULTS = {"enabled": False, "diameter": 50.0, "length": 150.0, "axis": "X", "output": "A", "zero": "axis"}


class Cmd:
    def __init__(self, name, params):
        self.Name = name
        self.Parameters = dict(params)

    def __repr__(self):
        return "Cmd(%s, %r)" % (self.Name, self.Parameters)


def normalized(s):
    out = dict(DEFAULTS)
    out.update({k: v for k, v in (s or {}).items() if k in DEFAULTS})
    out["enabled"] = bool(out["enabled"])
    out["diameter"] = max(1.0, min(1000.0, float(out["diameter"])))
    out["length"] = max(1.0, min(5000.0, float(out["length"])))
    out["axis"] = "Y" if str(out["axis"]).upper() == "Y" else "X"
    out["output"] = "port" if out["output"] == "port" else "A"
    out["zero"] = "surface" if out["zero"] == "surface" else "axis"
    return out


def circumference(s):
    return math.pi * normalized(s)["diameter"]


def radius(s):
    return normalized(s)["diameter"] / 2.0


def flat_size(s):
    """(x, y, thickness) of the flat stock that stands for the cylinder."""
    s = normalized(s)
    c = math.pi * s["diameter"]
    return (s["length"], c, s["diameter"] / 2.0) if s["axis"] == "X" else (c, s["length"], s["diameter"] / 2.0)


def wrapped_axis(s):
    return "Y" if normalized(s)["axis"] == "X" else "X"


def linear_axis(s):
    return normalized(s)["axis"]


def letter(s):
    """Letter the angle is written with."""
    s = normalized(s)
    return "A" if s["output"] == "A" else wrapped_axis(s)


def z_offset(s):
    """Added to every Z: the flat job has Z0 on the stock top."""
    s = normalized(s)
    return s["diameter"] / 2.0 if s["zero"] == "axis" else 0.0


def to_degrees(v, s):
    return v / circumference(s) * 360.0


def describe(s):
    s = normalized(s)
    return "Rotary: diameter {:g} mm, length {:g} mm, rotation along {}, {} wrapped to {} (degrees), Z0 {}".format(
        s["diameter"], s["length"], s["axis"], wrapped_axis(s), letter(s),
        "at the rotation axis" if s["zero"] == "axis" else "on the stock top")


def _scaled_feed(feed, p0, p1, s):
    """Feed for the controller so the move takes as long as the flat move at *feed*."""
    lin = 0 if linear_axis(s) == "X" else 1
    wrp = 1 - lin
    flat = math.dist(p0, p1)
    if flat <= 1e-9:
        return feed
    da = to_degrees(p1[wrp] - p0[wrp], s)
    ctrl = math.sqrt((p1[lin] - p0[lin]) ** 2 + da ** 2 + (p1[2] - p0[2]) ** 2)
    return feed * ctrl / flat


def wrap_moves(moves, s):
    """Commands for simulation Moves with the wrapped axis as an angle (key 'A', degrees)."""
    s = normalized(s)
    lin = 0 if s["axis"] == "X" else 1
    wrp = 1 - lin
    lk = "X" if lin == 0 else "Y"
    dz = z_offset(s)
    out = []
    for m in moves:
        if m.dwell:
            out.append(Cmd("G4", {"P": m.dwell}))
            continue
        p = {lk: m.p1[lin], "A": to_degrees(m.p1[wrp], s), "Z": m.p1[2] + dz}
        if m.rapid:
            out.append(Cmd("G0", p))
        else:
            p["F"] = _scaled_feed(m.feed, m.p0, m.p1, s)
            out.append(Cmd("G1", p))
    return out


MOTION = ("G0", "G00", "G1", "G01", "G2", "G02", "G3", "G03", "G4", "G04", "G81", "G82", "G83", "G98", "G99")


def wrap_commands(commands, start, s, default_feed=1000.0):
    """Wrap Path commands (flat job, mm, absolute) for a rotary job. Motion becomes G0/G1 with the linear axis,
    'A' in degrees and Z (shifted for the Z zero); anything else is passed through. Returns (commands, end)."""
    import simulation
    pos = tuple(float(v) for v in start)
    feed = float(default_feed or 1000.0)
    out = []
    for c in commands:
        if c.Name.upper() not in MOTION:
            out.append(Cmd(c.Name, c.Parameters))
            continue
        if c.Name.upper() in ("G98", "G99"):
            continue
        moves, pos = simulation.moves_from_commands([c], pos, default_feed=feed)
        cut = [m for m in moves if not m.rapid]
        if cut:
            feed = cut[-1].feed
        out.extend(wrap_moves(moves, s))
    return out, pos


# FreeCAD job storage ---------------------------------------------------------------------

def get_job(job):
    try:
        if job is not None and PROP in job.PropertiesList and job.getPropertyByName(PROP):
            return normalized(json.loads(job.getPropertyByName(PROP)))
    except Exception:
        pass
    return normalized(None)


def set_job(job, s, resize_stock=True):
    """Save rotary settings on *job*; when enabled (and *resize_stock*) the stock becomes the flat layout of
    the cylinder, top at Z0 and lower-left at the origin."""
    import FreeCAD as App
    s = normalized(s)
    if PROP not in job.PropertiesList:
        job.addProperty("App::PropertyString", PROP, "FreeShapeoko", "Rotary (wrapped) job settings, JSON")
    setattr(job, PROP, json.dumps(s, sort_keys=True))
    if s["enabled"] and resize_stock and getattr(job, "Stock", None) is not None:
        x, y, t = flat_size(s)
        st = job.Stock
        if all(hasattr(st, k) for k in ("Length", "Width", "Height")):
            st.Length, st.Width, st.Height = x, y, t
            st.Placement = App.Placement(App.Vector(0, 0, -t), App.Rotation())
        job.Document.recompute()
    return s


def job_of(objectslist):
    """The CAM job of the objects being posted (the one whose operations include them), or None."""
    jobs = []
    for o in objectslist:
        try:
            jobs = [d for d in o.Document.Objects if hasattr(d, "Operations") and hasattr(d, "Stock")]
            break
        except Exception:
            pass
    names = {getattr(o, "Name", None) for o in objectslist}
    for j in jobs:
        try:
            if names & {op.Name for op in j.Operations.Group}:
                return j
        except Exception:
            pass
    for o in objectslist:
        try:
            for d in o.Document.Objects:
                if hasattr(d, "Operations") and hasattr(d, "Stock"):
                    return d
        except Exception:
            pass
    return None
