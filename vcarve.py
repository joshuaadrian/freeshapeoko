"""
V-carve builder behind the V-Carve wizard (GUI-free, tested headless).

Carbide Create Pro-style V-carving on FreeCAD 1.1 CAM:

* closed shapes (sketches, Part faces, ShapeString text, imported SVG paths; holes/islands are
  found across all selected wire-only objects with the bullseye face maker) are V-carved with
  FreeCAD's medial-axis Vcarve operation;
* open lines are engraved along the line with the V-bit at a fixed depth (Engrave op);
* optional Start depth (carve below the stock top, e.g. inside a pocket floor);
* optional Max depth cap; with "clear flat areas" a flat end mill pockets the floor at the cap,
  the V-bit follows the outline in smooth contour passes (cam_ops.vcarve_wall_gcode) and a capped
  Vcarve pass adds sharp corners and narrow detail;
* "Stepped V walls": when the max depth is deeper than the V-bit's cone, the end mill clears the interior
  in a staircase (one terrace per wall pass, kept one cone height behind the V-bit) and the V-bit then
  cuts the wall level by level, so the 45 degree (half-angle) wall carries on to the max depth
  (like Carbide Create Pro's deep V-carve) without the shank ever cutting;
* depth per pass, quality (Discretize / Colinear), optional finishing pass;
* analyze() estimates the full V depth from the widest feature (maximum inscribed circle) and
  warns about bit reach, flat areas and stock thickness;
* the settings are stored on every created op so the wizard can re-open and rebuild them.

Units: mm. Z zero = stock top; depths are positive numbers below it.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import json
import math
import uuid

import FreeCAD as App

import cam_ops

TAG_PROP = "FreeShapeokoVCarve"
TAG_GROUP = "FreeShapeoko"
PARAM_PATH = "User parameter:BaseApp/Preferences/Mod/FreeShapeoko"
PARAM_KEY = "VCarveWizardLast"

# (label, Discretize = arc deflection mm, Colinear = filter angle deg); normal = FreeCAD defaults
QUALITY = {
    "draft": ("Draft (fastest)", 0.5, 15.0),
    "normal": ("Normal", 0.25, 10.0),
    "fine": ("Fine", 0.1, 5.0),
    "ultra": ("Ultra fine (slow)", 0.05, 2.0),
}

DEFAULTS = {
    "vbit": "301",              # Carbide 3D #301 90 deg
    "flat_tool": "102",         # 1/8" square end mill for flat areas
    "start_depth": 0.0,
    "use_max_depth": False,
    "max_depth": 3.0,
    "clear_flats": True,
    "flat_stepdown": 0.0,       # 0 = from the material recommendation
    "flat_stepover": 0.0,       # 0 = from the material recommendation
    "wall_stepdown": 1.0,
    "stepped_walls": True,      # deeper than the cone: stepped V walls (needs max depth + clear flats)
    "stepdown": 0.0,            # V-carve depth per pass, 0 = single pass
    "quality": "normal",
    "finishing_pass": False,
    "finishing_offset": 0.0,
    "line_depth": 1.0,          # engrave depth for open lines
    "feed": None,               # None = from the material recommendation
    "plunge": None,
}


def merged(settings=None):
    s = dict(DEFAULTS)
    for k, v in (settings or {}).items():
        if k in DEFAULTS:
            s[k] = v
    if s["quality"] not in QUALITY:
        s["quality"] = "normal"
    return s


# ---------------------------------------------------------------------------------------
# remembered settings
# ---------------------------------------------------------------------------------------

def load_last():
    try:
        raw = App.ParamGet(PARAM_PATH).GetString(PARAM_KEY, "")
        if raw:
            data = json.loads(raw)
            data.pop("feed", None)
            data.pop("plunge", None)
            return merged(data)
    except Exception:
        pass
    return merged()


def save_last(settings):
    data = {k: v for k, v in merged(settings).items() if k not in ("feed", "plunge")}
    App.ParamGet(PARAM_PATH).SetString(PARAM_KEY, json.dumps(data))


def clear_last():
    App.ParamGet(PARAM_PATH).RemString(PARAM_KEY)


# ---------------------------------------------------------------------------------------
# geometry
# ---------------------------------------------------------------------------------------

def _is_geometry(obj):
    if obj is None or not hasattr(obj, "Shape"):
        return False
    if hasattr(obj, "ToolController") or (hasattr(obj, "Operations") and hasattr(obj, "Stock")):
        return False
    try:
        return not obj.Shape.isNull()
    except Exception:
        return False


def split_sources(objs):
    """(closed faces, open wires, skipped labels).

    Objects with faces (text, Part faces) keep their faces. Closed wires of all wire-only
    objects (sketches, SVG paths) go through ONE bullseye face maker, so an SVG letter whose
    outline and hole are separate paths still becomes a face with a hole. Open wires are
    returned for single-line engraving."""
    import Part
    faces, closed, open_wires, skipped = [], [], [], []
    for obj in objs:
        if not _is_geometry(obj):
            skipped.append(getattr(obj, "Label", str(obj)))
            continue
        shape = obj.Shape
        if shape.Faces:
            flat = []
            for f in shape.Faces:
                try:
                    if abs(f.normalAt(0, 0).z) < 0.99:
                        continue
                except Exception:
                    continue
                if shape.Solids and f.BoundBox.ZMax < shape.BoundBox.ZMax - 1e-6:
                    continue        # solids: only the top faces
                c = f.copy()
                c.translate(App.Vector(0, 0, -c.BoundBox.ZMax))   # lay it on Z 0
                flat.append(cam_ops.safe_face(c))
            faces.extend(flat)
            continue
        wires = list(shape.Wires)
        used = set()
        for w in wires:
            for e in w.Edges:
                used.add(e.hashCode())
            (closed if w.isClosed() else open_wires).append(w.copy())
        loose = [e for e in shape.Edges if e.hashCode() not in used]
        for group in Part.sortEdges(loose) if loose else []:
            w = Part.Wire(group)
            (closed if w.isClosed() else open_wires).append(w)
    if closed:
        try:
            made = Part.makeFace(closed, "Part::FaceMakerBullseye")
            for f in made.Faces:
                c = f.copy()
                c.translate(App.Vector(0, 0, -c.BoundBox.ZMax))
                faces.append(cam_ops.safe_face(c))
        except Exception as e:
            App.Console.PrintWarning("FreeShapeoko: could not make faces from closed paths: {}\n".format(e))
    return faces, open_wires, skipped


def _boundary_segments(face, deflection):
    """Face boundary (outer wire and holes) as a polyline: array of segments [x1, y1, x2, y2]."""
    segs = []
    for w in face.Wires:
        pts = w.discretize(Deflection=deflection)
        for a, b in zip(pts, pts[1:] + pts[:1]):
            if (a.x - b.x) ** 2 + (a.y - b.y) ** 2 > 1e-18:
                segs.append((a.x, a.y, b.x, b.y))
    return segs


def inscribed_radius(face, tol=0.01):
    """Radius of the largest circle that fits inside *face* (holes respected).

    Pure geometry on the discretised boundary (a coarse-to-fine search for the point farthest from
    the boundary): OpenCascade's 2D offset - the obvious way to do this - can crash the whole app on
    some glyph outlines, so it is not used here."""
    import numpy as np
    bb = face.BoundBox
    if min(bb.XLength, bb.YLength) <= tol:
        return 0.0
    seg = np.array(_boundary_segments(face, min(tol * 0.25, 0.01)), dtype=float)
    if len(seg) < 3:
        return 0.0
    x1, y1, x2, y2 = seg[:, 0], seg[:, 1], seg[:, 2], seg[:, 3]
    dx, dy = x2 - x1, y2 - y1
    len2 = np.maximum(dx * dx + dy * dy, 1e-18)

    def depth(px, py):
        """Distance to the boundary for points inside the face, -1 outside (even-odd rule)."""
        px = px[:, None]
        py = py[:, None]
        t = np.clip(((px - x1) * dx + (py - y1) * dy) / len2, 0.0, 1.0)
        d = np.sqrt((px - (x1 + t * dx)) ** 2 + (py - (y1 + t * dy)) ** 2).min(axis=1)
        cross = ((y1 > py) != (y2 > py)) & (px < x1 + (py - y1) * dx / np.where(dy == 0, 1e-18, dy))
        inside = (cross.sum(axis=1) % 2) == 1
        return np.where(inside, d, -1.0)

    n = 48
    cell = max(bb.XLength, bb.YLength) / n
    gx, gy = np.meshgrid(np.linspace(bb.XMin, bb.XMax, n + 1), np.linspace(bb.YMin, bb.YMax, n + 1))
    px, py = gx.ravel(), gy.ravel()
    d = depth(px, py)
    best = float(d.max())
    if best <= 0:                       # thin shape that falls between grid points: densify
        n = 400
        cell = max(bb.XLength, bb.YLength) / n
        gx, gy = np.meshgrid(np.linspace(bb.XMin, bb.XMax, n + 1), np.linspace(bb.YMin, bb.YMax, n + 1))
        px, py = gx.ravel(), gy.ravel()
        d = depth(px, py)
        best = float(d.max())
        if best <= 0:
            return 0.0
    # candidates: every grid point within one cell-diagonal of the best (several glyph blobs can compete)
    keep = np.argsort(-d)[:24]
    cx, cy = px[keep], py[keep]
    while cell > tol * 0.2:
        k = 7
        off = np.linspace(-cell, cell, k)
        ox, oy = np.meshgrid(off, off)
        qx = (cx[:, None] + ox.ravel()[None, :]).ravel()
        qy = (cy[:, None] + oy.ravel()[None, :]).ravel()
        d = depth(qx, qy)
        best = max(best, float(d.max()))
        keep = np.argsort(-d)[:24]
        cx, cy = qx[keep], qy[keep]
        cell = 2.0 * cell / (k - 1)
    return best


def bit_geometry(vbit):
    """(tan(half angle), tip radius, reach) where reach = deepest the cone cuts to a point."""
    g = vbit.get("geometry", {})
    tan_a, tip_r, cone = cam_ops.vbit_limits(vbit)
    cut = float(g.get("cutting_edge_height", cone) or cone)
    return tan_a, tip_r, min(cone, cut)


def natural_depth(mic, vbit):
    tan_a, tip_r, _ = bit_geometry(vbit)
    return max(0.0, (mic - tip_r) / tan_a)


MIN_TERRACE_MM = 0.05           # thinner end mill layers are folded into the next terrace


def stepped_walls_active(settings, vbit):
    """True when the walls get the stepped (deeper than the cone) treatment: the option is on, the carve
    is depth limited with flat clearing, and the max depth is deeper than the V-bit's cone."""
    s = merged(settings)
    _t, _r, reach = bit_geometry(vbit)
    return bool(s["stepped_walls"] and s["use_max_depth"] and s["clear_flats"]
                and float(s["max_depth"]) > reach + 1e-6)


def wall_step(settings, reach):
    """Depth between stepped wall passes (mm): the wall pass stepdown (1 mm when 0), never more than the
    cone height, so the cone slices cut by consecutive passes overlap and the wall stays continuous."""
    step = float(merged(settings)["wall_stepdown"] or 1.0)
    return max(0.05, min(step, reach))


def terrace_plan(depths, reach):
    """End mill terraces that keep the material around the V-bit's shank cleared.

    A V pass at depth d has its cone from d up to d - reach; above that the cylindrical bit (radius R) would
    plough into uncut wall. So before the pass the interior is cleared down to t = d - reach out to the wall
    plane at that height. Returns [(t_prev, t, d)]: the layer between t_prev and t (mm below the top), and the
    V pass it protects. Layers thinner than MIN_TERRACE_MM are folded into the next terrace."""
    out = []
    prev = 0.0
    last = len(depths) - 1
    for i, d in enumerate(depths):
        t = d - reach
        if t <= 1e-6:
            continue
        if t - prev < MIN_TERRACE_MM and i != last:
            continue
        out.append((prev, t, d))
        prev = t
    return out


def stock_thickness(job):
    try:
        bb = job.Stock.Shape.BoundBox
        return bb.ZLength
    except Exception:
        return None


def analyze(faces, vbit, settings, job=None, radii=None, open_wires=None, fmt=None):
    """Depth estimate + warnings for the info line. radii: cached inscribed radii (one per face);
    fmt: mm -> display text (default "1.23 mm")."""
    s = merged(settings)
    fmt = fmt or (lambda mm: "{:.2f} mm".format(mm))
    if radii is None:
        radii = [inscribed_radius(f) for f in faces]
    tan_a, tip_r, reach = bit_geometry(vbit)
    mic = max(radii) if radii else 0.0
    full = natural_depth(mic, vbit)
    cap = s["max_depth"] if s["use_max_depth"] else None
    stepped = stepped_walls_active(s, vbit) and bool(faces) and full > reach + 1e-6
    limit = reach if cap is None else (cap if stepped else min(cap, reach))
    planned = min(full, limit) if faces else 0.0
    if open_wires:
        planned = max(planned, s["line_depth"])
    flat_width = 2.0 * (limit * tan_a + tip_r)           # features wider than this go flat
    flat = bool(faces) and full > (reach if stepped else limit) + 1e-6
    warnings = []
    wall_depths = []
    terraces = []
    if stepped:
        step = wall_step(s, reach)
        wall_depths = cam_ops.wall_pass_depths(float(cap), step)
        terraces = terrace_plan(wall_depths, reach)
        extra = " plus a finishing pass" if s["finishing_pass"] else ""
        warnings.append(
            "Max depth ({}) is deeper than this bit's V cone ({}). Walls will be stepped to {} in {} passes of "
            "up to {}{}: the end mill clears the inside in {} steps first, then the V-bit cuts the {} deg wall "
            "level by level.".format(fmt(cap), fmt(reach), fmt(cap), len(wall_depths), fmt(step), extra,
                                     len(terraces), int(round(2 * math.degrees(math.atan(tan_a))))))
        if float(s["wall_stepdown"] or 1.0) > reach + 1e-6:
            warnings.append("Wall pass stepdown is deeper than the V's cone; passes are {} apart so the wall "
                            "stays continuous.".format(fmt(step)))
    elif cap is not None and cap > reach + 1e-6:
        text = "Max depth is deeper than this bit's V can reach ({}); it is limited to that.".format(fmt(reach))
        if s["stepped_walls"] and s["use_max_depth"] and not s["clear_flats"]:
            text += " Stepped V walls need 'Clear flat areas with an end mill'."
        warnings.append(text)
    if flat and cap is None:
        warnings.append("Features wider than {} are too wide for this bit to carve to a point; their centres "
                        "stay uncut at {}. Set a max depth and clear flat areas, or use a larger V-bit."
                        .format(fmt(flat_width), fmt(reach)))
    elif flat and not s["clear_flats"]:
        warnings.append("Features wider than {} reach the max depth; their centres stay uncut unless "
                        "'Clear flat areas' is on.".format(fmt(flat_width)))
    if open_wires and s["line_depth"] > reach + 1e-6:
        warnings.append("Line engrave depth is deeper than this bit's V ({}).".format(fmt(reach)))
    thick = stock_thickness(job) if job is not None else None
    total = s["start_depth"] + planned
    if thick is not None and total > thick - 1e-6:
        warnings.append("Total depth {} reaches the stock thickness ({})!".format(fmt(total), fmt(thick)))
    return {
        "faces": len(faces), "open_wires": len(open_wires or []),
        "widest_mm": 2.0 * mic, "full_depth_mm": full, "reach_mm": reach,
        "planned_depth_mm": planned, "total_depth_mm": total, "flat_areas": flat,
        "flat_width_mm": flat_width, "uses_flat_clearing": flat and cap is not None and s["clear_flats"],
        "stepped_walls": stepped, "wall_passes": len(wall_depths), "wall_depth_mm": float(cap) if stepped else 0.0,
        "terraces": len(terraces),
        "stock_thickness_mm": thick, "warnings": warnings,
    }


# ---------------------------------------------------------------------------------------
# building
# ---------------------------------------------------------------------------------------

def _translated(shapes, dz):
    out = []
    for sh in shapes:
        c = sh.copy()
        if abs(dz) > 1e-9:
            c.translate(App.Vector(0, 0, dz))
        out.append(c)
    return out


def _tag(obj, payload):
    if TAG_PROP not in obj.PropertiesList:
        obj.addProperty("App::PropertyString", TAG_PROP, TAG_GROUP,
                        "V-Carve wizard settings (re-open the wizard with this op selected to edit)")
        try:
            obj.setEditorMode(TAG_PROP, 2)   # hidden in the property editor
        except Exception:
            pass
    setattr(obj, TAG_PROP, json.dumps(payload))


def read_tag(obj):
    try:
        raw = getattr(obj, TAG_PROP, "")
        return json.loads(raw) if raw else None
    except Exception:
        return None


def tagged_op(objs):
    """First selected object carrying V-carve wizard settings, or None."""
    for o in objs or []:
        if read_tag(o):
            return o
    return None


def group_ops(job, group_id):
    return [op for op in job.Operations.Group if (read_tag(op) or {}).get("id") == group_id]


def _delete(doc, objs):
    for o in objs:
        try:
            if doc.getObject(o.Name) is not None:
                doc.removeObject(o.Name)
        except Exception:
            pass
    doc.recompute()


def remove_group(job, group_id, delete=True):
    """Take the ops (and their helper features) of one wizard run out of the job and delete
    them (delete=False: only relabel them and return them for deleting later). Returns
    (insertion index of the first op, objects)."""
    doc = job.Document
    group = list(job.Operations.Group)
    ops = [op for op in group if (read_tag(op) or {}).get("id") == group_id]
    if not ops:
        return None, []
    index = group.index(ops[0])
    helpers = []
    for op in ops:
        for name in (read_tag(op) or {}).get("helpers", []):
            h = doc.getObject(name)
            if h is not None and h not in helpers:
                helpers.append(h)
    if delete:
        job.Operations.Group = [op for op in group if op not in ops]
    # delete=False keeps the ops in the job until they are deleted: a CAM op outside its
    # job logs "No parent job found" on every recompute
    objs = ops + helpers
    for o in objs:
        try:
            o.Label = "{}_old_{}".format(o.Name, group_id)    # frees the label for the rebuild
        except Exception:
            pass
    if delete:
        _delete(doc, objs)
    return index, objs


def _apply_quality(op, s):
    _label, disc, col = QUALITY[s["quality"]]
    if "Discretize" in op.PropertiesList:
        op.Discretize = float(disc)
    if "Colinear" in op.PropertiesList:
        op.Colinear = float(col)


def _vcarve_op(job, area, vbit, s, top, bottom, name, tc):
    import Path.Op.Vcarve as PathVcarve
    op = cam_ops.new_op(PathVcarve.Create, name, job, tc)
    op.Base = cam_ops.face_base(area)
    cam_ops.set_depths(op, top, bottom, s["stepdown"] if s["stepdown"] > 0 else None)
    if s["stepdown"] <= 0 and "StepDown" in op.PropertiesList:
        op.StepDown = 0.0
    _apply_quality(op, s)
    if "FinishingPass" in op.PropertiesList:
        op.FinishingPass = bool(s["finishing_pass"])
        if s["finishing_pass"] and "FinishingPassZOffset" in op.PropertiesList:
            op.FinishingPassZOffset = -abs(float(s["finishing_offset"] or 0.0))
    if "OptimizeMovements" in op.PropertiesList:
        op.OptimizeMovements = True
    return cam_ops.finalize(job, op)


def build(job, sources, settings, name="VCarve", vbit=None, flat_tool=None, insert_at=None):
    """Create the V-carve operations for *sources* (objects). Returns (ops, analysis)."""
    import Part
    s = merged(settings)
    doc = job.Document
    vbit = vbit or cam_ops.find_tool(s["vbit"])
    if vbit is None or vbit.get("type") != "VBit":
        raise RuntimeError("Choose a V-bit")
    faces, open_wires, skipped = split_sources(sources)
    if skipped:
        App.Console.PrintWarning("FreeShapeoko: ignored (no geometry): {}\n".format(", ".join(skipped)))
    if not faces and not open_wires:
        raise RuntimeError("Select closed shapes (sketch, text, SVG, faces) or open lines to V-carve")
    info = analyze(faces, vbit, s, job, open_wires=open_wires)
    tan_a, tip_r, reach = bit_geometry(vbit)
    start = max(0.0, float(s["start_depth"]))
    top = -start
    rec = cam_ops.rec_for(job, vbit, {"feed_mm_min": s["feed"], "plunge_mm_min": s["plunge"]})
    tc = cam_ops.get_or_create_tc(job, vbit, rec)
    gid = uuid.uuid4().hex[:12]
    ops, helpers = [], []

    if faces:
        area_faces = _translated(faces, top)
        area = cam_ops.face_feature(doc, area_faces, name + "Area")
        helpers.append(area)
        if info["uses_flat_clearing"]:
            flat_tool = flat_tool or cam_ops.find_tool(s["flat_tool"])
            if flat_tool is None:
                raise RuntimeError("Choose an end mill to clear the flat areas")
            stepped = info["stepped_walls"]
            depth = float(s["max_depth"]) if stepped else min(float(s["max_depth"]), reach)
            if stepped:
                wall_levels = cam_ops.wall_pass_depths(depth, wall_step(s, reach))
                terraces = terrace_plan(wall_levels, reach)
            else:
                wall_levels, terraces = None, []
            import Path.Op.PocketShape as PathPocketShape
            frec = cam_ops.rec_for(job, flat_tool)
            ftc = cam_ops.get_or_create_tc(job, flat_tool, frec)
            layer = s["flat_stepdown"] or frec["depth_per_pass_mm"]

            def pocket_op(label, feature, inset, z_from, z_to, step):
                """End mill pocket of the shape inset by *inset*, between z_from and z_to below the start."""
                feat = cam_ops.face_feature(doc, area_faces, feature, inset=inset)
                if feat is None:
                    return None
                helpers.append(feat)
                p = cam_ops.new_op(PathPocketShape.Create, label, job, ftc)
                p.Base = cam_ops.face_base(feat)
                cam_ops.set_depths(p, top - z_from, top - z_to, step)
                p.StepOver = int(round(s["flat_stepover"] or frec["stepover_pct"]))
                return cam_ops.finalize(job, p)

            # stepped walls: terraces first. Terrace k clears everything inside the wall plane at its own
            # depth, so the V-bit's shank (cone height above the pass depth) always runs through air.
            for i, (t_prev, t, _d) in enumerate(terraces):
                op = pocket_op("{}_Step{:02d}".format(name, i + 1), "{}Step{:02d}".format(name, i + 1),
                               cam_ops.flat_bottom_inset(t, vbit), t_prev, t, t - t_prev)
                if op is not None:
                    ops.append(op)
            floor_from = terraces[-1][1] if terraces else 0.0
            op = pocket_op(name + "_Flat", name + "Floor", cam_ops.flat_bottom_inset(depth, vbit),
                           floor_from, depth, layer)
            if op is not None:
                ops.append(op)
            ops.append(_vcarve_op(job, area, vbit, s, top, top - min(depth, reach), name, tc))
            import Path.Op.Custom as PathCustom
            stock_top = job.Stock.Shape.BoundBox.ZMax
            clearance = ops[0].ClearanceHeight.Value if ops else stock_top + 5.0
            safe = ops[0].SafeHeight.Value if ops else stock_top + 3.0
            # with a start depth the stock above it may still be there: rapid only to 1 mm over the stock top
            approach = stock_top + 1.0 if start > 0 else None
            wall_step_mm = wall_step(s, reach) if stepped else (s["wall_stepdown"] or 1.0)
            lines, depths = cam_ops.vcarve_wall_gcode(area_faces, vbit, depth, wall_step_mm,
                                                      top, clearance, safe, tc.HorizFeed.Value, tc.VertFeed.Value,
                                                      approach_z=approach,
                                                      final_lap=bool(stepped and s["finishing_pass"]))
            if lines:
                walls = cam_ops.new_op(PathCustom.Create, name + "_Walls", job, tc)
                walls.Source = "Text"
                walls.Gcode = lines
                walls.Comment = "V-bit wall passes at " + ", ".join("{:.2f}".format(start + d) for d in depths) + " mm"
                ops.append(cam_ops.finalize(job, walls))
        else:
            limit = reach if not s["use_max_depth"] else min(float(s["max_depth"]), reach)
            ops.append(_vcarve_op(job, area, vbit, s, top, top - limit, name, tc))

    if open_wires:
        import Path.Op.Engrave as PathEngrave
        lines_feat = doc.addObject("Part::Feature", name + "Lines")
        lines_feat.Shape = Part.makeCompound(_translated(open_wires, top))
        if getattr(lines_feat, "ViewObject", None) is not None:
            lines_feat.ViewObject.Visibility = False
        doc.recompute()
        helpers.append(lines_feat)
        eng = cam_ops.new_op(PathEngrave.Create, name + "_Lines", job, tc)
        eng.Base = [(lines_feat, tuple("Edge{}".format(i + 1) for i in range(len(lines_feat.Shape.Edges))))]
        depth = min(float(s["line_depth"]), reach)
        cam_ops.set_depths(eng, top, top - depth, s["stepdown"] if s["stepdown"] > 0 else depth)
        ops.append(cam_ops.finalize(job, eng))

    payload = {"id": gid, "settings": s, "name": name,
               "sources": [o.Name for o in sources if _is_geometry(o)],
               "helpers": [h.Name for h in helpers if h is not None]}
    for op in ops:
        _tag(op, payload)
    if insert_at is not None:
        group = [o for o in job.Operations.Group if o not in ops]
        insert_at = max(0, min(insert_at, len(group)))
        job.Operations.Group = group[:insert_at] + ops + group[insert_at:]
    cam_ops.prune_invalid_operations(job)
    doc.recompute()
    return ops, info


def rebuild(job, op, settings, sources=None):
    """Replace the ops of the wizard run that created *op* with a new build."""
    tag = read_tag(op)
    if not tag:
        raise RuntimeError("{} was not made by the V-Carve wizard".format(op.Label))
    doc = job.Document
    if sources is None:
        sources = [doc.getObject(n) for n in tag.get("sources", [])]
        sources = [o for o in sources if o is not None]
    if not sources:
        raise RuntimeError("The shapes this V-carve was made from no longer exist")
    old_ops = group_ops(job, tag["id"])
    old = [(type(o.Proxy).__name__, o.Label) for o in old_ops]
    labels = {o.Name: o.Label for o in old_ops}
    index, stale = remove_group(job, tag["id"], delete=False)
    for o in stale:
        labels.setdefault(o.Name, o.Label.split("_old_")[0])
    try:
        ops, info = build(job, sources, settings, name=tag.get("name", "VCarve"), insert_at=index)
    except Exception:
        for o in stale:                          # the old ops were never taken out; restore labels
            o.Label = labels[o.Name]
        raise
    job.Operations.Group = [o for o in job.Operations.Group if o not in stale]
    _delete(doc, stale)      # deleted after the build so the labels can be reused (headless)
    for op in ops:      # keep the user's labels (and avoid "001" suffixes) for ops of the same kind
        for i, (kind, label) in enumerate(old):
            if type(op.Proxy).__name__ == kind:
                op.Label = label
                del old[i]
                break
    return ops, info


def sources_of(op):
    tag = read_tag(op) or {}
    doc = op.Document
    return [o for o in (doc.getObject(n) for n in tag.get("sources", [])) if o is not None]
