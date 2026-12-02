"""Draw tool input logic without Qt or Coin: ray / plane maths, the mouse gesture state machine and
gesture -> shape parameters. Tested headless (tests/test_drawing.py).

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import math

import FreeCAD as App

import drawing


def ray_plane(origin, direction, z=0.0):
    """Intersection of a ray (App.Vector origin + t * direction) with the plane Z = z, or None."""
    if abs(direction.z) < 1e-12:
        return None
    t = (z - origin.z) / direction.z
    return App.Vector(origin.x + direction.x * t, origin.y + direction.y * t, z)


def _snap(v, step=0.01):
    return round(v / step) * step


# ---------------------------------------------------------------------------------------------
# Mouse gesture state machine (no Coin / Qt: unit-tested)
# ---------------------------------------------------------------------------------------------

class Gesture:
    """Turns press / move / release events (points on the stock plane + pixel positions) into shapes.

    mode 'drag2': press-drag-release, or click then click (rect, circle, ellipse, polygon, star).
    mode 'multi': a click per vertex; double-click, Enter or a click on the first point (closes) finishes.
    mode 'arc3':  start, end, then a point on the arc.
    on_update(points, cursor, final)  -> live preview / fields
    on_finish(points, closed)         -> create the shape
    """

    DRAG_PX = 4

    def __init__(self, mode, on_update, on_finish, close_tol=1.0):
        self.mode = mode
        self.on_update = on_update
        self.on_finish = on_finish
        self.close_tol = close_tol
        self.reset()

    def reset(self):
        self.points = []
        self.pressed = False
        self.press_xy = None
        self.moved = False
        self.waiting = False

    # -- helpers --
    def _dist_px(self, a, b):
        return math.hypot(a[0] - b[0], a[1] - b[1])

    def press(self, pt, xy):
        if self.mode == "drag2":
            if self.waiting:
                self._finish_drag(pt)
                return
            self.points = [pt]
            self.pressed = True
            self.press_xy = xy
            self.moved = False
            self.on_update(self.points, pt, False)
        elif self.mode == "multi":
            if len(self.points) >= 3 and (pt - self.points[0]).Length <= self.close_tol:
                self.finish(closed=True)
                return
            self.points.append(pt)
            self.on_update(self.points, pt, False)
        elif self.mode == "arc3":
            self.points.append(pt)
            if len(self.points) == 3:
                pts = list(self.points)
                self.points = []
                self.on_finish(pts, False)
            else:
                self.on_update(self.points, pt, False)

    def move(self, pt, xy):
        if self.mode == "drag2":
            if self.pressed and not self.moved and self._dist_px(xy, self.press_xy) > self.DRAG_PX:
                self.moved = True
            if self.points and (self.pressed or self.waiting):
                self.on_update(self.points, pt, False)
        elif self.points:
            self.on_update(self.points, pt, False)

    def release(self, pt, xy):
        if self.mode != "drag2" or not self.pressed:
            return
        self.pressed = False
        if self.moved:
            self._finish_drag(pt)
        else:
            self.waiting = True          # a click: wait for the second click

    def _finish_drag(self, pt):
        pts = [self.points[0], pt]
        self.reset()
        self.on_finish(pts, False)

    def finish(self, closed=False):
        if self.mode == "multi" and len(self.points) >= 2:
            pts = list(self.points)
            self.reset()
            self.on_finish(pts, closed)

    def undo_point(self):
        if self.points and self.mode != "drag2":
            self.points.pop()
            if self.points:
                self.on_update(self.points, self.points[-1], False)

    def cancel(self):
        had = bool(self.points)
        self.reset()
        return had


def params_from_gesture(kind, base, pts, cursor=None):
    """Update shape parameters (mm) from gesture points; `base` supplies the typed values we keep."""
    p = dict(base)
    if kind == "polyline":
        allp = [(_snap(q.x), _snap(q.y)) for q in pts]
        if cursor is not None:
            allp.append((_snap(cursor.x), _snap(cursor.y)))
        p["points"] = allp
        return p
    if kind == "arc":
        q = [(_snap(a.x), _snap(a.y)) for a in pts]
        if cursor is not None and len(q) < 3:
            q.append((_snap(cursor.x), _snap(cursor.y)))
        if len(q) < 3:
            raise ValueError("an arc needs three points")
        # clicks are: start, end, then a point ON the arc -> the helper wants start, middle, end
        cx, cy, r, a0, a1 = drawing.arc_from_three_points(q[0], q[2], q[1])
        p.update(cx=cx, cy=cy, r=r, a0=a0, a1=a1)
        return p
    p0 = pts[0]
    p1 = cursor if cursor is not None else (pts[1] if len(pts) > 1 else pts[0])
    x0, y0, x1, y1 = _snap(p0.x), _snap(p0.y), _snap(p1.x), _snap(p1.y)
    dx, dy = x1 - x0, y1 - y0
    if kind == "rect":
        w, h = abs(dx), abs(dy)
        if w > 1e-3 and h > 1e-3:
            bx, by = min(x0, x1), min(y0, y1)
            ax, ay = drawing.anchor_point_of_box(p.get("anchor", "c"), bx, by, w, h)
            p.update(x=ax, y=ay, w=w, h=h)
    elif kind == "circle":
        p.update(cx=x0, cy=y0, r=max(math.hypot(dx, dy), 1e-3))
    elif kind == "ellipse":
        p.update(cx=x0, cy=y0, rx=max(abs(dx), 1e-3), ry=max(abs(dy), 1e-3))
    elif kind in ("polygon", "star"):
        r = math.hypot(dx, dy)
        p.update(cx=x0, cy=y0, r=max(r, 1e-3))
        if r > 1e-3:
            p["rotation"] = round(math.degrees(math.atan2(dy, dx)), 1)
    return p


