"""Rest Machining... (Tools toolbar, after Rough / Adaptive Clear).

Carbide Create Pro style rest machining: after a pocket or clearing with a large bit, a smaller bit cuts
only what the large bit could not reach (inside corners, narrow slots). Select the earlier toolpath (or
the shapes) and pick the smaller bit.

Two methods:
* "Earlier toolpaths" (default) - FreeCAD CAM's own rest machining: a 2D pocket with UseRestMachining, which
  subtracts the area every earlier toolpath in the job really cleared.
* "One larger bit" - worked out from the shape and the larger bit's diameter + stock to leave (for
  adaptive roughing with stock left on the walls); an Adaptive pass with a finishing profile.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import sys

import FreeCAD as App  # noqa: F401
import FreeCADGui as Gui
from PySide import QtGui

import freeshapeoko_path
sys.path.insert(0, freeshapeoko_path.mod_path())

import cam_ops
from commands.advanced_wizards import WizardDialog, _done, _error, _icon


source_from_selection = cam_ops.rest_source_from_selection
op_depth_mm = cam_ops.op_depth_mm
op_tool = cam_ops.op_library_tool


class RestMachiningCommand:
    menu = "Rest Machining..."
    tip = ("Cut only what a larger bit left: select the earlier pocket / clearing (or the shapes) and pick a "
           "smaller bit; it cleans out the corners and narrow gaps")

    def GetResources(self):
        return {"Pixmap": _icon("RestMachining.svg"), "MenuText": self.menu, "ToolTip": self.tip}

    def IsActive(self):
        return cam_ops.find_job() is not None

    def Activated(self):
        job = cam_ops.find_job()
        sel = Gui.Selection.getSelection()
        if not sel:
            QtGui.QMessageBox.information(None, self.menu, "Select the earlier pocket or clearing toolpath, "
                                          "or the closed shapes, first.")
            return
        self.run(job, sel)

    def dialog(self, job, op):
        d = WizardDialog(self.menu, "Cuts only the material the earlier, larger bit left behind (inside "
                         "corners, narrow gaps). It is added after the toolpaths already in the job.", job)
        d.add_combo("method", "Leftover from:", [
            ("Earlier toolpaths in this job (FreeCAD CAM rest machining)", "cam"),
            ("One larger bit (worked out from its size)", "bit")])
        d.add_tool("small", "Smaller bit:", ("EndMill",), "102", primary=True)
        d.add_tool("big", "Larger bit (for 'One larger bit'):", ("EndMill",), "201")
        big = op_tool(op) if op is not None else None
        if big is not None:
            combo = d.tool_boxes["big"][0]
            for i in range(combo.count()):
                if combo.itemData(i).get("part_number") == big.get("part_number"):
                    combo.setCurrentIndex(i)
        d.add_len("leave", "Stock the larger bit left:", 0.0, "Stock to leave of the earlier pass (walls)",
                  minimum=0.0)
        d.add_len("depth", "Depth:", op_depth_mm(op) if op is not None else 3.0, minimum=0.0)
        d.add_len("stepdown", "Stepdown:", 1.0, minimum=0.0)
        d.add_pct("stepover", "Stepover:", 40)
        d.add_feeds()
        return d

    def build(self, job, shapes, d):
        feed, plunge = d.feeds()
        if d.v("method") == "cam":
            op, _rec, earlier = cam_ops.create_rest_pocket(job, shapes, d.tool("small"), d.v("depth"),
                                                           d.v("stepdown"), d.v("stepover"), feed=feed,
                                                           plunge=plunge)
            return op
        area = cam_ops.face_feature(job.Document, cam_ops.faces_from_objects(shapes), "RestSource")
        if area is None:
            raise RuntimeError("No closed shape in the selection")
        op, _rec = cam_ops.create_rest_pass(job, area, d.tool("small"), d.v("depth"), d.v("stepdown"),
                                            d.v("stepover"), name="RestMachining", rough_tool=d.tool("big"),
                                            rough_stock_to_leave_mm=d.v("leave"), feed=feed, plunge=plunge)
        if op is None:
            raise RuntimeError("The larger bit reaches everything; there is nothing left to cut")
        return op

    def run(self, job, sel):
        shapes, op = source_from_selection(sel)
        if not shapes:
            QtGui.QMessageBox.information(None, self.menu, "No closed shapes in the selection.")
            return
        d = self.dialog(job, op)
        d.finish()
        if not d.exec_():
            return
        try:
            _done([self.build(job, shapes, d)])
        except Exception as e:
            _error(self.menu, e)


Gui.addCommand("FreeShapeoko_RestMachining", RestMachiningCommand())
