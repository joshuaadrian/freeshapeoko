"""Two-Sided Setup... and Flip to Side 1 / 2 (Tools toolbar, after Rotary Setup).

Two-Sided Setup: flip axis (X: top-to-bottom, Y: left-to-right), alignment pin holes (diameter, distance
from the stock ends, depth into the spoilboard, bit) drilled on the flip line; mirrored side 2 copies of the
selected shapes; selected toolpaths can be marked as side 2. Flip Side switches which side's toolpaths are
active, so Post writes one side at a time (the pins are cut with both). Logic: two_sided.py.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import sys

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtGui

import freeshapeoko_path
sys.path.insert(0, freeshapeoko_path.mod_path())

import cam_ops
import select_move
import two_sided
from commands.advanced_wizards import WizardDialog, _error, _icon


def _status(text):
    try:
        Gui.getMainWindow().statusBar().showMessage(text, 6000)
    except Exception:
        pass


class TwoSidedCommand:
    menu = "Two-Sided Setup..."
    tip = ("Machine both faces of a board: alignment pin holes on the flip line, mirrored side 2 shapes, and "
           "side 1 / side 2 toolpaths posted separately")

    def GetResources(self):
        return {"Pixmap": _icon("TwoSided.svg"), "MenuText": self.menu, "ToolTip": self.tip}

    def IsActive(self):
        return cam_ops.find_job() is not None

    def Activated(self):
        self.run(cam_ops.find_job(), Gui.Selection.getSelection())

    def dialog(self, job, shapes, ops):
        d = WizardDialog(self.menu, "Pins are drilled on the flip line through the stock into the spoilboard. "
                         "Cut side 1, flip the board over the flip line onto dowels in the pin holes, then "
                         "use Flip Side and post side 2.", job)
        d.add_combo("axis", "Flip the board:", [("Left-to-right (about the Y axis)", "y"),
                                                ("Top-to-bottom (about the X axis)", "x")])
        d.add_check("pins", "Drill alignment pin holes", True)
        d.add_tool("bit", "Pin hole bit:", ("EndMill",), "201", primary=True)
        d.add_len("pin_dia", "Pin diameter:", 6.35, "Dowel diameter (a helix when bigger than the bit)", minimum=0.0)
        d.add_len("offset", "Pin distance from stock ends:", 12.7, "Along the flip line", minimum=0.0)
        d.add_len("spoil", "Depth into spoilboard:", 3.0, minimum=0.0)
        d.add_check("mirror", "Make mirrored side 2 copies of the {} selected shape(s)".format(len(shapes)),
                    bool(shapes))
        d.add_check("mark", "Mark the {} selected toolpath(s) as side 2".format(len(ops)), bool(ops))
        if not shapes:
            d.fields["mirror"][1].setEnabled(False)
        if not ops:
            d.fields["mark"][1].setEnabled(False)
        return d

    def run(self, job, sel):
        shapes = [o for o in sel if select_move.is_design_object(o, job)]
        ops = [o for o in sel if hasattr(o, "Path") and o in job.Operations.Group]
        d = self.dialog(job, shapes, ops)
        d.finish()
        if not d.exec_():
            return None
        doc = job.Document
        try:
            out = {"pins": None, "side2": [], "marked": []}
            axis = d.v("axis")
            if d.v("pins"):
                pin_dia = d.v("pin_dia")
                pins = two_sided.pin_positions(two_sided.stock_box(job), axis, d.v("offset"))
                clash = two_sided.pins_clear_of(pins, pin_dia, select_move.design_objects(doc, job))
                if clash:
                    QtGui.QMessageBox.warning(None, self.menu, "The pin holes cut into: {}. Move the design or change "
                                              "the pin distance.".format(", ".join(o.Label for o in clash)))
                out["pins"], _p = two_sided.create_pins(job, axis, pin_dia, d.v("offset"), d.v("spoil"), d.tool("bit"))
            if d.v("mirror") and shapes:
                out["side2"] = two_sided.make_side2_shapes(doc, shapes, axis, two_sided.stock_box(job))
            if d.v("mark"):
                for op in ops:
                    two_sided.tag_side(op, 2)
                    out["marked"].append(op)
            for op in job.Operations.Group:
                if op is not out["pins"] and two_sided.SIDE_PROP not in op.PropertiesList:
                    two_sided.tag_side(op, 1)
            two_sided.set_active_side(job, 1)
            Gui.Selection.clearSelection()
            for o in out["side2"] or ([out["pins"]] if out["pins"] else []):
                Gui.Selection.addSelection(o)
            _status("Two-sided: side 1 active. Toolpaths you make on the side 2 shapes: select them, run "
                    "Two-Sided Setup again and tick 'Mark as side 2'.")
            return out
        except Exception as e:
            _error(self.menu, e)
            return None


class FlipSideCommand:
    menu = "Flip Side (1 / 2)"
    tip = "Switch which side of a two-sided job is active: Post and Simulate then use that side's toolpaths"

    def GetResources(self):
        return {"Pixmap": _icon("FlipSide.svg"), "MenuText": self.menu, "ToolTip": self.tip}

    def IsActive(self):
        return cam_ops.find_job() is not None

    def Activated(self):
        job = cam_ops.find_job()
        side = 2 if two_sided.active_side(job) == 1 else 1
        on, off = two_sided.set_active_side(job, side)
        _status("Side {} active: {} toolpath(s) on, {} off".format(side, len(on), len(off)))
        App.Console.PrintMessage("FreeShapeoko: side {} active ({} on, {} off)\n".format(side, len(on), len(off)))
        return side


Gui.addCommand("FreeShapeoko_TwoSided", TwoSidedCommand())
Gui.addCommand("FreeShapeoko_FlipSide", FlipSideCommand())
