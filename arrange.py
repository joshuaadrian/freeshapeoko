"""Align / distribute / centre-in-stock for drawn shapes (headless; tested in tests/test_select_snap.py).

Every function works out a (dx, dy) per shape; apply_moves moves them as one undoable step through
select_move.move_objects, so the toolpaths made from the shapes move with them.

* align_moves(objs, mode, ref_box=None) - mode left / right / top / bottom / hcenter / vcenter. Two or more
  shapes line up on the selection's box; a single shape lines up on `ref_box` (the stock) instead.
* distribute_moves(objs, axis) - 'x' or 'y': three or more shapes get equal gaps between them; the outer two stay.
* center_in_stock_moves(objs, stock_box) - the selection as a group goes to the middle of the stock.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import FreeCAD as App

import select_move
from snapping import tight_box

ALIGN_MODES = ("left", "right", "top", "bottom", "hcenter", "vcenter")
EPS = 1e-9


def _box(objs):
    bb = None
    for o in objs:
        b = tight_box(o.Shape)
        if bb is None:
            bb = App.BoundBox(b)
        else:
            bb.add(b)
    return bb


def align_moves(objs, mode, ref_box=None):
    if mode not in ALIGN_MODES:
        raise ValueError("unknown align mode: %s" % mode)
    objs = select_move.movers(objs)
    if not objs:
        return []
    if len(objs) >= 2 or ref_box is None:
        ref = _box(objs)
    else:
        ref = ref_box
    out = []
    for o in objs:
        b = tight_box(o.Shape)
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
        else:
            dy = ref.Center.y - b.Center.y
        out.append((o, dx, dy))
    return out


def distribute_moves(objs, axis):
    """Equal gaps along 'x' or 'y' between three or more shapes (sorted by their centres)."""
    if axis not in ("x", "y"):
        raise ValueError("axis must be 'x' or 'y'")
    objs = select_move.movers(objs)
    if len(objs) < 3:
        return []
    lo = (lambda b: b.XMin) if axis == "x" else (lambda b: b.YMin)
    hi = (lambda b: b.XMax) if axis == "x" else (lambda b: b.YMax)
    mid = (lambda b: b.Center.x) if axis == "x" else (lambda b: b.Center.y)
    boxes_of = {o.Name: tight_box(o.Shape) for o in objs}
    items = sorted(objs, key=lambda o: mid(boxes_of[o.Name]))
    boxes = [boxes_of[o.Name] for o in items]
    span = hi(boxes[-1]) - lo(boxes[0])
    sizes = sum(hi(b) - lo(b) for b in boxes)
    gap = (span - sizes) / (len(items) - 1)
    out = []
    pos = lo(boxes[0])
    for o, b in zip(items, boxes):
        d = pos - lo(b)
        out.append((o, d, 0.0) if axis == "x" else (o, 0.0, d))
        pos += (hi(b) - lo(b)) + gap
    return out


def center_in_stock_moves(objs, stock_box):
    objs = select_move.movers(objs)
    if not objs:
        return []
    bb = _box(objs)
    dx = stock_box.Center.x - bb.Center.x
    dy = stock_box.Center.y - bb.Center.y
    return [(o, dx, dy) for o in objs]


def apply_moves(doc, moves, name="Align"):
    """Move every shape by its own delta, one transaction, one recompute. Returns the shapes moved."""
    moves = [(o, dx, dy) for o, dx, dy in moves if abs(dx) > EPS or abs(dy) > EPS]
    if not moves:
        return []
    doc.openTransaction(name)
    try:
        moved = []
        for o, dx, dy in moves:
            moved.extend(select_move.move_objects([o], dx, dy, recompute=False))
        doc.recompute()
        doc.commitTransaction()
    except Exception:
        doc.abortTransaction()
        raise
    return moved
