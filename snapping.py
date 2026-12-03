"""Snapping for the Select tool (no Qt / Coin; tested headless in tests/test_select_snap.py).

* settings / set_* - the grid and object snap switches and the grid size (FreeCAD preferences)
* snap_points(obj) - endpoints, midpoints and centres of a drawn shape (plus its bounding-box corners / centre)
* stock_points(job) - corners, edge midpoints and the centre of the stock top
* Snapper - built when a drag starts: the moving shapes' points against every other shape's points.
  snap(dx, dy, tol) -> (dx, dy, kind, (x, y) | None): an object snap (within `tol` mm of a target) wins,
  else the selection's lower-left corner lands on the grid, else the raw delta.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import math

import FreeCAD as App

PARAM_PATH = "User parameter:BaseApp/Preferences/Mod/FreeShapeoko"
DEFAULT_GRID_MM = 5.0
MAX_EDGES = 600            # big text / traced artwork: endpoints of the first edges are plenty
MAX_POINTS = 4000


def _params():
    return App.ParamGet(PARAM_PATH)


def settings():
    """{'grid': bool, 'grid_mm': float, 'objects': bool} from the preferences (grid off, objects on)."""
    try:
        g = _params()
        size = g.GetFloat("SnapGridSize", DEFAULT_GRID_MM)
        return {"grid": g.GetBool("SnapGrid", False), "grid_mm": size if size > 0 else DEFAULT_GRID_MM,
                "objects": g.GetBool("SnapObjects", True)}
    except Exception:
        return {"grid": False, "grid_mm": DEFAULT_GRID_MM, "objects": True}


def set_grid(on):
    _params().SetBool("SnapGrid", bool(on))


def set_objects(on):
    _params().SetBool("SnapObjects", bool(on))


def set_grid_size(mm):
    if mm <= 0:
        raise ValueError("grid size must be positive")
    _params().SetFloat("SnapGridSize", float(mm))


# ---------------------------------------------------------------------------------------------
# Snap points
# ---------------------------------------------------------------------------------------------

def tight_box(shape):
    """The exact XY box of a shape. Shape.BoundBox can be padded by the display tessellation (a circle
    drawn in the 3D view reports 65.03 for 65), which would put centres and edges off by hundredths."""
    try:
        return shape.optimalBoundingBox(False, False)
    except Exception:
        return shape.BoundBox


def _add(out, seen, kind, x, y):
    key = (kind, round(x, 4), round(y, 4))
    if key not in seen:
        seen.add(key)
        out.append((kind, x, y))


def snap_points(obj, max_edges=MAX_EDGES):
    """[(kind, x, y)] with kind 'end', 'mid' or 'center' for one shape."""
    out, seen = [], set()
    shape = obj.Shape
    for e in shape.Edges[:max_edges]:
        try:
            for v in e.Vertexes:
                _add(out, seen, "end", v.Point.x, v.Point.y)
            p = e.valueAt(0.5 * (e.FirstParameter + e.LastParameter))
            if not (e.isClosed() and len(e.Vertexes) <= 1):
                _add(out, seen, "mid", p.x, p.y)
            c = getattr(e.Curve, "Center", None)
            if c is not None and type(e.Curve).__name__ in ("Circle", "Ellipse", "ArcOfCircle", "ArcOfEllipse"):
                _add(out, seen, "center", c.x, c.y)
        except Exception:
            continue
    bb = tight_box(shape)
    _add(out, seen, "center", bb.Center.x, bb.Center.y)
    return out


def box_points(bb):
    """Corners, edge midpoints and centre of an XY box."""
    x0, y0, x1, y1 = bb.XMin, bb.YMin, bb.XMax, bb.YMax
    cx, cy = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
    return ([("end", x, y) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
            + [("mid", x, y) for x, y in ((cx, y0), (x1, cy), (cx, y1), (x0, cy))]
            + [("center", cx, cy)])


def stock_points(job):
    try:
        return box_points(tight_box(job.Stock.Shape))
    except Exception:
        return []


def selection_box(objs):
    bb = None
    for o in objs:
        b = tight_box(o.Shape)
        if bb is None:
            bb = App.BoundBox(b)
        else:
            bb.add(b)
    return bb


# ---------------------------------------------------------------------------------------------
# Snapper
# ---------------------------------------------------------------------------------------------

KIND_TEXT = {"end": "endpoint", "mid": "midpoint", "center": "centre", "grid": "grid"}


class Snapper:
    def __init__(self, moving, others, job=None, grid=False, grid_mm=DEFAULT_GRID_MM, objects=True, guides=None):
        self.guides = list(guides or [])          # [(axis, value)] guide lines (guides.py)
        self.grid = bool(grid)
        self.grid_mm = float(grid_mm) if grid_mm and grid_mm > 0 else DEFAULT_GRID_MM
        self.objects = bool(objects)
        self.box = selection_box(moving) if moving else None
        self.moving = []
        self.targets = []
        if self.objects and moving:
            pts = box_points(self.box)
            for o in moving:
                try:
                    pts.extend(snap_points(o))
                except Exception:
                    pass
            self.moving = pts[:MAX_POINTS]
            for o in others:
                try:
                    self.targets.extend(snap_points(o))
                except Exception:
                    pass
            if job is not None:
                self.targets.extend(stock_points(job))
            self.targets = self.targets[:MAX_POINTS * 4]
        self._cell = None
        self._buckets = None

    def _index(self, cell):
        if self._buckets is not None and self._cell == cell:
            return
        self._cell = cell
        self._buckets = {}
        for t in self.targets:
            k = (int(math.floor(t[1] / cell)), int(math.floor(t[2] / cell)))
            self._buckets.setdefault(k, []).append(t)

    def object_snap(self, dx, dy, tol):
        """(distance, ndx, ndy, kind, (x, y)) of the closest moving-point / target pair within tol, or None."""
        if not self.moving or not self.targets or tol <= 0:
            return None
        cell = max(tol, 0.05)
        cell = 2.0 ** math.ceil(math.log(cell, 2))         # few distinct cell sizes while zooming
        self._index(cell)
        best = None
        for _k, mx, my in self.moving:
            x, y = mx + dx, my + dy
            ix, iy = int(math.floor(x / cell)), int(math.floor(y / cell))
            for gx in (ix - 1, ix, ix + 1):
                for gy in (iy - 1, iy, iy + 1):
                    for kind, tx, ty in self._buckets.get((gx, gy), ()):
                        d = math.hypot(tx - x, ty - y)
                        if d <= tol and (best is None or d < best[0] - 1e-9):
                            best = (d, dx + tx - x, dy + ty - y, kind, (tx, ty))
        return best

    def grid_snap(self, dx, dy):
        if self.box is None:
            return dx, dy, None
        s = self.grid_mm
        x = round((self.box.XMin + dx) / s) * s
        y = round((self.box.YMin + dy) / s) * s
        return x - self.box.XMin, y - self.box.YMin, (x, y)

    def guide_snap(self, dx, dy, tol):
        """The selection's box edges or centre lines onto guide lines, each direction on its own:
        (ndx, ndy, (x, y)) or None."""
        if not self.guides or self.box is None or tol <= 0:
            return None
        b = self.box
        xs = (b.XMin, (b.XMin + b.XMax) / 2.0, b.XMax)
        ys = (b.YMin, (b.YMin + b.YMax) / 2.0, b.YMax)
        bx = by = None
        for axis, v in self.guides:
            for x in (xs if axis == "x" else ys):
                d = v - (x + (dx if axis == "x" else dy))
                if abs(d) <= tol:
                    if axis == "x" and (bx is None or abs(d) < abs(bx[0])):
                        bx = (d, v)
                    if axis == "y" and (by is None or abs(d) < abs(by[0])):
                        by = (d, v)
        if bx is None and by is None:
            return None
        ndx = dx + bx[0] if bx else dx
        ndy = dy + by[0] if by else dy
        return ndx, ndy, (bx[1] if bx else None, by[1] if by else None)

    def snap(self, dx, dy, tol):
        if self.objects:
            hit = self.object_snap(dx, dy, tol)
            if hit is not None:
                return hit[1], hit[2], hit[3], hit[4]
        g = self.guide_snap(dx, dy, tol)
        if g is not None:
            return g[0], g[1], "guide", g[2]
        if self.grid:
            ndx, ndy, at = self.grid_snap(dx, dy)
            return ndx, ndy, "grid", at
        return dx, dy, None, None


def marker(pt, size):
    """A small diamond around a snapped point, as a polyline for the preview."""
    if pt is None:
        return []
    x, y = pt
    s = size
    return [[(x - s, y), (x, y + s), (x + s, y), (x, y - s), (x - s, y)]]
