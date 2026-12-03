"""Dogbone and T-bone corners: inside corners of profiles and pockets get a small extra cut so a square
part (a tenon, a box joint, a panel) fits into the rounded corner a round bit leaves.

Wraps FreeCAD CAM's own Dogbone dressup (Path.Dressup.DogboneII) the way Tabs wraps the Tag dressup: the
dressup replaces the toolpath in the Job's list. Styles: dogbone (diagonal, into the corner) and T-bones
(along one side: horizontal, vertical, the long or the short edge - less visible from one face).

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import math

import FreeCAD as App

STYLES = [
    ("dogbone", "Dogbone (diagonal into the corner)", "Dogbone"),
    ("tbone_h", "T-bone, horizontal", "T-bone horizontal"),
    ("tbone_v", "T-bone, vertical", "T-bone vertical"),
    ("tbone_long", "T-bone, along the long edge", "T-bone long edge"),
    ("tbone_short", "T-bone, along the short edge", "T-bone short edge"),
]
LENGTHS = [
    ("adaptive", "Just enough to reach the corner", "adaptive"),
    ("fixed", "Tool radius", "fixed"),
    ("custom", "Custom length", "custom"),
]


def _cam(key, table):
    for k, _label, cam in table:
        if k == key or cam == key:
            return cam
    raise ValueError("unknown option {!r}".format(key))


def is_dogboned(op):
    return getattr(op, "Proxy", None).__class__.__name__ == "Proxy" and hasattr(op, "BoneBlacklist")


def can_dress(op):
    """True for a toolpath dogbones make sense on: a Profile or Pocket (or a dressup of one), not
    already dogboned, not a V-carve / drill / custom op."""
    if op is None or not hasattr(op, "Path") or is_dogboned(op):
        return False
    base = op
    while getattr(base, "Base", None) is not None and hasattr(base.Base, "Path"):
        base = base.Base
    tid = getattr(getattr(base, "Proxy", None), "__module__", "") or ""
    return any(s in tid for s in ("Profile", "Pocket", "Adaptive"))


def add_dogbones(job, op, style="dogbone", length="adaptive", custom_mm=0.0, name=None):
    """Dress *op* with bones in its inside corners. Returns the dressup, which takes op's place in the Job."""
    import Path.Dressup.DogboneII as DogboneII
    if not can_dress(op):
        raise ValueError("{} is not a profile or pocket toolpath".format(op.Label))
    if op not in job.Operations.Group:
        raise ValueError("{} is not in the job's toolpath list".format(op.Label))
    cam_style, cam_len = _cam(style, STYLES), _cam(length, LENGTHS)
    doc = job.Document
    App.setActiveDocument(doc.Name)
    d = DogboneII.Create(op, name or (op.Label + "_Dogbones"))
    job.Proxy.addOperation(d, op)
    d.Style = cam_style
    d.Incision = cam_len
    d.Custom = "{} mm".format(max(0.0, float(custom_mm or 0.0)))
    if App.GuiUp:
        try:
            from Path.Dressup.Gui.DogboneII import ViewProviderDressup
            d.ViewObject.Proxy = ViewProviderDressup(d.ViewObject)
            op.ViewObject.Visibility = False
        except Exception:
            pass
    job.Operations.Group = [o for o in job.Operations.Group if o is not op]
    doc.recompute()
    return d


def bone_count(d):
    """How many bones the dressup put in (one per inside corner per pass)."""
    try:
        return len(d.Proxy.bones)
    except Exception:
        return 0


def closest_reach(op, corner):
    """Closest the tool centre comes to *corner* (x, y) on a feed move, in mm."""
    import simulation
    moves, _ = simulation.moves_from_commands(op.Path.Commands, (0.0, 0.0, 100.0))
    best = math.inf
    for m in moves:
        if m.rapid:
            continue
        (x0, y0), (x1, y1) = m.p0[:2], m.p1[:2]
        dx, dy = x1 - x0, y1 - y0
        n = dx * dx + dy * dy
        t = 0.0 if n <= 0 else max(0.0, min(1.0, ((corner[0] - x0) * dx + (corner[1] - y0) * dy) / n))
        best = min(best, math.dist((x0 + dx * t, y0 + dy * t), corner))
    return best
