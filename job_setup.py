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
from contextlib import contextmanager

import FreeCAD as App

MIN_STOCK_MM = 0.001
# 3/4" plywood — same default as the New Project imperial preset.
DEFAULT_STOCK_THICKNESS_MM = 19.05

# While PathJob.Create runs, the setupStock restore hook must not treat a
# brand-new job (stock not set yet) as a broken file that needs repair.
_CREATING_JOB = 0
_PENDING_STOCK_DIMS = None


@contextmanager
def creating_job(stock_dims=None):
    """Skip the setupStock repair path while a new Path Job is being created.

    Path calls ObjectJob.setupStock during Job.Create, before any stock exists.
    The restore hook would otherwise call repair_job and log "repaired job".
    *stock_dims* is (length, width, height) used only if Path's own setupStock
    raises; the caller still sets stock afterwards.
    """
    global _CREATING_JOB, _PENDING_STOCK_DIMS
    _CREATING_JOB += 1
    prev = _PENDING_STOCK_DIMS
    if stock_dims is not None:
        _PENDING_STOCK_DIMS = stock_dims
    try:
        yield
    finally:
        _CREATING_JOB -= 1
        _PENDING_STOCK_DIMS = prev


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


def format_mm(value, places=2):
    """Format a millimetre value, trimming trailing zeros (304.8, 19.05, 100)."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    text = "%.*f" % (places, number)
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def format_stock_size(length, width, height, units=None):
    """Human-readable L × W × H in mm, plus inches when inch units are active."""
    mm_text = "%s × %s × %s mm" % (
        format_mm(length), format_mm(width), format_mm(height),
    )
    if units is None:
        try:
            from units_manager import get_units_manager
            units = get_units_manager().get_units()
        except Exception:
            units = "metric"
    if units == "imperial":
        inch_text = "%s × %s × %s in" % (
            format_mm(float(length) / 25.4, 3),
            format_mm(float(width) / 25.4, 3),
            format_mm(float(height) / 25.4, 3),
        )
        return "%s (%s)" % (mm_text, inch_text)
    return mm_text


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
    if (getattr(obj, "Name", "") or "").startswith("ReliefBound"):
        return False  # hidden solid that limits a 3D relief toolpath; not a model
    try:
        import relief
        if relief.is_display(obj):
            return False  # visible carved-region mesh; the CAM model is the hidden relief solid
    except ImportError:
        if (getattr(obj, "Name", "") or "").startswith("ReliefView"):
            return False
    try:
        import stock_grid
        if stock_grid.is_helper(obj):      # guide lines, stock grid and rulers are never models
            return False
    except ImportError:
        pass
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
                        material_id=None, router_id=None, grid=True):
    """Create a Path Job in *doc* with validated box stock (top at Z=0).

    *models*: objects to use as the job models. Unusable ones (empty sketches,
    null shapes, leftover placeholders, Path internals) are skipped. If none
    remain, a hidden stock placeholder is created. 2D sketches with a real
    XY size are kept as models; stock thickness still comes from *stock_dims*
    (or the default 3/4 in when the given height is missing or not positive).

    *grid*: also draw the stock grid and rulers (stock_grid.py), display only.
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

    with creating_job((length, width, height)):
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
        "Created Shapeoko job, stock %s (top at Z=0)\n"
        % format_stock_size(length, width, height)
    )
    if grid:
        try:
            import stock_grid
            stock_grid.generate(doc, job)      # grid and rulers showing the stock; display only
        except Exception as e:
            App.Console.PrintWarning("Could not draw the stock grid and rulers: %s\n" % e)
    return job


DEFAULT_STOCK_LENGTH_MM = 304.8
DEFAULT_STOCK_WIDTH_MM = 203.2

_HOOKS_INSTALLED = False
_OBSERVER = None


def iter_jobs(doc):
    """Path Job objects in *doc* (have Operations, Stock and Model)."""
    if doc is None:
        return
    for obj in doc.Objects:
        if hasattr(obj, "Operations") and hasattr(obj, "Stock") and hasattr(obj, "Model"):
            yield obj


def stock_dims_of(stock):
    """Validated (L, W, H) in mm from a stock object, or None if unusable."""
    if not stock:
        return None
    try:
        if all(hasattr(stock, prop) for prop in ("Length", "Width", "Height")):
            return validate_stock_dims(stock.Length, stock.Width, stock.Height)
    except Exception:
        pass
    try:
        shape = stock.Shape
        if shape is None or shape.isNull():
            return None
        if hasattr(shape, "isValid") and not shape.isValid():
            return None
        bbox = shape.BoundBox
        if not bbox_is_usable(bbox):
            return None
        if min(bbox.XLength, bbox.YLength, bbox.ZLength) <= MIN_STOCK_MM:
            return None
        return validate_stock_dims(bbox.XLength, bbox.YLength, bbox.ZLength)
    except Exception:
        return None


def is_valid_stock(stock):
    return stock_dims_of(stock) is not None


def suggested_stock_dims(doc=None, job=None):
    """Best available L×W×H: last-used, a valid sibling stock, or defaults."""
    try:
        from machine_profiles import get_profile_manager
        last = get_profile_manager().get_last_stock_dimensions() or {}
        if last.get("length") and last.get("width"):
            return validate_stock_dims(
                last["length"], last["width"], last.get("height"),
            )
    except Exception:
        pass
    if job is not None:
        dims = stock_dims_of(getattr(job, "Stock", None))
        if dims:
            return dims
    if doc is not None:
        for other in iter_jobs(doc):
            if other is job:
                continue
            dims = stock_dims_of(getattr(other, "Stock", None))
            if dims:
                return dims
        for obj in doc.Objects:
            label = getattr(obj, "Label", "") or ""
            name = getattr(obj, "Name", "") or ""
            if "Placeholder" in name or "Placeholder" in label:
                try:
                    return validate_stock_dims(obj.Length, obj.Width, obj.Height)
                except Exception:
                    pass
    return validate_stock_dims(
        DEFAULT_STOCK_LENGTH_MM, DEFAULT_STOCK_WIDTH_MM, default_stock_thickness(),
    )


def _set_model_group(model, keep):
    try:
        model.Group = keep
        return
    except Exception:
        pass
    for obj in list(model.Group):
        if obj not in keep:
            try:
                model.removeObject(obj)
            except Exception:
                pass
    have = list(model.Group)
    for obj in keep:
        if obj not in have:
            try:
                model.addObject(obj)
            except Exception:
                pass


def drop_unusable_models(job, doc):
    """Take unusable models out of job.Model (objects stay in the document).

    Returns (dropped_count, added_placeholder).
    """
    model = getattr(job, "Model", None)
    if not model or not hasattr(model, "Group"):
        return 0, False
    keep = []
    dropped = []
    for obj in list(model.Group):
        if is_usable_model(obj):
            keep.append(obj)
        else:
            dropped.append(obj)
    added = False
    if not keep:
        length, width, height = suggested_stock_dims(doc, job)
        keep = [make_placeholder_box(doc, length, width, height)]
        added = True
    if dropped or added:
        _set_model_group(model, keep)
    return len(dropped), added


def repair_job(job, doc=None):
    """Fix unusable models and missing or invalid stock on one Path Job.

    Returns True if anything was changed. Logs one Report line when it does.
    """
    if job is None:
        return False
    doc = doc or getattr(job, "Document", None) or App.ActiveDocument
    changes = []
    dropped, added = drop_unusable_models(job, doc)
    if dropped:
        changes.append("dropped %d unusable model(s)" % dropped)
    if added:
        changes.append("added a stock placeholder")
    if not is_valid_stock(getattr(job, "Stock", None)):
        length, width, height = suggested_stock_dims(doc, job)
        _set_box_stock(job, doc, length, width, height)
        changes.append(
            "set box stock %s (top at Z=0)" % format_stock_size(length, width, height)
        )
    if not changes:
        return False
    App.Console.PrintMessage(
        "FreeShapeoko: repaired job '%s' (%s)\n" % (job.Label, "; ".join(changes))
    )
    try:
        doc.recompute()
    except Exception:
        pass
    return True


def repair_document_jobs(doc):
    """Repair every Path Job in *doc*. Returns the number of jobs changed."""
    if doc is None:
        return 0
    count = 0
    for job in list(iter_jobs(doc)):
        try:
            if repair_job(job, doc):
                count += 1
        except Exception as exc:
            log_exception(
                "FreeShapeoko: could not repair job '%s'" % getattr(job, "Label", "?"),
                exc,
            )
    return count


class _JobRepairObserver(object):
    """After a document finishes restoring, repair jobs Path could not stock."""

    def slotFinishRestoreDocument(self, doc):
        try:
            repair_document_jobs(doc)
        except Exception as exc:
            App.Console.PrintLog(
                "FreeShapeoko: job repair observer error: %s\n" % exc
            )


def install_restore_hooks():
    """Patch Path Job.setupStock and observe document restore.

    If the workbench is already loaded, this runs before a later File Open or
    last-document restore, so setupStock can set a validated box instead of
    calling CreateFromBase on an empty sketch (preventing 'creation of box
    failed'). If Path has already thrown, slotFinishRestoreDocument still
    leaves the job usable. During create_shapeoko_job (see creating_job)
    the wrapper leaves stock for the creator and does not log a repair.
    """
    global _HOOKS_INSTALLED, _OBSERVER
    try:
        try:
            from Path.Main import Job as PathJob
        except (ImportError, AttributeError):
            import PathScripts.PathJob as PathJob
        cls = PathJob.ObjectJob
        if not getattr(cls.setupStock, "_freeshapeoko_patched", False):
            original = cls.setupStock

            def _safe_setup_stock(self, obj):
                creating = _CREATING_JOB > 0
                doc = getattr(obj, "Document", None) or App.ActiveDocument
                if not creating:
                    try:
                        if not is_valid_stock(getattr(obj, "Stock", None)):
                            repair_job(obj, doc)
                    except Exception as exc:
                        log_exception(
                            "FreeShapeoko: could not pre-repair job stock", exc
                        )
                try:
                    return original(self, obj)
                except Exception as exc:
                    if creating:
                        try:
                            dims = _PENDING_STOCK_DIMS or suggested_stock_dims(doc, obj)
                            _set_box_stock(obj, doc, dims[0], dims[1], dims[2])
                        except Exception as exc2:
                            log_exception(
                                "FreeShapeoko: could not set stock after "
                                "Path setupStock failed during job creation",
                                exc2,
                            )
                        if is_valid_stock(getattr(obj, "Stock", None)):
                            return
                        raise
                    try:
                        repair_job(obj, doc)
                    except Exception as exc2:
                        log_exception(
                            "FreeShapeoko: could not repair job after "
                            "stock restore failed",
                            exc2,
                        )
                    if is_valid_stock(getattr(obj, "Stock", None)):
                        App.Console.PrintWarning(
                            "FreeShapeoko: Path could not restore stock "
                            "for job '%s' (%s); the job was repaired "
                            "after the error.\n"
                            % (getattr(obj, "Label", "?"), exc)
                        )
                        return
                    raise

            _safe_setup_stock._freeshapeoko_patched = True
            cls.setupStock = _safe_setup_stock
        _HOOKS_INSTALLED = True
    except Exception as exc:
        App.Console.PrintLog(
            "FreeShapeoko: could not install stock restore hook: %s\n" % exc
        )

    if _OBSERVER is None:
        try:
            _OBSERVER = _JobRepairObserver()
            App.addDocumentObserver(_OBSERVER)
        except Exception as exc:
            _OBSERVER = None
            App.Console.PrintLog(
                "FreeShapeoko: could not install job repair observer: %s\n" % exc
            )
    return _HOOKS_INSTALLED
