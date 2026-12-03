"""Create a Shapeoko Path Job with validated stock.

FreeCAD 1.1's Job.Create builds default stock from the models' bounding box
(Path.Main.Stock.CreateFromBase). An empty sketch has an invalid box (lengths
are -inf); a failed or zero-height Part::Box has a null shape. Either one
makes Part.makeBox / Part::Box raise ("length of box too small" or
"creation of box failed"). This module never passes a non-positive size to
those APIs, and uses a real thickness when the model is flat (2D sketches).
"""

# SPDX-License-Identifier: LGPL-2.1-or-later

import math
import os
import traceback

import FreeCAD as App

MIN_STOCK_MM = 0.001
# 3/4" plywood — same default as the New Project imperial preset.
DEFAULT_STOCK_THICKNESS_MM = 19.05

_SKIP_TYPE_PREFIX = ("Path::",)
_SKIP_TYPE_EXACT = (
    "App::Origin",
    "App::Line",
    "App::Plane",
    "App::DocumentObjectGroup",
    "App::Part",
)


class StockSizeError(ValueError):
    """Stock length, width or thickness is missing, not finite, or not positive."""


def _as_float(value):
    if value is None or value == "":
        return None
    if hasattr(value, "Value"):
        value = value.Value
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def quantity_mm(value):
    """Numeric millimetres from a Quantity, property or raw number."""
    if hasattr(value, "Value"):
        return float(value.Value)
    return float(value)


def default_stock_thickness():
    """Last-used stock thickness, or 3/4 in (19.05 mm)."""
    try:
        from machine_profiles import get_profile_manager
        last = get_profile_manager().get_last_stock_dimensions() or {}
        height = _as_float(last.get("height"))
        if height is not None and math.isfinite(height) and height > 0:
            return height
    except Exception:
        pass
    return DEFAULT_STOCK_THICKNESS_MM


def validate_stock_dims(length, width, height, default_height=None):
    """Return (length, width, height) in mm, all >= MIN_STOCK_MM.

    Length and width must be finite and positive (clear error otherwise).
    A missing, zero or negative thickness falls back to default_height or
    default_stock_thickness() — the usual case for a flat 2D model.
    """
    def require_positive(value, name):
        number = _as_float(value)
        if number is None:
            raise StockSizeError(
                "Stock %s is missing or not a number (%r). "
                "Check the size fields and the unit (inch vs mm)." % (name, value)
            )
        if not math.isfinite(number):
            raise StockSizeError(
                "Stock %s is not a valid size (%r). "
                "The model may have an empty or invalid bounding box." % (name, value)
            )
        if number <= 0:
            raise StockSizeError(
                "Stock %s must be greater than zero (got %s mm). "
                "Check the size fields and the unit (inch vs mm)." % (name, number)
            )
        return max(number, MIN_STOCK_MM)

    length_mm = require_positive(length, "length")
    width_mm = require_positive(width, "width")
    fallback = default_height if default_height is not None else default_stock_thickness()
    number = _as_float(height)
    if number is None or not math.isfinite(number) or number <= 0:
        height_mm = max(float(fallback), MIN_STOCK_MM)
    else:
        height_mm = max(number, MIN_STOCK_MM)
    return length_mm, width_mm, height_mm


def bbox_is_usable(bbox):
    """True if a BoundBox has finite coordinates (flat/zero-thickness is OK)."""
    if bbox is None:
        return False
    try:
        if hasattr(bbox, "isValid") and not bbox.isValid():
            return False
        coords = (bbox.XMin, bbox.XMax, bbox.YMin, bbox.YMax, bbox.ZMin, bbox.ZMax,
                  bbox.XLength, bbox.YLength, bbox.ZLength)
        return all(math.isfinite(float(c)) for c in coords)
    except Exception:
        return False


def is_usable_model(obj):
    """True if obj can be a Path Job model without breaking stock creation."""
    if obj is None or not hasattr(obj, "Shape"):
        return False
    typ = getattr(obj, "TypeId", "") or ""
    if typ.startswith(_SKIP_TYPE_PREFIX) or typ in _SKIP_TYPE_EXACT:
        return False
    label = (getattr(obj, "Label", "") or "") + " " + (getattr(obj, "Name", "") or "")
    if "StockPlaceholder" in label:
        return False
    if typ == "Part::FeaturePython" and (obj.Name or "").startswith("Stock"):
        return False
    # A Part::Box with a zero or negative size will not build a solid (the
    # C++ create() error is "creation of box failed"). Never use it as a model.
    if typ == "Part::Box":
        try:
            for prop in ("Length", "Width", "Height"):
                if quantity_mm(getattr(obj, prop, 0)) <= MIN_STOCK_MM:
                    return False
        except Exception:
            return False
    try:
        shape = obj.Shape
        if shape is None or shape.isNull():
            return False
        if hasattr(shape, "isValid") and not shape.isValid():
            return False
        return bbox_is_usable(shape.BoundBox)
    except Exception:
        return False


def selected_objects():
    try:
        import FreeCADGui as Gui
        if getattr(Gui, "Selection", None):
            return list(Gui.Selection.getSelection())
    except Exception:
        pass
    return []


def job_models_from_document(doc, selected=None):
    """Usable selected objects, or every usable shape in the document."""
    if selected is None:
        selected = selected_objects()
    usable_selected = [o for o in selected if o.Document is doc and is_usable_model(o)]
    if usable_selected:
        return usable_selected
    return [o for o in doc.Objects if is_usable_model(o)]


def log_exception(prefix, exc):
    """Write prefix + str(exc) and the traceback to the Report view."""
    App.Console.PrintError("%s: %s\n" % (prefix, exc))
    App.Console.PrintError(traceback.format_exc())


def make_placeholder_box(doc, length, width, height, name="StockPlaceholder"):
    """A hidden Part::Box with top at Z=0. Sizes are validated first."""
    length, width, height = validate_stock_dims(length, width, height)
    placeholder = doc.addObject("Part::Box", name)
    placeholder.Length = length
    placeholder.Width = width
    placeholder.Height = height
    placeholder.Placement.Base = App.Vector(0, 0, -height)
    if hasattr(placeholder, "ViewObject") and placeholder.ViewObject:
        placeholder.ViewObject.Visibility = False
    placeholder.Label = "Stock Placeholder (hidden)"
    doc.recompute()
    return placeholder


def _set_box_stock(job, doc, length, width, height):
    length, width, height = validate_stock_dims(length, width, height)
    if job.Stock:
        try:
            doc.removeObject(job.Stock.Name)
        except Exception:
            job.Stock = None
    try:
        from Path.Main import Stock as PathStock
        extent = App.Vector(length, width, height)
        placement = App.Placement(App.Vector(0, 0, -height), App.Rotation())
        job.Stock = PathStock.CreateBox(job, extent, placement)
    except (ImportError, AttributeError):
        import Path
        job.Stock = Path.Stock.Create(job)
        job.Stock.Length = length
        job.Stock.Width = width
        job.Stock.Height = height
        job.Stock.Placement = App.Placement(App.Vector(0, 0, -height), App.Rotation())
    return job.Stock


def _configure_post(job, profile):
    from units_manager import get_units_manager
    units_arg = get_units_manager().get_post_processor_arg()
    available_posts = []
    try:
        if hasattr(job, "getEnumerationsOfProperty"):
            available_posts = job.getEnumerationsOfProperty("PostProcessor")
        else:
            from Path.Preferences import allAvailablePostProcessors
            available_posts = allAvailablePostProcessors()
    except Exception:
        pass
    name = "freeshapeoko_grbl"
    if name in available_posts:
        job.PostProcessor = name
    else:
        App.Console.PrintWarning(
            "FreeShapeoko post-processor '%s' not found in enumeration.\n"
            "Available: %s%s\n"
            "Job created without custom post-processor. You can set it manually.\n"
            % (name, ", ".join(available_posts[:5]),
               "..." if len(available_posts) > 5 else "")
        )
    if profile:
        base_args = profile.post_processor_args or "--precision=4 --safe-z=10"
        base_args = " ".join(
            arg for arg in base_args.split() if arg not in ("--imperial", "--metric")
        )
        job.PostProcessorArgs = "%s %s" % (base_args, units_arg)
        job.Label = "Job (%s)" % profile.name
    elif units_arg == "--imperial":
        job.PostProcessorArgs = "--precision=4 --safe-z=0.4 --imperial"
    else:
        job.PostProcessorArgs = "--precision=4 --safe-z=10 --metric"
    job.PostProcessorOutputFile = os.path.join(
        os.path.expanduser("~"), "%s.nc" % job.Document.Name
    )


def _configure_default_tool(job, doc, material_id, router_id):
    """Replace Job.Create's default TC with a single 1/4 in #201 endmill.

    Job.Create adds a default TC, but with two or more TCs headless op
    creation can crash (PathUtils.findToolController, FreeCAD 1.1.3/1.1.4).
    """
    import feeds_speeds
    from Path.Tool import Controller as PathToolController

    for tc in list(job.Tools.Group):
        job.Tools.Group = [t for t in job.Tools.Group if t != tc]
        try:
            doc.removeObject(tc.Name)
        except Exception:
            pass

    default_tc = PathToolController.Create(
        name='TC: 1/4" Endmill',
        tool=None,
        toolNumber=1,
    )
    rec = feeds_speeds.recommend(material_id, router_id, "201")
    default_tc.SpindleSpeed = rec["rpm"]
    default_tc.HorizFeed = rec["feed_mm_min"]
    default_tc.VertFeed = rec["plunge_mm_min"]
    if hasattr(default_tc, "Tool") and default_tc.Tool:
        if hasattr(default_tc.Tool, "Diameter"):
            default_tc.Tool.Diameter = 6.35
        if hasattr(default_tc.Tool, "Parameter"):
            try:
                params = default_tc.Tool.Parameter
                if hasattr(params, "__setitem__"):
                    params["Diameter"] = 6.35
            except Exception:
                pass
    job.Tools.Group = [default_tc]
    App.Console.PrintLog("Created default tool controller: %s\n" % default_tc.Label)


def check_stock_bounds(job, profile):
    """Warn in the Report view (and a dialog, when the GUI is up) if stock is too big."""
    if not job or not profile or not getattr(job, "Stock", None):
        return
    stock = job.Stock
    try:
        length = quantity_mm(stock.Length)
        width = quantity_mm(stock.Width)
        height = quantity_mm(stock.Height)
    except Exception:
        bb = stock.Shape.BoundBox
        length, width, height = bb.XLength, bb.YLength, bb.ZLength
    in_bounds, warnings = profile.check_bounds(length, width, height)
    if in_bounds:
        return
    text = "Stock exceeds the %s work area: %s" % (profile.name, "; ".join(warnings))
    App.Console.PrintWarning(text + "\n")
    try:
        import FreeCADGui as Gui
        from PySide import QtGui
        if getattr(Gui, "Up", False) or getattr(Gui, "isGUIUp", lambda: False)():
            QtGui.QMessageBox.warning(None, "Stock Size Warning", text)
    except Exception:
        pass


def create_shapeoko_job(doc, stock_dims, models=None, profile=None,
                        material_id=None, router_id=None):
    """Create a Path Job in *doc* with validated box stock (top at Z=0).

    *models*: objects to use as the job models. Unusable ones (empty sketches,
    null shapes, leftover placeholders, Path internals) are skipped. If none
    remain, a hidden stock placeholder is created. 2D sketches with a real
    XY size are kept as models; stock thickness still comes from *stock_dims*
    (or the default 3/4 in when the given height is missing or not positive).
    """
    import feeds_speeds
    from machine_profiles import get_profile_manager

    material_id = material_id or feeds_speeds.default_material()
    router_id = router_id or feeds_speeds.default_router()
    profile = profile or get_profile_manager().get_active_profile()

    length, width, height = validate_stock_dims(
        stock_dims["length"], stock_dims["width"], stock_dims.get("height"),
    )

    usable = [o for o in (models or []) if is_usable_model(o)]
    placeholder = None
    if not usable:
        placeholder = make_placeholder_box(doc, length, width, height)
        usable = [placeholder]

    try:
        from Path.Main import Job as PathJob
    except (ImportError, AttributeError):
        import PathScripts.PathJob as PathJob

    job = PathJob.Create("Job", usable)
    try:
        from commands.op_view import attach_job_view_provider
        attach_job_view_provider(job)
    except Exception as e:
        App.Console.PrintLog("Could not attach job view provider: %s\n" % e)

    _set_box_stock(job, doc, length, width, height)

    try:
        _configure_default_tool(job, doc, material_id, router_id)
    except Exception as e:
        App.Console.PrintWarning("Could not create default tool controller: %s\n" % e)

    _configure_post(job, profile)

    try:
        feeds_speeds.set_job_choice(job, material_id, router_id)
        feeds_speeds.apply_stock_color(job, material_id)
    except Exception as e:
        App.Console.PrintWarning("Could not store material/router on the job: %s\n" % e)

    check_stock_bounds(job, profile)
    doc.recompute()
    App.Console.PrintMessage(
        "Created Shapeoko job, stock %s × %s × %s mm (top at Z=0)\n"
        % (length, width, height)
    )
    return job
