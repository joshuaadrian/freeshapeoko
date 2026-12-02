"""Rotary Setup: turn the job into a wrapped (4th axis) job like Carbide Create Pro / VCarve (see rotary.py)."""

# SPDX-License-Identifier: LGPL-2.1-or-later

import sys

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtGui

import freeshapeoko_path
if freeshapeoko_path.mod_path() not in sys.path:
    sys.path.insert(0, freeshapeoko_path.mod_path())

import cam_ops
import rotary
from units_manager import get_units_manager


class RotarySetupDialog(QtGui.QDialog):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Rotary Setup")
        self.um = get_units_manager()
        lay = QtGui.QVBoxLayout(self)
        self.enabled = QtGui.QGroupBox("Rotary (wrapped) job")
        self.enabled.setCheckable(True)
        self.enabled.setToolTip("Design flat on the unrolled cylinder; the posted G-code wraps one axis "
                                "around the stock as degrees. Off = an ordinary flat job.")
        f = QtGui.QFormLayout(self.enabled)
        unit = self.um.get_unit_label().strip()
        self.diameter = QtGui.QDoubleSpinBox()
        self.diameter.setRange(0.1, 1000.0)
        self.diameter.setDecimals(4)
        self.diameter.setSuffix(" " + unit)
        self.diameter.setToolTip("Diameter of the round stock")
        f.addRow("Stock diameter:", self.diameter)
        self.length = QtGui.QDoubleSpinBox()
        self.length.setRange(0.1, 5000.0)
        self.length.setDecimals(4)
        self.length.setSuffix(" " + unit)
        self.length.setToolTip("Length of the stock along the rotation axis")
        f.addRow("Stock length:", self.length)
        self.axis = QtGui.QComboBox()
        self.axis.addItem("Along X (Y is wrapped)", "X")
        self.axis.addItem("Along Y (X is wrapped)", "Y")
        self.axis.setToolTip("Which machine axis the centre line of the rotary lies along")
        f.addRow("Rotation axis:", self.axis)
        self.output = QtGui.QComboBox()
        self.output.addItem("A axis (grblHAL, gSender rotary mode, 4-axis GRBL)", "A")
        self.output.addItem("Wrapped axis' own letter (rotary on the Y / X motor port)", "port")
        self.output.setToolTip("How the angle is written. On a stock Shapeoko the rotary replaces the Y motor, "
                               "so the degrees go out as Y words; set the controller to degrees per unit.")
        f.addRow("G-code output:", self.output)
        self.zero = QtGui.QComboBox()
        self.zero.addItem("Centre of rotation (recommended)", "axis")
        self.zero.addItem("Top of the stock", "surface")
        self.zero.setToolTip("Where Z0 is set on the machine. The centre does not depend on the stock being round.")
        f.addRow("Z zero:", self.zero)
        self.info = QtGui.QLabel("")
        self.info.setWordWrap(True)
        f.addRow(self.info)
        lay.addWidget(self.enabled)
        warn = QtGui.QLabel("Changing this resizes the job's stock to the unrolled cylinder "
                            "(length x circumference x radius). Existing toolpaths must be redone.")
        warn.setWordWrap(True)
        lay.addWidget(warn)
        bb = QtGui.QDialogButtonBox(QtGui.QDialogButtonBox.Ok | QtGui.QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.set_settings(settings)
        for w in (self.diameter, self.length):
            w.valueChanged.connect(self._update)
        self.axis.currentIndexChanged.connect(self._update)
        self._update()

    @staticmethod
    def _select(combo, value):
        for i in range(combo.count()):
            if combo.itemData(i) == value:
                combo.setCurrentIndex(i)

    def set_settings(self, s):
        s = rotary.normalized(s)
        self.enabled.setChecked(s["enabled"])
        self.diameter.setValue(self.um.mm_to_display(s["diameter"]))
        self.length.setValue(self.um.mm_to_display(s["length"]))
        self._select(self.axis, s["axis"])
        self._select(self.output, s["output"])
        self._select(self.zero, s["zero"])

    def settings(self):
        return rotary.normalized({
            "enabled": self.enabled.isChecked(),
            "diameter": self.um.display_to_mm(self.diameter.value()),
            "length": self.um.display_to_mm(self.length.value()),
            "axis": self.axis.currentData(), "output": self.output.currentData(), "zero": self.zero.currentData()})

    def _update(self, *_a):
        s = self.settings()
        x, y, t = rotary.flat_size(s)
        self.info.setText("Flat layout: {:.1f} x {:.1f} mm, {:.1f} mm thick (circumference {:.1f} mm). {}".format(
            x, y, t, rotary.circumference(s), rotary.describe(s)))


class RotarySetupCommand:
    def GetResources(self):
        return {"Pixmap": freeshapeoko_path.resource_path("Resources", "icons", "Rotary.svg"),
                "MenuText": "Rotary Setup...",
                "ToolTip": "Wrap the job around a cylinder: stock diameter and length, which axis rotates, "
                           "A-axis or Y-port output and where Z zero is"}

    def IsActive(self):
        return App.ActiveDocument is not None and cam_ops.find_job() is not None

    def Activated(self):
        job = cam_ops.find_job()
        if job is None:
            App.Console.PrintWarning("FreeShapeoko: no CAM job for the rotary setup\n")
            return
        d = RotarySetupDialog(rotary.get_job(job), Gui.getMainWindow())
        if not d.exec_():
            return
        s = rotary.set_job(job, d.settings())
        App.Console.PrintMessage("FreeShapeoko: {}\n".format(rotary.describe(s) if s["enabled"] else "rotary off"))


Gui.addCommand("FreeShapeoko_RotarySetup", RotarySetupCommand())
