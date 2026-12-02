"""V-Carve Inlay... (Tools toolbar, after Flat-bottom V-Carve).

Select the design (closed sketches, text, SVG paths, faces) and set the V-bit, the flat (pocket) depth and
the glue gap; the male start depth follows (flat depth - glue gap) and can be typed instead. Creates the
female pocket toolpaths on the design and a mirrored male (plug) beside it, or in the same place for a
separate board. The maths is in inlay.py.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import sys

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtGui

import freeshapeoko_path
sys.path.insert(0, freeshapeoko_path.mod_path())

import cam_ops
import inlay
from commands.advanced_wizards import WizardDialog, _done, _error, _icon


class InlayCommand:
    menu = "V-Carve Inlay..."
    tip = ("Make a V-carve inlay from one design: the female pocket and the mirrored male plug, with start depth, "
           "glue gap and flat depth worked out so the plug seats")

    def GetResources(self):
        return {"Pixmap": _icon("Inlay.svg"), "MenuText": self.menu, "ToolTip": self.tip}

    def IsActive(self):
        return cam_ops.find_job() is not None

    def Activated(self):
        job = cam_ops.find_job()
        sel = Gui.Selection.getSelection()
        if not sel:
            QtGui.QMessageBox.information(None, self.menu, "Select the closed shapes or text of the design first.")
            return
        self.run(job, sel)

    def dialog(self, job):
        d = WizardDialog(self.menu, "Female: the design V-carved with a flat bottom. Male: the design mirrored and "
                         "carved around, starting at the male start depth. Glued in, the plug's top sits at the start "
                         "depth, leaving the glue gap under it; plane off what stands proud.", job)
        d.add_tool("vbit", "V-bit:", ("VBit",), inlay.DEFAULTS["vbit"], primary=True)
        d.add_tool("flat", "Flat-area end mill:", ("EndMill",), inlay.DEFAULTS["flat_tool"])
        d.add_len("flat_depth", "Flat depth (pocket):", 3.0, "Depth of the female pocket's flat bottom", minimum=0.0)
        d.add_len("glue_gap", "Glue gap:", inlay.DEFAULTS["glue_gap"], "Space left under the plug", minimum=0.0)
        d.add_len("start_depth", "Male start depth:", 2.5, "Flat depth minus glue gap (edit either)", minimum=0.0)
        d.add_len("male_depth", "Male depth:", 3.0, "How deep the plug is cut (stands proud by male depth - start)",
                  minimum=0.0)
        d.add_combo("placement", "Male:", [("Beside the design (same board)", "beside"),
                                           ("Same position (separate board)", "same")])
        info = QtGui.QLabel()
        info.setWordWrap(True)
        d.form.addRow(info)
        d.inlay_info = info
        fd, gg, sd, md = (d.fields[k][1] for k in ("flat_depth", "glue_gap", "start_depth", "male_depth"))
        busy = []

        def sync(changed):
            if busy:
                return
            busy.append(1)
            try:
                if changed == "start":
                    gg.setValue(max(0.0, fd.value() - sd.value()))
                else:
                    sd.setValue(max(0.0, fd.value() - gg.value()))
                try:
                    _f, start, gap, male, proud = inlay.depths(self.settings(d))
                    info.setText("Plug top {} below the surface, glue gap {}, stands proud {}.".format(
                        *[d.um.format_length(v) if hasattr(d.um, "format_length") else "%.2f mm" % v
                          for v in (start, gap, proud)]))
                except ValueError as e:
                    info.setText(str(e))
            finally:
                busy.pop()
        fd.valueChanged.connect(lambda *_a: sync("flat"))
        gg.valueChanged.connect(lambda *_a: sync("gap"))
        sd.valueChanged.connect(lambda *_a: sync("start"))
        md.valueChanged.connect(lambda *_a: sync("male"))
        sync("flat")
        return d

    def settings(self, d):
        return {"flat_depth": d.v("flat_depth"), "start_depth": d.v("start_depth"), "male_depth": d.v("male_depth"),
                "placement": d.v("placement")}

    def run(self, job, sel):
        d = self.dialog(job)
        d.finish()
        if not d.exec_():
            return
        try:
            female, male, objs, info = inlay.build(job, sel, self.settings(d), vbit=d.tool("vbit"),
                                                   flat_tool=d.tool("flat"))
            if not info["fits_stock"]:
                QtGui.QMessageBox.warning(None, self.menu, "The male (plug) does not fit on the stock beside the "
                                          "design. Make the stock bigger or choose 'Same position' and cut it on "
                                          "a separate board.")
            App.Console.PrintMessage("FreeShapeoko: inlay - female {} toolpath(s), male {} toolpath(s); start {:.2f} mm, "
                                     "glue gap {:.2f} mm\n".format(len(female), len(male), info["start_depth"],
                                                                   info["glue_gap"]))
            _done(female + male)
        except Exception as e:
            _error(self.menu, e)


Gui.addCommand("FreeShapeoko_Inlay", InlayCommand())
