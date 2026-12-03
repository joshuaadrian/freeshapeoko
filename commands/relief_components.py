"""3D Components: the list of components (shapes + profile settings) that make up the job's relief, like
Carbide Create Pro's component list. Change a component's profile, height, angle, base or combine mode,
reorder or delete components, then the relief is rebuilt from the list (relief.rebuild_relief).

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import copy
import sys

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtGui

import freeshapeoko_path
sys.path.insert(0, freeshapeoko_path.mod_path())

import cam_ops
import relief
from commands.advanced_wizards import _icon
from units_manager import get_units_manager

KINDS = [("Dome", "dome"), ("Taper", "taper"), ("Flat", "flat"), ("Ramp", "ramp"), ("Revolve", "revolve")]
COMBINES = [("Add", "add"), ("Subtract", "subtract"), ("Merge", "merge")]
COLS = ["Shapes", "Profile", "Height", "Angle", "Base", "Combine"]


class ComponentsDialog(QtGui.QDialog):
    def __init__(self, job, obj, parent=None):
        super().__init__(parent)
        self.setWindowTitle("3D Components")
        self.job, self.obj = job, obj
        self.um = get_units_manager()
        self.comps = copy.deepcopy(relief.components(obj))
        lay = QtGui.QVBoxLayout(self)
        intro = QtGui.QLabel("Each row is one run of the 3D Relief wizard, applied top to bottom. Change a value, "
                             "move or delete rows, then Rebuild.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        self.table = QtGui.QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setSelectionBehavior(QtGui.QAbstractItemView.SelectionBehavior.SelectRows)
        lay.addWidget(self.table)
        row = QtGui.QHBoxLayout()
        for text, fn in (("Move up", lambda: self.move(-1)), ("Move down", lambda: self.move(1)),
                         ("Delete", self.delete)):
            b = QtGui.QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.status = QtGui.QLabel("")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        bb = QtGui.QDialogButtonBox(QtGui.QDialogButtonBox.StandardButton.Ok |
                                    QtGui.QDialogButtonBox.StandardButton.Cancel)
        bb.button(QtGui.QDialogButtonBox.StandardButton.Ok).setText("Rebuild")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.fill()
        self.setMinimumSize(760, 320)
        self.resize(760, 360)

    # -- table --------------------------------------------------------------------------
    def _spin(self, mm, length=True, hi=1000.0):
        s = QtGui.QDoubleSpinBox()
        if length:
            s.setDecimals(self.um.get_decimal_places())
            s.setSuffix(self.um.get_unit_label())
            s.setRange(0.0, self.um.mm_to_display(hi))
            s.setValue(self.um.mm_to_display(mm))
        else:
            s.setRange(0.0, 90.0)
            s.setSuffix(" \u00b0")
            s.setValue(mm)
        return s

    def _combo(self, items, value):
        c = QtGui.QComboBox()
        for label, key in items:
            c.addItem(label, key)
        i = c.findData(value)
        c.setCurrentIndex(max(i, 0))
        return c

    def fill(self):
        self.table.setRowCount(0)
        doc = self.job.Document
        for comp in self.comps:
            kw = comp.get("kw", {})
            r = self.table.rowCount()
            self.table.insertRow(r)
            names = [doc.getObject(n).Label if doc.getObject(n) else n + " (deleted)" for n in comp["objects"]]
            it = QtGui.QTableWidgetItem(", ".join(names))
            it.setToolTip(relief.describe_component(doc, comp))
            self.table.setItem(r, 0, it)
            self.table.setCellWidget(r, 1, self._combo(KINDS, kw.get("kind", "dome")))
            self.table.setCellWidget(r, 2, self._spin(float(kw.get("height", 5.0))))
            self.table.setCellWidget(r, 3, self._spin(float(kw.get("angle", 45.0)), length=False))
            self.table.setCellWidget(r, 4, self._spin(float(kw.get("base_height", 0.0))))
            self.table.setCellWidget(r, 5, self._combo(COMBINES, kw.get("combine", "merge")))
        self.status.setText("%d component(s)." % len(self.comps))

    def _val(self, r, col, old, to_mm):
        """A cell's value in mm, or the stored value when the (display-rounded) cell was not changed, so
        untouched components never pick up rounding from the display units."""
        spin = self.table.cellWidget(r, col)
        shown = round(spin.value(), spin.decimals())
        if shown == round(spin.valueFromText(spin.textFromValue(spin.value())), spin.decimals()) and \
                shown == round(self._shown(col, old), spin.decimals()):
            return old
        return to_mm(spin.value())

    def _shown(self, col, mm):
        return mm if col == 3 else self.um.mm_to_display(mm)

    def _len(self, r, col, old):
        return self._val(r, col, float(old), self.um.display_to_mm)

    def read(self):
        """Table values back into the component list (mm)."""
        out = []
        for r, comp in enumerate(self.comps):
            comp = copy.deepcopy(comp)
            kw = comp.setdefault("kw", {})
            kw["kind"] = self.table.cellWidget(r, 1).currentData()
            kw["height"] = self._len(r, 2, kw.get("height", 5.0))
            kw["angle"] = self._val(r, 3, float(kw.get("angle", 45.0)), lambda v: v)
            kw["base_height"] = self._len(r, 4, kw.get("base_height", 0.0))
            kw["combine"] = self.table.cellWidget(r, 5).currentData()
            if kw["kind"] == "taper":
                kw["taper_cap"] = kw["height"]
            if kw["kind"] == "revolve":
                kw.setdefault("revolve_profile", "round")
            out.append(comp)
        return out

    def move(self, step):
        r = self.table.currentRow()
        j = r + step
        if r < 0 or not 0 <= j < len(self.comps):
            return
        self.comps = self.read()
        self.comps[r], self.comps[j] = self.comps[j], self.comps[r]
        self.fill()
        self.table.selectRow(j)

    def delete(self):
        r = self.table.currentRow()
        if r < 0:
            return
        self.comps = self.read()
        del self.comps[r]
        self.fill()

    def rebuild(self):
        comps = self.read()
        doc = self.job.Document
        doc.openTransaction("3D Components")
        try:
            obj, skipped = relief.rebuild_relief(self.job, self.obj, comps)
            doc.commitTransaction()
        except Exception:
            doc.abortTransaction()
            raise
        App.Console.PrintMessage("FreeShapeoko: relief rebuilt from %d component(s)%s\n" % (
            len(relief.components(obj)), ", %d skipped (shapes deleted)" % skipped if skipped else ""))
        return obj


class ComponentsCommand:
    def GetResources(self):
        return {"Pixmap": _icon("Components3D.svg"), "MenuText": "3D Components...",
                "ToolTip": "List the 3D components that make up the relief: change their profile, height and "
                           "combine mode, reorder or delete them, and rebuild"}

    def IsActive(self):
        job = cam_ops.find_job()
        return job is not None and relief.find_relief(job) is not None

    def Activated(self):
        job = cam_ops.find_job()
        obj = relief.find_relief(job) if job else None
        if obj is None:
            QtGui.QMessageBox.information(None, "3D Components", "This job has no 3D relief yet. Make one with "
                                          "the 3D Relief wizard first.")
            return
        if not relief.components(obj):
            QtGui.QMessageBox.information(None, "3D Components", "This relief was made before components were "
                                          "recorded. Make it again with the 3D Relief wizard to edit it here.")
            return
        d = ComponentsDialog(job, obj)
        if not d.exec_():
            return
        try:
            return d.rebuild()
        except Exception as e:
            import traceback
            App.Console.PrintError("3D Components: %s\n%s" % (e, traceback.format_exc()))
            QtGui.QMessageBox.critical(None, "3D Components", str(e))


Gui.addCommand("FreeShapeoko_Components3D", ComponentsCommand())
