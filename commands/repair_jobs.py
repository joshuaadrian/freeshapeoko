"""Repair Shapeoko Jobs command: fix missing stock and unusable models."""

# SPDX-License-Identifier: LGPL-2.1-or-later

import os
import FreeCAD as App
import FreeCADGui as Gui

import freeshapeoko_path
import job_setup


class RepairJobsCommand:
    """Repair missing or invalid stock on Path Jobs in the current document."""

    def GetResources(self):
        icon_path = freeshapeoko_path.resource_path(
            "Resources", "icons", "SetupSheet.svg",
        )
        if not os.path.exists(icon_path):
            icon_path = freeshapeoko_path.resource_path(
                "Resources", "icons", "FreeShapeoko.svg",
            )
        return {
            "Pixmap": icon_path,
            "MenuText": "Repair Shapeoko Jobs",
            "ToolTip": "Fix missing or invalid stock and unusable models on jobs in the current document",
        }

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        doc = App.ActiveDocument
        if doc is None:
            return
        count = job_setup.repair_document_jobs(doc)
        message = (
            "Repaired %s job(s). Check the Report view for details." % count
            if count else
            "No jobs needed repair."
        )
        try:
            import stock_grid
            if stock_grid.refresh(doc):       # only a document that already has a grid, and only if the stock changed
                message += " The grid and rulers were redrawn for the stock."
        except Exception as exc:
            App.Console.PrintLog("FreeShapeoko: could not redraw the grid: %s\n" % exc)
        App.Console.PrintMessage("FreeShapeoko: %s\n" % message)
        try:
            from PySide import QtGui
            QtGui.QMessageBox.information(None, "Repair Shapeoko Jobs", message)
        except Exception:
            pass


if hasattr(Gui, "addCommand"):
    Gui.addCommand("FreeShapeoko_RepairJobs", RepairJobsCommand())
