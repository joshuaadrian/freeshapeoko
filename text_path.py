"""Text on a path (Carbide Create Pro's Text on Curve): letters placed one by one along a curve, each
turned to the curve's direction. Needs FreeCAD (Part.makeWireString).

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import bisect
import math

import FreeCAD as App
import Part


def path_wire(shape):
    """The first wire of a selected curve (sketch, edge, wire, face outline), joined from its edges."""
    if shape is None or shape.isNull():
        raise RuntimeError("Select a curve (sketch, line, arc, circle or shape) for the text to follow")
    if shape.Wires:
        return max(shape.Wires, key=lambda w: w.Length)
    edges = Part.__sortEdges__(shape.Edges)
    if not edges:
        raise RuntimeError("The selection has no curve to follow")
    return Part.Wire(edges)


class PathSampler:
    """Point and direction at a distance along a wire (polyline approximation, 0.1 mm spacing)."""

    def __init__(self, wire, reverse=False):
        n = max(16, int(wire.Length / 0.1))
        pts = [(p.x, p.y) for p in wire.discretize(Number=n)]
        if wire.isClosed():
            # closed curves run clockwise, so letters stand upright outside the top of a circle / oval
            area = 0.5 * sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1]))
            if area > 0:
                pts = pts[::-1]
        if reverse:
            pts = pts[::-1]
        self.pts = pts
        self.cum = [0.0]
        for a, b in zip(pts, pts[1:]):
            self.cum.append(self.cum[-1] + math.dist(a, b))
        self.length = self.cum[-1]
        self.closed = wire.isClosed()

    def at(self, s):
        if self.closed and self.length > 0:
            s %= self.length
        s = min(max(s, 0.0), self.length)
        k = min(max(bisect.bisect_right(self.cum, s) - 1, 0), len(self.pts) - 2)
        a, b = self.pts[k], self.pts[k + 1]
        seg = self.cum[k + 1] - self.cum[k]
        t = 0.0 if seg <= 0 else (s - self.cum[k]) / seg
        x, y = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
        # direction from a slightly wider window: smooth on curves, exact on straight segments
        s0, s1 = max(s - 0.5, 0.0), min(s + 0.5, self.length)
        if self.closed:
            s0, s1 = s - 0.5, s + 0.5
        p0, p1 = self._raw(s0), self._raw(s1)
        ang = math.atan2(p1[1] - p0[1], p1[0] - p0[0])
        return (x, y), ang

    def _raw(self, s):
        if self.closed and self.length > 0:
            s %= self.length
        s = min(max(s, 0.0), self.length)
        k = min(max(bisect.bisect_right(self.cum, s) - 1, 0), len(self.pts) - 2)
        a, b = self.pts[k], self.pts[k + 1]
        seg = self.cum[k + 1] - self.cum[k]
        t = 0.0 if seg <= 0 else (s - self.cum[k]) / seg
        return a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t


def _char_face(wires):
    try:
        f = Part.makeFace(wires, "Part::FaceMakerBullseye")
        return f if f.Faces else None
    except Exception:
        return None


def layout(text, font_file, size_mm, wire, start_pct=0.0, align="start", offset_mm=0.0, spacing_mm=0.0,
           flip=False):
    """Faces of *text* along *wire*. start_pct: where on the path (0-100 % of its length) the text starts
    (align 'start'), is centred (align 'center') or ends (align 'end'). offset_mm: distance of the baseline
    from the path (positive = left of the travel direction, i.e. above a left-to-right path). spacing_mm:
    extra space between letters. flip: run along the path backwards (text on the other side, e.g. along
    the bottom of a circle). Closed curves are followed clockwise from their start point, so on a circle
    drawn from its right-hand point 75 % is the top and the letters stand outside it.
    Returns (Part.Compound, letters placed, letters that ran off an open path)."""
    if not text.strip():
        raise RuntimeError("Enter some text")
    chars = Part.makeWireString(text, font_file, float(size_mm), 0.0)
    sampler = PathSampler(wire, reverse=flip)
    items = []
    for i, wires in enumerate(chars):
        if not wires:
            continue
        bb = Part.Compound(wires).BoundBox
        items.append((i, wires, (bb.XMin + bb.XMax) / 2.0, bb.XMax))
    if not items:
        raise RuntimeError("The font has no outlines for this text")
    width = max(x1 for _i, _w, _c, x1 in items) + spacing_mm * (len(chars) - 1)
    anchor = sampler.length * float(start_pct) / 100.0
    s0 = anchor - {"start": 0.0, "center": width / 2.0, "end": width}.get(align, 0.0)
    faces, dropped = [], 0
    for i, wires, cx, _x1 in items:
        s = s0 + cx + spacing_mm * i
        if not sampler.closed and (s < 0 or s > sampler.length):
            dropped += 1
            continue
        (x, y), ang = sampler.at(s)
        nx, ny = -math.sin(ang), math.cos(ang)
        m = App.Matrix()
        m.move(App.Vector(-cx, 0, 0))
        m.rotateZ(ang)
        m.move(App.Vector(x + nx * offset_mm, y + ny * offset_mm, 0))
        face = _char_face([w.copy() for w in wires])
        if face is None:
            continue
        face = face.transformGeometry(m)
        faces.append(face)
    return Part.makeCompound(faces), len(faces), dropped


def make_text_on_path(doc, text, font_file, size_mm, path_obj, **kw):
    """A Part::Feature with the letters (faces at Z 0) - pocket, V-carve or contour it like any shape."""
    wire = path_wire(getattr(path_obj, "Shape", None))
    comp, placed, dropped = layout(text, font_file, size_mm, wire, **kw)
    if placed == 0:
        raise RuntimeError("No letter fits on the path - lower the start or the letter height")
    feat = doc.addObject("Part::Feature", "TextOnPath")
    feat.Label = "Text on path: " + text[:24]
    feat.Shape = comp
    try:
        doc.recompute([feat])
    except Exception:
        try:
            feat.recompute()
        except Exception:
            pass
    return feat, placed, dropped
