"""Dogbone Corners... (Contour/Pocket row, after Rest Machining): dogbone or T-bone cuts in the inside
corners of the selected profile / pocket toolpaths, so square parts fit. Logic: dogbone.py (FreeCAD CAM's
Dogbone dressup).

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import sys

import FreeCADGui as Gui
from PySide import QtGui

import freeshapeoko_path
sys.path.insert(0, freeshapeoko_path.mod_path())

import cam_ops
import dogbone
from commands.advanced_wizards import WizardDialog, _error, _icon


def selected_ops(job, sel):
    return [o for o in sel if o in job.Operations.Group and dogbone.can_dress(o)]


class DogboneCommand:
    menu = "Dogbone Corners..."
    tip = ("Dogbone or T-bone cuts in the inside corners of the selected profile and pocket toolpaths, "
           "so square-cornered parts fit into them")

    def GetResources(self):
        return {"Pixmap": _icon("Dogbone.svg"), "MenuText": self.menu, "ToolTip": self.tip}

    def IsActive(self):
        return cam_ops.find_job() is not None

    def Activated(self):
        self.run(cam_ops.find_job(), Gui.Selection.getSelection())

    def dialog(self, job, ops):
        d = WizardDialog(self.menu, "Adds a small extra cut in each inside corner of {} toolpath(s): {}. "
                         "Dogbones cut diagonally into the corner; T-bones run along one side (less visible "
                         "from the face).".format(len(ops), ", ".join(o.Label for o in ops)), job)
        d.add_combo("style", "Corner style:", [(label, key) for key, label, _c in dogbone.STYLES])
        d.add_combo("length", "Cut length:", [(label, key) for key, label, _c in dogbone.LENGTHS])
        d.add_len("custom", "Custom length:", 1.0, "Used when Cut length is Custom", minimum=0.0)
        return d

    def run(self, job, sel):
        ops = selected_ops(job, sel)
        if not ops:
            QtGui.QMessageBox.information(None, self.menu, "Select one or more profile or pocket toolpaths "
                                          "(in the job's Operations) first.")
            return None
        d = self.dialog(job, ops)
        d.finish()
        if not d.exec_():
            return None
        try:
            job.Document.openTransaction("Dogbone corners")
            out = [dogbone.add_dogbones(job, op, d.v("style"), d.v("length"), d.v("custom")) for op in ops]
            job.Document.commitTransaction()
            Gui.Selection.clearSelection()
            for o in out:
                Gui.Selection.addSelection(o)
            try:
                Gui.getMainWindow().statusBar().showMessage(
                    "Dogbones: {} corner cut(s) on {} toolpath(s)".format(sum(dogbone.bone_count(o) for o in out),
                                                                          len(out)), 6000)
            except Exception:
                pass
            return out
        except Exception as e:
            job.Document.abortTransaction()
            _error(self.menu, e)
            return None


Gui.addCommand("FreeShapeoko_Dogbone", DogboneCommand())
