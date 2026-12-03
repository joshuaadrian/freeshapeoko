"""V-carve inlays (GUI-free, tested headless in tests/test_inlay.py).

One design -> two sets of V-carve toolpaths, Carbide Create Pro / VCarve style:

* female (pocket): the design V-carved with a flat bottom at the *flat depth* (end mill clears wide areas);
* male (plug): the design mirrored left-right, and the area *around* it V-carved with the same V-bit,
  starting at the *start depth* below the top and going down to the *male depth*.

Fit: with the same bit, the plug's wall at male depth d is offset (d - start) * tan(a) outward from the
outline and the pocket wall at depth e is offset e * tan(a) inward, so glued in, the plug's top sits at
`start` below the surface: the glue gap under it is flat_depth - start. So start = flat_depth - glue_gap,
and the plug stands proud of the surface by male_depth - start (planed off after gluing).

The male shape (a hidden-free, visible Part::Feature "InlayMale") is placed beside the design on the same
stock (default) or on the design itself for cutting on a separate board.

Units: mm, depths positive below the stock top.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import math

import FreeCAD as App

import cam_ops
import vcarve

DEFAULTS = {
    "vbit": "301",
    "flat_tool": "102",
    "flat_depth": 5.0,          # female pocket depth (flat bottom)
    "glue_gap": 0.5,            # gap left under the plug for glue
    "start_depth": None,        # male start depth; None = flat_depth - glue_gap
    "male_depth": None,         # how deep the male is cut; None = flat_depth
    "placement": "beside",      # beside | same
    "spacing": 10.0,            # gap between the design and the male region when beside
}


def merged(settings=None):
    s = dict(DEFAULTS)
    s.update({k: v for k, v in (settings or {}).items() if k in DEFAULTS})
    return s


def depths(settings):
    """(flat_depth, start_depth, glue_gap, male_depth, proud) with the derived values filled in.
    Raises ValueError for impossible combinations."""
    s = merged(settings)
    flat = float(s["flat_depth"])
    if flat <= 0:
        raise ValueError("The flat (pocket) depth must be more than zero")
    if s["start_depth"] is not None:
        start = float(s["start_depth"])
        gap = flat - start
    else:
        gap = float(s["glue_gap"])
        start = flat - gap
    if gap < 0:
        raise ValueError("The male start depth is deeper than the pocket: the plug would not seat")
    if start <= 0:
        raise ValueError("The glue gap must be smaller than the flat depth (the male start depth would be "
                         "at or above the top)")
    male = float(s["male_depth"]) if s["male_depth"] is not None else flat
    if male <= start:
        raise ValueError("The male depth must be deeper than the male start depth")
    return flat, start, gap, male, male - start


def mirrored_faces(faces, axis_x):
    """Faces mirrored left-right across the vertical line x = axis_x."""
    out = []
    for f in faces:
        m = f.mirror(App.Vector(axis_x, 0, 0), App.Vector(1, 0, 0))
        out.append(cam_ops.safe_face(m) if hasattr(cam_ops, "safe_face") else m)
    return out


def _box(shapes):
    bb = None
    for s in shapes:
        b = s.BoundBox
        if bb is None:
            bb = App.BoundBox(b)
        else:
            bb.add(b)
    return bb


def male_margin(vbit, flat_tool, start, male):
    """How far the male region reaches beyond the design: the widest V wall plus room for the end mill."""
    tan_a, _tip, _reach = vcarve.bit_geometry(vbit)
    wall = (male - start) * tan_a
    dia = float((flat_tool or {}).get("geometry", {}).get("diameter", 3.175))
    return wall + max(2.0 * dia, 3.0)


def plan(sources, vbit, flat_tool, settings):
    """Geometry only: {'faces', 'male_faces', 'region', 'offset': (dx, dy), 'margin', depths...}."""
    import Part
    s = merged(settings)
    flat, start, gap, male, proud = depths(s)
    _tan, _tip, reach = vcarve.bit_geometry(vbit)
    if flat > reach + 1e-6:
        raise ValueError("The flat depth ({:.2f} mm) is deeper than this V-bit can cut ({:.2f} mm); use a larger "
                         "V-bit or a shallower inlay".format(flat, reach))
    if male - start > reach + 1e-6:
        raise ValueError("The male is cut {:.2f} mm below its start depth, deeper than this V-bit can cut "
                         "({:.2f} mm)".format(male - start, reach))
    faces, _open, _skipped = vcarve.split_sources(sources)
    if not faces:
        raise RuntimeError("Select closed shapes (sketch, text, SVG, faces) for the inlay")
    bb = _box(faces)
    mfaces = mirrored_faces(faces, bb.Center.x)
    margin = male_margin(vbit, flat_tool, start, male)
    dx = 0.0
    if s["placement"] == "beside":
        dx = bb.XLength + 2.0 * margin + float(s["spacing"])
    for f in mfaces:
        f.translate(App.Vector(dx, 0, 0))
    mbb = _box(mfaces)
    outer = Part.Face(Part.makePolygon([
        App.Vector(mbb.XMin - margin, mbb.YMin - margin, 0), App.Vector(mbb.XMax + margin, mbb.YMin - margin, 0),
        App.Vector(mbb.XMax + margin, mbb.YMax + margin, 0), App.Vector(mbb.XMin - margin, mbb.YMax + margin, 0),
        App.Vector(mbb.XMin - margin, mbb.YMin - margin, 0)]))
    region = outer.cut(Part.makeCompound(mfaces) if len(mfaces) > 1 else mfaces[0])
    rfaces = [f for f in region.Faces if f.Area > 1e-6]
    return {"faces": faces, "male_faces": mfaces, "region": rfaces, "offset": (dx, 0.0), "margin": margin,
            "flat_depth": flat, "start_depth": start, "glue_gap": gap, "male_depth": male, "proud": proud,
            "male_box": (mbb.XMin - margin, mbb.YMin - margin, mbb.XMax + margin, mbb.YMax + margin)}


def fits_stock(job, info):
    try:
        sb = job.Stock.Shape.BoundBox
    except Exception:
        return True
    x0, y0, x1, y1 = info["male_box"]
    return x0 >= sb.XMin - 1e-6 and x1 <= sb.XMax + 1e-6 and y0 >= sb.YMin - 1e-6 and y1 <= sb.YMax + 1e-6


def build(job, sources, settings, vbit=None, flat_tool=None, name="Inlay"):
    """Create the female and male toolpaths. Returns (female_ops, male_ops, male_objects, info)."""
    import Part
    s = merged(settings)
    vbit = vbit or cam_ops.find_tool(s["vbit"])
    if vbit is None or vbit.get("type") != "VBit":
        raise RuntimeError("Choose a V-bit")
    flat_tool = flat_tool or cam_ops.find_tool(s["flat_tool"])
    info = plan(sources, vbit, flat_tool, s)
    doc = job.Document
    common = {"vbit": vbit.get("part_number", s["vbit"]), "flat_tool": (flat_tool or {}).get("part_number",
              s["flat_tool"]), "clear_flats": True, "use_max_depth": True}
    female, _finfo = vcarve.build(job, sources, dict(common, start_depth=0.0, max_depth=info["flat_depth"]),
                                  name=name + "Female", vbit=vbit, flat_tool=flat_tool)
    shape = doc.addObject("Part::Feature", name + "Male")
    shape.Shape = Part.makeCompound(info["male_faces"]) if len(info["male_faces"]) > 1 else info["male_faces"][0]
    region = doc.addObject("Part::Feature", name + "MaleRegion")
    region.Shape = Part.makeCompound(info["region"]) if len(info["region"]) > 1 else info["region"][0]
    if getattr(region, "ViewObject", None) is not None:
        region.ViewObject.Visibility = False
    doc.recompute()
    male, _minfo = vcarve.build(job, [region], dict(common, start_depth=info["start_depth"],
                                                    max_depth=info["male_depth"] - info["start_depth"]),
                                name=name + "Male_", vbit=vbit, flat_tool=flat_tool)
    for op in female:
        op.Comment = "Inlay female (pocket) - flat depth {:.2f} mm".format(info["flat_depth"])
    for op in male:
        op.Comment = ("Inlay male (plug, mirrored) - start {:.2f} mm, depth {:.2f} mm, glue gap {:.2f} mm"
                      .format(info["start_depth"], info["male_depth"], info["glue_gap"]))
    info["fits_stock"] = fits_stock(job, info)
    return female, male, [shape, region], info


def op_depth_range(op):
    """(highest, lowest) Z of the cutting moves of an op (feed moves below the stock top)."""
    import simulation
    moves, _ = simulation.moves_from_commands(op.Path.Commands, (0.0, 0.0, 100.0))
    zs = [z for m in moves if not m.rapid and m.p0[2] < -1e-6 and m.p1[2] < -1e-6 for z in (m.p0[2], m.p1[2])]
    return (max(zs), min(zs)) if zs else (None, None)


def wall_offset(depth_below_start, vbit):
    tan_a, tip_r, _ = vcarve.bit_geometry(vbit)
    return max(0.0, depth_below_start) * tan_a + tip_r


__all__ = ["DEFAULTS", "depths", "plan", "build", "fits_stock", "mirrored_faces", "male_margin", "math"]
