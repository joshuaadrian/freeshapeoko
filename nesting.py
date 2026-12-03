"""Nesting: pack the selected flat parts onto the stock with a gap between them and a margin round the
edge, trying each part at several rotations.

Two modes:
* "shape" (default): true-shape nesting by each part's real outline. Parts are rasterised on a grid
  (cell ~1 mm, at most ~150k cells), grown by the gap, and dropped in bottom-left-fill order, biggest first,
  at the rotation that sits lowest / leftmost. Collision maps come from FFT correlation (numpy), so ~50 parts
  take seconds. Parts can sit in each other's notches and holes. pack_raster() is the numpy core.
* "box": by each part's tight bounding box (MaxRects, best short side fit) - pack() is plain python.
Parts that don't fit are reported and left where they were. plan() / apply() need FreeCAD.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import math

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


def plan(objs, stock_box, spacing=3.0, margin=3.0, rotation_step=90.0, mode="shape", cell=None):
    """{obj: (angle, x, y)} target lower-left of each part's tight box, and the parts that don't fit.
    mode: "shape" (true outline) or "box"."""
    if mode == "shape":
        return plan_shapes(objs, stock_box, spacing, margin, rotation_step, cell)
    if mode != "box":
        raise ValueError("unknown nesting mode {!r}".format(mode))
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


# -- true-shape (raster) nesting ------------------------------------------------------------------

MAX_CELLS = 150_000


def auto_cell(width, height, max_cells=MAX_CELLS):
    """Grid cell (mm) for a width x height bin: fine enough to follow outlines, at most max_cells cells."""
    return max(0.5, min(5.0, math.sqrt(max(width * height, 1e-9) / max_cells)))


def _polys_of(shape, deflection):
    polys = []
    for w in shape.Wires:
        try:
            pts = [(p.x, p.y) for p in w.discretize(Deflection=deflection)]
        except Exception:
            continue
        if len(pts) >= 2:
            polys.append((pts, w.isClosed() and len(pts) >= 3))
    return polys


def rasterise(polys, x0, y0, cell, w, h):
    """Boolean (h, w) mask of cells a part covers: cell centres inside its closed outlines (even-odd, so
    holes stay free) plus every cell an outline passes through."""
    import numpy as np
    m = np.zeros((h, w), dtype=bool)
    xs = x0 + (np.arange(w) + 0.5) * cell
    ys = y0 + (np.arange(h) + 0.5) * cell
    X, Y = np.meshgrid(xs, ys)
    inside = np.zeros((h, w), dtype=bool)
    for pts, closed in polys:
        P = np.asarray(pts, dtype=float)
        if closed:
            A, B = P, np.roll(P, -1, axis=0)
            for (ax, ay), (bx, by) in zip(A, B):
                if ay == by:
                    continue
                cond = (ay > Y) != (by > Y)
                xi = ax + (Y - ay) * (bx - ax) / (by - ay)
                inside ^= cond & (X < xi)
        for (ax, ay), (bx, by) in zip(P[:-1], P[1:]):           # outline cells, sampled at cell / 3
            n = max(1, int(math.ceil(math.hypot(bx - ax, by - ay) / (cell / 3.0))))
            t = np.linspace(0.0, 1.0, n + 1)
            ix = np.clip(((ax + (bx - ax) * t - x0) / cell).astype(int), 0, w - 1)
            iy = np.clip(((ay + (by - ay) * t - y0) / cell).astype(int), 0, h - 1)
            m[iy, ix] = True
    return m | inside


def _corr(big_fft, shape, small):
    """Correlation of the padded occupancy (given by its rfft2) with *small*: C[y, x] = sum big[y+i, x+j] * small[i, j]."""
    import numpy as np
    sf = np.fft.rfft2(small[::-1, ::-1], s=shape)
    full = np.fft.irfft2(big_fft * sf, s=shape)
    hh, ww = small.shape
    return full[hh - 1:, ww - 1:]


def dilate(mask, r):
    """(h + 2r, w + 2r) mask grown by a disk of r cells (r = 0: a copy)."""
    import numpy as np
    h, w = mask.shape
    out = np.zeros((h + 2 * r, w + 2 * r), dtype=bool)
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            if dx * dx + dy * dy <= (r + 0.5) ** 2:
                out[r + dy:r + dy + h, r + dx:r + dx + w] |= mask
    return out


def pack_raster(parts, W, H, gap_cells):
    """parts: [(key, [(angle, mask), ...])] with masks in cells. Bottom-left fill into a W x H cell bin,
    keeping gap_cells free cells between parts. Returns ({key: (angle, ix, iy)}, unplaced)."""
    import numpy as np
    r = int(gap_cells)
    occ = np.zeros((H + 2 * r, W + 2 * r))
    order = sorted(parts, key=lambda p: -max(int(m.sum()) for _a, m in p[1]))
    placed, unplaced = {}, []
    for key, options in order:
        big = np.fft.rfft2(occ)
        best = None
        for oi, (a, m) in enumerate(options):
            h, w = m.shape
            if h > H or w > W:
                continue
            md = dilate(m, r).astype(float)                    # (h + 2r, w + 2r), origin shifted by -r
            C = _corr(big, occ.shape, md)[:H - h + 1, :W - w + 1]
            ok = np.argwhere(C < 0.5)
            if ok.size == 0:
                continue
            iy, ix = ok[0]                                      # lowest row, then leftmost
            score = (int(iy), int(ix), oi)
            if best is None or score < best[0]:
                best = (score, a, int(ix), int(iy), m)
        if best is None:
            unplaced.append(key)
            continue
        _s, a, ix, iy, m = best
        h, w = m.shape
        occ[r + iy:r + iy + h, r + ix:r + ix + w] += m
        placed[key] = (a, ix, iy)
    return placed, unplaced


def plan_shapes(objs, stock_box, spacing=3.0, margin=3.0, rotation_step=90.0, cell=None):
    """True-shape plan: same result format as plan()."""
    import snapping
    Wmm = stock_box.XLength - 2 * margin
    Hmm = stock_box.YLength - 2 * margin
    if Wmm <= 0 or Hmm <= 0:
        raise ValueError("the margin leaves no room on the stock")
    cell = float(cell or auto_cell(Wmm, Hmm))
    W, H = int(math.floor(Wmm / cell + 1e-9)), int(math.floor(Hmm / cell + 1e-9))
    parts, lookup = [], {}
    for o in objs:
        opts, seen = [], []
        for a in (angles(rotation_step) if can_rotate(o) else [0.0]):
            s = _rotated(o.Shape, a)
            b = snapping.tight_box(s)
            w = max(1, int(math.ceil(b.XLength / cell - 1e-9)))
            h = max(1, int(math.ceil(b.YLength / cell - 1e-9)))
            m = rasterise(_polys_of(s, min(0.1, cell / 4.0)), b.XMin, b.YMin, cell, w, h)
            if any(sm.shape == m.shape and (sm == m).all() for sm in seen):
                continue                                         # same footprint as a smaller turn
            seen.append(m)
            opts.append((a, m))
        lookup[o.Name] = o
        parts.append((o.Name, opts))
    gap_cells = int(math.ceil(spacing / cell - 1e-9)) + (1 if spacing > 0 else 0)
    placed, unplaced = pack_raster(parts, W, H, gap_cells)
    out = {lookup[k]: (a, stock_box.XMin + margin + ix * cell, stock_box.YMin + margin + iy * cell)
           for k, (a, ix, iy) in placed.items()}
    return out, [lookup[k] for k in unplaced]


def min_gap(objs):
    """Smallest true distance between any two parts' shapes (mm); inf for fewer than two."""
    best = math.inf
    for i, a in enumerate(objs):
        for b in objs[i + 1:]:
            try:
                best = min(best, a.Shape.distToShape(b.Shape)[0])
            except Exception:
                pass
    return best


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


