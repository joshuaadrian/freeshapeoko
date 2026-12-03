"""Select / move tool logic without Qt or Coin (tested headless in tests/test_select_move.py).

* is_design_object / design_objects - which document objects count as drawn shapes (sketches, text,
  Text on Path, traces, imported vectors, Draw-tool shapes; never the stock, the job, toolpaths or 3D models)
* pick - the shape under a point on the stock plane (on its outline, else inside it)
* move_objects - move shapes in XY: Placement, or AttachmentOffset for attached sketches / text; objects that
  follow a selected object (an offset of it, a mirror, an array) are left to follow
* box_select - shapes inside a dragged box (window, left to right) or touching it (crossing, right to left)
* SelectController - press / move / release -> selection and a drag with a live preview; the release is one
  undoable "Move" transaction that recomputes the document once (toolpaths follow the shape). A press on
  empty space drags a selection box instead. An optional snapper (snapping.Snapper) adjusts the drag

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import math
import re

import FreeCAD as App

V = App.Vector
FLAT_Z = 0.05          # design shapes are flat (stock-top sketches and text); anything thicker is a solid
NON_DESIGN_PREFIX = ("Path::", "CAM::", "App::DocumentObjectGroup", "App::Origin", "App::Plane", "App::Line")


# ---------------------------------------------------------------------------------------------
# What can be picked
# ---------------------------------------------------------------------------------------------

def _job_members(job):
    out = set()
    if job is None:
        return out
    for attr in ("Stock", "Tools", "Operations", "SetupSheet", "Model"):
        o = getattr(job, attr, None)
        if o is None:
            continue
        out.add(o.Name)
        for c in getattr(o, "Group", []) or []:
            out.add(c.Name)
    out.add(job.Name)
    return out


def _visible(obj):
    """False only when the object is hidden in a real 3D view. Headless runs (or FreeCADGui
    imported with no view) often report Visibility False on brand-new objects; those stay pickable."""
    vo = getattr(obj, "ViewObject", None)
    if vo is None:
        return True
    try:
        if vo.Visibility:
            return True
    except Exception:
        return True
    try:
        import FreeCADGui as Gui
        if Gui.ActiveDocument is None or Gui.activeView() is None:
            return True
    except Exception:
        return True
    return False


def is_design_object(obj, job=None, members=None, include_hidden=False, include_locked=False):
    """True for a visible, flat shape the user drew or imported (not stock, job, toolpaths, 3D models, guide
    lines, the stock grid and rulers, or shapes on a locked layer)."""
    try:
        tid = obj.TypeId
    except Exception:
        return False
    if tid.startswith(NON_DESIGN_PREFIX):
        return False
    import layers
    import stock_grid
    if stock_grid.is_helper(obj) or (not include_locked and layers.is_locked(obj)):
        return False
    if not include_hidden and layers.is_hidden(obj):
        return False                    # on a hidden layer (checked directly, not through the 3D view)
    members = members if members is not None else _job_members(job)
    if obj.Name in members:
        return False
    shape = getattr(obj, "Shape", None)
    if shape is None or shape.isNull() or not shape.Edges or shape.Solids:
        return False
    if shape.BoundBox.ZLength > FLAT_Z:
        return False
    if not include_hidden and not _visible(obj):
        return False
    if tid == "Part::Feature" and any(o.TypeId.startswith("Path::") for o in obj.InList):
        return False                    # the face copy a toolpath was made from, not a drawn shape
    return True


def design_objects(doc, job=None):
    if doc is None:
        return []
    members = _job_members(job)
    return [o for o in doc.Objects if is_design_object(o, job, members)]


# ---------------------------------------------------------------------------------------------
# Hit testing (XY, millimetres)
# ---------------------------------------------------------------------------------------------

def outline_polylines(obj, deflection=0.1):
    """Every edge of the object as an (x, y) polyline."""
    out = []
    for e in obj.Shape.Edges:
        try:
            pts = e.discretize(Deflection=deflection)
        except Exception:
            continue
        if len(pts) >= 2:
            out.append([(p.x, p.y) for p in pts])
    return out


def _closed_polygons(obj, deflection=0.1):
    polys = []
    for w in obj.Shape.Wires:
        try:
            if not w.isClosed():
                continue
            pts = [(p.x, p.y) for p in w.discretize(Deflection=deflection)]
        except Exception:
            continue
        if len(pts) >= 3:
            polys.append(pts)
    return polys


def _point_in_polygon(x, y, poly):
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-30) + xi:
            inside = not inside
        j = i
    return inside


def _dist_point_segment(x, y, a, b):
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 <= 0 else max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / L2))
    return math.hypot(x - (ax + t * dx), y - (ay + t * dy))


def hit_test(obj, x, y, tol):
    """None when (x, y) is not on / in the shape; else (rank, value): (0, distance to outline) when within
    `tol` of an edge, (1, bounding-box area) when inside a closed outline (even-odd, so holes in letters
    are not 'inside')."""
    bb = obj.Shape.BoundBox
    if x < bb.XMin - tol or x > bb.XMax + tol or y < bb.YMin - tol or y > bb.YMax + tol:
        return None
    best = None
    for pl in outline_polylines(obj):
        for a, b in zip(pl, pl[1:]):
            d = _dist_point_segment(x, y, a, b)
            if d <= tol and (best is None or d < best):
                best = d
    if best is not None:
        return (0, best)
    n = sum(1 for poly in _closed_polygons(obj) if _point_in_polygon(x, y, poly))
    if n % 2 == 1:
        return (1, max(bb.XLength, 1e-6) * max(bb.YLength, 1e-6))
    return None


def pick(objs, x, y, tol):
    """The object under (x, y): the nearest outline, else the smallest shape the point is inside."""
    best, best_key = None, None
    for o in objs:
        try:
            h = hit_test(o, x, y, tol)
        except Exception:
            h = None
        if h is not None and (best_key is None or h < best_key):
            best, best_key = o, h
    return best


def _seg_hits_rect(a, b, x0, y0, x1, y1):
    """Liang-Barsky: does segment a-b touch the box?"""
    ax, ay = a
    dx, dy = b[0] - ax, b[1] - ay
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, ax - x0), (dx, x1 - ax), (-dy, ay - y0), (dy, y1 - ay)):
        if abs(p) < 1e-15:
            if q < 0:
                return False
            continue
        t = q / p
        if p < 0:
            if t > t1:
                return False
            t0 = max(t0, t)
        else:
            if t < t0:
                return False
            t1 = min(t1, t)
    return t0 <= t1


def touches_box(obj, x0, y0, x1, y1):
    """True when any part of the shape's outline is in the box, or the box is inside a closed outline."""
    bb = obj.Shape.BoundBox
    if bb.XMax < x0 or bb.XMin > x1 or bb.YMax < y0 or bb.YMin > y1:
        return False
    for pl in outline_polylines(obj, 0.2):
        for a, b in zip(pl, pl[1:]):
            if _seg_hits_rect(a, b, x0, y0, x1, y1):
                return True
    cx, cy = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
    return sum(1 for poly in _closed_polygons(obj, 0.2) if _point_in_polygon(cx, cy, poly)) % 2 == 1


def inside_box(obj, x0, y0, x1, y1, tol=1e-6):
    bb = obj.Shape.BoundBox
    return bb.XMin >= x0 - tol and bb.XMax <= x1 + tol and bb.YMin >= y0 - tol and bb.YMax <= y1 + tol


def box_select(objs, a, b, crossing=False):
    """Shapes in the box with corners a and b ((x, y) mm): fully inside (window) or touching (crossing)."""
    x0, x1 = sorted((a[0], b[0]))
    y0, y1 = sorted((a[1], b[1]))
    test = touches_box if crossing else inside_box
    out = []
    for o in objs:
        try:
            if test(o, x0, y0, x1, y1):
                out.append(o)
        except Exception:
            pass
    return out


# ---------------------------------------------------------------------------------------------
# Moving
# ---------------------------------------------------------------------------------------------

def _is_attached(obj):
    mm = getattr(obj, "MapMode", None)
    if mm is None or mm == "Deactivated" or not hasattr(obj, "AttachmentOffset"):
        return False
    support = getattr(obj, "AttachmentSupport", None)
    if support is None:
        support = getattr(obj, "Support", None)
    return bool(support)


def movers(objs):
    """Objects to move: those that do not depend on another selected object (an offset / mirror / array of
    a selected shape follows its source, so moving both would move it twice)."""
    objs = list(objs)
    out = []
    for o in objs:
        follows = False
        for other in objs:
            if other is o:
                continue
            try:
                if other in o.OutListRecursive:
                    follows = True
                    break
            except Exception:
                pass
        if not follows:
            out.append(o)
    return out


def translate_object(obj, dx, dy):
    """Shift one object by (dx, dy) in the global XY plane without recomputing."""
    d = V(dx, dy, 0)
    if _is_attached(obj):
        # Placement = attacher * AttachmentOffset, so shift the offset by the delta in the attacher's frame
        off = App.Placement(obj.AttachmentOffset)
        attacher_rot = obj.Placement.Rotation.multiply(off.Rotation.inverted())
        local = attacher_rot.inverted().multVec(d)
        off.Base = off.Base + local
        obj.AttachmentOffset = off
    else:
        pl = App.Placement(obj.Placement)
        pl.Base = pl.Base + d
        obj.Placement = pl


# -- toolpaths made from a shape ------------------------------------------------------------
# The wizards build a toolpath from a hidden copy of the shape's faces (pocket, profile, V-carve, clearing)
# or from G-code worked out from them (flat-bottom V-carve walls, chamfer, texture), so those do not follow
# the sketch by themselves. When shapes are moved, the copies / G-code that belong to them move along.

BBOX_MATCH_MM = 15.0         # a toolpath's footprint may differ from its shape's by a tool radius or a chamfer


def _mismatch(a, b):
    return max(abs(a.XMin - b.XMin), abs(a.XMax - b.XMax), abs(a.YMin - b.YMin), abs(a.YMax - b.YMax))


def best_owner(bb, designs, max_mismatch=BBOX_MATCH_MM):
    """The drawn shape whose footprint matches `bb` best (None when nothing is close)."""
    best = None
    for o in designs:
        m = _mismatch(o.Shape.BoundBox, bb)
        if m <= max_mismatch and (best is None or m < best[0]):
            best = (m, o)
    return best[1] if best else None


_WORD = re.compile(r"(?<![A-Za-z])([XY])(-?\d*\.?\d+)")


def shift_gcode_line(line, dx, dy):
    """Shift the absolute X / Y words of one G-code line (comments are left alone)."""
    stripped = line.lstrip()
    if not stripped or stripped[0] in "(;%":
        return line
    cut = len(line)
    for ch in "(;":
        i = line.find(ch)
        if i != -1:
            cut = min(cut, i)
    head, tail = line[:cut], line[cut:]

    def sub(m):
        d = dx if m.group(1) == "X" else dy
        return "%s%.4f" % (m.group(1), float(m.group(2)) + d)
    return _WORD.sub(sub, head) + tail


def _path_bbox(op):
    pts = []
    cur = {"X": 0.0, "Y": 0.0}
    for c in op.Path.Commands:
        for k in "XY":
            if k in c.Parameters:
                cur[k] = c.Parameters[k]
        if c.Name in ("G1", "G01", "G2", "G02", "G3", "G03"):
            pts.append((cur["X"], cur["Y"]))
    if not pts:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return App.BoundBox(min(xs), min(ys), 0, max(xs), max(ys), 0)


def _dressup_base(o):
    """The operation a dressup wraps, or None. Same guards as cam_ops._single_base so a unittest.mock
    cannot make the walk below loop forever (see 03faaee)."""
    base = getattr(o, "Base", None)
    if base is None or base is o or isinstance(base, (list, tuple)) or not hasattr(base, "Path"):
        return None
    if not isinstance(getattr(base, "Name", None), str):
        return None
    return base


def _unwrap_dressup(top, limit=32):
    """Walk dressup.Base down to the wrapped operation. Returns (op, [dressups from outer to inner])."""
    op, chain, seen = top, [], set()
    for _ in range(limit):
        base = _dressup_base(op)
        if base is None or id(base) in seen or id(op) in seen:
            break
        seen.add(id(op))
        chain.append(op)
        op = base
    return op, chain


def toolpath_followers(job, moved, designs):
    """What belongs to the moved shapes: {'features': [...], 'custom': [...], 'tags': [...]}.
    `moved` is every drawn shape that ends up displaced (the selection and whatever follows it)."""
    out = {"features": [], "custom": [], "tags": []}
    if job is None or not moved:
        return out
    moved_names = {o.Name for o in moved if isinstance(getattr(o, "Name", None), str)}
    group = getattr(getattr(job, "Operations", None), "Group", None)
    try:
        ops = list(group) if isinstance(group, (list, tuple)) else []
    except TypeError:
        return out
    seen = set()
    for top in ops:
        op, chain = _unwrap_dressup(top)
        name = getattr(op, "Name", None)
        if not isinstance(name, str) or name in seen:
            continue
        seen.add(name)
        owner = None
        feats = []
        sources = list(getattr(op, "TextureSources", None) or []) if "TextureSources" in getattr(
            op, "PropertiesList", []) else []
        if sources:
            for src in sources:
                src_name = getattr(src, "Name", None)
                if isinstance(src_name, str) and src_name in moved_names:
                    owner = src
                    break
            if owner is not None:
                out["custom"].append(op)
                for d in chain + list(op.InListRecursive):
                    if hasattr(d, "Positions") and d not in out["tags"]:
                        out["tags"].append(d)
                continue
            # sources exist but none were moved: do not fall through to bbox matching
            continue
        base = getattr(op, "Base", None)
        if isinstance(base, (list, tuple)) and base:
            feats = [b[0] for b in base if getattr(b[0], "TypeId", "") == "Part::Feature"]
            bb = None
            for f in feats:
                bb = App.BoundBox(f.Shape.BoundBox) if bb is None else (bb.add(f.Shape.BoundBox) or bb)
            if bb is not None:
                owner = best_owner(bb, designs)
        elif getattr(op, "Source", None) == "Text" and hasattr(op, "Gcode"):
            bb = _path_bbox(op)
            if bb is not None:
                owner = best_owner(bb, designs)
        if owner is None or owner.Name not in moved_names:
            continue
        if feats:
            for f in feats:
                if f not in out["features"]:
                    out["features"].append(f)
        else:
            out["custom"].append(op)
        for d in chain + list(op.InListRecursive):
            if hasattr(d, "Positions") and d not in out["tags"]:
                out["tags"].append(d)
    return out


def _displaced(selected, designs):
    """The selection plus every drawn shape that follows it (an offset / mirror / array of a selected shape)."""
    sel = {o.Name for o in selected}
    out = []
    for o in designs:
        if o.Name in sel:
            out.append(o)
            continue
        try:
            if any(s in o.OutListRecursive for s in selected):
                out.append(o)
        except Exception:
            pass
    return out


def followers_of(objs):
    """The toolpath parts that belong to *objs* (see toolpath_followers), worked out now - for callers that
    transform several shapes in turn and must match them before anything moves."""
    try:
        import cam_ops
        mv = movers(objs)
        if not mv:
            return {"features": [], "custom": [], "tags": []}
        doc = mv[0].Document
        job = cam_ops.find_job(doc)
        designs = design_objects(doc, job)
        return toolpath_followers(job, _displaced(objs, designs), designs)
    except Exception as e:
        App.Console.PrintWarning("FreeShapeoko: could not match toolpaths to the shapes (%s)\n" % e)
        return {"features": [], "custom": [], "tags": []}


def move_objects(objs, dx, dy, recompute=True, toolpaths=True, follow=None):
    """Move shapes by (dx, dy) mm (and the toolpaths made from them). Returns the shapes actually moved;
    `last_followers` holds the toolpath parts that went with them. *follow*: followers worked out earlier
    (followers_of) instead of matching now."""
    global last_followers
    mv = movers(objs)
    if follow is not None:
        toolpaths = False
    else:
        follow = {"features": [], "custom": [], "tags": []}
    if toolpaths and mv:
        try:
            import cam_ops
            doc = mv[0].Document
            job = cam_ops.find_job(doc)
            designs = design_objects(doc, job)
            if job is not None:
                follow = toolpath_followers(job, _displaced(objs, designs), designs)
        except Exception as e:
            App.Console.PrintWarning("FreeShapeoko: could not match toolpaths to the moved shapes (%s)\n" % e)
    for o in mv:
        translate_object(o, dx, dy)
    for f in follow["features"]:
        translate_object(f, dx, dy)
    for op in follow["custom"]:
        op.Gcode = [shift_gcode_line(l, dx, dy) for l in op.Gcode]
    for t in follow["tags"]:
        try:
            t.Positions = [App.Vector(p.x + dx, p.y + dy, p.z) for p in t.Positions]
        except Exception:
            pass
    last_followers = follow
    if recompute:
        for d in {o.Document for o in mv}:
            d.recompute()
    return mv


last_followers = {"features": [], "custom": [], "tags": []}


# -- rotation (Rotate, Nest Parts): the toolpaths made from a shape turn with it ------------------

_WORD_ANY = re.compile(r"(?<![A-Za-z])([XYIJ])(-?\d*\.?\d+)")


def rotate_point(x, y, angle_deg, cx, cy):
    a = math.radians(angle_deg)
    c, s = math.cos(a), math.sin(a)
    dx, dy = x - cx, y - cy
    return cx + dx * c - dy * s, cy + dx * s + dy * c


def _f4(v):
    t = "%.4f" % v
    return "0.0000" if t == "-0.0000" else t


def rotate_gcode(lines, angle_deg, cx, cy, start=(0.0, 0.0)):
    """Rotate absolute G-code about (cx, cy): X / Y become the rotated point (both words written once a
    line has either, since one modal coordinate changes both), I / J arc offsets turn as vectors.
    Comments and other words are kept."""
    cur = list(start)
    a = math.radians(angle_deg)
    c, s = math.cos(a), math.sin(a)
    out = []
    for line in lines:
        stripped = line.lstrip()
        if not stripped or stripped[0] in "(;%":
            out.append(line)
            continue
        cut = len(line)
        for ch in "(;":
            i = line.find(ch)
            if i != -1:
                cut = min(cut, i)
        head, tail = line[:cut], line[cut:]
        words = {m.group(1): float(m.group(2)) for m in _WORD_ANY.finditer(head)}
        if not words:
            out.append(line)
            continue
        rest = _WORD_ANY.sub("", head).rstrip()
        new = []
        if "X" in words or "Y" in words:
            cur[0] = words.get("X", cur[0])
            cur[1] = words.get("Y", cur[1])
            x, y = rotate_point(cur[0], cur[1], angle_deg, cx, cy)
            new.append("X%s Y%s" % (_f4(x), _f4(y)))
        if "I" in words or "J" in words:
            i, j = words.get("I", 0.0), words.get("J", 0.0)
            new.append("I%s J%s" % (_f4(i * c - j * s), _f4(i * s + j * c)))
        rest = re.sub(r"\s+", " ", rest).strip()
        out.append((rest + " " if rest else "") + " ".join(new) + ((" " + tail.strip()) if tail.strip() else ""))
    return out


def _rotate_placement(obj, about):
    if _is_attached(obj):
        off = App.Placement(obj.AttachmentOffset)
        attacher = obj.Placement.multiply(off.inverse())
        obj.AttachmentOffset = attacher.inverse().multiply(about).multiply(obj.Placement)
    else:
        obj.Placement = about.multiply(obj.Placement)


def rotate_objects(objs, angle_deg, center=None, recompute=True, toolpaths=True, follow=None):
    """Rotate shapes about Z through *center* (default: the centre of their bounding box) and turn the
    toolpaths made from them too: the hidden face copies pockets / profiles / V-carves cut (their ops
    rebuild on recompute), custom G-code (flat V-carve walls, chamfers, textures, rotated with arcs) and tab
    positions. Returns the shapes rotated; `last_followers` holds what went with them."""
    global last_followers
    mv = movers(objs)
    if not mv:
        return []
    if center is None:
        bb = None
        for o in mv:
            bb = App.BoundBox(o.Shape.BoundBox) if bb is None else (bb.add(o.Shape.BoundBox) or bb)
        center = (bb.Center.x, bb.Center.y)
    cx, cy = float(center[0]), float(center[1])
    if follow is not None:
        toolpaths = False
    else:
        follow = {"features": [], "custom": [], "tags": []}
    if toolpaths:
        try:
            import cam_ops
            doc = mv[0].Document
            job = cam_ops.find_job(doc)
            designs = design_objects(doc, job)
            if job is not None:
                follow = toolpath_followers(job, _displaced(objs, designs), designs)
        except Exception as e:
            App.Console.PrintWarning("FreeShapeoko: could not match toolpaths to the rotated shapes (%s)\n" % e)
    rot = App.Placement(V(0, 0, 0), App.Rotation(V(0, 0, 1), angle_deg))
    about = App.Placement(V(cx, cy, 0), App.Rotation()).multiply(rot).multiply(
        App.Placement(V(-cx, -cy, 0), App.Rotation()))
    for o in mv:
        _rotate_placement(o, about)
    for f in follow["features"]:
        _rotate_placement(f, about)
    for op in follow["custom"]:
        op.Gcode = rotate_gcode(list(op.Gcode), angle_deg, cx, cy)
    for t in follow["tags"]:
        try:
            pts = [rotate_point(p.x, p.y, angle_deg, cx, cy) + (p.z,) for p in t.Positions]
            t.Positions = [App.Vector(*q) for q in pts]
        except Exception:
            pass
    last_followers = follow
    if recompute:
        for d in {o.Document for o in mv}:
            d.recompute()
    return mv


def rotate_in_transaction(doc, objs, angle_deg, center=None, name="Rotate"):
    doc.openTransaction(name)
    try:
        mv = rotate_objects(objs, angle_deg, center)
        doc.commitTransaction()
    except Exception:
        doc.abortTransaction()
        raise
    return mv


def follower_count():
    """Toolpaths that went along with the last move."""
    f = last_followers
    return len(f["features"]) + len(f["custom"])


def move_in_transaction(doc, objs, dx, dy, name="Move"):
    """One undoable step: shift the shapes and their toolpaths, recompute once."""
    doc.openTransaction(name)
    try:
        mv = move_objects(objs, dx, dy)
        doc.commitTransaction()
    except Exception:
        doc.abortTransaction()
        raise
    return mv


# ---------------------------------------------------------------------------------------------
# Gesture controller
# ---------------------------------------------------------------------------------------------

def _snap(v, step=0.01):
    return round(v / step) * step


class SelectController:
    """Press / move / release on the stock plane -> selection and move.

    Callbacks (all optional):
      get_objects()        design objects that can be picked
      get_selection()      list of selected objects
      set_selection(list)  replace the selection
      tol(xy)              pick tolerance in mm at that pixel
      on_preview(polylines | None, dx, dy)   live outline while dragging (None clears it)
      on_status(text)
      on_moved(objs, dx, dy)                 after the release committed
      snapper(moving, others)                a snapping.Snapper (or None) for the shapes being dragged
    """
    DRAG_PX = 4

    def __init__(self, doc, get_objects, get_selection, set_selection, tol=None, on_preview=None,
                 on_status=None, on_moved=None, fmt=None, snapper=None):
        self.doc = doc
        self.get_objects = get_objects
        self.get_selection = get_selection
        self.set_selection = set_selection
        self.tol = tol or (lambda xy: 0.5)
        self.on_preview = on_preview or (lambda *a: None)
        self.on_status = on_status or (lambda *a: None)
        self.on_moved = on_moved or (lambda *a: None)
        self.fmt = fmt or (lambda mm: "%.2f mm" % mm)
        self.make_snapper = snapper
        self.reset()

    def reset(self):
        self.armed = False
        self.dragging = False
        self.press_pt = None
        self.press_xy = None
        self.hit = None
        self.additive = False
        self.was_selected = False
        self.delta = (0.0, 0.0)
        self._lines = []
        self.boxing = False
        self.box_crossing = False
        self.snap_kind = None
        self._snapper = None

    # -- helpers
    def _selected(self):
        return [o for o in self.get_selection() if o is not None]

    def _targets(self):
        names = {o.Name for o in self.get_objects()}
        return movers([o for o in self._selected() if o.Name in names])

    def _moved_text(self, moved, dx, dy):
        n, t = len(moved), follower_count()
        extra = "" if not t else " and %d toolpath%s" % (t, "" if t == 1 else "s")
        return "Moved %d shape%s%s   dX %s   dY %s" % (n, "" if n == 1 else "s", extra, self.fmt(dx), self.fmt(dy))

    # -- events
    def press(self, pt, xy, additive=False):
        self.reset()
        hit = pick(self.get_objects(), pt.x, pt.y, self.tol(xy))
        self.hit, self.additive = hit, additive
        if hit is None:
            if not additive:
                self.set_selection([])
            self.on_status("")
            # a drag from here draws a selection box
            self.armed = True
            self.boxing = True
            self.press_pt, self.press_xy = pt, xy
            return None
        sel = self._selected()
        self.was_selected = hit in sel
        if not self.was_selected:
            self.set_selection(sel + [hit] if additive else [hit])
        self.armed = True
        self.press_pt, self.press_xy = pt, xy
        return hit

    def _box_preview(self, pt):
        a, b = self.press_pt, pt
        return [[(a.x, a.y), (b.x, a.y), (b.x, b.y), (a.x, b.y), (a.x, a.y)]]

    def move(self, pt, xy):
        if not self.armed:
            return
        if not self.dragging:
            if math.hypot(xy[0] - self.press_xy[0], xy[1] - self.press_xy[1]) <= self.DRAG_PX:
                return
            self.dragging = True
            self._lines = []
            if not self.boxing:
                targets = self._targets()
                for o in targets:
                    self._lines.extend(outline_polylines(o, 0.2))
                if self.make_snapper is not None:
                    names = {o.Name for o in _displaced(targets, self.get_objects())}
                    others = [o for o in self.get_objects() if o.Name not in names]
                    try:
                        self._snapper = self.make_snapper(targets, others)
                    except Exception:
                        self._snapper = None
        if self.boxing:
            # left to right: window (shapes fully inside); right to left: crossing (shapes it touches)
            self.box_crossing = xy[0] < self.press_xy[0]
            self.on_preview(self._box_preview(pt), 0.0, 0.0)
            self.on_status("Crossing select: shapes the box touches" if self.box_crossing
                           else "Window select: shapes fully inside the box")
            return
        dx = _snap(pt.x - self.press_pt.x)
        dy = _snap(pt.y - self.press_pt.y)
        self.snap_kind, at = None, None
        if self._snapper is not None:
            tol = self.tol(xy)
            dx, dy, self.snap_kind, at = self._snapper.snap(dx, dy, tol)
        self.delta = (dx, dy)
        lines = [[(x + dx, y + dy) for x, y in pl] for pl in self._lines]
        if at is not None:
            import snapping
            lines += snapping.marker(at, max(self.tol(xy) * 0.6, 0.2))
        self.on_preview(lines, dx, dy)
        extra = ""
        if self.snap_kind:
            import snapping
            extra = "   snap: %s" % snapping.KIND_TEXT.get(self.snap_kind, self.snap_kind)
        self.on_status("Move   dX %s   dY %s%s" % (self.fmt(dx), self.fmt(dy), extra))

    def release(self, pt, xy):
        if not self.armed:
            return None
        if self.boxing:
            if self.dragging:
                self.move(pt, xy)
            dragged, crossing, additive, a = self.dragging, self.box_crossing, self.additive, self.press_pt
            if dragged:
                self.on_preview(None, 0.0, 0.0)
            self.reset()
            if not dragged:
                return None
            picked = box_select(self.get_objects(), (a.x, a.y), (pt.x, pt.y), crossing)
            if additive:
                sel = self._selected()
                picked = sel + [o for o in picked if o not in sel]
            self.set_selection(picked)
            n = len(picked)
            self.on_status("%d shape%s selected" % (n, "" if n == 1 else "s"))
            return None
        if self.dragging:
            self.move(pt, xy)
            dx, dy = self.delta
            self.on_preview(None, 0.0, 0.0)
            objs = self._targets()
            self.reset()
            if (abs(dx) < 1e-9 and abs(dy) < 1e-9) or not objs:
                return None
            moved = move_in_transaction(self.doc, objs, dx, dy)
            self.on_status(self._moved_text(moved, dx, dy))
            self.on_moved(moved, dx, dy)
            return moved
        # a plain click on something that was already selected
        hit, additive, was = self.hit, self.additive, self.was_selected
        self.reset()
        if was:
            sel = self._selected()
            if additive:
                self.set_selection([o for o in sel if o is not hit])
            elif len(sel) > 1:
                self.set_selection([hit])
        return None

    def cancel(self):
        had = self.dragging
        if had:
            self.on_preview(None, 0.0, 0.0)
            self.on_status("")
        self.reset()
        return had

    def nudge(self, dx, dy):
        """Arrow keys: move the selection by (dx, dy) mm as one undoable step."""
        objs = self._targets()
        if not objs:
            return None
        moved = move_in_transaction(self.doc, objs, dx, dy, "Nudge")
        self.on_status(self._moved_text(moved, dx, dy))
        self.on_moved(moved, dx, dy)
        return moved
