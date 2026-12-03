"""Import Carbide Create (.c2d) projects: stock, vectors and toolpaths (see c2d_import.py)."""

# SPDX-License-Identifier: LGPL-2.1-or-later

import os
import sys

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtGui

import freeshapeoko_path
if freeshapeoko_path.mod_path() not in sys.path:
    sys.path.insert(0, freeshapeoko_path.mod_path())

import c2d
import c2d_import
import cam_ops


class C2DImportDialog(QtGui.QDialog):
    def __init__(self, path, data, has_job, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Import Carbide Create Project")
        lay = QtGui.QVBoxLayout(self)
        head = QtGui.QLabel("<h3>{}</h3>".format(os.path.basename(path)))
        lay.addWidget(head)
        box = QtGui.QPlainTextEdit(c2d.summary(data))
        box.setReadOnly(True)
        box.setMinimumHeight(140)
        lay.addWidget(box)
        self.into_job = QtGui.QRadioButton("Add to the current job")
        self.new_job = QtGui.QRadioButton("New project with the file's stock size")
        lay.addWidget(self.new_job)
        lay.addWidget(self.into_job)
        self.into_job.setEnabled(has_job)
        (self.into_job if has_job else self.new_job).setChecked(True)
        self.toolpaths = QtGui.QCheckBox("Create toolpaths (contours, pockets, V-carves) as operations")
        self.toolpaths.setChecked(True)
        self.toolpaths.setToolTip("Contour tabs come in as a Tag dressup; drilling and engraving toolpaths are not "
                                  "imported; the vectors always are")
        lay.addWidget(self.toolpaths)
        bb = QtGui.QDialogButtonBox(QtGui.QDialogButtonBox.Ok | QtGui.QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.resize(560, 420)


class ImportC2DCommand:
    def GetResources(self):
        return {"Pixmap": freeshapeoko_path.resource_path("Resources", "icons", "ImportC2D.svg"),
                "MenuText": "Import Carbide Create (.c2d)...",
                "ToolTip": "Import a Carbide Create project: stock size, vectors and contour, pocket and "
                           "V-carve toolpaths"}

    def IsActive(self):
        return True

    def Activated(self):
        path, _flt = QtGui.QFileDialog.getOpenFileName(
            Gui.getMainWindow(), "Import Carbide Create project", os.path.expanduser("~"),
            "Carbide Create projects (*.c2d);;All files (*)")
        if path:
            run(path)


def run(path, parent=None):
    parent = parent or Gui.getMainWindow()
    try:
        data = c2d.load(path)
    except Exception as e:
        QtGui.QMessageBox.warning(parent, "Import Carbide Create", "Could not read the file:\n{}".format(e))
        return None
    job = cam_ops.find_job()
    d = C2DImportDialog(path, data, job is not None, parent)
    if not d.exec_():
        return None
    try:
        rep = c2d_import.import_c2d(path, doc=App.ActiveDocument if d.into_job.isChecked() else None,
                                    job=job if d.into_job.isChecked() else None,
                                    make_toolpaths=d.toolpaths.isChecked(), new_job=d.new_job.isChecked())
    except Exception as e:
        QtGui.QMessageBox.critical(parent, "Import Carbide Create", "Import failed:\n{}".format(e))
        return None
    try:
        App.setActiveDocument(rep["doc"].Name)
        Gui.SendMsgToActiveView("ViewFit")
    except Exception:
        pass
    msg = "Imported {} vector(s) and {} operation(s).".format(len(rep["vectors"]), len(rep["ops"]))
    if rep["warnings"]:
        msg += "\n\nNot imported / check:\n- " + "\n- ".join(rep["warnings"])
    App.Console.PrintMessage("FreeShapeoko: " + msg.replace("\n", " ") + "\n")
    QtGui.QMessageBox.information(parent, "Import Carbide Create", msg)
    return rep


Gui.addCommand("FreeShapeoko_ImportC2D", ImportC2DCommand())
