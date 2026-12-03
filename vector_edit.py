"""Vector editing extras (Carbide Create's Node Edit, Weld and Fillet tools) on 2D shapes at Z = 0.

* corner_shape(): fillet (round) or chamfer the corners of closed or open paths made of straight lines.
  Each corner between two line segments is trimmed back by t on both sides and bridged by a tangent arc
  (fillet, t = r / tan(a/2) where a is the angle between the lines) or a straight cut (chamfer of leg t).
  Corners whose legs are too short for the size are skipped (reported back), curves are kept as they are.
* to_sketch(): turn any shape (a boolean result, an import, an offset) into an editable Sketcher sketch of
  lines, arcs, circles and B-splines, so its nodes can be dragged like a drawn shape (node editing).
* weld(): merge overlapping closed shapes into one outline (union), keeping separate ones separate.

All distances are millimetres. The GUI is in commands/draw_tools.py.
SPDX-License-Identifier: LGPL-2.1-or-later
"""

import math

import FreeCAD as App

V = App.Vector
TOL = 1e-6


def _need(cond, msg):
    if not cond:
        raise ValueError(msg)


def _is_line(e):
    return type(e.Curve).__name__ in ("Line", "LineSegment")


def _ordered_edges(wire):
    import Part
    try:
        return Part.Wire(Part.__sortEdges__(wire.Edges)).OrderedEdges
    except Exception:
        return list(wire.OrderedEdges)


def _endpoints(e):
    return e.Vertexes[0].Point, e.Vertexes[-1].Point


def _chain_points(edges):
    """Edges in order, each with its start and end following the chain direction."""
    out = []
    prev_end = None
    for i, e in enumerate(edges):
        a, b = _endpoints(e)
        if prev_end is None:
            if len(edges) > 1:
                n0, n1 = _endpoints(edges[1])
                if min((a - n0).Length, (a - n1).Length) < min((b - n0).Length, (b - n1).Length):
                    a, b = b, a
        elif (b - prev_end).Length < (a - prev_end).Length:
            a, b = b, a
        out.append((e, a, b))
        prev_end = b
    return out


def corner_angle(p_in, vertex, p_out):
    """Angle (radians, 0..pi) between the two legs at *vertex*; pi means straight on (no corner)."""
    u = p_in - vertex
    w = p_out - vertex
    if u.Length < TOL or w.Length < TOL:
        return math.pi
    c = max(-1.0, min(1.0, u.dot(w) / (u.Length * w.Length)))
    return math.acos(c)


def trim_length(size, angle, style):
    """How far each leg is cut back for a corner of *size*: fillet radius r -> r / tan(a/2); chamfer -> size."""
    if style == "round":
        return size / math.tan(angle / 2.0)
    return float(size)


def _corner_geometry(vertex, p_in, p_out, size, style):
    """(point on the incoming leg, point on the outgoing leg, bridging edge) or None for a straight joint."""
    import Part
    a = corner_angle(p_in, vertex, p_out)
    if a > math.pi - 1e-4 or a < 1e-4:
        return None
    t = trim_length(size, a, style)
    u = (p_in - vertex)
    u.normalize()
    w = (p_out - vertex)
    w.normalize()
    q1 = vertex + u * t
    q2 = vertex + w * t
    if style == "chamfer":
        return q1, q2, Part.LineSegment(q1, q2).toShape(), t
    bis = u + w
    bis.normalize()
    centre_d = size / math.sin(a / 2.0)
    mid = vertex + bis * (centre_d - size)
    return q1, q2, Part.Arc(q1, mid, q2).toShape(), t


def corner_wire(wire, size, style="round", which="all", hole=False):
    """New wire with the line-line corners of *wire* rounded or chamfered. which: "all", "convex" or "concave"
    (as seen from the part: inside an outline, outside a *hole*; open paths treat every corner as convex).
    Returns (wire, corners_done, corners_skipped)."""
    import Part
    _need(size > 0, "The corner size must be more than zero")
    _need(style in ("round", "chamfer"), "style must be round or chamfer")
    _need(which in ("all", "convex", "concave"), "which must be all, convex or concave")
    edges = _chain_points(_ordered_edges(wire))
    closed = wire.isClosed()
    n = len(edges)
    area_sign = 1.0
    if closed:
        pts = [a for _e, a, _b in edges]
        s = sum(pts[k].x * pts[(k + 1) % n].y - pts[(k + 1) % n].x * pts[k].y for k in range(n))
        area_sign = 1.0 if s >= 0 else -1.0
        if hole:
            area_sign = -area_sign
    starts = [a for _e, a, _b in edges]
    ends = [b for _e, _a, b in edges]
    cut_start = [0.0] * n
    cut_end = [0.0] * n
    bridges = {}
    done = skipped = 0
    for k in range(n if closed else n - 1):
        e1, a1, b1 = edges[k]
        e2, a2, b2 = edges[(k + 1) % n]
        if not (_is_line(e1) and _is_line(e2)):
            continue
        cross = (b1 - a1).cross(b2 - a2).z * area_sign
        convex = cross > 0 or not closed
        if which == "convex" and not convex or which == "concave" and convex:
            continue
        g = _corner_geometry(b1, a1, b2, size, style)
        if g is None:
            continue
        q1, q2, bridge, t = g
        if t + cut_start[k] > (b1 - a1).Length + TOL or t > (b2 - a2).Length + TOL:
            skipped += 1
            continue
        cut_end[k] = t
        cut_start[(k + 1) % n] = t
        ends[k] = q1
        starts[(k + 1) % n] = q2
        bridges[k] = bridge
        done += 1
    out = []
    for k in range(n):
        e, a, b = edges[k]
        if _is_line(e):
            if (ends[k] - starts[k]).Length > TOL:
                out.append(Part.LineSegment(starts[k], ends[k]).toShape())
        else:
            out.append(e.copy())
        if k in bridges:
            out.append(bridges[k])
    return Part.Wire(Part.__sortEdges__(out)), done, skipped


def corner_shape(shape, size, style="round", which="all"):
    """Round or chamfer the corners of every wire of a shape; faces stay faces (holes too).
    Returns (shape, corners_done, corners_skipped)."""
    import Part
    done = skipped = 0
    if shape.Faces:
        faces = []
        for f in shape.Faces:
            wires = []
            for w in [f.OuterWire] + [w for w in f.Wires if not w.isSame(f.OuterWire)]:
                nw, d, s = corner_wire(w, size, style, which, hole=not w.isSame(f.OuterWire))
                done, skipped = done + d, skipped + s
                wires.append(nw)
            face = Part.Face(wires[0])
            if len(wires) > 1:
                face = face.cut(Part.makeCompound([Part.Face(w) for w in wires[1:]])).Faces[0]
            faces.append(face)
        res = faces[0] if len(faces) == 1 else Part.makeCompound(faces)
    else:
        wires = []
        for w in shape.Wires:
            nw, d, s = corner_wire(w, size, style, which)
            done, skipped = done + d, skipped + s
            wires.append(nw)
        _need(wires, "Nothing to round: select a path or a closed shape")
        res = wires[0] if len(wires) == 1 else Part.makeCompound(wires)
    return res, done, skipped


def _flat_edges(shape):
    edges = []
    for e in shape.Edges:
        bb = e.BoundBox
        _need(abs(bb.ZMax - bb.ZMin) < 1e-4, "Only flat (XY) shapes can be edited this way")
        edges.append(e)
    return edges


def _ccw_arc(edge):
    """Counter-clockwise (around +Z) ArcOfCircle through the edge's ends and midpoint, as Sketcher wants."""
    import Part
    a, b = _endpoints(edge)
    mid = edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2.0)
    c = Part.Arc(a, mid, b).toShape().Curve
    centre, radius = c.Center, c.Radius

    def ang(p):
        return math.atan2(p.y - centre.y, p.x - centre.x)

    def span(s, e):
        while e <= s:
            e += 2 * math.pi
        return s, e

    s, e = span(ang(a), ang(b))
    m = ang(mid)
    while m < s:
        m += 2 * math.pi
    if m > e:                      # the midpoint is on the other side: the arc runs b -> a
        s, e = span(ang(b), ang(a))
    return Part.ArcOfCircle(Part.Circle(V(centre.x, centre.y, 0), V(0, 0, 1), radius), s, e)


def sketch_geometry(edge):
    """Sketcher geometry for one edge: a line, arc, circle or (anything else) a B-spline."""
    import Part
    c = edge.Curve
    kind = type(c).__name__
    if kind in ("Line", "LineSegment"):
        a, b = _endpoints(edge)
        return Part.LineSegment(V(a.x, a.y, 0), V(b.x, b.y, 0))
    if kind == "Circle":
        if edge.isClosed():
            return Part.Circle(V(c.Center.x, c.Center.y, 0), V(0, 0, 1), c.Radius)
        return _ccw_arc(edge)
    try:
        return c.toBSpline(edge.FirstParameter, edge.LastParameter)
    except Exception:
        return edge.toNurbs().Edges[0].Curve


def to_sketch(doc, shape, label="Edited shape"):
    """Editable sketch (identity placement, Z = 0) with one geometry per edge of a flat shape. Returns it."""
    edges = _flat_edges(shape)
    _need(edges, "The shape has no lines or curves")
    sk = doc.addObject("Sketcher::SketchObject", "EditNodes")
    sk.Label = label
    sk.addGeometry([sketch_geometry(e) for e in edges], False)
    _add_coincidences(sk)
    doc.recompute()
    return sk


def _add_coincidences(sk, tol=1e-4):
    """Glue shared end points so dragging a node keeps the outline closed."""
    import Sketcher
    ends = []
    for i, g in enumerate(sk.Geometry):
        if type(g).__name__ == "Circle":
            continue
        ends.append((i, 1, g.StartPoint))
        ends.append((i, 2, g.EndPoint))
    used = set()
    for x in range(len(ends)):
        for y in range(x + 1, len(ends)):
            i, pi_, p = ends[x]
            j, pj, q = ends[y]
            if i == j or (i, pi_) in used or (j, pj) in used:
                continue
            if (p - q).Length < tol:
                try:
                    sk.addConstraint(Sketcher.Constraint("Coincident", i, pi_, j, pj))
                    used.add((j, pj))
                except Exception:
                    pass


def weld(shapes):
    """Union of closed shapes: overlapping ones become one outline, separate ones stay separate faces."""
    import cam_ops
    faces = []
    for s in shapes:
        faces.extend(cam_ops.faces_from_objects([s]) if hasattr(s, "Shape") else s.Faces)
    _need(len(faces) >= 2, "Select at least two closed shapes to weld")
    res = faces[0]
    for f in faces[1:]:
        res = res.fuse(f)
    res = res.removeSplitter()
    _need(res.Faces, "Nothing to weld")
    return res


# ---------------------------------------------------------------------------------------
# document level (one undo step each in the GUI)
# ---------------------------------------------------------------------------------------

def _hide(objs):
    for o in objs:
        try:
            o.ViewObject.Visibility = False
        except Exception:
            pass


def round_corners(doc, objs, size, style="round", which="all"):
    """Rounded / chamfered copy of each selected shape as an editable sketch; the originals are hidden.
    Returns (new sketches, corners done, corners skipped)."""
    out, done, skipped = [], 0, 0
    for o in objs:
        shape, d, k = corner_shape(o.Shape, size, style, which)
        done, skipped = done + d, skipped + k
        out.append(to_sketch(doc, shape, "%s (%s corners)" % (o.Label, "round" if style == "round" else "chamfered")))
    _need(done, "No corners could be changed: only corners between two straight lines are rounded, and the "
          "size must fit the shorter side")
    _hide(objs)
    return out, done, skipped


def edit_nodes(doc, obj):
    """The sketch to node-edit for *obj*: a sketch is returned as it is; any other flat shape is converted to
    an editable sketch (the original is hidden)."""
    if obj.TypeId == "Sketcher::SketchObject":
        return obj
    sk = to_sketch(doc, obj.Shape, obj.Label + " (nodes)")
    _hide([obj])
    return sk


def weld_objects(doc, objs):
    """Weld the selected closed shapes into one shape object; the originals are hidden."""
    import Part
    res = weld(objs)
    feat = doc.addObject("Part::Feature", "Weld")
    feat.Shape = Part.makeCompound(res.Faces) if len(res.Faces) > 1 else res.Faces[0]
    feat.Label = "Weld"
    doc.recompute()
    _hide(objs)
    return feat
