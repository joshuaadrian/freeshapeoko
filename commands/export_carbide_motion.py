"""Export to Carbide Motion... (Tools row and menu, after Post G-code): save one .nc file with all the
job's toolpaths in order, in Carbide Motion's form, to any folder (last one remembered), then optionally
open it in Carbide Motion. Logic: carbide_motion.py.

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
import carbide_motion
from commands.advanced_wizards import _error, _icon


class ExportCarbideMotionCommand:
    menu = "Export to Carbide Motion..."
    tip = ("Save one .nc file with every toolpath in order (tool changes, stock and zero for Carbide Motion) "
           "to any folder, then open it in Carbide Motion if it's on this Mac")

    def GetResources(self):
        return {"Pixmap": _icon("ExportCarbideMotion.svg"), "MenuText": self.menu, "ToolTip": self.tip}

    def IsActive(self):
        return cam_ops.find_job() is not None

    def choose_path(self, job):
        path, _f = QtGui.QFileDialog.getSaveFileName(Gui.getMainWindow(), "Export to Carbide Motion",
                                                     carbide_motion.default_path(job),
                                                     "Carbide Motion G-code (*.nc);;All files (*)")
        return path

    def preflight_ok(self, job):
        try:
            from commands.post_gcode import PostGcodeCommand
            warnings = PostGcodeCommand()._preflight_check(job)
        except Exception:
            warnings = []
        if not warnings:
            return True
        msg = "Preflight check found:\n\n" + "\n".join("\u2022 " + w for w in warnings) + "\n\nExport anyway?"
        return QtGui.QMessageBox.question(None, self.menu, msg, QtGui.QMessageBox.Yes | QtGui.QMessageBox.No,
                                          QtGui.QMessageBox.No) == QtGui.QMessageBox.Yes

    def Activated(self):
        self.run(cam_ops.find_job())

    def run(self, job, path=None, runner=None, platform=None, exists=None, post=None):
        if not self.preflight_ok(job):
            return None
        path = path or self.choose_path(job)
        if not path:
            return None
        if not os.path.splitext(path)[1]:
            path += ".nc"
        try:
            path, info = carbide_motion.export(job, path, **({"post": post} if post else {}))
        except Exception as e:
            _error(self.menu, e)
            return None
        try:
            import workflow
            workflow.mark_posted(job, path)
        except Exception:
            pass
        try:
            from machine import settings as _msettings
            _msettings.set_last_file(path)
        except Exception:
            pass
        res = {"path": path, "ops": len(info["ops"]), "opened": False, "message": "Saved " + path}
        kw = {k: v for k, v in (("runner", runner), ("platform", platform), ("exists", exists)) if v is not None}
        app_kw = {k: v for k, v in kw.items() if k in ("platform", "exists")}
        if carbide_motion.app_installed(**app_kw):
            ask = QtGui.QMessageBox.question(
                None, self.menu, "Saved {} ({} toolpaths).\n\nOpen it in Carbide Motion now?".format(
                    os.path.basename(path), len(info["ops"])),
                QtGui.QMessageBox.Yes | QtGui.QMessageBox.No, QtGui.QMessageBox.Yes)
            if ask == QtGui.QMessageBox.Yes:
                res["opened"], res["message"] = carbide_motion.open_in_app(path, **kw)
                if not res["opened"]:
                    QtGui.QMessageBox.warning(None, self.menu, res["message"])
        else:
            res["message"] = "Saved {} ({} toolpaths). Carbide Motion isn't on this computer - open the file " \
                             "there on the machine's computer.".format(path, len(info["ops"]))
        App.Console.PrintMessage("FreeShapeoko: {}\n".format(res["message"]))
        try:
            Gui.getMainWindow().statusBar().showMessage(res["message"], 8000)
        except Exception:
            pass
        return res


Gui.addCommand("FreeShapeoko_ExportCarbideMotion", ExportCarbideMotionCommand())
