"""Two-sided jobs (GUI-free, tested headless in tests/test_two_sided.py).

Machine one face, flip the board, machine the other - Carbide Create Pro style:

* flip axis: 'x' = turn the board over top-to-bottom (rotate about a line along X through the stock centre:
  Y is mirrored), 'y' = turn it over left-to-right (about a line along Y: X is mirrored). flip_xy() maps a
  point on side 1 to where it is after the flip, in the same stock coordinates.
* alignment pins: two holes on the flip line, outside the design, symmetric about the stock centre, so they
  land on themselves after the flip. They are drilled through the stock into the spoilboard; dowels in the
  spoilboard holes register the flipped board. Pin holes are bored with an end mill (plunge pecks when the
  pin is the bit's size, a helix when it is bigger).
* side 2 shapes: the selected shapes mirrored the same way, so a feature drawn where it should be on the
  finished bottom (seen through from the top) is cut in the right place after the flip.
* sides: toolpaths carry a FreeShapeokoSide property (0 = both, 1, 2); set_active_side() turns the other
  side's toolpaths off (inactive toolpaths post and simulate nothing) so each side is posted on its own.

Units: mm; Z zero = stock top.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import math

import FreeCAD as App

import cam_ops

SIDE_PROP = "FreeShapeokoSide"
V = App.Vector


def stock_box(job):
    return job.Stock.Shape.BoundBox


def flip_xy(x, y, axis, box):
    if axis == "x":
        return x, box.YMin + box.YMax - y
    if axis == "y":
        return box.XMin + box.XMax - x, y
    raise ValueError("flip axis must be 'x' or 'y'")


def pin_positions(box, axis, edge_offset_mm):
    """Two pin centres on the flip line, `edge_offset_mm` in from the stock's ends along that line."""
    if edge_offset_mm <= 0:
        raise ValueError("The pin offset from the stock edge must be more than zero")
    if axis == "y":        # flip line x = centre, pins near the bottom and top edges
        cx = 0.5 * (box.XMin + box.XMax)
        if 2 * edge_offset_mm >= box.YLength:
            raise ValueError("The pins do not fit: offset too big for the stock")
        return [(cx, box.YMin + edge_offset_mm), (cx, box.YMax - edge_offset_mm)]
    if axis == "x":        # flip line y = centre, pins near the left and right edges
        cy = 0.5 * (box.YMin + box.YMax)
        if 2 * edge_offset_mm >= box.XLength:
            raise ValueError("The pins do not fit: offset too big for the stock")
        return [(box.XMin + edge_offset_mm, cy), (box.XMax - edge_offset_mm, cy)]
    raise ValueError("flip axis must be 'x' or 'y'")


def pins_clear_of(pins, pin_dia_mm, objs, clearance_mm=1.0):
    """Shapes whose box a pin hole (plus clearance) would cut into."""
    r = 0.5 * pin_dia_mm + clearance_mm
    hit = []
    for o in objs:
        b = o.Shape.BoundBox
        for x, y in pins:
            if b.XMin - r < x < b.XMax + r and b.YMin - r < y < b.YMax + r:
                hit.append(o)
                break
    return hit


def pin_gcode(pins, pin_dia_mm, bit_dia_mm, depth_mm, top_z, safe_z, peck_mm, hfeed, vfeed):
    """Bore each pin hole to `depth_mm` below top_z. Same size as the bit: peck plunges. Bigger: a helix down
    the hole wall (radius = (pin - bit) / 2), then a full circle at the bottom. Returns gcode lines."""
    if bit_dia_mm > pin_dia_mm + 1e-6:
        raise ValueError("The bit is bigger than the pin hole")
    lines = ["G0 Z{:.4f}".format(safe_z)]
    r = 0.5 * (pin_dia_mm - bit_dia_mm)
    bottom = top_z - abs(depth_mm)
    peck = max(0.2, float(peck_mm))
    for x, y in pins:
        if r < 0.05:
            lines.append("G0 X{:.4f} Y{:.4f}".format(x, y))
            lines.append("G0 Z{:.4f}".format(top_z + 1.0))
            z = top_z
            while z > bottom + 1e-9:
                z = max(bottom, z - peck)
                lines.append("G1 Z{:.4f} F{:.4f}".format(z, vfeed))
                lines.append("G0 Z{:.4f}".format(top_z + 1.0))
        else:
            sx = x + r
            lines.append("G0 X{:.4f} Y{:.4f}".format(sx, y))
            lines.append("G0 Z{:.4f}".format(top_z + 1.0))
            lines.append("G1 Z{:.4f} F{:.4f}".format(top_z, vfeed))
            z = top_z
            while z > bottom + 1e-9:
                z = max(bottom, z - peck)
                lines.append("G2 X{:.4f} Y{:.4f} Z{:.4f} I{:.4f} J0 F{:.4f}".format(sx, y, z, -r, hfeed))
            lines.append("G2 X{:.4f} Y{:.4f} Z{:.4f} I{:.4f} J0 F{:.4f}".format(sx, y, bottom, -r, hfeed))
            lines.append("G1 X{:.4f} Y{:.4f} F{:.4f}".format(x, y, hfeed))
            lines.append("G0 Z{:.4f}".format(top_z + 1.0))
        lines.append("G0 Z{:.4f}".format(safe_z))
    return lines


def tag_side(op, side):
    if SIDE_PROP not in op.PropertiesList:
        op.addProperty("App::PropertyInteger", SIDE_PROP, "FreeShapeoko",
                       "Two-sided job: 0 = both sides (pins), 1 = first side, 2 = second side")
    setattr(op, SIDE_PROP, int(side))


def side_of(op):
    return int(getattr(op, SIDE_PROP, 1)) if SIDE_PROP in getattr(op, "PropertiesList", []) else 1


def create_pins(job, axis, pin_dia_mm, edge_offset_mm, spoil_depth_mm, tool, peck_mm=None, name="AlignmentPins"):
    """Custom toolpath boring the two pin holes through the stock and `spoil_depth_mm` into the spoilboard."""
    import Path.Op.Custom as PathCustom
    box = stock_box(job)
    pins = pin_positions(box, axis, edge_offset_mm)
    rec = cam_ops.rec_for(job, tool)
    tc = cam_ops.get_or_create_tc(job, tool, rec)
    depth = box.ZLength + abs(spoil_depth_mm)
    bit = float(tool.get("geometry", {}).get("diameter", 6.35))
    lines = pin_gcode(pins, pin_dia_mm, bit, depth, box.ZMax, box.ZMax + 5.0, peck_mm or rec["depth_per_pass_mm"],
                      tc.HorizFeed.Value, tc.VertFeed.Value)
    op = cam_ops.new_op(PathCustom.Create, name, job, tc)
    op.Source = "Text"
    op.Gcode = lines
    op.Comment = "Alignment pins {:.2f} mm at {} - flip about {}, {:.2f} mm into the spoilboard".format(
        pin_dia_mm, ", ".join("({:.1f}, {:.1f})".format(*p) for p in pins), axis.upper(), abs(spoil_depth_mm))
    tag_side(op, 0)
    cam_ops.finalize(job, op)
    return op, pins


def make_side2_shapes(doc, objs, axis, box, label="Side2"):
    """Mirrored copies (Part::Feature) of the shapes for the second side, in a 'Side 2' folder."""
    import Part  # noqa: F401
    if axis == "x":
        base, normal = V(0, 0.5 * (box.YMin + box.YMax), 0), V(0, 1, 0)
    elif axis == "y":
        base, normal = V(0.5 * (box.XMin + box.XMax), 0, 0), V(1, 0, 0)
    else:
        raise ValueError("flip axis must be 'x' or 'y'")
    group = doc.getObject("Side2Shapes")
    if group is None:
        group = doc.addObject("App::DocumentObjectGroup", "Side2Shapes")
        group.Label = "Side 2"
    out = []
    for o in objs:
        shp = o.Shape.copy().mirror(base, normal)
        f = doc.addObject("Part::Feature", label + "_" + o.Name)
        f.Shape = shp
        f.Label = "{} (side 2)".format(o.Label)
        group.addObject(f)
        out.append(f)
    doc.recompute()
    return out


def set_active_side(job, side):
    """Turn on the toolpaths of `side` (1 or 2) and the both-sides ones, turn off the other side's.
    Returns (on, off) labels."""
    if side not in (1, 2):
        raise ValueError("side must be 1 or 2")
    on, off = [], []
    for op in job.Operations.Group:
        if not hasattr(op, "Active"):
            continue
        s = side_of(op)
        want = s in (0, side)
        if op.Active != want:
            op.Active = want
        (on if want else off).append(op.Label)
    job.Document.recompute()
    return on, off


def active_side(job):
    """1 or 2 from the active side-tagged toolpaths (1 when nothing is tagged)."""
    for op in job.Operations.Group:
        if side_of(op) == 2 and getattr(op, "Active", True):
            return 2
    return 1


def hole_centres(op):
    """XY of the plunges / helix centres in a pin toolpath (for tests and the setup sheet)."""
    import simulation
    moves, _ = simulation.moves_from_commands(op.Path.Commands, (0.0, 0.0, 100.0))
    xs = [(round(m.p1[0], 3), round(m.p1[1], 3)) for m in moves if not m.rapid and m.p1[2] < 0]
    return xs


__all__ = ["flip_xy", "pin_positions", "pin_gcode", "create_pins", "make_side2_shapes", "set_active_side",
           "active_side", "tag_side", "side_of", "pins_clear_of", "math"]
