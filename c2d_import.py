"""Import a Carbide Create project (.c2d) into FreeCAD: stock, vectors and (optionally) toolpaths.

Vectors become one Part::Feature each (lines and cubic Beziers, Z = 0, millimetres, origin lower-left of the
stock like Carbide Create). Contour, pocket and V-carve toolpaths become FreeShapeoko operations on the
shapes they used, with the file's tool (matched by Carbide 3D part number), depths, stepdown and feeds.
Not imported: drill / engrave / other toolpath types, text objects (their outlines are not stored
as vectors), and anything the file has only as G-code. Everything skipped is listed in the report.

This module also provides ``open`` and ``insert`` so FreeCAD can use it as an import type.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import os

import FreeCAD as App

import c2d
import cam_ops


def _wire_for(sp):
    import Part
    edges = []
    cur = App.Vector(sp["start"][0], sp["start"][1], 0)
    for seg in sp["segments"]:
        end = App.Vector(seg[-1][0], seg[-1][1], 0)
        if seg[0] == "L":
            if (end - cur).Length > 1e-7:
                edges.append(Part.LineSegment(cur, end).toShape())
        else:
            poles = [cur, App.Vector(seg[1][0], seg[1][1], 0), App.Vector(seg[2][0], seg[2][1], 0), end]
            bz = Part.BezierCurve()
            bz.setPoles(poles)
            edges.append(bz.toShape())
        cur = end
    return Part.Wire(Part.__sortEdges__(edges)) if edges else None


def vector_shape(vec):
    import Part
    wires = [w for w in (_wire_for(sp) for sp in vec["subpaths"]) if w is not None]
    if not wires:
        return None
    return wires[0] if len(wires) == 1 else Part.makeCompound(wires)


def pick_tool(info, kind):
    """(library tool, note) for a toolpath's tool: same part number when it fits the operation, else the
    closest bit of the right kind."""
    want = ("VBit",) if kind == "vcarve" else ("EndMill", "BallEnd")
    for key in (str(info["tool_number"]), info["tool_model"]):
        t = cam_ops.find_tool(key) if key else None
        if t is not None and t.get("type") in want:
            return t, ""
    cands = cam_ops.tools_of_type(*want)
    if not cands:
        return None, "no suitable bit in the tool library"
    if kind == "vcarve":
        best = min(cands, key=lambda t: abs(float(t["geometry"].get("angle") or 0) - info["tool_angle"]))
    else:
        best = min(cands, key=lambda t: (t.get("type") != "EndMill",
                                         abs(t["geometry"]["diameter"] - info["tool_diameter"])))
    return best, "tool #{} is not in the library, used {}".format(info["tool_number"], best.get("name"))


def _stock_dims(data, vectors):
    d = c2d.document_info(data)
    w, h, t = d["width"], d["height"], d["thickness"]
    if w <= 0 or h <= 0:
        xs = [v["bounds"][2] for v in vectors] or [100.0]
        ys = [v["bounds"][3] for v in vectors] or [100.0]
        w, h = max(xs) + 10.0, max(ys) + 10.0
    return {"length": w, "width": h, "height": t if t > 0 else 19.05}


def _make_job(doc, dims):
    """Job with the file's stock. In the GUI this is the same job New Project makes (machine profile, post
    processor, feeds); headless there is no command layer, so a plain Job is built."""
    if App.GuiUp:
        from commands.new_project import NewProjectCommand
        return NewProjectCommand()._create_job_with_stock(doc, dims)
    import Part  # noqa: F401
    from Path.Main import Job as PathJob
    from Path.Main import Stock as PathStock
    import feeds_speeds
    import job_setup
    ph = doc.addObject("Part::Box", "StockPlaceholder")
    ph.Length, ph.Width, ph.Height = dims["length"], dims["width"], dims["height"]
    ph.Placement.Base = App.Vector(0, 0, -dims["height"])
    doc.recompute()
    with job_setup.creating_job((dims["length"], dims["width"], dims["height"])):
        job = PathJob.Create("Job", [ph])
    doc.removeObject(job.Stock.Name)
    job.Stock = PathStock.CreateBox(job, App.Vector(dims["length"], dims["width"], dims["height"]),
                                    App.Placement(App.Vector(0, 0, -dims["height"]), App.Rotation()))
    for tc in list(job.Tools.Group):
        job.Tools.Group = [t for t in job.Tools.Group if t != tc]
        doc.removeObject(tc.Name)
    feeds_speeds.set_job_choice(job, feeds_speeds.default_material(), feeds_speeds.default_router())
    doc.recompute()
    return job


def import_c2d(path, doc=None, job=None, make_toolpaths=True, new_job=None):
    """Import *path*. With no *job* the document's job is used; with none there, a job with the file's stock
    is created (in a new document when *doc* is None). Returns a report dict:
    {"doc", "job", "vectors": [features], "ops": [ops], "warnings": [str], "info": document info}."""
    data = c2d.load(path)
    vecs = c2d.vectors(data)
    warnings = []
    if doc is None and job is not None:
        doc = job.Document
    if doc is None:
        doc = App.newDocument(os.path.splitext(os.path.basename(path))[0] or "CarbideCreate")
    if job is None and not new_job:
        job = cam_ops.find_job(doc)
    if job is None:
        job = _make_job(doc, _stock_dims(data, vecs))
    import Part  # noqa: F401
    group = doc.addObject("App::DocumentObjectGroup", "CarbideCreateVectors")
    group.Label = "Carbide Create: " + os.path.basename(path)
    features, by_id = [], {}
    for i, v in enumerate(vecs):
        shape = vector_shape(v)
        if shape is None:
            continue
        f = doc.addObject("Part::Feature", "C2DVector")
        f.Label = "C2D {} {}".format(i + 1, v["layer"] or "").strip()
        f.Shape = shape
        group.addObject(f)
        features.append(f)
        by_id[v["id"]] = (f, v)
    doc.recompute()
    ops = []
    if make_toolpaths:
        for tp in c2d.toolpaths(data):
            ops.extend(_make_ops(job, tp, by_id, warnings))
    if data.get("TEXT_OBJECTS"):
        warnings.append("{} text object(s) were not imported (convert them to curves in Carbide Create "
                        "first, or use Add Text)".format(len(data["TEXT_OBJECTS"])))
    return {"doc": doc, "job": job, "vectors": features, "ops": ops, "warnings": warnings,
            "info": c2d.document_info(data), "summary": c2d.summary(data), "format": data["format"]}


def _make_ops(job, tp, by_id, warnings):
    info = c2d.toolpath_info(tp)
    name = info["name"] or "Toolpath"
    kind = info["kind"]
    if not info["enabled"]:
        warnings.append("{}: disabled in Carbide Create, skipped".format(name))
        return []
    if kind not in ("contour", "pocket", "vcarve"):
        warnings.append("{}: {} toolpaths are not imported (vectors are)".format(name, kind))
        return []
    hits = [by_id[u] for u in info["element_ids"] if u in by_id]
    if not hits:
        warnings.append("{}: its shapes were not found in the file".format(name))
        return []
    closed = [f for f, v in hits if v["closed"]]
    opens = [f for f, v in hits if not v["closed"]]
    # On-the-line contours can follow an open path; Inside/Outside and other kinds need a closed shape
    use_open = bool(opens) and kind == "contour" and info["side"] == "On"
    skipped = opens if not use_open else []
    if skipped:
        warnings.append("{}: {} open shape(s) skipped".format(name, len(skipped)))
    sources = closed + (opens if use_open else [])
    if not sources:
        return []
    tool, note = pick_tool(info, kind)
    if tool is None:
        warnings.append("{}: {}".format(name, note))
        return []
    if note:
        warnings.append("{}: {}".format(name, note))
    depth = info["end_depth"]
    if depth <= 0:
        warnings.append("{}: zero depth, skipped".format(name))
        return []
    feeds = {"feed": info["feed"] or None, "plunge": info["plunge"] or None}
    try:
        if kind == "contour":
            op, _ = cam_ops.create_profile(job, sources, tool, depth, side=info["side"],
                                           stepdown_mm=info["stepdown"] or None, name=_safe(name),
                                           feed=feeds["feed"], plunge=feeds["plunge"],
                                           start_depth_mm=info["start_depth"])
            if info["tabs"] and kind == "contour":
                return [_add_tabs(job, op, info, closed or sources, by_id, name, warnings)]
            return [op]
        if kind == "pocket":
            pct = 100.0 * info["stepover"] / tool["geometry"]["diameter"] if info["stepover"] else None
            op, _ = cam_ops.create_pocket(job, closed, tool, depth, stepdown_mm=info["stepdown"] or None,
                                          stepover_pct=min(pct, 100.0) if pct else None, name=_safe(name),
                                          feed=feeds["feed"], plunge=feeds["plunge"])
            return [op]
        import vcarve
        settings = {"vbit": tool["part_number"], "use_max_depth": True, "max_depth": depth,
                    "start_depth": info["start_depth"], "feed": feeds["feed"], "plunge": feeds["plunge"]}
        ops, binfo = vcarve.build(job, closed, settings, name=_safe(name))
        warnings.extend("{}: {}".format(name, w) for w in binfo.get("warnings", []))
        return list(ops)
    except Exception as e:
        warnings.append("{}: could not create the operation ({})".format(name, e))
        return []


def _add_tabs(job, op, info, closed, by_id, name, warnings):
    """Holding tabs from the file (tab_u along each shape, tab_width / tab_height) as a Tag dressup on *op*."""
    pts = []
    for uuid, el in info["elements"].items():
        hit = by_id.get(uuid)
        if hit is None or hit[0] not in closed:
            continue
        pts.extend(c2d.tab_points(hit[1], el))
    if not pts:
        return op
    width, height = info["tab_width"] or 6.0, info["tab_height"] or 3.0
    try:
        dressup, rep = cam_ops.add_tabs(job, op, pts, width, height)
    except Exception as e:
        warnings.append("{}: tabs could not be added ({}); add them with Path > Dressup > Tag".format(name, e))
        return op
    if rep["unplaced"]:
        warnings.append("{}: {} of {} tab(s) did not land on the toolpath and are disabled".format(
            name, len(rep["unplaced"]), rep["requested"]))
    return dressup


def _safe(name):
    return "".join(ch if ch.isalnum() or ch in "_-" else "_" for ch in name)[:40] or "Toolpath"


# FreeCAD import-type interface -----------------------------------------------------------

def open(filename):
    return import_c2d(filename)["doc"]


def insert(filename, docname):
    import_c2d(filename, doc=App.getDocument(docname))
