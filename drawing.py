"""Draw: Carbide Create-style 2D vector creation and editing on the stock top (Z = 0).

Headless (no Qt): shapes become editable Sketcher sketches on the XY plane at the document root,
with real constraints (so double-click -> Sketcher edit still works). Edit tools (move, rotate,
mirror, align, offset, array, join, boolean) work on any object with a planar Shape. All
distances are millimetres. The GUI layer is commands/draw_tools.py.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import math

import FreeCAD as App

V = App.Vector
EPS = 1e-6

KINDS = ("rect", "circle", "ellipse", "polygon", "star", "polyline", "arc")
LABELS = {"rect": "Rectangle", "circle": "Circle", "ellipse": "Ellipse", "polygon": "Polygon",
          "star": "Star", "polyline": "Polyline", "arc": "Arc"}
ANCHORS = [("Bottom left", "bl"), ("Bottom centre", "bc"), ("Bottom right", "br"),
           ("Middle left", "ml"), ("Centre", "c"), ("Middle right", "mr"),
           ("Top left", "tl"), ("Top centre", "tc"), ("Top right", "tr")]
CORNERS = [("Square", "square"), ("Round (fillet)", "round"), ("Chamfer", "chamfer"), ("Cove (concave)", "cove")]


# ---------------------------------------------------------------------------------------------
# Stock helpers
# ---------------------------------------------------------------------------------------------

def stock_box(job):
    """(xmin, ymin, width, height) of the job's stock, or a 100 x 100 default."""
    try:
        bb = job.Stock.Shape.BoundBox
        return bb.XMin, bb.YMin, bb.XLength, bb.YLength
    except Exception:
        return 0.0, 0.0, 100.0, 100.0


def default_params(kind, job=None):
    """Sensible starting values for a kind, centred on the stock."""
    x0, y0, sw, sh = stock_box(job) if job is not None else (0.0, 0.0, 100.0, 100.0)
    cx, cy = x0 + sw / 2.0, y0 + sh / 2.0
    size = round(max(min(sw, sh) * 0.4, 1.0), 1)
    if kind == "rect":
        return {"anchor": "c", "x": cx, "y": cy, "w": size, "h": round(size * 0.6, 1),
                "corner": "square", "radius": round(size * 0.1, 1)}
    if kind == "circle":
        return {"cx": cx, "cy": cy, "r": round(size / 2.0, 1)}
    if kind == "ellipse":
        return {"cx": cx, "cy": cy, "rx": round(size / 2.0, 1), "ry": round(size / 3.0, 1)}
    if kind == "polygon":
        return {"cx": cx, "cy": cy, "r": round(size / 2.0, 1), "sides": 6, "rotation": 90.0}
    if kind == "star":
        return {"cx": cx, "cy": cy, "r": round(size / 2.0, 1), "ratio": 0.4, "points": 5, "rotation": 90.0}
    if kind == "arc":
        return {"cx": cx, "cy": cy, "r": round(size / 2.0, 1), "a0": 0.0, "a1": 180.0}
    if kind == "polyline":
        return {"points": [(cx - size / 2.0, cy - size / 4.0), (cx, cy + size / 4.0),
                           (cx + size / 2.0, cy - size / 4.0)], "closed": False}
    raise ValueError("unknown shape kind: %s" % kind)


def anchor_offset(anchor, w, h):
    """(dx, dy) from the lower-left corner to the named anchor point."""
    if anchor == "c":
        return w * 0.5, h * 0.5
    row = {"b": 0.0, "m": 0.5, "t": 1.0}[anchor[0]]
    col = {"l": 0.0, "c": 0.5, "r": 1.0}[anchor[1]]
    return w * col, h * row


def rect_corner(params):
    """Lower-left corner of a rect from its anchor point."""
    dx, dy = anchor_offset(params.get("anchor", "c"), params["w"], params["h"])
    return params["x"] - dx, params["y"] - dy


def anchor_point_of_box(anchor, x0, y0, w, h):
    dx, dy = anchor_offset(anchor, w, h)
    return x0 + dx, y0 + dy


# ---------------------------------------------------------------------------------------------
# Geometry builders: segments (geo, start_pos, end_pos) in traversal order, plus roles
# ---------------------------------------------------------------------------------------------

def _line(a, b):
    return Part_().LineSegment(V(a[0], a[1], 0), V(b[0], b[1], 0))


def Part_():
    import Part
    return Part


def _arc(c, r, a0_deg, a1_deg):
    P = Part_()
    return P.ArcOfCircle(P.Circle(V(c[0], c[1], 0), V(0, 0, 1), r), math.radians(a0_deg), math.radians(a1_deg))


def _pos(p, r, ang_deg):
    return (p[0] + r * math.cos(math.radians(ang_deg)), p[1] + r * math.sin(math.radians(ang_deg)))


def _need(cond, msg):
    if not cond:
        raise ValueError(msg)


def _rect_segments(p):
    w, h = float(p["w"]), float(p["h"])
    _need(w > EPS and h > EPS, "Width and height must be greater than zero")
    x, y = rect_corner(p)
    corner = p.get("corner", "square")
    r = float(p.get("radius", 0.0))
    if corner == "square" or r <= EPS:
        pts = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
        segs = [(_line(pts[i], pts[(i + 1) % 4]), 1, 2) for i in range(4)]
        return segs, ["bottom", "right", "top", "left"], False
    r = min(r, 0.499 * min(w, h))
    if corner == "chamfer":
        segs = [(_line((x + r, y), (x + w - r, y)), 1, 2), (_line((x + w - r, y), (x + w, y + r)), 1, 2),
                (_line((x + w, y + r), (x + w, y + h - r)), 1, 2),
                (_line((x + w, y + h - r), (x + w - r, y + h)), 1, 2),
                (_line((x + w - r, y + h), (x + r, y + h)), 1, 2), (_line((x + r, y + h), (x, y + h - r)), 1, 2),
                (_line((x, y + h - r), (x, y + r)), 1, 2), (_line((x, y + r), (x + r, y)), 1, 2)]
        return segs, ["bottom", "d", "right", "d", "top", "d", "left", "d"], False
    if corner == "round":
        segs = [(_line((x + r, y), (x + w - r, y)), 1, 2), (_arc((x + w - r, y + r), r, -90, 0), 1, 2),
                (_line((x + w, y + r), (x + w, y + h - r)), 1, 2), (_arc((x + w - r, y + h - r), r, 0, 90), 1, 2),
                (_line((x + w - r, y + h), (x + r, y + h)), 1, 2), (_arc((x + r, y + h - r), r, 90, 180), 1, 2),
                (_line((x, y + h - r), (x, y + r)), 1, 2), (_arc((x + r, y + r), r, 180, 270), 1, 2)]
        return segs, ["bottom", "arc", "right", "arc", "top", "arc", "left", "arc"], True
    if corner == "cove":
        # concave corners: arcs centred on the rectangle corners, traversed clockwise
        segs = [(_line((x + r, y), (x + w - r, y)), 1, 2), (_arc((x + w, y), r, 90, 180), 2, 1),
                (_line((x + w, y + r), (x + w, y + h - r)), 1, 2), (_arc((x + w, y + h), r, 180, 270), 2, 1),
                (_line((x + w - r, y + h), (x + r, y + h)), 1, 2), (_arc((x, y + h), r, 270, 360), 2, 1),
                (_line((x, y + h - r), (x, y + r)), 1, 2), (_arc((x, y), r, 0, 90), 2, 1)]
        return segs, ["bottom", "arc", "right", "arc", "top", "arc", "left", "arc"], False
    raise ValueError("unknown corner type: %s" % corner)


def _poly_segments(pts, closed):
    n = len(pts)
    _need(n >= 2, "A polyline needs at least two points")
    segs = []
    last = n if closed else n - 1
    for i in range(last):
        a, b = pts[i], pts[(i + 1) % n]
        _need(math.hypot(b[0] - a[0], b[1] - a[1]) > EPS, "Two consecutive points are identical")
        segs.append((_line(a, b), 1, 2))
    return segs


def polygon_points(p):
    n = int(p["sides"])
    _need(n >= 3, "A polygon needs at least 3 sides")
    _need(p["r"] > EPS, "Radius must be greater than zero")
    return [_pos((p["cx"], p["cy"]), p["r"], p.get("rotation", 90.0) + 360.0 * i / n) for i in range(n)]


def star_points(p):
    n = int(p["points"])
    _need(n >= 3, "A star needs at least 3 points")
    _need(p["r"] > EPS, "Radius must be greater than zero")
    ratio = float(p.get("ratio", 0.4))
    _need(0.02 < ratio < 0.999, "Inner radius must be between 2% and 99% of the outer radius")
    pts = []
    for i in range(2 * n):
        rr = p["r"] if i % 2 == 0 else p["r"] * ratio
        pts.append(_pos((p["cx"], p["cy"]), rr, p.get("rotation", 90.0) + 180.0 * i / n))
    return pts


def arc_from_three_points(p1, p2, p3):
    """Circle through three points -> (cx, cy, r, a0, a1) with the arc running counter-clockwise from
    a0 to a1 (degrees) through the middle point p2 (the point ON the arc between the ends)."""
    ax, ay = p1
    bx, by = p2
    cx_, cy_ = p3
    d = 2.0 * (ax * (by - cy_) + bx * (cy_ - ay) + cx_ * (ay - by))
    _need(abs(d) > 1e-9, "The three points lie on a straight line")
    ux = ((ax * ax + ay * ay) * (by - cy_) + (bx * bx + by * by) * (cy_ - ay) + (cx_ * cx_ + cy_ * cy_) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx_ - bx) + (bx * bx + by * by) * (ax - cx_) + (cx_ * cx_ + cy_ * cy_) * (bx - ax)) / d
    r = math.hypot(ax - ux, ay - uy)
    ang = lambda q: math.degrees(math.atan2(q[1] - uy, q[0] - ux)) % 360.0
    a1, am, a3 = ang(p1), ang(p2), ang(p3)
    ccw_span = (a3 - a1) % 360.0
    mid_span = (am - a1) % 360.0
    if mid_span <= ccw_span:          # p1 -> p2 -> p3 runs counter-clockwise
        return ux, uy, r, a1, a3
    return ux, uy, r, a3, a1          # clockwise: swap ends


def build_geometry(kind, p):
    """-> (list of geometry, segments or None, roles, tangent_flag). Raises ValueError on bad input."""
    P = Part_()
    if kind == "rect":
        segs, roles, tang = _rect_segments(p)
        return [s[0] for s in segs], segs, roles, tang
    if kind == "circle":
        _need(p["r"] > EPS, "Radius must be greater than zero")
        return [P.Circle(V(p["cx"], p["cy"], 0), V(0, 0, 1), p["r"])], None, [], False
    if kind == "ellipse":
        rx, ry = float(p["rx"]), float(p["ry"])
        _need(rx > EPS and ry > EPS, "Both radii must be greater than zero")
        c = V(p["cx"], p["cy"], 0)
        if abs(rx - ry) < 1e-9:
            return [P.Circle(c, V(0, 0, 1), rx)], None, [], False
        if rx > ry:
            e = P.Ellipse(V(p["cx"] + rx, p["cy"], 0), V(p["cx"], p["cy"] + ry, 0), c)
        else:
            e = P.Ellipse(V(p["cx"], p["cy"] + ry, 0), V(p["cx"] + rx, p["cy"], 0), c)
        return [e], None, [], False
    if kind in ("polygon", "star"):
        pts = polygon_points(p) if kind == "polygon" else star_points(p)
        segs = _poly_segments(pts, True)
        return [s[0] for s in segs], segs, [], False
    if kind == "polyline":
        pts = [tuple(q) for q in p["points"]]
        closed = bool(p.get("closed", False)) and len(pts) >= 3
        segs = _poly_segments(pts, closed)
        return [s[0] for s in segs], segs, [], False
    if kind == "arc":
        _need(p["r"] > EPS, "Radius must be greater than zero")
        a0, a1 = float(p["a0"]) % 360.0, float(p["a1"]) % 360.0
        _need(abs(a1 - a0) > 1e-6, "Start and end angle must differ")
        if a1 < a0:
            a1 += 360.0
        return [_arc((p["cx"], p["cy"]), p["r"], a0, a1)], None, [], False
    raise ValueError("unknown shape kind: %s" % kind)


def preview_polylines(kind, p, deflection=0.15):
    """Outline of the shape as a list of [(x, y), ...] polylines, for the live preview."""
    geos, _segs, _roles, _t = build_geometry(kind, p)
    out = []
    for g in geos:
        try:
            if g.TypeId == "Part::GeomLineSegment":
                pts = [g.StartPoint, g.EndPoint]
            else:
                pts = g.toShape().discretize(Deflection=deflection)
        except Exception:
            pts = g.toShape().discretize(Deflection=deflection)
        out.append([(q.x, q.y) for q in pts])
    return out


# ---------------------------------------------------------------------------------------------
# Sketch creation with constraints
# ---------------------------------------------------------------------------------------------

def _constraints_for(kind, p, geos, segs, roles, tangent):
    import Sketcher
    C = Sketcher.Constraint
    cons = []
    if kind == "rect":
        idx = {}
        for i, role in enumerate(roles):
            idx.setdefault(role, i)
        x, y = rect_corner(p)
        bot, right, top, left = idx["bottom"], idx["right"], idx["top"], idx["left"]
        cons += [C("Horizontal", bot), C("Horizontal", top), C("Vertical", left), C("Vertical", right)]
        cons.append(C("DistanceX", left, 1, right, 1, float(p["w"])))
        cons.append(C("DistanceY", bot, 1, top, 1, float(p["h"])))
        cons.append(C("DistanceX", -1, 1, left, 1, x))
        cons.append(C("DistanceY", -1, 1, bot, 1, y))
        arcs = [i for i, r in enumerate(roles) if r == "arc"]
        if arcs:
            cons.append(C("Radius", arcs[0], geos[arcs[0]].Radius))
            for a in arcs[1:]:
                cons.append(C("Equal", arcs[0], a))
    elif kind == "circle" or (kind == "ellipse" and geos[0].TypeId == "Part::GeomCircle"):
        cons.append(C("Radius", 0, geos[0].Radius))
        cons.append(C("DistanceX", -1, 1, 0, 3, p["cx"]))
        cons.append(C("DistanceY", -1, 1, 0, 3, p["cy"]))
    elif kind == "ellipse":
        cons.append(C("DistanceX", -1, 1, 0, 3, p["cx"]))
        cons.append(C("DistanceY", -1, 1, 0, 3, p["cy"]))
    elif kind == "arc":
        cons.append(C("Radius", 0, p["r"]))
        cons.append(C("DistanceX", -1, 1, 0, 3, p["cx"]))
        cons.append(C("DistanceY", -1, 1, 0, 3, p["cy"]))
    return cons


def _joint_constraints(segs, closed, tangent):
    import Sketcher  # noqa: F401  (loads Sketcher's geometry types)
    out = []
    n = len(segs)
    last = n if closed else n - 1
    for i in range(last):
        j = (i + 1) % n
        g1, e1 = segs[i][0], segs[i][2]
        g2, s2 = segs[j][0], segs[j][1]
        a_is_arc = g1.TypeId == "Part::GeomArcOfCircle"
        b_is_arc = g2.TypeId == "Part::GeomArcOfCircle"
        kind = "Tangent" if tangent and (a_is_arc != b_is_arc) else "Coincident"
        out.append((kind, i, e1, j, s2))
    return out


def create(doc, kind, p, label=None):
    """Create the shape as a constrained, visible Sketcher sketch on the stock top. Returns the sketch."""
    import Sketcher
    geos, segs, roles, tangent = build_geometry(kind, p)
    sk = doc.addObject("Sketcher::SketchObject", LABELS[kind].replace(" ", ""))
    sk.Placement = App.Placement(V(0, 0, 0), App.Rotation())
    sk.addGeometry(geos, False)
    joints = []
    closed = False
    if segs is not None:
        closed = kind in ("rect", "polygon", "star") or (kind == "polyline" and len(segs) >= 3 and
                                                         bool(p.get("closed", False)))
        joints = _joint_constraints(segs, closed, tangent)
    plain = [Sketcher.Constraint("Coincident", i, e, j, s) for _k, i, e, j, s in joints]
    full = [Sketcher.Constraint(k, i, e, j, s) for k, i, e, j, s in joints]
    full += _constraints_for(kind, p, geos, segs, roles, tangent)
    ok = False
    try:
        sk.addConstraint(full)
        ok = sk.solve() == 0
    except Exception:
        ok = False
    if not ok:                     # never leave a broken sketch: fall back to plain joints
        try:
            sk.deleteAllConstraints()
        except Exception:
            pass
        if plain:
            sk.addConstraint(plain)
    try:
        # name the main dimensions so they show up as editable parameters
        if kind == "rect" and ok:
            names = {"DistanceX": "Width", "DistanceY": "Height"}
            seen = set()
            for i, c in enumerate(sk.Constraints):
                if c.Type in names and c.Type not in seen and c.First >= 0:
                    sk.renameConstraint(i, names[c.Type])
                    seen.add(c.Type)
    except Exception:
        pass
    _recompute([sk])
    sk.Label = label or LABELS[kind]
    if sk.Shape.isNull():
        doc.removeObject(sk.Name)
        raise ValueError("The shape could not be built from these values")
    return sk


# ---------------------------------------------------------------------------------------------
# Edit tools
# ---------------------------------------------------------------------------------------------

def shape_objects(objs):
    return [o for o in objs if getattr(o, "Shape", None) is not None and not o.Shape.isNull()
            and (o.Shape.Edges or o.Shape.Faces)]


def selection_box(objs):
    bb = None
    for o in objs:
        b = o.Shape.BoundBox
        if bb is None:
            bb = App.BoundBox(b)
        else:
            bb.add(b)
    return bb


def _recompute(objs, doc=None):
    """Recompute only these objects, not every CAM operation in the document."""
    objs = [o for o in (objs or []) if o is not None]
    docs = {o.Document for o in objs}
    if doc is not None:
        docs.add(doc)
    for d in docs:
        these = [o for o in objs if getattr(o, "Document", None) is d]
        try:
            if these:
                d.recompute(these)
            else:
                continue
        except Exception:
            for o in these:
                try:
                    o.recompute()
                except Exception:
                    pass


def move(objs, dx, dy):
    for o in objs:
        pl = App.Placement(o.Placement)
        pl.Base = pl.Base + V(dx, dy, 0)
        o.Placement = pl
    _recompute(objs)


def rotate(objs, angle_deg, center=None):
    """Rotate about Z through `center` (default: centre of the selection's bounding box)."""
    bb = selection_box(objs)
    c = V(center[0], center[1], 0) if center else V(bb.Center.x, bb.Center.y, 0)
    rot = App.Placement(V(0, 0, 0), App.Rotation(V(0, 0, 1), angle_deg))
    about = App.Placement(c, App.Rotation()).multiply(rot).multiply(App.Placement(V(-c.x, -c.y, 0), App.Rotation()))
    for o in objs:
        o.Placement = about.multiply(o.Placement)
    _recompute(objs)


def align(objs, mode, reference_box=None):
    """mode: left right top bottom hcenter vcenter. reference_box: BoundBox (default: first object)."""
    ref = reference_box or objs[0].Shape.BoundBox
    for o in objs:
        b = o.Shape.BoundBox
        dx = dy = 0.0
        if mode == "left":
            dx = ref.XMin - b.XMin
        elif mode == "right":
            dx = ref.XMax - b.XMax
        elif mode == "hcenter":
            dx = ref.Center.x - b.Center.x
        elif mode == "bottom":
            dy = ref.YMin - b.YMin
        elif mode == "top":
            dy = ref.YMax - b.YMax
        elif mode == "vcenter":
            dy = ref.Center.y - b.Center.y
        else:
            raise ValueError("unknown align mode: %s" % mode)
        if abs(dx) > 1e-9 or abs(dy) > 1e-9:
            move([o], dx, dy)


def mirror(doc, objs, axis="vertical", position=0.0):
    """Mirrored copies across the line x = position ('vertical') or y = position ('horizontal')."""
    out = []
    for o in objs:
        m = doc.addObject("Part::Mirroring", "Mirror")
        m.Source = o
        m.Base = V(position, 0, 0) if axis == "vertical" else V(0, position, 0)
        m.Normal = V(1, 0, 0) if axis == "vertical" else V(0, 1, 0)
        m.Label = "Mirror of %s" % o.Label
        out.append(m)
    _recompute(out, doc)
    return out


def _slot_outline(doc, line_edge, dist, sharp):
    """Outline around one straight line (Part's 2D offset needs a plane, which a lone line does not define)."""
    import Part
    a, b = line_edge.firstVertex().Point, line_edge.lastVertex().Point
    u = (b - a)
    u.normalize()
    n = V(-u.y, u.x, 0)
    if sharp:
        a, b = a - u * dist, b + u * dist
        pts = [a + n * dist, b + n * dist, b - n * dist, a - n * dist, a + n * dist]
        return Part.makePolygon(pts)
    edges = [Part.LineSegment(a + n * dist, b + n * dist).toShape(),
             Part.Arc(b + n * dist, b + u * dist, b - n * dist).toShape(),
             Part.LineSegment(b - n * dist, a - n * dist).toShape(),
             Part.Arc(a - n * dist, a - u * dist, a + n * dist).toShape()]
    return Part.Wire(edges)


def _offset_safe_source(doc, obj):
    """OpenCascade's 2D offset segfaults on some spline outlines (holed TrueType letters, see
    cam_ops.safe_face). For such sources the offset runs on a hidden polyline copy instead
    (still a live feature, but it no longer follows later edits of the original)."""
    import Part
    import cam_ops
    shape = obj.Shape
    splines = ("Part::GeomBSplineCurve", "Part::GeomBezierCurve")
    try:
        has_spline = any(e.Curve.TypeId in splines for e in shape.Edges)
    except Exception:
        has_spline = True
    if not has_spline:
        return obj
    if shape.Faces:
        parts = [cam_ops.safe_face(f.copy()) for f in shape.Faces]
    else:
        parts = []
        for w in shape.Wires:
            pts = w.discretize(Deflection=0.01)
            if w.isClosed() and pts[0].distanceToPoint(pts[-1]) > 1e-9:
                pts.append(pts[0])
            parts.append(Part.makePolygon(pts))
    feat = doc.addObject("Part::Feature", "OffsetSource")
    feat.Shape = Part.makeCompound(parts) if len(parts) > 1 else parts[0]
    feat.Label = "%s (offset source)" % obj.Label
    try:
        feat.ViewObject.Visibility = False
    except Exception:
        pass
    _recompute([feat], doc)
    return feat


def offset(doc, obj, dist, inside=False, sharp=False, keep_original_visible=True):
    """2D offset. Outside grows closed shapes; open paths get an outline around them. Parametric
    (Part::Offset2D) except for a lone straight line, which gets a plain slot-shaped outline."""
    _need(dist > EPS, "Offset distance must be greater than zero")
    edges = obj.Shape.Edges
    if len(edges) == 1 and edges[0].Curve.TypeId == "Part::GeomLine":
        _need(not inside, "A single line has no inside")
        import Part  # noqa: F401
        feat = doc.addObject("Part::Feature", "Offset")
        feat.Shape = _slot_outline(doc, edges[0], dist, sharp)
        feat.Label = "Outline around %s" % obj.Label
        _recompute([feat], doc)
        return feat
    o = doc.addObject("Part::Offset2D", "Offset")
    o.Source = _offset_safe_source(doc, obj)
    o.Value = -dist if inside else dist
    o.Join = 2 if sharp else 0
    o.Fill = False
    o.Mode = "Pipe"
    o.Label = "%s offset of %s" % ("Inside" if inside else "Outside", obj.Label)
    _recompute([o], doc)
    if sharp and (o.Shape.isNull() or not o.Shape.Edges):
        # mitred corners can fail on curvy outlines (text): fall back to rounded corners
        o.Join = 0
        o.Label += " (rounded corners)"
        _recompute([o], doc)
    if o.Shape.isNull() or not o.Shape.Edges:
        doc.removeObject(o.Name)
        raise ValueError("The offset produced nothing (inside offset larger than the shape?)")
    try:
        if keep_original_visible:
            obj.ViewObject.Visibility = True
    except Exception:
        pass
    return o


def array(doc, obj, nx, ny, dx, dy):
    """Rectangular array (Draft ortho array, parametric)."""
    import Draft
    _need(nx >= 1 and ny >= 1 and nx * ny > 1, "Use at least 2 copies in total")
    a = Draft.make_ortho_array(obj, V(dx, 0, 0), V(0, dy, 0), V(0, 0, 1), int(nx), int(ny), 1, use_link=False)
    a.Label = "Array of %s" % obj.Label
    _recompute([a], doc)
    return a


def _chain_edges(edges, tol):
    """Chain edges end to end (either direction) when their ends are within `tol`; gaps get a line."""
    import Part
    remaining = list(edges)
    chains = []
    while remaining:
        chain = [remaining.pop(0)]
        grew = True
        while grew:
            grew = False
            head = chain[0].firstVertex(True).Point
            tail = chain[-1].lastVertex(True).Point
            for i, e in enumerate(remaining):
                a, b = e.firstVertex(True).Point, e.lastVertex(True).Point
                if tail.distanceToPoint(a) <= tol:
                    chain.append(e)
                elif tail.distanceToPoint(b) <= tol:
                    chain.append(e.reversed())
                elif head.distanceToPoint(b) <= tol:
                    chain.insert(0, e)
                elif head.distanceToPoint(a) <= tol:
                    chain.insert(0, e.reversed())
                else:
                    continue
                remaining.pop(i)
                grew = True
                break
        chains.append(chain)
    wires = []
    for chain in chains:
        seq = []
        for i, e in enumerate(chain):
            if i:
                p, q = seq[-1].lastVertex(True).Point, e.firstVertex(True).Point
                if p.distanceToPoint(q) > 1e-7:
                    seq.append(Part.LineSegment(p, q).toShape())
            seq.append(e)
        p, q = seq[-1].lastVertex(True).Point, seq[0].firstVertex(True).Point
        if len(seq) > 1 or seq[0].Curve.TypeId != "Part::GeomLine":
            if 1e-7 < p.distanceToPoint(q) <= tol:
                seq.append(Part.LineSegment(p, q).toShape())
        wires.append(Part.Wire(seq))
    return wires


def join(doc, objs, tolerance=0.05):
    """Join edges of the objects into continuous wires (closing gaps up to `tolerance`)."""
    import Part
    edges = []
    for o in objs:
        edges.extend(e.copy() for e in o.Shape.Edges)
    _need(edges, "Nothing to join")
    wires = _chain_edges(edges, max(tolerance, 1e-6))
    feat = doc.addObject("Part::Feature", "Joined")
    feat.Shape = Part.makeCompound(wires) if len(wires) > 1 else wires[0]
    feat.Label = "Joined"
    _recompute([feat], doc)
    _hide(objs)
    return feat


def boolean(doc, objs, op):
    """2D boolean of the objects' faces: 'union', 'subtract' (first minus the rest) or 'intersect'."""
    import cam_ops
    _need(len(objs) >= 2, "Select at least two closed shapes")
    face_sets = []
    for o in objs:
        faces = cam_ops.faces_from_objects([o])
        _need(faces, "%s is not a closed shape" % o.Label)
        face_sets.append(faces)

    def merged(faces):
        s = faces[0]
        for f in faces[1:]:
            s = s.fuse(f)
        return s

    shapes = [merged(fs) for fs in face_sets]
    res = shapes[0]
    for s in shapes[1:]:
        if op == "union":
            res = res.fuse(s)
        elif op == "subtract":
            res = res.cut(s)
        elif op == "intersect":
            res = res.common(s)
        else:
            raise ValueError("unknown boolean: %s" % op)
    res = res.removeSplitter() if res.Faces else res
    _need(res.Faces, "The %s is empty (do the shapes overlap?)" % op)
    import Part
    feat = doc.addObject("Part::Feature", {"union": "Union", "subtract": "Subtract", "intersect": "Intersect"}[op])
    feat.Shape = Part.makeCompound(res.Faces) if len(res.Faces) > 1 else res.Faces[0]
    _recompute([feat], doc)
    _hide(objs)
    return feat


def _hide(objs):
    for o in objs:
        try:
            o.ViewObject.Visibility = False
        except Exception:
            pass


def new_sketch(doc):
    """Empty XY sketch on the stock top (Z = 0), at the document root."""
    sk = doc.addObject("Sketcher::SketchObject", "Sketch")
    sk.Placement = App.Placement(V(0, 0, 0), App.Rotation())
    _recompute([sk], doc)
    return sk
