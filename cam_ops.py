"""
GUI-free builders for FreeShapeoko's advanced operations (FreeCAD 1.1 CAM):

* adaptive clearing for 2D areas (+ optional rest/finish pass with a smaller bit)
* flat-bottom V-carve (V-bit walls via Vcarve with a max depth + flat endmill floor pocket)
* text for V-carving (Draft ShapeString at Z=0)
* 3D roughing (Adaptive, model-aware) and 3D finishing: Surface (drop-cutter raster) or
  Waterline when OpenCamLib is importable (pip package `opencamlib`), otherwise model-aware
  Adaptive profiling = waterline-style finishing

All ops: feeds from feeds_speeds.recommend_for_job() go on the tool controller, depth
expressions are cleared before assigning depths, tool controllers are reused only for the
same bit and otherwise get a unique tool number, and view providers are attached.
Z zero = stock top; depths below it are negative. Units: mm.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import json
import math
import os
import re
from contextlib import contextmanager

import FreeCAD as App

import feeds_speeds

SHAPE_FILES = {"EndMill": "endmill.fcstd", "BallEnd": "ballend.fcstd", "VBit": "v-bit.fcstd"}
PLACEHOLDER_PREFIX = "StockPlaceholder"


# ---------------------------------------------------------------------------------------
# tool library / jobs
# ---------------------------------------------------------------------------------------

def load_tools():
    base = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(base, "Resources", "tools", "carbide3d_tools.json")
    if not os.path.exists(path):
        import freeshapeoko_path
        path = freeshapeoko_path.resource_path("Resources", "tools", "carbide3d_tools.json")
    with open(path, "r", encoding="utf-8") as f:
        tools = json.load(f).get("tools", [])
    try:                                   # custom tools (imported bundles) join the built-in library
        import sharing
        extra = sharing.load_user_tools()
    except Exception:
        extra = []
    if extra:
        mine = {str(t.get("part_number")) for t in extra}
        tools = [t for t in tools if str(t.get("part_number")) not in mine] + extra
    return tools


def find_tool(part_number, tools=None):
    for t in tools or load_tools():
        if t.get("part_number") == part_number:
            return t
    return None


def tools_of_type(*types):
    return [t for t in load_tools() if t.get("type") in types]


def find_job(doc=None):
    doc = doc or App.ActiveDocument
    if doc is None:
        return None
    for o in doc.Objects:
        if hasattr(o, "Proxy") and hasattr(o, "Stock") and hasattr(o, "Operations"):
            return o
    return None


@contextmanager
def patched_user_input(tc):
    """FreeCAD 1.1.x PathUtils.findToolController crashes headless with 2+ TCs; answer for it."""
    original = None
    PathUtils = None
    try:
        from PathScripts import PathUtils as _PU
        PathUtils = _PU
        if hasattr(PathUtils, "UserInput"):
            original = PathUtils.UserInput

            class _UI:
                @staticmethod
                def selectedToolController():
                    return tc

            PathUtils.UserInput = _UI
    except Exception:
        pass
    try:
        yield
    finally:
        if PathUtils is not None and original is not None:
            PathUtils.UserInput = original


def tool_data(tool, rec):
    g = tool.get("geometry", {})
    return {
        "name": tool.get("name", "Tool"),
        "type": tool.get("type", "EndMill"),
        "diameter": g.get("diameter", 6.35),
        "flutes": g.get("flutes", 2),
        "angle": g.get("angle", 90),
        "tip_diameter": g.get("tip_diameter", 0.1),
        "speed_rpm": rec["rpm"],
        "feed_rate_mm_min": rec["feed_mm_min"],
        "plunge_rate_mm_min": rec["plunge_mm_min"],
    }


def get_or_create_tc(job, tool, rec):
    """Tool controller for this exact bit (reused + refreshed) or a new one with a unique number."""
    td = tool_data(tool, rec)
    for tc in job.Tools.Group:
        if feeds_speeds.tc_matches(tc, td["name"]):
            feeds_speeds.apply_tc_settings(tc, td)
            return tc
    from Path.Tool.toolbit.models.base import ToolBit
    from Path.Tool import Controller as PathToolController
    params = {"Diameter": "{} mm".format(td["diameter"]), "Flutes": int(td["flutes"])}
    if td["type"] == "VBit":
        params["CuttingEdgeAngle"] = "{} \u00b0".format(td["angle"])
        params["TipDiameter"] = "{} mm".format(td["tip_diameter"])
    tb = ToolBit.from_dict({"name": td["name"], "shape": SHAPE_FILES.get(td["type"], "endmill.fcstd"),
                            "parameter": params, "attribute": {}})
    bit = tb.attach_to_doc(doc=job.Document)
    tc = PathToolController.Create(name="TC: {}".format(td["name"]), tool=bit,
                                   toolNumber=feeds_speeds.next_tool_number(job))
    feeds_speeds.apply_tc_settings(tc, td)
    job.Tools.Group = job.Tools.Group + [tc]
    return tc


def new_op(create_fn, name, job, tc):
    with patched_user_input(tc):
        op = create_fn(name, obj=None, parentJob=job)
    if op is None:
        raise RuntimeError("{} could not be created".format(name))
    op.ToolController = tc
    return op


def set_depths(op, start, final, stepdown=None):
    for prop in ("StartDepth", "FinalDepth", "StepDown"):
        if prop in op.PropertiesList:
            op.setExpression(prop, None)
    op.StartDepth = start
    op.FinalDepth = final
    if stepdown and stepdown > 0 and "StepDown" in op.PropertiesList:
        op.StepDown = stepdown


def _single_base(op):
    """The one object a dressup wraps (op.Base), or None. A Profile's Base is a list of (object, subs)."""
    base = getattr(op, "Base", None)
    if base is None or base is op or isinstance(base, (list, tuple)) or not hasattr(base, "Path"):
        return None
    # Same guard as post._dressup_base: Mock auto-attributes are not document objects.
    if not isinstance(getattr(base, "Name", None), str):
        return None
    return base


def tool_controller_of(op):
    """The op's ToolController; for a dressup (Tag, Dogbone, Array ...) that of the operation it wraps."""
    for _ in range(8):
        tc = getattr(op, "ToolController", None)
        if tc is not None:
            return tc
        op = _single_base(op)
        if op is None:
            return None
    return None


def shadowed_ops(ops):
    """Operations that another operation in *ops* wraps as a dressup. The dressup posts and simulates the
    cut; its base must not be posted or counted again."""
    names = set()
    for op in ops:
        base = _single_base(op)
        seen = set()
        while base is not None and id(base) not in seen:
            seen.add(id(base))
            name = getattr(base, "Name", None)
            if isinstance(name, str):
                names.add(name)
            base = _single_base(base)
    return {op.Name for op in ops if op.Name in names}


def operation_is_usable(op):
    """False if *op* was removed from the document, has no Name, or has no tool controller (a dressup uses the
    tool controller of the operation it wraps).

    SimulatorGL.SimPlay calls PathDressup.toolController(op) -> baseOp, which does
    ``"Dressup" in path.Name`` and TypeErrors when Name is None."""
    try:
        if op is None:
            return False
        name = op.Name
        if not name:
            return False
        doc = op.Document
        if doc is None or doc.getObject(name) is not op:
            return False
        tc = tool_controller_of(op)
        if tc is None:
            return False
        _ = tc.Name
        return True
    except Exception:
        return False


def prune_invalid_operations(job):
    """Drop removed / nameless operations from job.Operations.Group. Returns how many were dropped."""
    group = list(job.Operations.Group)
    keep = [op for op in group if operation_is_usable(op)]
    dropped = len(group) - len(keep)
    if dropped:
        job.Operations.Group = keep
        App.Console.PrintWarning(
            "FreeShapeoko: removed {} invalid operation(s) from the Job (they cannot be simulated)\n".format(dropped)
        )
    return dropped


def finalize(job, op):
    if op not in job.Operations.Group:
        job.Proxy.addOperation(op, before=None)
    prune_invalid_operations(job)
    try:
        if App.GuiUp:
            from commands.op_view import attach_job_view_provider
            attach_job_view_provider(job)  # no-op if the Job already has a proper provider
    except Exception as e:
        App.Console.PrintLog("FreeShapeoko: job view provider skipped: {}\n".format(e))
    job.Document.recompute()
    try:
        if App.GuiUp:
            from commands.op_view import attach_view_provider
            attach_view_provider(op)
    except Exception as e:
        App.Console.PrintLog("FreeShapeoko: view provider repair skipped: {}\n".format(e))
    if len(op.Path.Commands) == 0:
        App.Console.PrintWarning(
            "FreeShapeoko: '{}' produced no toolpath; check geometry and depths.\n".format(op.Label))
    return op


def rec_for(job, tool, overrides=None):
    rec = dict(feeds_speeds.recommend_for_job(job, tool))
    for k, v in (overrides or {}).items():
        if v:
            rec[k] = v
    return rec


# ---------------------------------------------------------------------------------------
# 2D geometry
# ---------------------------------------------------------------------------------------

_SPLINE_TYPES = ("Part::GeomBSplineCurve", "Part::GeomBezierCurve")


def safe_face(face, deflection=0.01):
    """A face OpenCASCADE can offset without crashing.

    FreeCAD's 2D offset (Face.makeOffset2D, used for inscribed radius, flat-floor insets and rest
    machining) segfaults on some faces whose outlines are B-spline curves, notably holed TrueType
    letters (B b d g p q 6 8 9 in Arial) on Apple Silicon: a native crash, not a Python error, so it
    cannot be caught. Planar faces with spline edges are therefore rebuilt from polylines
    (`deflection` mm chord error, 0.01 mm by default), which never crashed in testing. Faces made only
    of lines and arcs are returned unchanged.
    """
    import Part
    try:
        if face.Surface.TypeId != "Part::GeomPlane":
            return face
        if not any(e.Curve.TypeId in _SPLINE_TYPES for e in face.Edges):
            return face
        wires = []
        for w in face.Wires:
            pts = w.discretize(Deflection=deflection)
            if len(pts) < 3:
                return face
            if pts[0].distanceToPoint(pts[-1]) > 1e-9:
                pts.append(pts[0])
            wires.append(Part.makePolygon(pts))
        made = Part.makeFace(wires, "Part::FaceMakerBullseye")
        if made.isNull() or not made.Faces or abs(made.Area - face.Area) > 0.02 * max(face.Area, 1e-9):
            return face
        return made.Faces[0] if len(made.Faces) == 1 else face
    except Exception:
        return face


def faces_from_objects(objs):
    """Planar faces from closed sketches / Part objects with faces (ShapeString text too).
    Spline outlines are made offset-safe (see safe_face)."""
    import Part
    faces = []
    for obj in objs:
        shape = getattr(obj, "Shape", None)
        if shape is None or shape.isNull():
            continue
        if shape.Faces:
            faces.extend(safe_face(f.copy()) for f in shape.Faces)
            continue
        wires = [w for w in shape.Wires if w.isClosed()]
        if wires:
            try:
                made = Part.makeFace(wires, "Part::FaceMakerBullseye")
                faces.extend(safe_face(f) for f in made.Faces)
            except Exception as e:
                App.Console.PrintWarning("FreeShapeoko: could not make a face from {}: {}\n".format(obj.Label, e))
    return faces


def open_wires_from_objects(objs):
    """Open wires from sketches or Part objects (closed outlines are ignored)."""
    import Part
    wires = []
    for obj in objs:
        shape = getattr(obj, "Shape", None)
        if shape is None or shape.isNull():
            continue
        found = False
        for w in shape.Wires:
            if not w.isClosed():
                wires.append(w.copy())
                found = True
        if found or shape.Wires:
            continue
        if not shape.Edges:
            continue
        try:
            w = Part.Wire(Part.__sortEdges__(list(shape.Edges)))
        except Exception:
            continue
        if not w.isClosed():
            wires.append(w)
    return wires


def face_feature(doc, faces, name="ClearingArea", inset=0.0):
    """Hidden Part::Feature holding faces (optionally inset by `inset` mm). None if empty."""
    import Part
    out = []
    for f in faces:
        if inset > 0:
            try:
                off = f.makeOffset2D(-inset, join=0)
                out.extend(ff for ff in off.Faces if ff.Area > 1e-6)
            except Exception:
                continue
        else:
            out.append(f)
    if not out:
        return None
    feat = doc.addObject("Part::Feature", name)
    feat.Shape = Part.makeCompound(out) if len(out) > 1 else out[0]
    if getattr(feat, "ViewObject", None) is not None:
        feat.ViewObject.Visibility = False
    doc.recompute()
    return feat


def face_base(feat):
    return [(feat, tuple("Face{}".format(i + 1) for i in range(len(feat.Shape.Faces))))]


# ---------------------------------------------------------------------------------------
# 1. adaptive clearing (+ rest/finish pass)
# ---------------------------------------------------------------------------------------

def create_adaptive_clearing(job, area_feat, tool, depth_mm, stepdown_mm=None, stepover_pct=None,
                             stock_to_leave_mm=0.0, finishing_profile=False, name="AdaptiveClear",
                             feed=None, plunge=None):
    import Path.Op.Adaptive as PathAdaptive
    rec = rec_for(job, tool, {"feed_mm_min": feed, "plunge_mm_min": plunge})
    tc = get_or_create_tc(job, tool, rec)
    op = new_op(PathAdaptive.Create, name, job, tc)
    op.Base = face_base(area_feat)
    op.OperationType = "Clearing"
    op.Side = "Inside"
    op.StepOver = int(round(stepover_pct or rec["stepover_pct"]))
    op.StockToLeave = float(stock_to_leave_mm or 0.0)
    op.FinishingProfile = bool(finishing_profile)
    set_depths(op, 0.0, -abs(depth_mm), stepdown_mm or rec["depth_per_pass_mm"])
    return finalize(job, op), rec


def _offset_faces(faces, dist):
    out = []
    for f in faces:
        try:
            out.extend(ff for ff in f.makeOffset2D(dist, join=0).Faces if ff.Area > 1e-6)
        except Exception:
            continue
    return out


def rest_region_faces(faces, rough_dia_mm, rough_leave_mm, small_dia_mm):
    """Material the roughing pass left (walls with stock-to-leave and corners the big bit could
    not reach), grown by two small-bit diameters into already-cleared air so the small bit (and
    its helix entry) fits.
    FreeCAD 1.1.4's Adaptive has no rest-machining option, so this is computed geometrically:
    reached = (area offset in by R+leave) offset out by R; rest = area - reached."""
    import Part
    r = rough_dia_mm / 2.0
    out = []
    for f in faces:
        centres = _offset_faces([f], -(r + rough_leave_mm))
        reached = _offset_faces(centres, r)
        rest = f
        for rf in reached:
            rest = rest.cut(rf)
        rest_faces = [x for x in rest.Faces if x.Area > 1e-3]
        if not rest_faces:
            continue
        grown = _offset_faces(rest_faces, 2.0 * small_dia_mm)
        if not grown:
            continue
        region = f.common(Part.makeCompound(grown) if len(grown) > 1 else grown[0])
        out.extend(x for x in region.Faces if x.Area > 1e-3)
    return out


def create_rest_pass(job, area_feat, small_tool, depth_mm, stepdown_mm=None, stepover_pct=None,
                     name="RestFinish", rough_tool=None, rough_stock_to_leave_mm=0.0,
                     feed=None, plunge=None):
    """Adaptive with a smaller bit, no stock left, finishing profile on.

    With `rough_tool` it is true rest machining: only the region the roughing bit left behind
    (see rest_region_faces) is cut. Without it the whole area is re-cleared. Returns (op, rec);
    op is None when nothing is left to cut."""
    feat = area_feat
    if rough_tool is not None:
        faces = list(area_feat.Shape.Faces)
        rough_dia = rough_tool.get("geometry", {}).get("diameter", 6.35)
        small_dia = small_tool.get("geometry", {}).get("diameter", 3.175)
        region = rest_region_faces(faces, rough_dia, float(rough_stock_to_leave_mm or 0.0), small_dia)
        if not region:
            App.Console.PrintMessage("FreeShapeoko: roughing bit reached everything; no rest pass needed\n")
            return None, rec_for(job, small_tool)
        feat = face_feature(job.Document, region, "RestArea")
    return create_adaptive_clearing(job, feat, small_tool, depth_mm, stepdown_mm, stepover_pct,
                                    0.0, True, name, feed=feed, plunge=plunge)


# ---------------------------------------------------------------------------------------
# 2. flat-bottom V-carve and text
# ---------------------------------------------------------------------------------------

def create_vcarve(job, area_feat, vbit, max_depth_mm, name="VCarve", feed=None, plunge=None):
    import Path.Op.Vcarve as PathVcarve
    rec = rec_for(job, vbit, {"feed_mm_min": feed, "plunge_mm_min": plunge})
    tc = get_or_create_tc(job, vbit, rec)
    op = new_op(PathVcarve.Create, name, job, tc)
    op.Base = face_base(area_feat)
    set_depths(op, 0.0, -abs(max_depth_mm))
    return finalize(job, op), rec


def final_pass_polylines(op):
    """XY polylines of the lowest pass of a contour operation (what holding tabs have to sit on)."""
    import simulation
    moves, _ = simulation.moves_from_commands(op.Path.Commands, (0.0, 0.0, 100.0))
    cuts = [m for m in moves if not m.rapid]
    if not cuts:
        return [], 0.0
    zmin = min(min(m.p0[2], m.p1[2]) for m in cuts)
    lines, cur = [], None
    for m in cuts:
        if abs(m.p0[2] - zmin) > 1e-4 or abs(m.p1[2] - zmin) > 1e-4:
            cur = None
            continue
        if cur is not None and math.dist(cur[-1], m.p0[:2]) < 1e-6:
            cur.append(m.p1[:2])
        else:
            cur = [m.p0[:2], m.p1[:2]]
            lines.append(cur)
    return lines, zmin


def nearest_on_polylines(lines, pt):
    """Closest point to *pt* on any of the polylines, and its distance."""
    best, bd = None, float("inf")
    for line in lines:
        for a, b in zip(line, line[1:]):
            dx, dy = b[0] - a[0], b[1] - a[1]
            n = dx * dx + dy * dy
            t = 0.0 if n <= 0 else max(0.0, min(1.0, ((pt[0] - a[0]) * dx + (pt[1] - a[1]) * dy) / n))
            q = (a[0] + dx * t, a[1] + dy * t)
            d = math.dist(q, pt)
            if d < bd:
                best, bd = q, d
    return best, bd


def add_tabs(job, op, points, width_mm, height_mm, name=None, remove_base=True):
    """Holding tabs on a Profile *op*: a Tag dressup with a rectangular tab (width x height above the cut bottom) at
    each of *points* (XY on or beside the shape; each is moved to the nearest spot on the lowest pass). The
    wrapped op leaves the Job's list (the dressup cuts it), as in Carbide Create the tabs are part of the contour.
    Returns (dressup, report) with report = {"placed": n, "requested": n, "unplaced": [..]}."""
    import Path.Dressup.Tags as Tags
    lines, zmin = final_pass_polylines(op)
    d = Tags.Create(op, name or (op.Label + "_Tabs"))
    if d is None:
        raise RuntimeError("could not add tabs to {}".format(op.Label))
    z0 = d.Positions[0].z if len(d.Positions) else zmin
    placed = []
    for p in points:
        q, dist = nearest_on_polylines(lines, p)
        if q is not None:
            placed.append(App.Vector(q[0], q[1], z0))
    d.Width = "{} mm".format(width_mm)
    d.Height = "{} mm".format(height_mm)
    d.Angle = 90
    d.Radius = "0 mm"
    d.Positions = placed
    d.Disabled = []
    job.Document.recompute()
    unplaced = [i for i in list(d.Disabled)]
    if remove_base:
        job.Operations.Group = [o for o in job.Operations.Group if o is not op]
        job.Document.recompute()
    return d, {"placed": len(placed) - len(unplaced), "requested": len(points), "unplaced": unplaced}


def create_pocket(job, source_objs, tool, depth_mm, stepdown_mm=None, stepover_pct=None,
                  name="Pocket", feed=None, plunge=None):
    """2D PocketShape of closed sketches, faces or text (ShapeString)."""
    import Path.Op.PocketShape as PathPocketShape
    faces = faces_from_objects(source_objs)
    if not faces:
        raise RuntimeError("Select closed sketches, faces or text for pocketing")
    area = face_feature(job.Document, faces, name + "Area")
    if area is None:
        raise RuntimeError("No pocketable faces found")
    rec = rec_for(job, tool, {"feed_mm_min": feed, "plunge_mm_min": plunge})
    tc = get_or_create_tc(job, tool, rec)
    op = new_op(PathPocketShape.Create, name, job, tc)
    op.Base = face_base(area)
    set_depths(op, 0.0, -abs(depth_mm), stepdown_mm or rec["depth_per_pass_mm"])
    op.StepOver = int(round(stepover_pct or rec["stepover_pct"]))
    return finalize(job, op), rec


def earlier_clearing_ops(job, before=None):
    """Active operations with a toolpath that run before `before` (all of them when None): what CAM's
    rest machining subtracts. Returns [(op, tool diameter mm)]."""
    out = []
    for op in list(job.Operations.Group):
        if before is not None and op is before:
            break
        try:
            if not getattr(op, "Active", True) or not op.Path.Commands:
                continue
            tc = tool_controller_of(op)
            dia = float(tc.Tool.Diameter.getValueAs("mm")) if tc is not None else 0.0
        except Exception:
            continue
        out.append((op, dia))
    return out


def cut_length(op):
    """Total XY+Z length of the feed moves (G1/G2/G3 as chords) of an operation, in mm."""
    import simulation
    moves, _ = simulation.moves_from_commands(op.Path.Commands, (0.0, 0.0, 100.0))
    return sum(math.dist(m.p0, m.p1) for m in moves if not m.rapid)


def rest_source_from_selection(sel):
    """(shapes, earlier op or None) from a selection of shapes and / or a toolpath."""
    shapes, op = [], None
    for o in sel:
        base = getattr(o, "Base", None)
        if hasattr(o, "Path") and isinstance(base, (list, tuple)):
            if op is None:
                op = o
            for b in base:
                if b and b[0] not in shapes:
                    shapes.append(b[0])
        elif not hasattr(o, "Path"):
            shapes.append(o)
    return shapes, op


def op_depth_mm(op, default=3.0):
    try:
        return abs(float(op.FinalDepth.getValueAs("mm")) - float(op.StartDepth.getValueAs("mm"))) or default
    except Exception:
        return default


def op_library_tool(op):
    """The library tool dict closest to the op's bit (by diameter), or None."""
    try:
        dia = float(tool_controller_of(op).Tool.Diameter.getValueAs("mm"))
    except Exception:
        return None
    best = None
    for t in tools_of_type("EndMill"):
        d = abs(t["geometry"]["diameter"] - dia)
        if best is None or d < best[0]:
            best = (d, t)
    return best[1] if best else None


def create_rest_pocket(job, source_objs, small_tool, depth_mm, stepdown_mm=None, stepover_pct=None,
                       name="RestPocket", feed=None, plunge=None):
    """Rest machining with FreeCAD CAM's own support: a 2D pocket with UseRestMachining on, so it only
    cuts the parts of the shape that the earlier toolpaths in the job (a larger bit's pocket or clearing)
    could not reach - corners and narrow gaps. Returns (op, rec, earlier) where earlier is the list
    earlier_clearing_ops gave; raises when there is nothing earlier to rest-machine after."""
    earlier = earlier_clearing_ops(job)
    if not earlier:
        raise RuntimeError("Rest machining needs an earlier toolpath (a pocket or clearing with a larger bit) "
                           "in this job; create that first")
    small_dia = float(small_tool.get("geometry", {}).get("diameter", 0.0))
    if small_dia and all(d and d <= small_dia + 1e-6 for _op, d in earlier):
        App.Console.PrintWarning("FreeShapeoko: rest machining with a bit no smaller than the earlier ones "
                                 "will find little or nothing to cut\n")
    op, rec = create_pocket(job, source_objs, small_tool, depth_mm, stepdown_mm, stepover_pct, name=name,
                            feed=feed, plunge=plunge)
    if "UseRestMachining" not in op.PropertiesList:
        raise RuntimeError("This FreeCAD version's pocket has no rest machining option")
    op.UseRestMachining = True
    op.Comment = "Rest machining after: " + ", ".join(o.Label for o, _d in earlier)
    job.Document.recompute()
    return op, rec, earlier


def normalize_profile_side(side):
    """Map a contour side name to (Profile.Side enum value, UseComp).

    FreeCAD 1.1's Profile.Side enumeration is only 'Inside' and 'Outside' — it has no 'On'.
    On-the-line cuts are UseComp=False (the tool centre follows the path; Side is hidden and
    kept at 'Outside', which only matters if OffsetExtra is non-zero).
    """
    key = (side or "Outside")
    if not isinstance(key, str):
        key = "Outside"
    low = key.strip().lower().replace("_", " ").replace("-", " ")
    if low in ("on", "on line", "online"):
        return "Outside", False
    if low == "inside":
        return "Inside", True
    return "Outside", True


def apply_profile_side(op, side):
    """Set Side and UseComp on a Profile without writing the invalid enum value 'On'."""
    enum_side, use_comp = normalize_profile_side(side)
    if "Side" in op.PropertiesList:
        op.Side = enum_side
    if "UseComp" in op.PropertiesList:
        op.UseComp = use_comp
    return enum_side, use_comp


def _engrave_on_line(job, wires, tool, depth_mm, name, feed, plunge, start_depth_mm, stepdown_mm):
    """Follow open (or closed) wires with the tool centre, using Path Engrave."""
    import Part
    import Path.Op.Engrave as PathEngrave
    rec = rec_for(job, tool, {"feed_mm_min": feed, "plunge_mm_min": plunge})
    tc = get_or_create_tc(job, tool, rec)
    doc = job.Document
    feat = doc.addObject("Part::Feature", name + "Lines")
    feat.Shape = Part.makeCompound(wires) if len(wires) > 1 else wires[0]
    if getattr(feat, "ViewObject", None) is not None:
        feat.ViewObject.Visibility = False
    doc.recompute()
    op = new_op(PathEngrave.Create, name, job, tc)
    op.Base = [(feat, tuple("Edge{}".format(i + 1) for i in range(len(feat.Shape.Edges))))]
    set_depths(op, -abs(start_depth_mm) if start_depth_mm else 0.0, -abs(depth_mm),
               stepdown_mm or rec["depth_per_pass_mm"])
    return finalize(job, op), rec


def create_profile(job, source_objs, tool, depth_mm, side="Outside", stepdown_mm=None,
                   name="Profile", feed=None, plunge=None, start_depth_mm=0.0, offset_mm=0.0):
    """2D Profile (contour) of sketches, faces or wires. side: Outside, Inside or On (on the line,
    no cutter-radius compensation).

    FreeCAD 1.1's Profile.Side enum is only Inside / Outside; 'On' is UseComp=False (the tool
    centre follows the path). Open paths only support On Line, and use an Engrave operation so
    the bit follows the line — Profile's open-edge mode errors when Final Depth matches the
    wire's Z and is otherwise unreliable.
    """
    import Path.Op.Profile as PathProfile
    faces = faces_from_objects(source_objs)
    opens = open_wires_from_objects(source_objs)
    if not faces and not opens:
        raise RuntimeError("Select a shape to profile")
    _enum_side, use_comp = normalize_profile_side(side)
    if opens and not faces:
        if use_comp:
            raise RuntimeError("Inside and Outside contours need a closed shape; use On Line for an open path")
        return _engrave_on_line(job, opens, tool, depth_mm, name, feed, plunge, start_depth_mm, stepdown_mm)
    if opens:
        App.Console.PrintWarning(
            "FreeShapeoko: open path(s) skipped in '{}'; use On Line on the open path on its own.\n".format(name))
    area = face_feature(job.Document, faces, name + "Area")
    if area is None:
        raise RuntimeError("No profileable faces found")
    rec = rec_for(job, tool, {"feed_mm_min": feed, "plunge_mm_min": plunge})
    tc = get_or_create_tc(job, tool, rec)
    op = None
    try:
        op = new_op(PathProfile.Create, name, job, tc)
        op.Base = face_base(area)
        apply_profile_side(op, side)
        if "OffsetExtra" in op.PropertiesList:
            op.OffsetExtra = float(offset_mm or 0.0)
        set_depths(op, -abs(start_depth_mm) if start_depth_mm else 0.0, -abs(depth_mm),
                   stepdown_mm or rec["depth_per_pass_mm"])
        return finalize(job, op), rec
    except Exception:
        if op is not None:
            try:
                if op in getattr(job.Operations, "Group", []):
                    job.Operations.Group = [o for o in job.Operations.Group if o is not op]
                job.Document.removeObject(op.Name)
            except Exception:
                pass
        raise


def flat_bottom_inset(max_depth_mm, vbit):
    """How far the V-bit wall is inset from the outline at the flat floor."""
    angle = float(vbit.get("geometry", {}).get("angle", 90))
    return abs(max_depth_mm) * math.tan(math.radians(angle / 2.0))


def vbit_limits(vbit):
    """(tan(half angle), tip radius, deepest wall the cone can cut) for a V-bit tool dict."""
    g = vbit.get("geometry", {})
    tan_a = math.tan(math.radians(float(g.get("angle", 90))) / 2.0)
    tip_r = float(g.get("tip_diameter", 0.1)) / 2.0
    radius = float(g.get("diameter", 6.35)) / 2.0
    return tan_a, tip_r, max(0.0, (radius - tip_r) / tan_a)


def _loop_points(wire, deflection=0.005):
    pts = [(p.x, p.y) for p in wire.discretize(Deflection=deflection)]
    if pts and (abs(pts[0][0] - pts[-1][0]) > 1e-6 or abs(pts[0][1] - pts[-1][1]) > 1e-6):
        pts.append(pts[0])
    return pts


def _signed_area(pts):
    return 0.5 * sum(pts[k][0] * pts[k + 1][1] - pts[k + 1][0] * pts[k][1] for k in range(len(pts) - 1))


def wall_pass_depths(max_depth_mm, stepdown_mm):
    """Evenly spaced pass depths (mm below the top) down to max_depth_mm, each at most stepdown_mm deeper
    than the one before (stepdown below 0.05 mm is treated as 0.05)."""
    n = max(1, int(math.ceil(max_depth_mm / max(stepdown_mm, 0.05) - 1e-9)))
    return [max_depth_mm * (k + 1) / n for k in range(n)]


def vcarve_wall_gcode(faces, vbit, max_depth_mm, stepdown_mm, top_z, clearance_z, safe_z, hfeed, vfeed,
                      approach_z=None, final_lap=False):
    """Continuous contour passes for the walls of a flat-bottom V-carve.

    The V-bit tip rides the outline inset by d*tan(angle/2) (+ tip radius) at Z=-d, so the cone
    flank lies exactly on the sloped wall plane. Passes step down to max depth; the last pass at
    full depth leaves a smooth plane that meets the flat floor (no medial-axis spokes). Outer
    loops run counter-clockwise and islands clockwise (climb with a clockwise spindle).
    top_z is the Z the carve starts from (stock top, or the start depth below it). approach_z is where the
    rapid down stops before the feed plunge (default 1 mm above top_z; give a Z above the stock top when
    the material above a start depth is not cut away, e.g. an inlay plug). final_lap repeats the full-depth
    pass once more (a finishing pass at the same inset: any deeper would gouge the wall).
    Returns (gcode_lines, pass_depths), the repeated lap included in the depths."""
    tan_a, tip_r, _reach = vbit_limits(vbit)
    depths = wall_pass_depths(max_depth_mm, stepdown_mm)
    if final_lap:
        depths = depths + [depths[-1]]
    lines = []
    approach = top_z + 1.0 if approach_z is None else approach_z
    for d in depths:
        inset = d * tan_a + tip_r
        loops = []
        for f in faces:
            try:
                off = f.makeOffset2D(-inset, join=0)
            except Exception:
                continue            # shape narrower than 2*inset: nothing to cut at this depth
            for of in off.Faces:
                for w in of.Wires:
                    pts = _loop_points(w)
                    if len(pts) < 4:
                        continue
                    ccw = _signed_area(pts) > 0
                    want_ccw = w.isSame(of.OuterWire)
                    loops.append(pts if ccw == want_ccw else pts[::-1])
        for pts in loops:
            lines.append("G0 Z{:.4f}".format(clearance_z if not lines else safe_z))
            lines.append("G0 X{:.4f} Y{:.4f}".format(*pts[0]))
            lines.append("G0 Z{:.4f}".format(approach))
            lines.append("G1 Z{:.4f} F{:.4f}".format(top_z - d, vfeed))
            for x, y in pts[1:]:
                # F on every move, like FreeCAD's own ops
                lines.append("G1 X{:.4f} Y{:.4f} F{:.4f}".format(x, y, hfeed))
            lines.append("G0 Z{:.4f}".format(safe_z))
    return lines, depths


def create_flat_bottom_vcarve(job, source_objs, vbit, flat_tool, max_depth_mm, stepdown_mm=None,
                              stepover_pct=None, name="FlatVCarve", wall_stepdown_mm=1.0):
    """Flat-bottom V-carve: a flat endmill pockets the floor at max depth, then the V-bit walks
    the outline in continuous inset contour passes (see vcarve_wall_gcode) so the sloped wall
    is smooth and meets the floor. Returns (walls_op, pocket_op or None, area_feature)."""
    import Path.Op.PocketShape as PathPocketShape
    import Path.Op.Custom as PathCustom
    doc = job.Document
    faces = faces_from_objects(source_objs)
    if not faces:
        raise RuntimeError("Select closed sketches, faces or text for V-carving")
    _tan, _tip, reach = vbit_limits(vbit)
    if max_depth_mm > reach:
        App.Console.PrintWarning(
            "FreeShapeoko: this V-bit's cone only reaches {:.2f} mm deep; max depth reduced from {:.2f} mm\n"
            .format(reach, max_depth_mm))
        max_depth_mm = reach
    area = face_feature(doc, faces, name + "Area")
    floor = face_feature(doc, faces, name + "Floor", inset=flat_bottom_inset(max_depth_mm, vbit))
    pocket = None
    top_z = job.Stock.Shape.BoundBox.ZMax
    clearance, safe = top_z + 5.0, top_z + 3.0
    if floor is not None:
        rec = rec_for(job, flat_tool)
        tc = get_or_create_tc(job, flat_tool, rec)
        pocket = new_op(PathPocketShape.Create, name + "_Floor", job, tc)
        pocket.Base = face_base(floor)
        set_depths(pocket, 0.0, -abs(max_depth_mm), stepdown_mm or rec["depth_per_pass_mm"])
        pocket.StepOver = int(round(stepover_pct or rec["stepover_pct"]))
        finalize(job, pocket)
        clearance, safe = pocket.ClearanceHeight.Value, pocket.SafeHeight.Value
    vrec = rec_for(job, vbit)
    vtc = get_or_create_tc(job, vbit, vrec)
    lines, depths = vcarve_wall_gcode(faces, vbit, max_depth_mm, wall_stepdown_mm, top_z, clearance, safe,
                                      vtc.HorizFeed.Value, vtc.VertFeed.Value)
    vop = new_op(PathCustom.Create, name + "_Walls", job, vtc)
    vop.Source = "Text"
    vop.Gcode = lines
    vop.Comment = "V-bit wall passes at depths " + ", ".join("{:.2f}".format(d) for d in depths) + " mm"
    finalize(job, vop)
    return vop, pocket, area


ROUNDOVER_TYPES = ("RoundOver",)


def roundover_limits(bit):
    """(radius, tip radius) of a round-over bit (geometry: radius, tip_diameter)."""
    g = bit.get("geometry", {})
    radius = float(g.get("radius") or 0.0)
    if radius <= 0:
        radius = max(0.1, (float(g.get("diameter", 6.35)) - float(g.get("tip_diameter", 0.0))) / 2.0)
    return radius, float(g.get("tip_diameter", 0.0)) / 2.0


def chamfer_size(bit, size_mm, by="width"):
    """Depth, top width and tip offset for an edge toolpath.

    V-bit / chamfer mill: the cone leaves a straight bevel, depth = width / tan(half angle).
    Round-over bit: the concave quarter-circle flank (radius R) leaves a rounded edge. With the tip at depth d
    and the tip edge on the outline, the cut is R - sqrt(R^2 - d^2) wide on the top; d = R gives the full radius.
    by: "width" (size is the width on the top surface) or "depth" (size is how deep the tip goes).
    Returns (depth, width, tip_offset, capped)."""
    size = abs(float(size_mm))
    if by not in ("width", "depth"):
        raise ValueError("by must be width or depth")
    if bit.get("type") in ROUNDOVER_TYPES:
        radius, tip_r = roundover_limits(bit)
        capped = size > radius + 1e-9
        s = min(size, radius)
        if by == "width":
            depth = math.sqrt(max(radius * radius - (radius - s) ** 2, 0.0))
        else:
            depth = s
        width = radius - math.sqrt(max(radius * radius - depth * depth, 0.0))
        return depth, width, tip_r, capped
    tan_a, tip_r, reach = vbit_limits(bit)
    depth = size / max(tan_a, 1e-3) if by == "width" else size
    capped = depth > reach + 1e-9
    depth = min(depth, reach)
    return depth, depth * tan_a, tip_r, capped


def chamfer_gcode(faces, vbit, width_mm, side, stepdown_mm, top_z, clearance_z, safe_z, hfeed, vfeed, by="width"):
    """Chamfer the top edges of closed shapes with a V-bit or chamfer mill (Carbide Create Pro's Chamfer
    toolpath), or round them over with a round-over bit. The bit's tip rides the outline (moved off it by the
    tip radius so the flat tip only touches the edge) at the depth from chamfer_size(), so a 90 deg bit leaves
    a 45 deg bevel *width* wide on the part and a round-over bit leaves a rounded edge. side "Outside": the
    shape is the part (an outside-profiled sign, a box lid): the tip runs just outside the outline and inside
    holes. side "Inside": the shape is a hole or pocket: the tip runs just inside it. by "depth": width_mm is
    the depth instead. Deeper cuts step down. Returns (gcode_lines, pass_depths, width_used)."""
    depth, width, tip_r, capped = chamfer_size(vbit, width_mm, by)
    if capped:
        App.Console.PrintWarning("FreeShapeoko: this bit only reaches {:.2f} mm deep; the edge is cut {:.2f} mm "
                                 "wide instead of the {:.2f} mm asked for\n".format(depth, width, width_mm))
    n = max(1, int(math.ceil(depth / max(stepdown_mm or depth, 0.05) - 1e-9)))
    depths = [depth * (k + 1) / n for k in range(n)]
    off = tip_r if side == "Outside" else -tip_r
    loops = []
    for f in faces:
        try:
            g = f.makeOffset2D(off, join=0) if abs(off) > 1e-6 else f
        except Exception:
            continue
        for of in g.Faces:
            for w in of.Wires:
                pts = _loop_points(w)
                if len(pts) < 4:
                    continue
                ccw = _signed_area(pts) > 0
                outer = w.isSame(of.OuterWire)
                # climb with a clockwise spindle: material to the right of travel
                want_ccw = (not outer) if side == "Outside" else outer
                loops.append(pts if ccw == want_ccw else pts[::-1])
    lines = []
    approach = top_z + 1.0
    for pts in loops:
        lines.append("G0 Z{:.4f}".format(clearance_z if not lines else safe_z))
        lines.append("G0 X{:.4f} Y{:.4f}".format(*pts[0]))
        lines.append("G0 Z{:.4f}".format(approach))
        for d in depths:
            lines.append("G1 Z{:.4f} F{:.4f}".format(top_z - d, vfeed))
            for x, y in pts[1:]:
                lines.append("G1 X{:.4f} Y{:.4f} F{:.4f}".format(x, y, hfeed))
        lines.append("G0 Z{:.4f}".format(safe_z))
    return lines, depths, width


def create_chamfer(job, source_objs, vbit, width_mm, side="Outside", stepdown_mm=None, name="Chamfer",
                   feed=None, plunge=None, by="width"):
    """Chamfer / round-over toolpath (Custom op) along the selected closed shapes. by "depth": width_mm is the
    depth of the cut instead of its width on the top. Returns (op, width_used)."""
    import Path.Op.Custom as PathCustom
    faces = faces_from_objects(source_objs)
    if not faces:
        raise RuntimeError("Select closed sketches, faces or text to chamfer")
    if side not in ("Outside", "Inside"):
        raise ValueError("side must be Outside or Inside")
    rec = rec_for(job, vbit, {"feed_mm_min": feed, "plunge_mm_min": plunge})
    tc = get_or_create_tc(job, vbit, rec)
    top_z = job.Stock.Shape.BoundBox.ZMax
    lines, depths, used = chamfer_gcode(faces, vbit, width_mm, side, stepdown_mm, top_z, top_z + 5.0,
                                        top_z + 3.0, tc.HorizFeed.Value, tc.VertFeed.Value, by=by)
    if not lines:
        raise RuntimeError("Nothing to chamfer in the selection")
    op = new_op(PathCustom.Create, name, job, tc)
    op.Source = "Text"
    op.Gcode = lines
    kind = "Round-over" if vbit.get("type") in ROUNDOVER_TYPES else "Chamfer"
    op.Comment = "{} {:.2f} mm wide, {:.2f} mm deep ({}), passes at {}".format(
        kind, used, depths[-1], side.lower(), ", ".join("{:.2f}".format(d) for d in depths))
    return finalize(job, op), used


def texture_strokes(segments, depth_mm, stroke_mm, randomness, rng):
    """Scoop strokes along line segments [(u0, u1, v)]: each stroke is (u_start, u_end, v, depth). Lengths,
    gaps and depths vary by *randomness* (0 = regular, 1 = very irregular)."""
    out = []
    rnd = max(0.0, min(1.0, float(randomness)))
    for u0, u1, v in segments:
        u = u0 + rng.uniform(0.0, 0.5) * stroke_mm * rnd
        while True:
            ln = stroke_mm * (1.0 + rnd * rng.uniform(-0.5, 0.5))
            if u + ln > u1:
                ln = u1 - u
                if ln < stroke_mm * 0.4:
                    break
            d = depth_mm * (1.0 - rnd * rng.uniform(0.0, 0.5))
            out.append((u, u + ln, v, d))
            u += ln + stroke_mm * (0.15 + 0.35 * rnd * rng.random())
            if u >= u1:
                break
    return out


TEXTURE_PATTERNS = ("scoops", "waves")


def texture_inset(tool, depth_mm):
    """How far the bit centre stays inside the outline: the bit's radius, or for a V-bit the half-width of the
    groove it cuts at *depth_mm* (tip radius + depth * tan(half angle), never more than its radius)."""
    g = tool.get("geometry", {})
    radius = float(g.get("diameter", 3.175)) / 2.0
    if tool.get("type") in ("VBit", "Chamfer"):
        tan_a, tip_r, _reach = vbit_limits(tool)
        return min(radius, tip_r + abs(depth_mm) * tan_a)
    return radius


def _inside_polys(x, y, polys):
    """Even-odd point-in-polygon over a list of closed point loops (outer loops and holes alike)."""
    inside = False
    for pts in polys:
        n = len(pts)
        for i in range(n - 1):
            (x1, y1), (x2, y2) = pts[i], pts[i + 1]
            if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
                inside = not inside
    return inside


def wave_runs(polys, umin, umax, v, amplitude, wavelength, phase, depth_mm, randomness, to_xy, step_mm=0.5):
    """One wavy row: the path swings sideways by *amplitude* (a sine of *wavelength*) along u at row v, and its
    depth breathes between 60 % and 100 % of *depth_mm* (more with randomness). Points outside the area are
    dropped, so a row splits into runs. Returns [[(x, y, depth), ...], ...]."""
    runs, cur = [], []
    m = max(2, int(math.ceil((umax - umin) / step_mm)))
    rnd = max(0.0, min(1.0, float(randomness)))
    for i in range(m + 1):
        u = umin + (umax - umin) * i / m
        t = 2.0 * math.pi * u / wavelength + phase
        x, y = to_xy(u, v + amplitude * math.sin(t))
        d = depth_mm * (0.8 + 0.2 * math.cos(t * 0.5)) * (1.0 - 0.25 * rnd * (1.0 + math.sin(t * 0.37 + phase)))
        if _inside_polys(x, y, polys):
            cur.append((x, y, d))
        elif cur:
            runs.append(cur)
            cur = []
    if cur:
        runs.append(cur)
    return [r for r in runs if len(r) >= 3]


def texture_gcode(faces, tool, depth_mm, spacing_mm, stroke_mm, randomness, angle_deg, seed, top_z, clearance_z,
                  safe_z, hfeed, vfeed, step_mm=0.5, pattern="scoops"):
    """Carbide Create Pro-style texture over the area, rows *spacing_mm* apart at *angle_deg*, alternating
    direction. pattern "scoops": rows of short scoops (each dips to its depth along a half-sine and comes back
    to the surface; *stroke_mm* long). pattern "waves": continuous wavy grooves that swing sideways (wavelength
    *stroke_mm*, amplitude a third of the row spacing) with a gently varying depth. Works with a ball-end,
    end mill or V-bit; the bit stays inside the outline (see texture_inset). Deterministic for a seed.
    Returns (gcode_lines, stroke_count)."""
    import random
    import Part
    if pattern not in TEXTURE_PATTERNS:
        raise ValueError("Unknown texture pattern: %s" % pattern)
    rng = random.Random(int(seed))
    radius = texture_inset(tool, depth_mm)
    area = []
    for f in faces:
        try:
            g = f.makeOffset2D(-radius, join=0)
            area.extend(g.Faces)
        except Exception:
            continue
    if not area:
        return [], 0
    a = math.radians(angle_deg)
    ca, sa = math.cos(a), math.sin(a)
    to_xy = lambda u, v: (u * ca - v * sa, u * sa + v * ca)
    corners = []
    for f in area:
        bb = f.BoundBox
        for x in (bb.XMin, bb.XMax):
            for y in (bb.YMin, bb.YMax):
                corners.append((x * ca + y * sa, -x * sa + y * ca))
    umin, umax = min(c[0] for c in corners) - 1, max(c[0] for c in corners) + 1
    vmin, vmax = min(c[1] for c in corners), max(c[1] for c in corners)
    if pattern == "waves":
        return _wave_gcode(area, umin, umax, vmin, vmax, depth_mm, spacing_mm, stroke_mm, randomness, rng, to_xy,
                           top_z, clearance_z, safe_z, hfeed, vfeed, step_mm)
    rows = []
    v = vmin + spacing_mm / 2.0
    k = 0
    while v <= vmax:
        vj = v + (rng.uniform(-0.25, 0.25) * spacing_mm * randomness)
        p0, p1 = to_xy(umin, vj), to_xy(umax, vj)
        line = Part.makeLine(App.Vector(p0[0], p0[1], 0), App.Vector(p1[0], p1[1], 0))
        segs = []
        for f in area:
            try:
                for e in f.common(line).Edges:
                    us = sorted(pt.x * ca + pt.y * sa for pt in (e.Vertexes[0].Point, e.Vertexes[-1].Point))
                    if us[1] - us[0] > 1e-3:
                        segs.append((us[0], us[1], vj))
            except Exception:
                continue
        segs.sort()
        strokes = texture_strokes(segs, depth_mm, stroke_mm, randomness, rng)
        if k % 2:
            strokes = [(s1, s0, vv, d) for s0, s1, vv, d in reversed(strokes)]
        rows.append(strokes)
        v += spacing_mm
        k += 1
    lines = []
    hop = top_z + 1.0
    n = 0
    for strokes in rows:
        for s0, s1, vv, d in strokes:
            x0, y0 = to_xy(s0, vv)
            lines.append("G0 Z{:.4f}".format(clearance_z if not lines else hop))
            lines.append("G0 X{:.4f} Y{:.4f}".format(x0, y0))
            lines.append("G1 Z{:.4f} F{:.4f}".format(top_z, vfeed))
            m = max(4, int(math.ceil(abs(s1 - s0) / step_mm)))
            for i in range(1, m + 1):
                t = i / m
                x, y = to_xy(s0 + (s1 - s0) * t, vv)
                z = top_z - d * math.sin(math.pi * t)
                lines.append("G1 X{:.4f} Y{:.4f} Z{:.4f} F{:.4f}".format(x, y, z, hfeed))
            n += 1
    if lines:
        lines.append("G0 Z{:.4f}".format(safe_z))
    return lines, n


def _wave_gcode(area, umin, umax, vmin, vmax, depth_mm, spacing_mm, wavelength, randomness, rng, to_xy, top_z,
                clearance_z, safe_z, hfeed, vfeed, step_mm):
    polys = []
    for f in area:
        for w in f.Wires:
            pts = _loop_points(w, deflection=0.02)
            if len(pts) >= 4:
                polys.append(pts)
    amp = spacing_mm / 3.0
    rnd = max(0.0, min(1.0, float(randomness)))
    lines, n, k = [], 0, 0
    hop = top_z + 1.0
    v = vmin + spacing_mm / 2.0
    while v <= vmax:
        phase = rng.uniform(0.0, 2.0 * math.pi) * rnd
        a = amp * (1.0 - 0.4 * rnd * rng.random())
        runs = wave_runs(polys, umin, umax, v, a, max(wavelength, 1.0), phase, depth_mm, rnd, to_xy, step_mm)
        if k % 2:
            runs = [r[::-1] for r in reversed(runs)]
        for run in runs:
            lines.append("G0 Z{:.4f}".format(clearance_z if not lines else hop))
            lines.append("G0 X{:.4f} Y{:.4f}".format(run[0][0], run[0][1]))
            lines.append("G1 Z{:.4f} F{:.4f}".format(top_z - run[0][2], vfeed))
            for x, y, d in run[1:]:
                lines.append("G1 X{:.4f} Y{:.4f} Z{:.4f} F{:.4f}".format(x, y, top_z - d, hfeed))
            lines.append("G0 Z{:.4f}".format(hop))
            n += 1
        v += spacing_mm
        k += 1
    if lines:
        lines.append("G0 Z{:.4f}".format(safe_z))
    return lines, n


# Texture toolpath settings stored on the Custom op so the wizard can re-open and rebuild it.
TEXTURE_COMMENT_RE = re.compile(
    r"Texture \((\w+)\): .*?([\d.]+) mm deep, rows ([\d.]+) mm apart at (-?[\d.]+) deg, seed (\d+)")
TEXTURE_PROP_GROUP = "FreeShapeoko"
# (type, name, doc)
TEXTURE_PROPS = (
    ("App::PropertyEnumeration", "TexturePattern", "Pattern: scoops (hand-tooled) or waves (wavy grooves)"),
    ("App::PropertyDistance", "TextureDepth", "Deepest point of a scoop or groove"),
    ("App::PropertyDistance", "TextureSpacing", "Distance between rows"),
    ("App::PropertyDistance", "TextureStroke", "Length of one scoop, or of one full wave"),
    ("App::PropertyFloat", "TextureRandomness", "0 = regular rows, 1 = very irregular"),
    ("App::PropertyAngle", "TextureAngle", "Direction of the rows"),
    ("App::PropertyInteger", "TextureSeed", "Another number gives another random pattern"),
    ("App::PropertyLinkList", "TextureSources", "Shapes this texture was made from"),
)


def _qty(value, default=0.0):
    if value is None:
        return default
    return float(getattr(value, "Value", value))


def is_texture_op(obj):
    """True if *obj* is a Texture toolpath made by create_texture (new properties, recipe or comment)."""
    if obj is None or not hasattr(obj, "Gcode"):
        return False
    props = getattr(obj, "PropertiesList", []) or []
    if "TexturePattern" in props or "TextureSources" in props:
        return True
    if RECIPE_PROP in props:
        try:
            if (json.loads(getattr(obj, RECIPE_PROP) or "") or {}).get("fn") == "create_texture":
                return True
        except (TypeError, ValueError, AttributeError):
            pass
    return (getattr(obj, "Comment", "") or "").startswith("Texture (")


def texture_op(objs):
    """First selected Texture toolpath, or None."""
    for o in objs or []:
        if is_texture_op(o):
            return o
    return None


def tool_from_controller(tc):
    """Library tool dict for a tool controller, or None."""
    if tc is None:
        return None
    for t in load_tools():
        if feeds_speeds.tc_matches(tc, t.get("name")):
            return t
    return None


def _sources_from_names(doc, names):
    out = []
    for n in names or []:
        o = doc.getObject(n) if doc is not None and n else None
        if o is not None:
            out.append(o)
    return out


def _settings_from_recipe(op, recipe):
    """Map a create_texture recipe to a settings dict (partial if the recipe is short)."""
    args = list(recipe.get("args") or [])
    kw = dict(recipe.get("kwargs") or {})
    rename = {"depth_mm": "depth", "spacing_mm": "spacing", "stroke_mm": "stroke",
              "angle_deg": "angle", "source_objs": "sources"}
    keys = ("tool", "depth", "spacing", "stroke", "randomness", "angle", "seed")
    out = {}
    for i, key in enumerate(keys):
        if i < len(args):
            out[key] = args[i]
    for k, v in kw.items():
        out[rename.get(k, k)] = v
    doc = getattr(op, "Document", None)
    out["sources"] = _sources_from_names(doc, recipe.get("geometry") or [])
    return out


def write_texture_props(op, source_objs, pattern, depth_mm, spacing_mm, stroke_mm, randomness, angle_deg, seed):
    """Store the wizard settings on *op* as FreeCAD properties."""
    for typ, name, doc in TEXTURE_PROPS:
        if name not in op.PropertiesList:
            op.addProperty(typ, name, TEXTURE_PROP_GROUP, doc)
    op.TexturePattern = list(TEXTURE_PATTERNS)
    op.TexturePattern = pattern if pattern in TEXTURE_PATTERNS else "scoops"
    op.TextureDepth = float(depth_mm)
    op.TextureSpacing = float(spacing_mm)
    op.TextureStroke = float(stroke_mm)
    op.TextureRandomness = float(randomness)
    op.TextureAngle = float(angle_deg)
    op.TextureSeed = int(seed)
    op.TextureSources = list(source_objs or [])
    return op


def read_texture_settings(op):
    """Settings for the Texture wizard from *op*.

    Returns (settings, note). *note* is a Report-view message when the op predates the
    stored properties and some values had to come from the comment or from defaults.
    """
    tc = getattr(op, "ToolController", None)
    s = {
        "pattern": "scoops",
        "depth": 1.0,
        "spacing": 2.5,
        "stroke": 12.0,
        "randomness": 0.5,
        "angle": 0.0,
        "seed": 1,
        "feed": _qty(getattr(tc, "HorizFeed", None), None) if tc is not None else None,
        "plunge": _qty(getattr(tc, "VertFeed", None), None) if tc is not None else None,
        "tool": tool_from_controller(tc),
        "sources": [],
    }
    props = getattr(op, "PropertiesList", []) or []
    if "TexturePattern" in props:
        s["pattern"] = getattr(op, "TexturePattern", "scoops") or "scoops"
        if s["pattern"] not in TEXTURE_PATTERNS:
            s["pattern"] = "scoops"
        if "TextureDepth" in props:
            s["depth"] = _qty(op.TextureDepth, s["depth"])
        if "TextureSpacing" in props:
            s["spacing"] = _qty(op.TextureSpacing, s["spacing"])
        if "TextureStroke" in props:
            s["stroke"] = _qty(op.TextureStroke, s["stroke"])
        if "TextureRandomness" in props:
            s["randomness"] = float(op.TextureRandomness)
        if "TextureAngle" in props:
            s["angle"] = _qty(op.TextureAngle, s["angle"])
        if "TextureSeed" in props:
            s["seed"] = int(op.TextureSeed)
        if "TextureSources" in props:
            s["sources"] = list(op.TextureSources or [])
        return s, None

    recipe = None
    if RECIPE_PROP in props:
        try:
            raw = getattr(op, RECIPE_PROP, "") or ""
            rec = json.loads(raw) if raw else None
            if rec and rec.get("fn") == "create_texture":
                recipe = rec
        except (TypeError, ValueError, AttributeError):
            recipe = None
    if recipe:
        got = _settings_from_recipe(op, recipe)
        for k, v in got.items():
            if v is not None and k in s:
                s[k] = v
        if s["pattern"] not in TEXTURE_PATTERNS:
            s["pattern"] = "scoops"
        if isinstance(s.get("seed"), float):
            s["seed"] = int(s["seed"])
        if isinstance(s.get("tool"), dict) and s.get("tool"):
            pass
        return s, None

    comment = getattr(op, "Comment", "") or ""
    m = TEXTURE_COMMENT_RE.search(comment)
    if m:
        if m.group(1) in TEXTURE_PATTERNS:
            s["pattern"] = m.group(1)
        s["depth"] = float(m.group(2))
        s["spacing"] = float(m.group(3))
        s["angle"] = float(m.group(4))
        s["seed"] = int(m.group(5))
        note = ("FreeShapeoko: this Texture was made before settings were stored on the toolpath; "
                "the wizard is filled from its comment and tool, with default scoop length / wavelength "
                "and randomness.")
        return s, note
    note = ("FreeShapeoko: this Texture has no stored settings; the wizard is filled with defaults "
            "and the stored tool.")
    return s, note


def _update_texture_recipe(op, source_objs, tool, depth_mm, spacing_mm, stroke_mm, randomness,
                           angle_deg, seed, feed, plunge, pattern, name):
    """Keep the toolpath-template recipe in sync after an in-place rebuild."""
    rid = None
    if RECIPE_PROP in op.PropertiesList:
        try:
            rid = (json.loads(getattr(op, RECIPE_PROP, "") or "") or {}).get("id")
        except (TypeError, ValueError, AttributeError):
            rid = None
    import uuid
    text = json.dumps({
        "id": rid or uuid.uuid4().hex,
        "fn": "create_texture",
        "geom": "objs",
        "geometry": [o.Name for o in (source_objs or [])],
        "args": [tool, depth_mm, spacing_mm, stroke_mm, randomness, angle_deg, seed],
        "kwargs": {"feed": feed, "plunge": plunge, "pattern": pattern, "name": name},
    })
    if RECIPE_PROP not in op.PropertiesList:
        op.addProperty("App::PropertyString", RECIPE_PROP, "FreeShapeoko",
                       "How this toolpath was made (used by toolpath templates)")
        try:
            op.setEditorMode(RECIPE_PROP, 2)
        except Exception:
            pass
    setattr(op, RECIPE_PROP, text)


def _texture_lines(job, source_objs, tool, depth_mm, spacing_mm, stroke_mm, randomness, angle_deg,
                   seed, feed, plunge, pattern):
    """Build G-code and a tool controller for a texture. Returns (tc, lines, n, comment, spacing)."""
    faces = faces_from_objects(source_objs)
    if not faces:
        raise RuntimeError("Select closed sketches, faces or text to texture")
    dia = float(tool.get("geometry", {}).get("diameter", 3.175))
    spacing_mm = float(spacing_mm or dia * 0.8)
    if spacing_mm <= 0 or stroke_mm <= 0 or depth_mm <= 0:
        raise ValueError("Depth, spacing and stroke length must be positive")
    rec = rec_for(job, tool, {"feed_mm_min": feed, "plunge_mm_min": plunge})
    tc = get_or_create_tc(job, tool, rec)
    top_z = job.Stock.Shape.BoundBox.ZMax
    lines, n = texture_gcode(faces, tool, depth_mm, spacing_mm, stroke_mm, randomness, angle_deg, seed, top_z,
                             top_z + 5.0, top_z + 3.0, tc.HorizFeed.Value, tc.VertFeed.Value, pattern=pattern)
    if not n:
        raise RuntimeError("The area is too small for this bit (it stays inside the outline)")
    comment = "Texture ({}): {} strokes, {:.2f} mm deep, rows {:.2f} mm apart at {:g} deg, seed {}".format(
        pattern, n, depth_mm, spacing_mm, angle_deg, seed)
    return tc, lines, n, comment, spacing_mm


def create_texture(job, source_objs, tool, depth_mm=1.0, spacing_mm=None, stroke_mm=12.0, randomness=0.5,
                   angle_deg=0.0, seed=1, name="Texture", feed=None, plunge=None, pattern="scoops"):
    """Texture toolpath (Custom op) over the selected closed shapes; pattern "scoops" or "waves" (see
    texture_gcode). Returns (op, stroke count). Settings are stored on the op so the Texture wizard
    can re-open and rebuild it in place."""
    import Path.Op.Custom as PathCustom
    tc, lines, n, comment, spacing_mm = _texture_lines(
        job, source_objs, tool, depth_mm, spacing_mm, stroke_mm, randomness, angle_deg, seed,
        feed, plunge, pattern)
    op = new_op(PathCustom.Create, name, job, tc)
    op.Source = "Text"
    op.Gcode = lines
    op.Comment = comment
    write_texture_props(op, source_objs, pattern, depth_mm, spacing_mm, stroke_mm, randomness,
                        angle_deg, seed)
    return finalize(job, op), n


def rebuild_texture(job, op, source_objs, tool, depth_mm=1.0, spacing_mm=None, stroke_mm=12.0, randomness=0.5,
                    angle_deg=0.0, seed=1, feed=None, plunge=None, pattern="scoops"):
    """Regenerate a Texture toolpath into the same operation (name, order and tool controller stay
    unless the bit changes). Returns (op, stroke count)."""
    if op is None:
        raise RuntimeError("No Texture toolpath to update")
    tc, lines, n, comment, spacing_mm = _texture_lines(
        job, source_objs, tool, depth_mm, spacing_mm, stroke_mm, randomness, angle_deg, seed,
        feed, plunge, pattern)
    op.ToolController = tc
    op.Source = "Text"
    op.Gcode = lines
    op.Comment = comment
    write_texture_props(op, source_objs, pattern, depth_mm, spacing_mm, stroke_mm, randomness,
                        angle_deg, seed)
    _update_texture_recipe(op, source_objs, tool, depth_mm, spacing_mm, stroke_mm, randomness,
                           angle_deg, seed, feed, plunge, pattern, op.Label)
    return finalize(job, op), n


FONT_CANDIDATES = [
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/Library/Fonts/Arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]


def default_font():
    """Last-used or Arial Bold if present, else the first known candidate."""
    try:
        import fonts
        path = fonts.default_font_path()
        if path:
            return path
    except Exception:
        pass
    for f in FONT_CANDIDATES:
        if os.path.exists(f):
            return f
    return ""


def make_text(doc, text, size_mm=25.0, font_file=None, x=0.0, y=0.0):
    """ShapeString (filled letter faces) lying on the stock top (Z=0)."""
    import Draft
    font_file = font_file or default_font()
    if not font_file:
        raise RuntimeError("No font file found; choose a .ttf, .otf or .ttc font")
    ss = Draft.make_shapestring(String=text, FontFile=font_file, Size=size_mm, Tracking=0)
    ss.Placement = App.Placement(App.Vector(x, y, 0), App.Rotation())
    doc.recompute()
    return ss


def create_text_toolpath(job, text_obj, mode, vbit=None, flat_tool=None, depth_mm=3.0,
                         stepdown_mm=None, wall_stepdown_mm=1.0, stepover_pct=None,
                         feed=None, plunge=None):
    """V-carve, flat-bottom V-carve, or pocket on a ShapeString. Returns the operations created.

    mode is 'vcarve', 'flat_vcarve', 'pocket', or 'none'. Already calls prune_invalid_operations
    and recompute via finalize(); this also prunes and recomputes once more so Simulate is ready.
    """
    if not mode or mode == "none":
        return []
    if job is None:
        raise RuntimeError("Create a job first (New Project) before adding a toolpath")
    ops = []
    if mode == "vcarve":
        if vbit is None:
            raise RuntimeError("Choose a V-bit")
        area = face_feature(job.Document, faces_from_objects([text_obj]), "TextArea")
        if area is None:
            raise RuntimeError("The text has no filled faces to carve")
        op, _rec = create_vcarve(job, area, vbit, depth_mm, feed=feed, plunge=plunge)
        ops = [op]
    elif mode == "flat_vcarve":
        if vbit is None or flat_tool is None:
            raise RuntimeError("Choose a V-bit and a floor-clearing end mill")
        vop, pocket, _area = create_flat_bottom_vcarve(
            job, [text_obj], vbit, flat_tool, depth_mm, stepdown_mm,
            stepover_pct=stepover_pct, wall_stepdown_mm=wall_stepdown_mm or 1.0)
        ops = [pocket, vop]
    elif mode == "pocket":
        endmill = flat_tool
        if endmill is None:
            raise RuntimeError("Choose an end mill")
        op, _rec = create_pocket(job, [text_obj], endmill, depth_mm, stepdown_mm, stepover_pct,
                                 feed=feed, plunge=plunge)
        ops = [op]
    else:
        raise RuntimeError("Unknown toolpath mode: {}".format(mode))
    prune_invalid_operations(job)
    job.Document.recompute()
    return ops


# ---------------------------------------------------------------------------------------
# 3. / 4. 3D roughing and finishing
# ---------------------------------------------------------------------------------------

def ocl_available():
    try:
        import ocl  # noqa: F401
        return True
    except ImportError:
        try:
            import opencamlib  # noqa: F401
            return True
        except ImportError:
            return False


def solid_from_object(obj):
    """Part::Feature solid for a mesh selection; Part objects are returned as-is."""
    if obj.isDerivedFrom("Mesh::Feature"):
        import Part
        shape = Part.Shape()
        shape.makeShapeFromMesh(obj.Mesh.Topology, 0.05)
        try:
            shape = Part.makeSolid(Part.makeShell(shape.Faces)).removeSplitter()
        except Exception:
            pass
        feat = obj.Document.addObject("Part::Feature", obj.Name + "_Solid")
        feat.Label = obj.Label + " (solid)"
        feat.Shape = shape
        if getattr(obj, "ViewObject", None) is not None:
            obj.ViewObject.Visibility = False
        obj.Document.recompute()
        return feat
    return obj


def model_objects(job):
    return [job.Proxy.baseObject(job, c) for c in job.Model.Group]


def prepare_3d_model(job, obj=None):
    """Make `obj` (solid or mesh) the job's model and drop the New Project placeholder box
    (which would otherwise fill the whole stock). Returns the list of real models."""
    import Path.Main.Job as PathJob
    if obj is not None:
        obj = solid_from_object(obj)
        if obj not in model_objects(job):
            job.Model.addObject(PathJob.createModelResourceClone(job, obj))
    for clone in list(job.Model.Group):
        base = job.Proxy.baseObject(job, clone)
        if base.Name.startswith(PLACEHOLDER_PREFIX) and len(job.Model.Group) > 1:
            job.Proxy.removeBase(job, clone, True)
    job.Document.recompute()
    models = [m for m in model_objects(job) if not m.Name.startswith(PLACEHOLDER_PREFIX)]
    if not models:
        raise RuntimeError("Select your 3D model (solid or mesh) first")
    return models


def model_zmin(job):
    zs = [m.Shape.BoundBox.ZMin for m in model_objects(job) if hasattr(m, "Shape")]
    stock_z = job.Stock.Shape.BoundBox.ZMin
    return max(min(zs), stock_z) if zs else stock_z


def find_undercuts(shapes, nz_limit=-0.02, z_tol=0.05, min_area_mm2=1.0):
    """Faces a 3-axis bit can't reach from above: their surface normal points down (nz < nz_limit)
    and they sit above the part's own bottom (a flat underside resting on the table is fine).
    `shapes` are Part shapes or objects with .Shape. Returns [{"index", "area", "z"}] sorted by
    area, largest first. Curved faces are sampled on a 5x5 grid; planar ones use one normal."""
    out = []
    for s in shapes:
        shape = getattr(s, "Shape", s)
        if shape is None or shape.isNull() or not shape.Faces:
            continue
        zmin = shape.BoundBox.ZMin
        for i, f in enumerate(shape.Faces):
            if f.Area < min_area_mm2 or f.BoundBox.ZMax <= zmin + z_tol:
                continue
            u0, u1, v0, v1 = f.ParameterRange
            planar = f.Surface.__class__.__name__ == "Plane"
            steps = [0.5] if planar else [0.1, 0.3, 0.5, 0.7, 0.9]
            down = False
            for a in steps:
                for b in steps:
                    u, v = u0 + (u1 - u0) * a, v0 + (v1 - v0) * b
                    try:
                        if not planar and not f.isPartOfDomain(u, v):
                            continue
                        n = f.normalAt(u, v)
                        z = f.valueAt(u, v).z if not planar else f.CenterOfMass.z
                    except Exception:
                        continue
                    if n.z < nz_limit and z > zmin + z_tol:
                        down = True
                        break
                if down:
                    break
            if down:
                out.append({"index": i, "area": f.Area, "z": f.CenterOfMass.z})
    return sorted(out, key=lambda d: -d["area"])


def undercut_warning(shapes):
    """One-line user warning for find_undercuts(), or "" when the part is fully reachable."""
    found = find_undercuts(shapes)
    if not found:
        return ""
    area = sum(d["area"] for d in found)
    return ("Undercut warning: %d face(s), about %.0f mm\u00b2, face downward and can't be reached "
            "from above. A 3-axis machine leaves material under them (and the toolpath treats them "
            "as solid down to the table). Flip the part and machine a second side if you need them."
            % (len(found), area))


ROUGH_TOLERANCE_MM = 0.2
ROUGH_STRATEGIES = ("adaptive", "raster")


def rough_stepdown(tool, rec):
    """Adaptive roughing runs at ~40 % radial engagement, so it can take deeper layers than the
    full-slot DOC in rec: 2.5x, capped at half the bit diameter. Layers dominate the move count
    (1 mm -> ~64k moves on a 150 mm dome, 3 mm -> ~12k)."""
    dia = tool.get("geometry", {}).get("diameter", 6.35)
    return round(max(rec["depth_per_pass_mm"], min(0.5 * dia, 2.5 * rec["depth_per_pass_mm"])), 2)


# How far past a relief's outline the 3D raster may reach, on top of the bit radius (mm).
RELIEF_BOUND_MARGIN_MM = 1.0
BOUND_PROP = "FreeShapeokoBound"


def _tool_radius_mm(tool):
    geo = (tool or {}).get("geometry") or {}
    if "diameter" in geo:
        return float(geo["diameter"]) / 2.0
    return float(geo.get("ball_radius") or 0.0)


def relief_final_depth(job):
    """Final depth (already negative or 0) for a 3D op: the relief's lowest surface when
    the job has one, otherwise the model bottom. The relief solid goes to the stock bottom,
    which would make Multi-pass roughing add empty layers all the way to the table."""
    import relief
    z = relief.surface_zmin(job)
    if z is None:
        return None
    return z - 0.2


def _bound_object(op):
    name = getattr(op, BOUND_PROP, None) if BOUND_PROP in getattr(op, "PropertiesList", []) else None
    if not name:
        return None
    doc = getattr(op, "Document", None)
    return doc.getObject(name) if doc is not None else None


def _run_with_bound_stock(obj, orig, args):
    """Call orig(self, obj) (or orig(obj)) with the job stock swapped for this op's bound solid."""
    bound = _bound_object(obj)
    j = parent_job(obj) or find_job(getattr(obj, "Document", None))
    if bound is None or j is None or getattr(bound, "Shape", None) is None or bound.Shape.isNull():
        if BOUND_PROP in getattr(obj, "PropertiesList", []) and getattr(obj, BOUND_PROP) and bound is None:
            App.Console.PrintWarning(
                "FreeShapeoko: the bound shape for '%s' is missing; the toolpath may cover the whole stock.\n"
                % obj.Label)
        return orig(*args)
    old = j.Stock
    if old is bound:
        return orig(*args)
    j.Stock = bound
    try:
        return orig(*args)
    finally:
        j.Stock = old


def _patch_op_class(cls):
    """Wrap cls.execute so FreeCAD's C++ recompute (which calls the class method) swaps stock."""
    if cls is None or getattr(cls.execute, "_fsz_bound_patched", False):
        return
    orig = cls.execute

    def execute(self, obj):
        return _run_with_bound_stock(obj, orig, (self, obj))

    execute._fsz_bound_patched = True
    cls.execute = execute


def patch_bound_execute():
    """Patch Path Surface / Waterline execute so a bound op stays inside the carved region
    even when the document is recomputed. Safe to call more than once."""
    try:
        import Path.Op.Surface as PathSurface
        _patch_op_class(getattr(PathSurface, "ObjectSurface", None))
    except Exception as e:
        App.Console.PrintLog("FreeShapeoko: could not patch Surface execute: %s\n" % e)
    try:
        import Path.Op.Waterline as PathWaterline
        _patch_op_class(getattr(PathWaterline, "ObjectWaterline", None))
    except Exception as e:
        App.Console.PrintLog("FreeShapeoko: could not patch Waterline execute: %s\n" % e)


def wrap_bound_execute(op, job=None):
    """Ensure the Surface / Waterline class execute is patched (job is unused, kept for callers)."""
    patch_bound_execute()


def parent_job(op):
    """The Path Job that owns *op*, or None."""
    try:
        from PathScripts import PathUtils
        job = PathUtils.findParentJob(op)
        if job is not None:
            return job
    except Exception:
        pass
    doc = getattr(op, "Document", None)
    if doc is None:
        return None
    import job_setup
    for j in job_setup.iter_jobs(doc):
        group = getattr(getattr(j, "Operations", None), "Group", [])
        if op in group:
            return j
    return find_job(doc)


class _BoundProxy(object):
    """Document proxy for the hidden solid that limits a 3D relief toolpath.

    A plain Part::Feature has no Python view-provider Proxy; assigning it to Job.Stock
    makes Path's Job GUI (updateData) raise AttributeError. FeaturePython + this proxy
    (and _BoundViewProvider when the GUI is up) is enough for that access to succeed.
    execute() is a no-op so a recompute does not replace the carved-region solid.
    """

    def execute(self, obj):
        return None

    def dumps(self):
        return None

    def loads(self, state):
        return None


class _BoundViewProvider(object):
    """Minimal view provider: Job.updateData reads Stock.ViewObject.Proxy and, if it
    is truthy, calls onEdit. Stay hidden; do not open a stock editor."""

    def __init__(self, vobj):
        vobj.Proxy = self
        try:
            vobj.Visibility = False
        except Exception:
            pass

    def attach(self, vobj):
        try:
            vobj.Visibility = False
        except Exception:
            pass

    def onEdit(self, callback):
        return None

    def dumps(self):
        return None

    def loads(self, state):
        return None

    def onDelete(self, vobj, args):
        return True


def _make_bound_object(doc, solid):
    """Hidden Part::FeaturePython for *solid*, safe to assign to Job.Stock in the GUI."""
    obj = doc.addObject("Part::FeaturePython", "ReliefBound")
    obj.Label = "Relief toolpath bound"
    obj.Proxy = _BoundProxy()
    obj.Shape = solid
    try:
        if App.GuiUp and obj.ViewObject:
            _BoundViewProvider(obj.ViewObject)
    except Exception as e:
        App.Console.PrintLog("FreeShapeoko: could not attach a view provider to the relief bound: %s\n" % e)
    return obj


def attach_relief_bound(job, op, tool):
    """For an inside-only relief, keep this 3D Surface / Waterline op inside the carved region.

    Surface's BoundBox is only the model or the job stock; the relief solid spans the whole
    stock, so a Stock bound box would raster the entire sheet. A hidden solid of the carved
    region (outline offset by the bit radius plus a small margin) is swapped in as the job
    stock while the op runs, and remembered on the op so a later Recompute does the same.
    """
    import relief
    extra = _tool_radius_mm(tool) + RELIEF_BOUND_MARGIN_MM
    solid = relief.carved_region_solid(job, extra)
    if solid is None:
        return None
    doc = job.Document
    obj = _make_bound_object(doc, solid)
    if BOUND_PROP not in op.PropertiesList:
        op.addProperty("App::PropertyString", BOUND_PROP, "Relief",
                       "Hidden solid that limits this 3D op to the carved region")
        op.setEditorMode(BOUND_PROP, 2)
    setattr(op, BOUND_PROP, obj.Name)
    wrap_bound_execute(op, job)
    App.Console.PrintMessage("FreeShapeoko: limiting '%s' to the carved region.\n" % op.Label)
    return obj


def create_3d_rough(job, tool, final_depth_mm=None, stepdown_mm=None, stepover_pct=None,
                    stock_to_leave_mm=0.5, name="Rough3D", feed=None, plunge=None,
                    tolerance_mm=ROUGH_TOLERANCE_MM, strategy="adaptive", sample_interval_mm=1.0):
    """Rough everything above the model, leaving stock_to_leave.

    strategy="adaptive": model-aware Adaptive clearing (constant engagement, any bit). Tolerance
        0.2 mm (Adaptive's default 0.1 doubles the move count and is far finer than the 0.5 mm
        left for finishing); step-down defaults to rough_stepdown().
    strategy="raster": OpenCamLib Surface op in Multi-pass mode with a flat end mill -- zig-zag
        passes layer by layer, dropped onto the model (gouge-free), DepthOffset = stock to leave.
        Simple and predictable; the leave is measured vertically, so steep walls keep less.
        Needs OpenCamLib; falls back to adaptive without it."""
    patch_bound_execute()
    rec = rec_for(job, tool, {"feed_mm_min": feed, "plunge_mm_min": plunge})
    tc = get_or_create_tc(job, tool, rec)
    if final_depth_mm is not None:
        final = final_depth_mm
    else:
        final = relief_final_depth(job)
        if final is None:
            final = model_zmin(job)
    strategy = (strategy or "adaptive").lower()
    if strategy == "adaptive" and heavy_model(job) and ocl_available():
        App.Console.PrintMessage("FreeShapeoko: using raster roughing for this relief "
                                 "(faster than Adaptive on detailed 3D surfaces).\n")
        strategy = "raster"
    if strategy == "raster" and ocl_available():
        import Path.Op.Surface as PathSurface
        op = new_op(PathSurface.Create, name, job, tc)
        op.ScanType = "Planar"
        op.CutPattern = "ZigZag"
        op.LayerMode = "Multi-pass"
        op.BoundBox = "Stock"
        op.StepOver = float(stepover_pct or rec["stepover_pct"])
        op.SampleInterval = float(sample_interval_mm)
        op.DepthOffset = float(stock_to_leave_mm)
        set_depths(op, 0.0, -abs(final), stepdown_mm or rough_stepdown(tool, rec))
        if op not in job.Operations.Group:
            job.Proxy.addOperation(op, before=None)
        attach_relief_bound(job, op, tool)
        op.touch()
        return finalize(job, op), rec
    import Path.Op.Adaptive as PathAdaptive
    op = new_op(PathAdaptive.Create, name, job, tc)
    op.OperationType = "Clearing"
    op.Side = "Outside"
    op.ModelAwareExperiment = True
    op.StepOver = int(round(stepover_pct or rec["stepover_pct"]))
    op.StockToLeave = float(stock_to_leave_mm)
    op.ZStockToLeave = float(stock_to_leave_mm)
    op.Tolerance = float(tolerance_mm)
    set_depths(op, 0.0, -abs(final), stepdown_mm or rough_stepdown(tool, rec))
    return finalize(job, op), rec


FINISH_METHODS = ("surface", "waterline", "adaptive")

HEAVY_FACES = 1500


def heavy_model(job):
    """True when the job's model has so many faces (3D Relief meshes, STL conversions) that Path's
    per-face envelope step would take minutes; Surface/Waterline then use the Stock bound box,
    which skips it. For an inside-only relief that stock is swapped for a solid of the carved
    region (see attach_relief_bound), so the raster does not cover the whole sheet."""
    try:
        return sum(len(m.Shape.Faces) for m in model_objects(job) if hasattr(m, "Shape")) > HEAVY_FACES
    except Exception:
        return False


# 3D finish quality presets: stepover (% of bit diameter, Surface), sample interval along each
# pass, and contour spacing (Waterline / fallback). Finer = smoother and slower.
FINISH_QUALITY = {
    "draft":  {"label": "Draft",  "stepover_pct": 20.0, "sample_interval_mm": 1.0,  "stepdown_mm": 1.0},
    "normal": {"label": "Normal", "stepover_pct": 10.0, "sample_interval_mm": 0.5,  "stepdown_mm": 0.5},
    "fine":   {"label": "Fine",   "stepover_pct": 5.0,  "sample_interval_mm": 0.25, "stepdown_mm": 0.25},
}


def scallop_height(diameter_mm, stepover_pct):
    """Cusp height a ball-nose leaves on a flat area between passes: R - sqrt(R^2 - (s/2)^2)."""
    import math
    r = diameter_mm / 2.0
    half = min(diameter_mm * stepover_pct / 100.0 / 2.0, r)
    return r - math.sqrt(r * r - half * half)


def create_3d_finish(job, tool, final_depth_mm=None, stepdown_mm=0.5, stepover_pct=10,
                     name="Finish3D", feed=None, plunge=None, force_fallback=False, method="surface",
                     sample_interval_mm=0.5, cut_pattern="ZigZag", quality=None):
    """3D finishing with a ball-nose bit. quality="draft"|"normal"|"fine" (FINISH_QUALITY)
    overrides stepover, sample interval and step-down.

    method="surface"   : FreeCAD Surface op, OCL drop-cutter raster (stepover % of the bit,
                         sample interval along each line) -- best for gentle slopes/organic shapes.
    method="waterline" : FreeCAD Waterline op (OCL drop-cutter), constant-Z contours every
                         `stepdown_mm` -- best for steep walls.
    Both need OpenCamLib. Without it (or with force_fallback / method="adaptive") it uses
    model-aware Adaptive profiling at a fine step-down (waterline-style; treats the ball as a
    flat bit, so it leaves scallops on shallow slopes)."""
    if quality:
        q = FINISH_QUALITY[quality.lower()]
        stepover_pct, sample_interval_mm, stepdown_mm = (q["stepover_pct"], q["sample_interval_mm"],
                                                         q["stepdown_mm"])
    patch_bound_execute()
    rec = rec_for(job, tool, {"feed_mm_min": feed, "plunge_mm_min": plunge})
    tc = get_or_create_tc(job, tool, rec)
    if final_depth_mm is not None:
        final = final_depth_mm
    else:
        final = relief_final_depth(job)
        if final is None:
            final = model_zmin(job)
    method = (method or "surface").lower()
    if force_fallback or not ocl_available():
        method = "adaptive"
    if method == "surface":
        import Path.Op.Surface as PathSurface
        op = new_op(PathSurface.Create, name, job, tc)
        op.ScanType = "Planar"
        op.CutPattern = cut_pattern
        op.LayerMode = "Single-pass"
        op.BoundBox = "Stock" if heavy_model(job) else "BaseBoundBox"
        op.StepOver = float(stepover_pct)
        op.SampleInterval = float(sample_interval_mm)
        set_depths(op, 0.0, -abs(final))
        if op not in job.Operations.Group:
            job.Proxy.addOperation(op, before=None)
        attach_relief_bound(job, op, tool)
        op.touch()
        return finalize(job, op), rec
    if method == "waterline":
        import Path.Op.Waterline as PathWaterline
        op = new_op(PathWaterline.Create, name, job, tc)
        op.Algorithm = "OCL Dropcutter"
        op.LayerMode = "Multi-pass"   # Single-pass only cuts one layer at the final depth
        op.BoundBox = "Stock" if heavy_model(job) else "BaseBoundBox"
        op.StepOver = float(stepover_pct)
        op.SampleInterval = float(sample_interval_mm)
        set_depths(op, 0.0, -abs(final), stepdown_mm)
        if op not in job.Operations.Group:
            job.Proxy.addOperation(op, before=None)
        attach_relief_bound(job, op, tool)
        op.touch()
        return finalize(job, op), rec
    import Path.Op.Adaptive as PathAdaptive
    op = new_op(PathAdaptive.Create, name, job, tc)
    op.OperationType = "Profiling"
    op.Side = "Outside"
    op.ModelAwareExperiment = True
    op.StepOver = int(round(stepover_pct))
    op.StockToLeave = 0.0
    op.ZStockToLeave = 0.0
    set_depths(op, 0.0, -abs(final), stepdown_mm)
    return finalize(job, op), rec


# ---------------------------------------------------------------------------------------
# Recipes: each create_* call is recorded on the operations it makes (without the geometry), so a toolpath
# template (templates.py) can make the same toolpaths again on other shapes.
# ---------------------------------------------------------------------------------------
RECIPE_PROP = "FreeShapeokoRecipe"
# name: (kind of the geometry argument after job: "objs" a list, "obj" one object, "area" a face feature, or
# None when there is none)
RECIPE_FUNCS = {
    "create_adaptive_clearing": "area", "create_rest_pass": "area", "create_vcarve": "area",
    "create_pocket": "objs", "create_rest_pocket": "objs", "create_profile": "objs",
    "create_flat_bottom_vcarve": "objs", "create_chamfer": "objs", "create_texture": "objs",
    "create_text_toolpath": "obj", "create_3d_rough": None, "create_3d_finish": None,
}


def recipe_ops(fn_name, result):
    """The operations a create_* call made, from what it returned (create_rest_pocket also returns the
    earlier toolpaths it builds on: those are not its own)."""
    if fn_name == "create_rest_pocket" and isinstance(result, (list, tuple)):
        result = result[:1]
    return _recipe_ops(result)


def _recipe_ops(result):
    if hasattr(result, "ToolController") and hasattr(result, "Path"):
        return [result]
    if isinstance(result, (list, tuple)):
        out = []
        for r in result:
            out += _recipe_ops(r)
        return out
    return []


def _recorded(fn, geom):
    import functools
    import uuid

    @functools.wraps(fn)
    def wrapper(job, *args, **kwargs):
        result = fn(job, *args, **kwargs)
        try:
            rest = list(args)
            geometry = []
            if geom is not None:
                g = rest.pop(0) if rest else kwargs.get("source_objs") or kwargs.get("area_feat")
                geometry = [o.Name for o in (g if isinstance(g, (list, tuple)) else [g])]
            text = json.dumps({"id": uuid.uuid4().hex, "fn": fn.__name__, "geom": geom, "geometry": geometry,
                               "args": rest, "kwargs": kwargs})
        except (TypeError, ValueError, AttributeError):
            return result                    # something not JSON-able: the op just has no recipe
        for op in recipe_ops(fn.__name__, result):
            try:
                if RECIPE_PROP not in op.PropertiesList:
                    op.addProperty("App::PropertyString", RECIPE_PROP, "FreeShapeoko",
                                   "How this toolpath was made (used by toolpath templates)")
                    op.setEditorMode(RECIPE_PROP, 2)
                setattr(op, RECIPE_PROP, text)
            except Exception:
                pass
        return result
    return wrapper


for _name, _geom in RECIPE_FUNCS.items():
    globals()[_name] = _recorded(globals()[_name], _geom)
