"""Setup Sheet... (Tools row, after Post G-code): a printable sheet of the job - stock, work zero,
material, each toolpath's bit, RPM, feeds, depths and estimated time, and the bit change order. Saves HTML
(opens in the browser to print) or PDF. Logic: setup_sheet.py.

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
import setup_sheet
from commands.advanced_wizards import _error, _icon
from units_manager import get_units_manager


def display_units():
    try:
        return "in" if get_units_manager().get_units() == "imperial" else "mm"
    except Exception:
        return "mm"


class SetupSheetCommand:
    menu = "Setup Sheet..."
    tip = ("Printable setup sheet: stock, work zero, each toolpath's bit, feeds, depth and estimated time, "
           "and the bit change order (HTML or PDF)")

    def GetResources(self):
        return {"Pixmap": _icon("SetupSheet.svg"), "MenuText": self.menu, "ToolTip": self.tip}

    def IsActive(self):
        return cam_ops.find_job() is not None

    def Activated(self):
        job = cam_ops.find_job()
        default = setup_sheet.default_path(job)
        path, _f = QtGui.QFileDialog.getSaveFileName(Gui.getMainWindow(), self.menu, default,
                                                     "Web page (*.html);;PDF (*.pdf)")
        if path:
            self.run(job, path)

    def run(self, job, path, open_after=True):
        try:
            units = display_units()
            info = setup_sheet.collect(job)
            text = setup_sheet.render_html(info, units)
            if path.lower().endswith(".pdf"):
                setup_sheet.write_pdf(text, path)
            else:
                if not path.lower().endswith((".html", ".htm")):
                    path += ".html"
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)
            App.Console.PrintMessage("FreeShapeoko: setup sheet written to {} ({} toolpaths, {} bit(s))\n".format(
                path, len(info["ops"]), len(info["changes"])))
            if open_after and os.path.exists(path):
                QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(path))
            return path, info
        except Exception as e:
            _error(self.menu, e)
            return None


Gui.addCommand("FreeShapeoko_SetupSheet", SetupSheetCommand())
