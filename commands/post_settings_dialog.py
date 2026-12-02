"""Post Settings dialog: sender preset + formatting options, saved to preferences and applied
to the active Job (Post & Save always uses the saved settings)."""
import os
import sys

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtGui

import freeshapeoko_path
if freeshapeoko_path.mod_path() not in sys.path:
    sys.path.insert(0, freeshapeoko_path.mod_path())

import post_settings
import accessories
from units_manager import get_units_manager


class PostSettingsDialog(QtGui.QDialog):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Post Settings")
        self.um = get_units_manager()
        self._loading = False
        lay = QtGui.QVBoxLayout(self)
        form = QtGui.QFormLayout()
        lay.addLayout(form)

        self.sender = QtGui.QComboBox()
        for sid, sp in post_settings.SENDERS.items():
            self.sender.addItem(sp["label"], sid)
        self.sender.setToolTip("Choosing a sender sets its tool-change handling, file type, and formatting")
        form.addRow("G-code sender:", self.sender)
        self.note = QtGui.QLabel("")
        self.note.setWordWrap(True)
        form.addRow("", self.note)

        self.tool_change = QtGui.QComboBox()
        for k, label in post_settings.TOOL_CHANGE_MODES.items():
            self.tool_change.addItem(label, k)
        form.addRow("Tool changes:", self.tool_change)

        self.ext = QtGui.QComboBox()
        for e in post_settings.EXTENSIONS:
            self.ext.addItem(e, e)
        form.addRow("File type:", self.ext)

        self.precision = QtGui.QSpinBox()
        self.precision.setRange(1, 6)
        form.addRow("Decimal places:", self.precision)

        self.safe_z = QtGui.QDoubleSpinBox()
        self.safe_z.setDecimals(4)
        self.safe_z.setRange(0.0, 1000.0)
        self.safe_z.setSuffix(" " + self.um.get_unit_label().strip())
        self.safe_z.setToolTip("Height for retracts at the start, the end, and tool changes")
        form.addRow("Safe Z:", self.safe_z)

        self.line_numbers = QtGui.QCheckBox("Line numbers (N10, N20, ...)")
        form.addRow(self.line_numbers)
        self.comments = QtGui.QCheckBox("Comments (operation names, router dial, tool change notes)")
        form.addRow(self.comments)
        self.return_home = QtGui.QCheckBox("Return to X0 Y0 at the end")
        form.addRow(self.return_home)
        self.header = QtGui.QLineEdit()
        self.header.setPlaceholderText("e.g. Walnut sign | 1/4\" + 60 deg V-bit")
        self.header.setToolTip("Extra comment lines at the top of the file; use | for a new line")
        form.addRow("Header note:", self.header)

        acc_box = QtGui.QGroupBox("Machine accessories (active machine profile)")
        af = QtGui.QFormLayout(acc_box)
        acc = accessories.load()
        self.bitsetter = QtGui.QCheckBox("BitSetter installed (tool length sensor)")
        self.bitsetter.setChecked(acc["bitsetter"])
        self.bitsetter.setToolTip("Tool changes stay M6 T# so Carbide Motion, gSender or Shapeoko "
                                  "Control measure each new bit and adjust Z")
        af.addRow(self.bitsetter)
        self.bitrunner = QtGui.QCheckBox("BitRunner installed (router switched by the controller)")
        self.bitrunner.setChecked(acc["bitrunner"])
        self.bitrunner.setToolTip("On: M3 starts the router, M5 stops it, with a spin-up dwell. "
                                  "Off: the file pauses (M0) to ask you to switch the router on/off "
                                  "and notes the dial setting.")
        af.addRow(self.bitrunner)
        self.dwell = QtGui.QDoubleSpinBox()
        self.dwell.setRange(0.0, 30.0)
        self.dwell.setDecimals(1)
        self.dwell.setSuffix(" s")
        self.dwell.setToolTip("Pause after M3 so the router reaches speed before cutting (G4 P)")
        af.addRow("Router spin-up dwell:", self.dwell)
        self.acc_warn = QtGui.QLabel("")
        self.acc_warn.setWordWrap(True)
        self.acc_warn.setStyleSheet("color: #c62828;")
        af.addRow(self.acc_warn)
        lay.addWidget(acc_box)
        self.bitsetter.toggled.connect(self._update_acc)
        self.bitrunner.toggled.connect(self._update_acc)
        self.tool_change.currentIndexChanged.connect(self._update_acc)

        bb = QtGui.QDialogButtonBox(QtGui.QDialogButtonBox.Save | QtGui.QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

        self.set_settings(settings)
        self.sender.currentIndexChanged.connect(self._sender_changed)
        self._update_acc()

    def accessories(self):
        return {"bitsetter": self.bitsetter.isChecked(), "bitrunner": self.bitrunner.isChecked()}

    def _update_acc(self, *a):
        self.dwell.setEnabled(self.bitrunner.isChecked())
        self.acc_warn.setText(post_settings.bitsetter_warning(self.settings(), self.accessories()))

    def _select(self, combo, value):
        i = combo.findData(value)
        if i >= 0:
            combo.setCurrentIndex(i)

    def set_settings(self, s):
        self._loading = True
        self._select(self.sender, s["sender"])
        self._select(self.tool_change, s["tool_change"])
        self._select(self.ext, s["extension"])
        self.precision.setValue(int(s["precision"]))
        self.safe_z.setValue(self.um.mm_to_display(s["safe_z_mm"]))
        self.line_numbers.setChecked(bool(s["line_numbers"]))
        self.comments.setChecked(bool(s["comments"]))
        self.return_home.setChecked(bool(s["return_home"]))
        self.header.setText(s["header"])
        self.dwell.setValue(float(s.get("spindle_dwell_s", 3.0)))
        self.note.setText(post_settings.SENDERS.get(s["sender"], {}).get("note", ""))
        self._loading = False

    def _sender_changed(self, _i):
        if not self._loading:
            self.set_settings(post_settings.preset(self.sender.currentData(), self.settings()))

    def settings(self):
        return post_settings.normalized({
            "sender": self.sender.currentData(),
            "tool_change": self.tool_change.currentData(),
            "extension": self.ext.currentData(),
            "precision": self.precision.value(),
            "safe_z_mm": round(self.um.display_to_mm(self.safe_z.value()), 2),
            "line_numbers": self.line_numbers.isChecked(),
            "comments": self.comments.isChecked(),
            "return_home": self.return_home.isChecked(),
            "header": self.header.text(),
            "spindle_dwell_s": self.dwell.value(),
        })


def _active_job():
    doc = App.ActiveDocument
    if doc is None:
        return None
    for o in doc.Objects:
        if hasattr(o, "Operations") and hasattr(o, "Stock") and hasattr(o, "PostProcessorArgs"):
            return o
    return None


class PostSettingsCommand:
    def GetResources(self):
        icon = freeshapeoko_path.resource_path("Resources", "icons", "FreeShapeoko.svg")
        return {"Pixmap": icon, "MenuText": "Post Settings...",
                "ToolTip": "Choose your G-code sender and output formatting for Post & Save"}

    def IsActive(self):
        return True

    def Activated(self):
        d = PostSettingsDialog(post_settings.load(), Gui.getMainWindow())
        if not d.exec_():
            return
        s = d.settings()
        post_settings.save(s)
        accessories.save(**d.accessories())
        job = _active_job()
        if job is not None:
            args = post_settings.apply_to_job(job, s)
            App.Console.PrintMessage(f"FreeShapeoko: post settings applied to {job.Label}: {args}\n")
        else:
            App.Console.PrintMessage("FreeShapeoko: post settings saved\n")


Gui.addCommand("FreeShapeoko_PostSettings", PostSettingsCommand())
