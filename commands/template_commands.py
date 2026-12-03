"""Save Toolpath Template / Apply Toolpath Template (see templates.py).

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import sys

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtGui

import freeshapeoko_path
if freeshapeoko_path.mod_path() not in sys.path:
    sys.path.insert(0, freeshapeoko_path.mod_path())

import cam_ops
import templates

ALL, SKIP = "__all__", "__skip__"


def _icon(name):
    return freeshapeoko_path.resource_path("Resources", "icons", name)


class SaveTemplateDialog(QtGui.QDialog):
    def __init__(self, job, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Save Toolpath Template")
        self.job = job
        self.template = templates.capture(job, job.Document.Label or "Template")
        lay = QtGui.QVBoxLayout(self)
        form = QtGui.QFormLayout()
        self.name = QtGui.QLineEdit(self.template["name"])
        self.note = QtGui.QLineEdit("")
        form.addRow("Template name:", self.name)
        form.addRow("Note:", self.note)
        lay.addLayout(form)
        lay.addWidget(QtGui.QLabel("Toolpaths saved (bits, depths, feeds and settings), with the group of "
                                   "shapes each one uses:"))
        self.ops = QtGui.QListWidget()
        self.ops.addItems(templates.describe(self.template))
        lay.addWidget(self.ops)
        sk = ["%s: %s" % s for s in self.template["skipped"]]
        self.skipped = QtGui.QLabel("Not saved: " + "; ".join(sk) if sk else "")
        self.skipped.setWordWrap(True)
        lay.addWidget(self.skipped)
        self.result = QtGui.QLabel("")
        self.result.setWordWrap(True)
        lay.addWidget(self.result)
        bb = QtGui.QDialogButtonBox(QtGui.QDialogButtonBox.StandardButton.Save |
                                    QtGui.QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.setMinimumSize(560, 360)
        self.resize(560, 380)

    def save(self):
        name = self.name.text().strip()
        if not name:
            raise ValueError("Give the template a name.")
        self.template["name"] = name
        self.template["note"] = self.note.text()
        if not self.template["ops"]:
            raise ValueError("This job has no toolpaths a template can hold.")
        return templates.save(self.template)


class ApplyTemplateDialog(QtGui.QDialog):
    def __init__(self, job, selection, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Apply Toolpath Template")
        self.job = job
        self.selection = [o for o in selection if hasattr(o, "Shape")]
        self.template = None
        lay = QtGui.QVBoxLayout(self)
        row = QtGui.QHBoxLayout()
        row.addWidget(QtGui.QLabel("Template:"))
        self.pick = QtGui.QComboBox()
        for name, path in templates.list_templates():
            self.pick.addItem(name, path)
        self.pick.currentIndexChanged.connect(self.load_current)
        row.addWidget(self.pick, 1)
        self.btn_delete = QtGui.QPushButton("Delete template")
        self.btn_delete.clicked.connect(self.delete_current)
        row.addWidget(self.btn_delete)
        lay.addLayout(row)
        self.info = QtGui.QLabel("")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        self.ops = QtGui.QListWidget()
        lay.addWidget(self.ops)
        lay.addWidget(QtGui.QLabel("Shapes for each group the template used (from your selection):"))
        self.map = QtGui.QTableWidget(0, 2)
        self.map.setHorizontalHeaderLabels(["Template shapes", "Use"])
        self.map.horizontalHeader().setStretchLastSection(True)
        lay.addWidget(self.map)
        bb = QtGui.QDialogButtonBox(QtGui.QDialogButtonBox.StandardButton.Ok |
                                    QtGui.QDialogButtonBox.StandardButton.Cancel)
        bb.button(QtGui.QDialogButtonBox.StandardButton.Ok).setText("Apply")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.load_current()
        self.setMinimumSize(620, 460)
        self.resize(620, 480)

    def load_current(self, *_a):
        self.ops.clear()
        self.map.setRowCount(0)
        path = self.pick.currentData()
        if not path:
            self.template = None
            self.info.setText("No templates yet. Make one with Save Toolpath Template on a finished job.")
            return
        try:
            self.template = templates.load(path)
        except (OSError, ValueError) as e:
            self.template = None
            self.info.setText(str(e))
            return
        t = self.template
        note = " - " + t["note"] if t.get("note") else ""
        self.info.setText("%s%s  (saved %s)" % (t["name"], note, t.get("created", "")))
        self.ops.addItems(templates.describe(t))
        for i, slot in enumerate(t["slots"]):
            self.map.insertRow(i)
            self.map.setItem(i, 0, QtGui.QTableWidgetItem("%d: %s" % (i + 1, slot["label"])))
            c = QtGui.QComboBox()
            c.addItem("All selected shapes", ALL)
            for o in self.selection:
                c.addItem(o.Label, o.Name)
            c.addItem("Skip these toolpaths", SKIP)
            # default: the selected shape in the same position, else all of them
            c.setCurrentIndex(i + 1 if len(t["slots"]) > 1 and i < len(self.selection) else 0)
            if not self.selection:
                c.setCurrentIndex(c.count() - 1)
            self.map.setCellWidget(i, 1, c)

    def mapping(self):
        out = {}
        doc = self.job.Document
        for i in range(self.map.rowCount()):
            v = self.map.cellWidget(i, 1).currentData()
            if v == ALL:
                out[i] = list(self.selection)
            elif v != SKIP:
                out[i] = [doc.getObject(v)]
        return out

    def delete_current(self):
        path = self.pick.currentData()
        if path:
            templates.delete(path)
            self.pick.removeItem(self.pick.currentIndex())

    def apply(self):
        if self.template is None:
            raise ValueError("Pick a template.")
        doc = self.job.Document
        doc.openTransaction("Apply Toolpath Template")
        try:
            made, skipped = templates.apply(self.job, self.template, self.mapping())
            doc.commitTransaction()
        except Exception:
            doc.abortTransaction()
            raise
        return made, skipped


class SaveTemplateCommand:
    def GetResources(self):
        return {"Pixmap": _icon("TemplateSave.svg"), "MenuText": "Save Toolpath Template...",
                "ToolTip": "Save this job's toolpaths (bits, depths, feeds and settings) as a template to use on "
                           "other designs"}

    def IsActive(self):
        job = cam_ops.find_job()
        return job is not None and bool(job.Operations.Group)

    def Activated(self):
        job = cam_ops.find_job()
        if job is None:
            return
        d = SaveTemplateDialog(job, Gui.getMainWindow())
        if not d.exec_():
            return
        try:
            path = d.save()
            App.Console.PrintMessage("FreeShapeoko: toolpath template saved to %s\n" % path)
            return path
        except Exception as e:
            QtGui.QMessageBox.warning(None, "Save Toolpath Template", str(e))


class ApplyTemplateCommand:
    def GetResources(self):
        return {"Pixmap": _icon("TemplateApply.svg"), "MenuText": "Apply Toolpath Template...",
                "ToolTip": "Make a saved template's toolpaths on the selected shapes"}

    def IsActive(self):
        return cam_ops.find_job() is not None

    def Activated(self):
        job = cam_ops.find_job()
        if job is None:
            return
        d = ApplyTemplateDialog(job, Gui.Selection.getSelection(), Gui.getMainWindow())
        if not d.exec_():
            return
        try:
            made, skipped = d.apply()
        except Exception as e:
            QtGui.QMessageBox.warning(None, "Apply Toolpath Template", str(e))
            return
        App.Console.PrintMessage("FreeShapeoko: template made %d toolpath(s)\n" % len(made))
        if skipped:
            QtGui.QMessageBox.information(None, "Apply Toolpath Template", "Made %d toolpath(s). Skipped:\n%s" % (
                len(made), "\n".join("%s: %s" % s for s in skipped)))
        return made


Gui.addCommand("FreeShapeoko_SaveTemplate", SaveTemplateCommand())
Gui.addCommand("FreeShapeoko_ApplyTemplate", ApplyTemplateCommand())
