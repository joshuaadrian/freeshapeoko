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
from PySide import QtCore, QtGui

import freeshapeoko_path
sys.path.insert(0, freeshapeoko_path.mod_path())

import cam_ops
import feeds_speeds
import fonts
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

    def exec_(self):
        """Modal dialog, or docked in the Tasks panel when that preference is on (same return value)."""
        from commands import task_dock
        return task_dock.exec_dialog(self, lambda: QtGui.QDialog.exec_(self))

    # -- builders -------------------------------------------------------------------
    def add_tool(self, key, label, types, default_part, primary=False):
        combo = QtGui.QComboBox()
        for t in cam_ops.tools_of_type(*types):
            g = t["geometry"]
            dia = g["diameter"]
            extra = ", tip {:.2f} mm".format(g.get("tip_diameter", 0.0)) if t.get("type") == "VBit" else ""
            combo.addItem("{} ({:.3f}\" / {:.2f} mm{})".format(t["name"], dia / 25.4, dia, extra), t)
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
        return e

    def add_font(self, key, label, default_path=""):
        """Searchable dropdown of installed fonts, plus Browse for a custom file."""
        row = QtGui.QWidget()
        box = QtGui.QHBoxLayout(row)
        box.setContentsMargins(0, 0, 0, 0)
        combo = QtGui.QComboBox()
        combo.setEditable(True)
        combo.setInsertPolicy(QtGui.QComboBox.NoInsert)
        combo.setMaxVisibleItems(20)
        combo.setSizeAdjustPolicy(QtGui.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(24)
        combo.setToolTip(
            "Installed fonts by family and style. TrueType collections (.ttc) are listed "
            "for their first face only; FreeCAD cannot pick a later face in a collection."
        )
        entries = fonts.scan_installed_fonts()
        for face in entries:
            combo.addItem(face["label"], face)
        completer = QtGui.QCompleter([combo.itemText(i) for i in range(combo.count())], combo)
        completer.setCaseSensitivity(QtCore.Qt.CaseInsensitive)
        completer.setFilterMode(QtCore.Qt.MatchContains)
        completer.setCompletionMode(QtGui.QCompleter.PopupCompletion)
        combo.setCompleter(completer)

        browse = QtGui.QPushButton("Browse...")
        browse.setAutoDefault(False)
        box.addWidget(combo, 1)
        box.addWidget(browse)
        self.form.addRow(label, row)

        preview = QtGui.QLabel()
        preview.setMinimumHeight(28)
        preview.setWordWrap(False)
        self.form.addRow("Preview:", preview)

        self.font_combo = combo
        self.font_preview = preview
        self.fields[key] = ("font", combo)

        def on_browse():
            start = fonts.default_font_path() or os.path.expanduser("~")
            path, _ok = QtGui.QFileDialog.getOpenFileName(
                self, "Choose a font file", start,
                "Font files (*.ttf *.otf *.ttc);;All files (*)")
            if not path:
                return
            self._add_or_select_font(combo, path)
            self.update_font_preview()

        browse.clicked.connect(on_browse)
        combo.currentIndexChanged.connect(lambda _i: self.update_font_preview())
        combo.editTextChanged.connect(lambda _t: self.update_font_preview())
        self._select_font_path(combo, default_path or fonts.default_font_path())
        if "text" in self.fields and self.fields["text"][0] == "str":
            self.fields["text"][1].textChanged.connect(lambda _t: self.update_font_preview())
        self.update_font_preview()
        return combo

    def _select_font_path(self, combo, path):
        if not path:
            return
        real = os.path.realpath(path) if os.path.isfile(path) else os.path.normpath(path)
        for i in range(combo.count()):
            data = combo.itemData(i)
            item_path = data.get("path") if isinstance(data, dict) else data
            if item_path and os.path.realpath(item_path) == real:
                combo.setCurrentIndex(i)
                return
        if os.path.isfile(path):
            self._add_or_select_font(combo, path)

    def _add_or_select_font(self, combo, path):
        entry = fonts.entry_for_path(path)
        if entry is None:
            entry = {
                "label": os.path.basename(path),
                "family": "",
                "style": "",
                "path": path,
                "face_index": 0,
                "collection": os.path.splitext(path)[1].lower() == ".ttc",
            }
        real = os.path.realpath(entry["path"]) if os.path.isfile(entry["path"]) else entry["path"]
        for i in range(combo.count()):
            data = combo.itemData(i)
            item_path = data.get("path") if isinstance(data, dict) else data
            if item_path and os.path.isfile(item_path) and os.path.realpath(item_path) == real:
                combo.setCurrentIndex(i)
                return
        combo.addItem(entry.get("label") or os.path.basename(path), entry)
        combo.setCurrentIndex(combo.count() - 1)

    def update_font_preview(self):
        preview = getattr(self, "font_preview", None)
        combo = getattr(self, "font_combo", None)
        if preview is None or combo is None:
            return
        sample = "The quick brown fox"
        if "text" in self.fields and self.fields["text"][0] == "str":
            typed = self.fields["text"][1].text().strip()
            if typed:
                sample = typed
        preview.setText(sample)
        path = self._font_path_from_combo(combo)
        entry = None
        data = combo.currentData()
        if isinstance(data, dict) and data.get("path") == path:
            entry = data
        elif path:
            entry = fonts.entry_for_path(path)
        family = (entry or {}).get("family") or ""
        style = (entry or {}).get("style") or ""
        if path and os.path.isfile(path):
            try:
                QtGui.QFontDatabase.addApplicationFont(path)
            except Exception:
                pass
        qf = QtGui.QFont()
        if family:
            qf.setFamily(family)
        if style:
            qf.setStyleName(style)
        qf.setPointSize(16)
        preview.setFont(qf)

    def _font_path_from_combo(self, combo):
        text = (combo.currentText() or "").strip()
        data = combo.currentData()
        if isinstance(data, dict):
            path = data.get("path") or ""
            if text == combo.itemText(combo.currentIndex()) or text == path:
                return path
        elif isinstance(data, str) and os.path.isfile(data):
            if text == combo.itemText(combo.currentIndex()) or text == data:
                return data
        for i in range(combo.count()):
            if combo.itemText(i).lower() == text.lower():
                d = combo.itemData(i)
                if isinstance(d, dict):
                    return d.get("path") or ""
                return d or ""
        if os.path.isfile(text):
            return text
        if isinstance(data, dict):
            return data.get("path") or ""
        return ""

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
        if kind == "font":
            return self._font_path_from_combo(w)
        return w.text()

    def feeds(self):
        if not hasattr(self, "feed"):
            return None, None
        return (feeds_speeds.feed_from_display(self.um, self.feed.value()),
                feeds_speeds.feed_from_display(self.um, self.plunge.value()))

    def _set_form_row_visible(self, widget, visible):
        if widget is None:
            return
        label = self.form.labelForField(widget)
        if label is not None:
            label.setVisible(visible)
        widget.setVisible(visible)

    def set_row_visible(self, key, visible):
        if key in self.tool_boxes:
            combo, info = self.tool_boxes[key]
            self._set_form_row_visible(combo, visible)
            self._set_form_row_visible(info, visible)
            return
        if key in self.fields:
            self._set_form_row_visible(self.fields[key][1], visible)

    def set_feeds_visible(self, visible):
        if hasattr(self, "feed"):
            self._set_form_row_visible(self.feed, visible)
            self._set_form_row_visible(self.plunge, visible)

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


def _done(ops, verb="created"):
    Gui.Selection.clearSelection()
    for op in ops:
        if op is not None:
            Gui.Selection.addSelection(op)
            App.Console.PrintMessage("FreeShapeoko: {} {} ({} moves)\n".format(
                verb, op.Label, len(op.Path.Commands)))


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
    icon = "Adaptive.svg"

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
    tip = "V-carve with a depth limit: a flat endmill clears the floor, the V-bit cuts the walls " \
          "(opens the V-Carve wizard with Max depth and flat-area clearing on)"
    icon = "FlatVCarve.svg"

    def run(self, job, sel):
        from commands.vcarve_wizard import run_wizard
        run_wizard(job, sel, preset={"use_max_depth": True, "clear_flats": True})


class ChamferCommand(_Base):
    menu = "Chamfer / Round-over..."
    tip = "Bevel the top edges of the selected shapes with a V-bit or chamfer mill, or round them over with a " \
          "round-over bit (like Carbide Create Pro's Chamfer toolpath)"
    icon = "Chamfer.svg"

    def run(self, job, sel):
        d = WizardDialog(self.menu, "Bevels or rounds the top edge of the selected closed shapes. Outside: the "
                         "shape is the part (cut it out afterwards or before); Inside: the shape is a hole or "
                         "pocket.", job)
        d.add_tool("bit", "Bit:", ("VBit", "Chamfer", "RoundOver"), "301", primary=True)
        d.add_combo("by", "Size by:", [("Width on the top surface", "width"), ("Depth of the cut", "depth")])
        d.add_len("width", "Edge size:", 2.0, "Width of the bevel on the top surface (or its depth)", minimum=0.05)
        d.add_combo("side", "Edge:", [("Outside of shape (part edge)", "Outside"),
                                      ("Inside of shape (hole / pocket edge)", "Inside")])
        d.add_len("stepdown", "Stepdown:", 3.0, "Deeper chamfers are cut in passes", minimum=0.0)
        d.add_feeds()
        result = QtGui.QLabel()
        result.setWordWrap(True)
        d.form.addRow(result)

        def sync(*_a):
            bit = d.tool("bit")
            if not bit:
                return
            try:
                depth, width, _off, capped = cam_ops.chamfer_size(bit, d.v("width"), d.v("by"))
            except Exception as e:
                result.setText(str(e))
                return
            um = d.um
            places = um.get_decimal_places()
            kind = "Round-over" if bit.get("type") in cam_ops.ROUNDOVER_TYPES else "Chamfer"
            txt = "{}: {:.{p}f}{u} wide on the top, {:.{p}f}{u} deep.".format(
                kind, um.mm_to_display(width), um.mm_to_display(depth), p=places, u=um.get_unit_label())
            if capped:
                txt += " The bit cannot go further, so the edge is smaller than asked."
            result.setText(txt)
            result.setStyleSheet("QLabel { color: %s; }" % ("#b00020" if capped else "#2c5aa0"))

        d.tool_boxes["bit"][0].currentIndexChanged.connect(sync)
        d.fields["by"][1].currentIndexChanged.connect(sync)
        d.fields["width"][1].valueChanged.connect(sync)
        d.finish()
        sync()
        if not d.exec_():
            return
        try:
            feed, plunge = d.feeds()
            op, used = cam_ops.create_chamfer(job, sel, d.tool("bit"), d.v("width"), d.v("side"),
                                              d.v("stepdown") or None, feed=feed, plunge=plunge, by=d.v("by"))
            _done([op])
            return op
        except Exception as e:
            _error("Chamfer", e)


class TextOnPathCommand(_Base):
    menu = "Text on Path..."
    tip = "Letters along a selected curve (line, arc, circle, sketch), each turned to follow it"
    icon = "TextOnPath.svg"

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        sel = Gui.Selection.getSelection()
        if not sel:
            QtGui.QMessageBox.information(None, self.menu, "Select the curve the text should follow first.")
            return
        self.run(cam_ops.find_job(), sel)

    def run(self, job, sel):
        import text_path
        d = WizardDialog(self.menu, "Places the text along the selected curve, each letter turned to the curve's "
                         "direction. Carve or pocket the result with the usual wizards.", job)
        d.add_line("text", "Text:", "Hello")
        d.add_len("size", "Letter height:", 12.0, minimum=0.1)
        d.add_font("font", "Font:", cam_ops.default_font())
        d.add_pct("start", "Position on path:", 50, "Where the text sits along the curve (0-100 %)")
        d.fields["start"][1].setRange(0.0, 100.0)
        d.add_combo("align", "Text is:", [("Centred on that point", "center"), ("Starting there", "start"),
                                          ("Ending there", "end")])
        d.add_len("offset", "Distance from path:", 0.0, "Baseline above (+) or below (-) the curve",
                  minimum=-1000.0)
        d.add_len("spacing", "Extra letter spacing:", 0.0, minimum=-100.0)
        d.add_check("flip", "Other side (run the path backwards, e.g. along the bottom of a circle)")
        d.finish()
        if not d.exec_():
            return
        try:
            doc = App.ActiveDocument
            feat, placed, dropped = text_path.make_text_on_path(
                doc, d.v("text"), d.v("font"), d.v("size"), sel[0], start_pct=d.v("start"), align=d.v("align"),
                offset_mm=d.v("offset"), spacing_mm=d.v("spacing"), flip=d.v("flip"))
            msg = "FreeShapeoko: {} letter(s) placed on the path".format(placed)
            if dropped:
                msg += "; {} ran off its end (move the text or make it smaller)".format(dropped)
                App.Console.PrintWarning(msg + "\n")
            else:
                App.Console.PrintMessage(msg + "\n")
            Gui.Selection.clearSelection()
            Gui.Selection.addSelection(feat)
        except Exception as e:
            _error("Text on Path", e)


class TraceImageCommand(_Base):
    menu = "Trace Image..."
    tip = "Turn a PNG / JPG / BMP into closed outline shapes (dark areas become shapes) for the wizards"
    icon = "TraceImage.svg"
    needs_selection = False

    def IsActive(self):
        return App.ActiveDocument is not None

    def run(self, job, sel, path=None):
        import trace_image
        if path is None:
            path, _f = QtGui.QFileDialog.getOpenFileName(
                Gui.getMainWindow(), "Trace an image", os.path.expanduser("~"),
                "Images (*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff);;All files (*)")
            if not path:
                return
        try:
            gray = trace_image.load_gray(path)
        except Exception as e:
            _error("Trace Image", e)
            return
        h, w = gray.shape
        d = WizardDialog(self.menu, "Dark areas of the image become closed shapes (outlines inside outlines are "
                         "holes and islands). Pocket, V-carve or contour them with the usual wizards.", job)
        d.add_len("width", "Width:", 100.0, "Width of the traced artwork; the height follows the image",
                  minimum=0.1)
        d.add_len("x", "X position:", 0.0)
        d.add_len("y", "Y position:", 0.0)
        d.add_pct("threshold", "Threshold:", 50, "Pixels darker than this are traced")
        d.add_check("invert", "Invert (trace the light areas)")
        d.add_pct("despeckle", "Ignore specks smaller than (px):", 4, "Outlines enclosing fewer pixels are dropped")
        d.fields["despeckle"][1].setSuffix(" px")
        d.fields["despeckle"][1].setRange(0.0, 10000.0)
        d.add_combo("smooth", "Smoothing:", [("Normal", 0.8), ("Fine (more points)", 0.4),
                                             ("Smooth (fewer points)", 1.5)])
        info = QtGui.QLabel("")
        info.setWordWrap(True)
        d.form.addRow(info)
        d.trace_info = info

        def update():
            try:
                loops, scale = trace_image.trace(
                    trace_image.mask_from_gray(gray, d.v("threshold") / 100.0, d.v("invert")),
                    d.v("width"), d.v("despeckle"), d.v("smooth"))
                info.setText("{} x {} px image, {} outline(s), {:.1f} x {:.1f} {}".format(
                    w, h, len(loops), d.um.mm_to_display(d.v("width")),
                    d.um.mm_to_display(d.v("width") * h / max(w, 1)), d.um.get_unit_label().strip()))
            except Exception as e:
                info.setText("Preview failed: {}".format(e))

        for key in ("threshold", "despeckle", "width"):
            d.fields[key][1].valueChanged.connect(lambda *_a: update())
        d.fields["invert"][1].toggled.connect(lambda *_a: update())
        d.fields["smooth"][1].currentIndexChanged.connect(lambda *_a: update())
        d.finish()
        update()
        if not d.exec_():
            return
        try:
            feat, n = trace_image.make_trace_feature(
                App.ActiveDocument, path, d.v("width"), d.v("threshold") / 100.0, d.v("invert"), d.v("despeckle"),
                d.v("smooth"), (d.v("x"), d.v("y")))
            App.Console.PrintMessage("FreeShapeoko: traced {} outline(s) from {}\n".format(n, os.path.basename(path)))
            Gui.Selection.clearSelection()
            Gui.Selection.addSelection(feat)
            return feat
        except Exception as e:
            _error("Trace Image", e)


class TextureCommand(_Base):
    menu = "Texture..."
    tip = "Decorative texture across the selected area: hand-tooled scoops or wavy grooves, with a ball-end " \
          "or V-bit (like Carbide Create Pro's Texture toolpath). Select a Texture toolpath to edit it."
    icon = "Texture.svg"

    def Activated(self):
        job = cam_ops.find_job()
        sel = Gui.Selection.getSelection()
        if not sel:
            QtGui.QMessageBox.information(
                None, self.menu, "Select closed shapes to texture, or a Texture toolpath to edit it.")
            return
        self.run(job, sel)

    def run(self, job, sel):
        editing = cam_ops.texture_op(sel)
        fallback_note = None
        if editing is not None:
            settings, fallback_note = cam_ops.read_texture_settings(editing)
            sources = list(settings.get("sources") or [])
            if not sources:
                QtGui.QMessageBox.warning(
                    None, "Edit Texture", "The shapes this texture was made from no longer exist.")
                return
            title = "Edit Texture"
            intro = ("Reopens the settings for this Texture toolpath and rebuilds it in place. "
                     "Cancel leaves the toolpath unchanged.")
        else:
            sources = list(sel)
            settings = {
                "pattern": "scoops", "depth": 1.0, "spacing": 2.5, "stroke": 12.0,
                "randomness": 0.5, "angle": 0.0, "seed": 1, "feed": None, "plunge": None,
                "tool": None,
            }
            title = self.menu
            intro = ("Covers the selected closed shapes with a decorative texture: rows of short "
                     "scoops (hand-tooled look) or continuous wavy grooves. The bit stays inside the outline. "
                     "Change the seed for a different pattern. Select a Texture toolpath and run this "
                     "command again to edit it.")
        if fallback_note:
            App.Console.PrintMessage(fallback_note + "\n")
        default_part = "101"
        if settings.get("tool") and settings["tool"].get("part_number"):
            default_part = settings["tool"].get("part_number")
        d = WizardDialog(title, intro, job)
        d.add_combo("pattern", "Pattern:", [("Scoops (hand-tooled)", "scoops"), ("Waves (wavy grooves)", "waves")])
        box = d.fields["pattern"][1]
        for i in range(box.count()):
            if box.itemData(i) == settings.get("pattern"):
                box.setCurrentIndex(i)
                break
        d.add_tool("bit", "Bit:", ("BallEnd", "EndMill", "VBit"), default_part, primary=True)
        d.add_len("depth", "Depth:", settings.get("depth", 1.0), "Deepest point of a scoop or groove", minimum=0.01)
        d.add_len("spacing", "Row spacing:", settings.get("spacing", 2.5), "Distance between rows", minimum=0.1)
        d.add_len("stroke", "Scoop length / wavelength:", settings.get("stroke", 12.0),
                  "Length of one scoop, or of one full wave", minimum=0.5)
        d.add_pct("random", "Randomness:", float(settings.get("randomness", 0.0)) * 100.0,
                  "0 % = regular rows, 100 % = very irregular")
        d.fields["random"][1].setRange(0.0, 100.0)
        d.add_pct("angle", "Row angle:", settings.get("angle", 0.0), "Direction of the rows")
        d.fields["angle"][1].setRange(-180.0, 180.0)
        d.fields["angle"][1].setSuffix(" \u00b0")
        d.add_pct("seed", "Pattern seed:", settings.get("seed", 1), "Another number gives another random pattern")
        d.fields["seed"][1].setRange(0.0, 99999.0)
        d.fields["seed"][1].setSuffix("")
        d.add_feeds()
        d.finish()
        if editing is not None and settings.get("feed") and settings.get("plunge"):
            d.feed.setValue(feeds_speeds.feed_to_display(d.um, settings["feed"]))
            d.plunge.setValue(feeds_speeds.feed_to_display(d.um, settings["plunge"]))
        if not d.exec_():
            return
        try:
            feed, plunge = d.feeds()
            doc = job.Document
            verb = "updated" if editing is not None else "created"
            doc.openTransaction("Edit Texture" if editing is not None else "Texture")
            try:
                if editing is not None:
                    op, _n = cam_ops.rebuild_texture(
                        job, editing, sources, d.tool("bit"), d.v("depth"), d.v("spacing"), d.v("stroke"),
                        d.v("random") / 100.0, d.v("angle"), int(d.v("seed")),
                        feed=feed, plunge=plunge, pattern=d.v("pattern"))
                else:
                    op, _n = cam_ops.create_texture(
                        job, sources, d.tool("bit"), d.v("depth"), d.v("spacing"), d.v("stroke"),
                        d.v("random") / 100.0, d.v("angle"), int(d.v("seed")),
                        feed=feed, plunge=plunge, pattern=d.v("pattern"))
                doc.commitTransaction()
            except Exception:
                doc.abortTransaction()
                raise
            _done([op], verb=verb)
            return op
        except Exception as e:
            _error("Texture", e)


class AddTextCommand(_Base):
    menu = "Add Text..."
    tip = "Add text on the stock top for V-carving or pocketing"
    icon = "AddText.svg"
    needs_selection = False

    def IsActive(self):
        return App.ActiveDocument is not None

    def run(self, job, sel):
        d = WizardDialog(self.menu, "Creates filled letters on the stock top (Z 0). Optionally carve or pocket "
                         "them right away, or choose None and run a wizard later.", job)
        d.add_line("text", "Text:", "Hello")
        d.add_len("size", "Letter height:", 25.4, minimum=0.0)
        d.add_len("x", "X position:", 10.0)
        d.add_len("y", "Y position:", 10.0)
        d.add_font("font", "Font:", cam_ops.default_font())
        mode = d.add_combo("mode", "Create toolpath now:", [
            ("None (text only)", "none"),
            ("V-Carve", "vcarve"),
            ("Flat-bottom V-Carve", "flat_vcarve"),
            ("Pocket", "pocket"),
        ])
        if job is not None:
            mode.setCurrentIndex(1)  # V-Carve
            d.add_tool("vbit", "V-bit:", ("VBit",), "301", primary=True)
            d.add_tool("flat", "End mill:", ("EndMill",), "102")
            d.add_len("depth", "Max depth:", 3.0, "Depth of the carve or pocket", minimum=0.0)
            d.add_len("stepdown", "Stepdown:", 1.0, minimum=0.0)
            d.add_len("wall_step", "Wall pass stepdown:", 1.0,
                      "Depth between V-bit contour passes along the wall (flat-bottom only)",
                      minimum=0.0)
            d.add_feeds()
        else:
            mode.setEnabled(False)
            note = QtGui.QLabel("Create a job (New Project) first to add a toolpath now.")
            note.setWordWrap(True)
            d.form.addRow(note)

        def sync_mode():
            if job is None:
                return
            m = d.v("mode")
            has = m not in (None, "none")
            d.set_row_visible("vbit", m in ("vcarve", "flat_vcarve"))
            d.set_row_visible("flat", m in ("flat_vcarve", "pocket"))
            d.set_row_visible("depth", has)
            d.set_row_visible("stepdown", m in ("flat_vcarve", "pocket"))
            d.set_row_visible("wall_step", m == "flat_vcarve")
            d.set_feeds_visible(has)
            if m == "pocket":
                d.primary = "flat"
                d._tool_changed("flat")
            elif m in ("vcarve", "flat_vcarve"):
                d.primary = "vbit"
                d._tool_changed("vbit")

        mode.currentIndexChanged.connect(lambda _i: sync_mode())
        d.finish()
        sync_mode()
        if not d.exec_():
            return
        try:
            font_file = d.v("font")
            if not font_file or not os.path.isfile(font_file):
                raise RuntimeError("Choose a font from the list, or Browse for a .ttf, .otf or .ttc file")
            ss = cam_ops.make_text(App.ActiveDocument, d.v("text"), d.v("size"), font_file, d.v("x"), d.v("y"))
            fonts.remember_font(font_file)
            Gui.Selection.clearSelection()
            Gui.Selection.addSelection(ss)
            toolpath_mode = d.v("mode")
            if toolpath_mode and toolpath_mode != "none":
                if job is None:
                    raise RuntimeError("Create a job first (New Project) before adding a toolpath")
                feed, plunge = d.feeds()
                ops = cam_ops.create_text_toolpath(
                    job, ss, toolpath_mode,
                    vbit=d.tool("vbit") if "vbit" in d.tool_boxes else None,
                    flat_tool=d.tool("flat") if "flat" in d.tool_boxes else None,
                    depth_mm=d.v("depth"),
                    stepdown_mm=d.v("stepdown") if "stepdown" in d.fields else None,
                    wall_stepdown_mm=d.v("wall_step") if "wall_step" in d.fields else 1.0,
                    feed=feed, plunge=plunge)
                cam_ops.prune_invalid_operations(job)
                job.Document.recompute()
                _done(ops)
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
Gui.addCommand("FreeShapeoko_Chamfer", ChamferCommand())
Gui.addCommand("FreeShapeoko_TextOnPath", TextOnPathCommand())
Gui.addCommand("FreeShapeoko_TraceImage", TraceImageCommand())
Gui.addCommand("FreeShapeoko_Texture", TextureCommand())
Gui.addCommand("FreeShapeoko_3DRoughWizard", Rough3DCommand())
Gui.addCommand("FreeShapeoko_3DFinishWizard", Finish3DCommand())
