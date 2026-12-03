"""Nest Parts... (Edit row, after Centre in Stock): pack the selected flat parts onto the stock with a gap
between them, a margin round the edge and a rotation step. Logic: nesting.py.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import sys

import FreeCADGui as Gui
from PySide import QtGui

import freeshapeoko_path
sys.path.insert(0, freeshapeoko_path.mod_path())

import cam_ops
import nesting
import select_move
from commands.advanced_wizards import WizardDialog, _error, _icon


class NestCommand:
    menu = "Nest Parts..."
    tip = "Pack the selected flat parts onto the stock, with a gap between parts, a margin and rotation steps"

    def GetResources(self):
        return {"Pixmap": _icon("Nest.svg"), "MenuText": self.menu, "ToolTip": self.tip}

    def IsActive(self):
        return cam_ops.find_job() is not None

    def Activated(self):
        job = cam_ops.find_job()
        sel = Gui.Selection.getSelection()
        if not sel:
            sel = select_move.design_objects(job.Document, job)
        self.run(job, sel)

    def dialog(self, job, parts):
        d = WizardDialog(self.menu, "Packs {} part(s) onto the stock, biggest first. True shape lets parts sit in "
                         "each other's notches and holes; Bounding box packs their outline boxes. "
                         "Toolpaths follow parts that only move; re-make the toolpaths of parts that get "
                         "turned.".format(len(parts)), job)
        d.add_combo("mode", "Nest by:", [("True shape (outline)", "shape"), ("Bounding box", "box")])
        d.add_len("spacing", "Gap between parts:", 6.35, "At least the bit diameter for cut-out profiles",
                  minimum=0.0)
        d.add_len("margin", "Margin from the stock edge:", 6.35, minimum=0.0)
        d.add_combo("rotation", "Rotation:", [("90° steps", 90.0), ("45° steps", 45.0), ("15° steps", 15.0),
                                              ("180° only (flip end for end)", 180.0), ("Don't rotate", 0.0)])
        return d

    def run(self, job, sel):
        parts = select_move.movers([o for o in sel if select_move.is_design_object(o, job)])
        if not parts:
            QtGui.QMessageBox.information(None, self.menu, "Select the parts to nest first.")
            return None
        d = self.dialog(job, parts)
        d.finish()
        if not d.exec_():
            return None
        try:
            box = job.Stock.Shape.BoundBox
            plan, unplaced = nesting.plan(parts, box, d.v("spacing"), d.v("margin"), d.v("rotation"),
                                          mode=d.v("mode"))
            rotated = nesting.apply(job.Document, plan, "Nest parts")
            if unplaced:
                QtGui.QMessageBox.warning(None, self.menu, "{} part(s) did not fit and were left where they were: "
                                          "{}".format(len(unplaced), ", ".join(o.Label for o in unplaced)))
            try:
                Gui.getMainWindow().statusBar().showMessage(
                    "Nested {} part(s), {} turned, {} didn't fit".format(len(plan), len(rotated), len(unplaced)), 6000)
            except Exception:
                pass
            return {"placed": list(plan), "rotated": rotated, "unplaced": unplaced}
        except Exception as e:
            _error(self.menu, e)
            return None


Gui.addCommand("FreeShapeoko_Nest", NestCommand())
