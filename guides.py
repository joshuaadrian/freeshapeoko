"""Guide lines (like Carbide Create's guides): horizontal or vertical construction lines across the stock that
the Select tool and the Draw tools snap to. A guide is a hidden-from-toolpaths Part::Feature (a long line at
Z = 0) marked with GUIDE_PROP, kept in a "Guides" group.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import FreeCAD as App

GUIDE_PROP = "FreeShapeokoGuide"
GROUP_NAME = "Guides"
COLOR = (0.0, 0.67, 0.85)
MARGIN_MM = 50.0


def is_guide(obj):
    try:
        return GUIDE_PROP in obj.PropertiesList
    except Exception:
        return False


def guide_objects(doc):
    return [o for o in doc.Objects if is_guide(o)] if doc is not None else []


def guides(doc):
    """[(axis, value_mm)]; axis "x" is a vertical line at X = value, "y" a horizontal one at Y = value."""
    return [(o.GuideAxis, float(o.GuidePosition)) for o in guide_objects(doc)]


def _extent(doc, job=None):
    bb = None
    try:
        import cam_ops
        job = job or cam_ops.find_job(doc)
        if job is not None and job.Stock is not None:
            bb = job.Stock.Shape.BoundBox
    except Exception:
        bb = None
    if bb is None or not bb.isValid():
        return -MARGIN_MM, -MARGIN_MM, 300.0 + MARGIN_MM, 300.0 + MARGIN_MM
    return bb.XMin - MARGIN_MM, bb.YMin - MARGIN_MM, bb.XMax + MARGIN_MM, bb.YMax + MARGIN_MM


def _group(doc):
    for o in doc.Objects:
        if o.TypeId == "App::DocumentObjectGroup" and getattr(o, "Label", "") == GROUP_NAME and \
                "FreeShapeokoGuides" in o.PropertiesList:
            return o
    g = doc.addObject("App::DocumentObjectGroup", "Guides")
    g.Label = GROUP_NAME
    g.addProperty("App::PropertyBool", "FreeShapeokoGuides", "FreeShapeoko", "Holds the guide lines")
    g.setEditorMode("FreeShapeokoGuides", 2)
    return g


def _line(doc, axis, value, job=None):
    import Part
    x0, y0, x1, y1 = _extent(doc, job)
    if axis == "x":
        return Part.makeLine(App.Vector(value, y0, 0), App.Vector(value, y1, 0))
    return Part.makeLine(App.Vector(x0, value, 0), App.Vector(x1, value, 0))


def add_guide(doc, axis, value_mm, job=None):
    if axis not in ("x", "y"):
        raise ValueError("axis must be 'x' (vertical guide) or 'y' (horizontal guide)")
    o = doc.addObject("Part::Feature", "Guide")
    o.addProperty("App::PropertyString", GUIDE_PROP, "FreeShapeoko", "This is a guide line")
    o.setEditorMode(GUIDE_PROP, 2)
    o.addProperty("App::PropertyString", "GuideAxis", "FreeShapeoko", "x: vertical line, y: horizontal line")
    o.addProperty("App::PropertyFloat", "GuidePosition", "FreeShapeoko", "X or Y of the line, mm")
    setattr(o, GUIDE_PROP, "1")
    o.GuideAxis = axis
    o.GuidePosition = float(value_mm)
    o.Label = "Guide %s = %g" % ("X" if axis == "x" else "Y", value_mm)
    o.Shape = _line(doc, axis, float(value_mm), job)
    _group(doc).addObject(o)
    style(o)
    doc.recompute()
    return o


def move_guide(o, value_mm):
    o.GuidePosition = float(value_mm)
    o.Label = "Guide %s = %g" % ("X" if o.GuideAxis == "x" else "Y", value_mm)
    o.Shape = _line(o.Document, o.GuideAxis, float(value_mm))
    o.Document.recompute()


def remove_guide(o):
    o.Document.removeObject(o.Name)


def clear_guides(doc):
    for o in guide_objects(doc):
        doc.removeObject(o.Name)
    doc.recompute()


def style(o):
    vo = getattr(o, "ViewObject", None)
    if vo is None:
        return
    for prop, val in (("LineColor", COLOR), ("DrawStyle", "Dashed"), ("LineWidth", 1.0), ("Selectable", False)):
        try:
            if prop in vo.PropertiesList:
                setattr(vo, prop, val)
        except Exception:
            pass


def snap_point(doc, x, y, tol):
    """(x, y) moved onto the nearest guide in each direction when within *tol* mm, plus what it snapped to."""
    hit = []
    best_x = best_y = None
    for axis, v in guides(doc):
        if axis == "x" and abs(x - v) <= tol and (best_x is None or abs(x - v) < abs(x - best_x)):
            best_x = v
        if axis == "y" and abs(y - v) <= tol and (best_y is None or abs(y - v) < abs(y - best_y)):
            best_y = v
    if best_x is not None:
        x = best_x
        hit.append("x")
    if best_y is not None:
        y = best_y
        hit.append("y")
    return x, y, hit
