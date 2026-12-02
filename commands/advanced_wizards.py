"""
Advanced operation wizards: Adaptive Rough/Clear (+ rest pass), Flat-bottom V-Carve,
Add Text, 3D Rough and 3D Finish. The CAM work is done by cam_ops (GUI-free, tested
headless); these dialogs only collect settings, prefilled from feeds_speeds.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import os
import sys

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtGui

import freeshapeoko_path
sys.path.insert(0, freeshapeoko_path.mod_path())

import cam_ops
import feeds_speeds
from units_manager import get_units_manager


def _icon(name):
    path = freeshapeoko_path.resource_path("Resources", "icons", name)
    if not os.path.exists(path):
        path = freeshapeoko_path.resource_path("Resources", "icons", "FreeShapeoko.svg")
    return path


class WizardDialog(QtGui.QDialog):
    """Small form builder: tool pickers prefilled from the job's material + router."""

    def __init__(self, title, intro, job):
        super(WizardDialog, self).__init__()
        self.setWindowTitle(title)
        self.job = job
        self.um = get_units_manager()
        self.fields = {}
        self.tool_boxes = {}
        self.layout_ = QtGui.QVBoxLayout(self)
        header = QtGui.QLabel("<h2>{}</h2>".format(title))
        header.setStyleSheet("QLabel { color: #2c5aa0; font-weight: bold; }")
        self.layout_.addWidget(header)
        if intro:
            lab = QtGui.QLabel(intro)
            lab.setWordWrap(True)
            self.layout_.addWidget(lab)
        self.form = QtGui.QFormLayout()
        self.layout_.addLayout(self.form)
        self.primary = None

    # -- builders -------------------------------------------------------------------
    def add_tool(self, key, label, types, default_part, primary=False):
        combo = QtGui.QComboBox()
        for t in cam_ops.tools_of_type(*types):
            dia = t["geometry"]["diameter"]
            combo.addItem("{} ({:.3f}\" / {:.2f} mm)".format(t["name"], dia / 25.4, dia), t)
        for i in range(combo.count()):
            if combo.itemData(i).get("part_number") == default_part:
                combo.setCurrentIndex(i)
        info = QtGui.QLabel()
        info.setWordWrap(True)
        info.setStyleSheet("QLabel { color: #666; font-size: 10px; }")
        self.form.addRow(label, combo)
        self.form.addRow(info)
        self.tool_boxes[key] = (combo, info)
        combo.currentIndexChanged.connect(lambda _i, k=key: self._tool_changed(k))
        if primary:
            self.primary = key
        return combo

    def add_feeds(self):
        self.feed = QtGui.QDoubleSpinBox()
        self.plunge = QtGui.QDoubleSpinBox()
        for s in (self.feed, self.plunge):
            s.setRange(1.0, 10000.0)
            s.setValue(1000.0)
        feeds_speeds.configure_feed_spins(self.um, self.feed, self.plunge)
        self.form.addRow("Feed rate:", self.feed)
        self.form.addRow("Plunge rate:", self.plunge)

    def add_len(self, key, label, mm, tip="", minimum=-1000.0):
        s = QtGui.QDoubleSpinBox()
        s.setDecimals(self.um.get_decimal_places())
        s.setSuffix(self.um.get_unit_label())
        s.setRange(self.um.mm_to_display(minimum), self.um.mm_to_display(1000.0))
        s.setValue(self.um.mm_to_display(mm))
        s.setToolTip(tip)
        self.form.addRow(label, s)
        self.fields[key] = ("len", s)

    def add_pct(self, key, label, pct, tip=""):
        s = QtGui.QDoubleSpinBox()
        s.setRange(1.0, 100.0)
        s.setDecimals(0)
        s.setSuffix(" %")
        s.setValue(pct)
        s.setToolTip(tip)
        self.form.addRow(label, s)
        self.fields[key] = ("pct", s)

    def add_check(self, key, label, checked=False):
        c = QtGui.QCheckBox(label)
        c.setChecked(checked)
        self.form.addRow(c)
        self.fields[key] = ("bool", c)
        return c

    def add_combo(self, key, label, items, tip=""):
        """items: list of (text, value)."""
        c = QtGui.QComboBox()
        for text, value in items:
            c.addItem(text, value)
        if tip:
            c.setToolTip(tip)
        self.form.addRow(label, c)
        self.fields[key] = ("combo", c)
        return c

    def add_line(self, key, label, text=""):
        e = QtGui.QLineEdit(text)
        self.form.addRow(label, e)
        self.fields[key] = ("str", e)

    def finish(self):
        for key in self.tool_boxes:
            self._tool_changed(key)
        bb = QtGui.QDialogButtonBox(QtGui.QDialogButtonBox.Ok | QtGui.QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        self.layout_.addWidget(bb)
        self.resize(520, 480)

    # -- values ---------------------------------------------------------------------
    def tool(self, key):
        return self.tool_boxes[key][0].currentData()

    def v(self, key):
        kind, w = self.fields[key]
        if kind == "len":
            return self.um.display_to_mm(w.value())
        if kind == "pct":
            return w.value()
        if kind == "bool":
            return w.isChecked()
        if kind == "combo":
            return w.currentData()
        return w.text()

    def feeds(self):
        if not hasattr(self, "feed"):
            return None, None
        return (feeds_speeds.feed_from_display(self.um, self.feed.value()),
                feeds_speeds.feed_from_display(self.um, self.plunge.value()))

    def _tool_changed(self, key):
        combo, info = self.tool_boxes[key]
        tool = combo.currentData()
        if not tool:
            return
        rec = feeds_speeds.recommend_for_job(self.job, tool)
        info.setText(feeds_speeds.describe(rec))
        if key != self.primary:
            return
        if hasattr(self, "feed"):
            self.feed.setValue(feeds_speeds.feed_to_display(self.um, rec["feed_mm_min"]))
            self.plunge.setValue(feeds_speeds.feed_to_display(self.um, rec["plunge_mm_min"]))
        if "stepdown" in self.fields:
            fn = getattr(self, "stepdown_fn", None)
            mm = fn(tool, rec) if fn else rec["depth_per_pass_mm"]
            self.fields["stepdown"][1].setValue(self.um.mm_to_display(mm))
        if "stepover" in self.fields:
            self.fields["stepover"][1].setValue(rec["stepover_pct"])


def _error(title, e):
    import traceback
    App.Console.PrintError("{}: {}\n{}".format(title, e, traceback.format_exc()))
    QtGui.QMessageBox.critical(None, title, str(e))


def _done(ops):
    Gui.Selection.clearSelection()
    for op in ops:
        if op is not None:
            Gui.Selection.addSelection(op)
            App.Console.PrintMessage("FreeShapeoko: created {} ({} moves)\n".format(op.Label, len(op.Path.Commands)))


class _Base:
    menu = ""
    tip = ""
    icon = "FreeShapeoko.svg"
    needs_selection = True

    def GetResources(self):
        return {"Pixmap": _icon(self.icon), "MenuText": self.menu, "ToolTip": self.tip}

    def IsActive(self):
        return cam_ops.find_job() is not None

    def Activated(self):
        job = cam_ops.find_job()
        sel = Gui.Selection.getSelection()
        if self.needs_selection and not sel:
            QtGui.QMessageBox.information(None, self.menu, "Select a closed sketch, face or text first.")
            return
        self.run(job, sel)


class AdaptiveCommand(_Base):
    menu = "Rough / Adaptive Clear..."
    tip = "Adaptive clearing of a closed area with a roughing bit, optional stock to leave and rest pass"
    icon = "Pocket.svg"

    def run(self, job, sel):
        d = WizardDialog(self.menu, "Clears the selected closed shape with constant tool load. "
                         "Leave a little stock and let the smaller bit finish walls and corners.", job)
        d.add_tool("rough", "Roughing bit:", ("EndMill",), "201", primary=True)
        d.add_len("depth", "Depth:", 6.35, "Total depth below the stock top", minimum=0.0)
        d.add_len("stepdown", "Stepdown:", 1.5, minimum=0.0)
        d.add_pct("stepover", "Stepover:", 40)
        d.add_len("leave", "Stock to leave:", 0.5, "Left on walls for the finish pass", minimum=0.0)
        d.add_feeds()
        d.add_check("rest", "Rest / finish pass with a smaller bit", True)
        d.add_tool("small", "Finishing bit:", ("EndMill",), "102")
        d.finish()
        if not d.exec_():
            return
        try:
            area = cam_ops.face_feature(job.Document, cam_ops.faces_from_objects(sel), "ClearingArea")
            if area is None:
                raise RuntimeError("No closed shape in the selection")
            feed, plunge = d.feeds()
            op, _ = cam_ops.create_adaptive_clearing(job, area, d.tool("rough"), d.v("depth"), d.v("stepdown"),
                                                     d.v("stepover"), d.v("leave"), feed=feed, plunge=plunge)
            ops = [op]
            if d.v("rest"):
                ops.append(cam_ops.create_rest_pass(job, area, d.tool("small"), d.v("depth"),
                                                    rough_tool=d.tool("rough"),
                                                    rough_stock_to_leave_mm=d.v("leave"))[0])
            _done(ops)
        except Exception as e:
            _error("Adaptive clearing", e)


class FlatVCarveCommand(_Base):
    menu = "Flat-bottom V-Carve..."
    tip = "V-carve with a depth limit: a flat endmill clears the floor, the V-bit cuts the walls"
    icon = "VCarve.svg"

    def run(self, job, sel):
        d = WizardDialog(self.menu, "For wide letters and shapes: a flat endmill clears the flat floor at the max depth, then "
                         "the V-bit follows the outline in smooth contour passes down to it.", job)
        d.add_tool("vbit", "V-bit:", ("VBit",), "301", primary=True)
        d.add_tool("flat", "Floor clearing bit:", ("EndMill",), "102")
        d.add_len("depth", "Max depth:", 3.0, "Depth of the flat floor", minimum=0.0)
        d.add_len("stepdown", "Floor stepdown:", 1.0, minimum=0.0)
        d.add_len("wall_step", "Wall pass stepdown:", 1.0, "Depth between V-bit contour passes along the wall",
                  minimum=0.0)
        d.finish()
        if not d.exec_():
            return
        try:
            vop, pocket, _a = cam_ops.create_flat_bottom_vcarve(job, sel, d.tool("vbit"), d.tool("flat"),
                                                                d.v("depth"), d.v("stepdown"),
                                                                wall_stepdown_mm=d.v("wall_step") or 1.0)
            if pocket is None:
                App.Console.PrintWarning("FreeShapeoko: shape too narrow for a flat floor at that depth; "
                                         "only the V-carve was created\n")
            _done([pocket, vop])
        except Exception as e:
            _error("Flat-bottom V-carve", e)


class AddTextCommand(_Base):
    menu = "Add Text..."
    tip = "Add text on the stock top for V-carving or pocketing"
    icon = "VCarve.svg"
    needs_selection = False

    def IsActive(self):
        return App.ActiveDocument is not None

    def run(self, job, sel):
        d = WizardDialog(self.menu, "Creates filled letters on the stock top (Z 0). Select the text and run "
                         "V-Carve, Flat-bottom V-Carve or Pocket.", job)
        d.add_line("text", "Text:", "Hello")
        d.add_len("size", "Letter height:", 25.4, minimum=0.0)
        d.add_len("x", "X position:", 10.0)
        d.add_len("y", "Y position:", 10.0)
        d.add_line("font", "Font file (.ttf):", cam_ops.default_font())
        d.finish()
        if not d.exec_():
            return
        try:
            ss = cam_ops.make_text(App.ActiveDocument, d.v("text"), d.v("size"), d.v("font"), d.v("x"), d.v("y"))
            Gui.Selection.clearSelection()
            Gui.Selection.addSelection(ss)
        except Exception as e:
            _error("Add text", e)


def _fmt(value, places):
    return ("%.*f" % (places, value))


def _selected_model(sel):
    for o in sel:
        if o.isDerivedFrom("Mesh::Feature") or (o.isDerivedFrom("Part::Feature") and o.Shape.Solids):
            return o
    return None


def _model_from_selection(job, sel):
    return cam_ops.prepare_3d_model(job, _selected_model(sel))


def _undercut_note(d, job, sel):
    """Red warning row in a 3D wizard when the model has faces a 3-axis bit can't reach."""
    try:
        obj = _selected_model(sel)
        if obj is not None and obj.isDerivedFrom("Part::Feature"):
            shapes = [obj.Shape]
        else:
            shapes = [m.Shape for m in cam_ops.model_objects(job) if hasattr(m, "Shape")
                      and not m.Name.startswith(cam_ops.PLACEHOLDER_PREFIX)]
        msg = cam_ops.undercut_warning(shapes)
    except Exception as e:
        App.Console.PrintLog("FreeShapeoko: undercut check skipped: %s\n" % e)
        return ""
    if msg:
        lab = QtGui.QLabel(msg)
        lab.setWordWrap(True)
        lab.setStyleSheet("color: #b00020; font-weight: bold;")
        d.form.addRow(lab)
        App.Console.PrintWarning("FreeShapeoko: " + msg + "\n")
    return msg


class Rough3DCommand(_Base):
    menu = "3D Rough Wizard"
    tip = "Rough a 3D model with model-aware adaptive clearing, leaving stock for finishing"
    icon = "3DRough.svg"
    needs_selection = False

    def run(self, job, sel):
        d = WizardDialog(self.menu, "Select your 3D model (solid or mesh) before starting. Removes "
                         "material above the model in layers and leaves stock for the finish pass.", job)
        d.stepdown_fn = cam_ops.rough_stepdown      # deeper layers than a full-slot cut: far fewer moves
        _undercut_note(d, job, sel)
        d.add_tool("rough", "Roughing bit:", ("EndMill",), "201", primary=True)
        if cam_ops.ocl_available():
            d.add_combo("strategy", "Strategy:", [("Adaptive clearing (constant engagement)", "adaptive"),
                                                  ("Raster layers (OpenCamLib drop cutter)", "raster")],
                        "Adaptive keeps the bit load even and is the default. Raster cuts zig-zag "
                        "layers dropped onto the model: simple and predictable, stock to leave is "
                        "measured vertically so steep walls keep less.")
        d.add_len("stepdown", "Stepdown:", 1.5, "Layer depth. Fewer, deeper layers mean far fewer moves "
                  "(1 mm layers can make 100k+ moves on a large part)", minimum=0.0)
        d.add_pct("stepover", "Stepover:", 40)
        d.add_len("leave", "Stock to leave:", 0.5, minimum=0.0)
        d.add_feeds()
        d.finish()
        if not d.exec_():
            return
        try:
            _model_from_selection(job, sel)
            feed, plunge = d.feeds()
            strategy = d.v("strategy") if "strategy" in d.fields else "adaptive"
            op, _ = cam_ops.create_3d_rough(job, d.tool("rough"), None, d.v("stepdown"), d.v("stepover"),
                                            d.v("leave"), feed=feed, plunge=plunge, strategy=strategy)
            _done([op])
        except Exception as e:
            _error("3D rough", e)


class Finish3DCommand(_Base):
    menu = "3D Finish Wizard"
    tip = "Finish a 3D model with a ball-nose bit (Surface raster or Waterline contours)"
    icon = "3DFinish.svg"
    needs_selection = False

    def run(self, job, sel):
        has_ocl = cam_ops.ocl_available()
        intro = ("Select your 3D model first. Surface rasters the bit over the model (best for gentle "
                 "slopes); Waterline cuts constant-height contours (best for steep walls)." if has_ocl else
                 "Select your 3D model first. OpenCamLib is not installed, so FreeCAD's Surface and "
                 "Waterline ops are unavailable; uses waterline-style contours instead.")
        d = WizardDialog(self.menu, intro, job)
        _undercut_note(d, job, sel)
        d.add_tool("ball", "Ball-nose bit:", ("BallEnd",), "101", primary=True)
        quality = d.add_combo("quality", "Quality:", [(q["label"], k) for k, q in cam_ops.FINISH_QUALITY.items()]
                              + [("Custom", "custom")],
                              "Draft 20 % stepover / 1 mm samples, Normal 10 % / 0.5 mm, Fine 5 % / 0.25 mm. "
                              "Editing the numbers below switches to Custom.")
        if has_ocl:
            d.add_combo("method", "Method:", [("Surface (raster, drop cutter)", "surface"),
                                              ("Waterline (contours)", "waterline")])
            d.add_combo("pattern", "Surface pattern:", [("Zig-zag", "ZigZag"), ("One direction", "Line"),
                                                        ("Offset", "Offset"), ("Spiral", "Spiral")])
            d.add_len("sample", "Sample interval:", 0.5, "Point spacing along each pass (smaller = finer, slower)",
                      minimum=0.0)
        d.add_len("stepdown", "Stepdown (contour spacing):", 0.5, "Used by Waterline / contours", minimum=0.0)
        d.add_pct("stepover", "Stepover:", 10, "Percent of bit diameter (Surface)")
        scallop = QtGui.QLabel("")
        d.form.addRow("Scallop height:", scallop)
        d.add_feeds()
        d.finish()
        state = {"applying": False}

        def update_scallop(*_a):
            try:
                dia = (d.tool("ball") or {}).get("geometry", {}).get("diameter", 6.35)
                h = cam_ops.scallop_height(dia, d.v("stepover"))
                scallop.setText("%s %s on flat areas (ball %s %s)" % (
                    _fmt(d.um.mm_to_display(h), 4), d.um.get_unit_label().strip(),
                    _fmt(d.um.mm_to_display(dia), 3), d.um.get_unit_label().strip()))
            except Exception:
                scallop.setText("")

        def apply_quality(*_a):
            key = quality.currentData()
            if key not in cam_ops.FINISH_QUALITY:
                return
            q = cam_ops.FINISH_QUALITY[key]
            state["applying"] = True
            try:
                # finishing uses fine steps: don't let the roughing depth-per-pass overwrite them
                d.fields["stepdown"][1].setValue(d.um.mm_to_display(q["stepdown_mm"]))
                d.fields["stepover"][1].setValue(q["stepover_pct"])
                if "sample" in d.fields:
                    d.fields["sample"][1].setValue(d.um.mm_to_display(q["sample_interval_mm"]))
            finally:
                state["applying"] = False
            update_scallop()

        def to_custom(*_a):
            if not state["applying"]:
                quality.setCurrentIndex(quality.count() - 1)
            update_scallop()

        quality.setCurrentIndex(list(cam_ops.FINISH_QUALITY).index("normal"))
        apply_quality()
        quality.currentIndexChanged.connect(apply_quality)
        for key in ("stepdown", "stepover", "sample"):
            if key in d.fields:
                d.fields[key][1].valueChanged.connect(to_custom)
        try:
            d.tool_boxes["ball"][0].currentIndexChanged.connect(update_scallop)
        except Exception:
            pass
        if not d.exec_():
            return
        try:
            _model_from_selection(job, sel)
            feed, plunge = d.feeds()
            kw = {}
            if has_ocl:
                kw = {"method": d.v("method"), "cut_pattern": d.v("pattern"),
                      "sample_interval_mm": d.v("sample") or 0.5}
            op, _ = cam_ops.create_3d_finish(job, d.tool("ball"), None, d.v("stepdown"), d.v("stepover"),
                                             feed=feed, plunge=plunge, **kw)
            _done([op])
        except Exception as e:
            _error("3D finish", e)


Gui.addCommand("FreeShapeoko_Adaptive", AdaptiveCommand())
Gui.addCommand("FreeShapeoko_FlatVCarve", FlatVCarveCommand())
Gui.addCommand("FreeShapeoko_AddText", AddTextCommand())
Gui.addCommand("FreeShapeoko_3DRoughWizard", Rough3DCommand())
Gui.addCommand("FreeShapeoko_3DFinishWizard", Finish3DCommand())
