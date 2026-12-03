"""Nesting: pack the selected flat parts onto the stock with a gap between them and a margin round the
edge, trying each part at several rotations.

Each part is packed by its tight bounding box at the rotation that fits best (MaxRects, best short side
fit, biggest parts first) - good for the rectangular-ish parts sheet goods jobs are mostly made of. Parts
that don't fit are reported and left where they were. pack() is plain python; plan() / apply() need FreeCAD.

SPDX-License-Identifier: LGPL-2.1-or-later
"""


EPS = 1e-6


def angles(step):
    """Rotations to try for a rotation step in degrees: 0 only for 0 / None, else 0, step, 2*step ... < 360."""
    if not step or step <= 0:
        return [0.0]
    n = max(1, int(round(360.0 / float(step))))
    return [round(i * 360.0 / n, 6) for i in range(n)]


def _contains(a, b):
    return (b[0] >= a[0] - EPS and b[1] >= a[1] - EPS and b[0] + b[2] <= a[0] + a[2] + EPS
            and b[1] + b[3] <= a[1] + a[3] + EPS)


def _split(free, used):
    """Free rectangles left after *used* (x, y, w, h) is taken out of *free*."""
    out = []
    ux, uy, uw, uh = used
    for f in free:
        fx, fy, fw, fh = f
        if ux >= fx + fw - EPS or ux + uw <= fx + EPS or uy >= fy + fh - EPS or uy + uh <= fy + EPS:
            out.append(f)
            continue
        if ux > fx + EPS:
            out.append((fx, fy, ux - fx, fh))
        if ux + uw < fx + fw - EPS:
            out.append((ux + uw, fy, fx + fw - ux - uw, fh))
        if uy > fy + EPS:
            out.append((fx, fy, fw, uy - fy))
        if uy + uh < fy + fh - EPS:
            out.append((fx, uy + uh, fw, fy + fh - uy - uh))
    out = [r for r in out if r[2] > EPS and r[3] > EPS]
    return [r for i, r in enumerate(out)
            if not any(j != i and _contains(o, r) and (o != r or j < i) for j, o in enumerate(out))]


def pack(parts, width, height, spacing=0.0):
    """parts: [(key, [(angle, w, h), ...])]. Packs into a width x height area (origin 0, 0), *spacing*
    between parts. Returns (placed {key: (angle, x, y)} with x, y the lower-left of the part's box,
    unplaced [key])."""
    free = [(0.0, 0.0, width + spacing, height + spacing)]
    order = sorted(parts, key=lambda p: -max(w * h for _a, w, h in p[1]))
    placed, unplaced = {}, []
    for key, options in order:
        best = None
        for a, w, h in options:
            W, H = w + spacing, h + spacing
            for fx, fy, fw, fh in free:
                if W <= fw + EPS and H <= fh + EPS:
                    score = (round(min(fw - W, fh - H), 6), round(max(fw - W, fh - H), 6), round(fy, 6), round(fx, 6), a)
                    if best is None or score < best[0]:
                        best = (score, a, fx, fy, W, H)
        if best is None:
            unplaced.append(key)
            continue
        _s, a, x, y, W, H = best
        placed[key] = (a, x, y)
        free = _split(free, (x, y, W, H))
    return placed, unplaced


def utilisation(parts_area, width, height):
    return 0.0 if width <= 0 or height <= 0 else parts_area / (width * height)


# -- FreeCAD side ---------------------------------------------------------------------------------

def _rotated(shape, angle):
    import FreeCAD as App
    s = shape.copy()
    if angle:
        c = s.BoundBox.Center
        s.rotate(App.Vector(c.x, c.y, 0), App.Vector(0, 0, 1), angle)
    return s


def can_rotate(obj):
    import select_move
    return not select_move._is_attached(obj)


def plan(objs, stock_box, spacing=3.0, margin=3.0, rotation_step=90.0):
    """{obj: (angle, x, y)} target lower-left of each part's tight box, and the parts that don't fit."""
    import snapping
    parts, lookup = [], {}
    for o in objs:
        opts = []
        for a in (angles(rotation_step) if can_rotate(o) else [0.0]):
            b = snapping.tight_box(_rotated(o.Shape, a))
            w, h = round(b.XLength, 4), round(b.YLength, 4)
            if not any(abs(w - ow) < 1e-3 and abs(h - oh) < 1e-3 for _a, ow, oh in opts):
                opts.append((a, w, h))             # a turn that gives the same box is no better than none
        key = o.Name
        lookup[key] = o
        parts.append((key, opts))
    w = stock_box.XLength - 2 * margin
    h = stock_box.YLength - 2 * margin
    if w <= 0 or h <= 0:
        raise ValueError("the margin leaves no room on the stock")
    placed, unplaced = pack(parts, w, h, spacing)
    out = {lookup[k]: (a, stock_box.XMin + margin + x, stock_box.YMin + margin + y) for k, (a, x, y) in placed.items()}
    return out, [lookup[k] for k in unplaced]


def apply(doc, placement, name="Nest"):
    """Rotate and move each part to its planned spot, one undo step. Toolpaths of moved (not rotated) parts
    follow; returns the parts that were rotated (their toolpaths need re-making)."""
    import FreeCAD as App
    import select_move
    import snapping
    rotated = []
    doc.openTransaction(name)
    try:
        for o, (a, x, y) in placement.items():
            if a:
                c = o.Shape.BoundBox.Center
                rot = App.Placement(App.Vector(), App.Rotation(App.Vector(0, 0, 1), a), App.Vector(c.x, c.y, 0))
                o.Placement = rot.multiply(o.Placement)
                rotated.append(o)
        doc.recompute()
        for o, (a, x, y) in placement.items():
            b = snapping.tight_box(o.Shape)
            dx, dy = x - b.XMin, y - b.YMin
            if abs(dx) > EPS or abs(dy) > EPS:
                select_move.move_objects([o], dx, dy, recompute=False, toolpaths=not a)
        doc.recompute()
        doc.commitTransaction()
    except Exception:
        doc.abortTransaction()
        raise
    return rotated


def overlaps(objs, spacing=0.0):
    """Pairs of parts whose tight boxes are closer than *spacing* (for checks)."""
    import snapping
    boxes = [(o, snapping.tight_box(o.Shape)) for o in objs]
    bad = []
    for i, (a, ba) in enumerate(boxes):
        for b, bb in boxes[i + 1:]:
            gx = max(bb.XMin - ba.XMax, ba.XMin - bb.XMax)
            gy = max(bb.YMin - ba.YMax, ba.YMin - bb.YMax)
            if max(gx, gy) < spacing - 1e-4:
                bad.append((a, b))
    return bad


