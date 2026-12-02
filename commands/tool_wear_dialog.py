"""Tool Wear: cutting time and distance per bit (recorded when a job finishes in Shapeoko Control, or from
a G-code file you ran in another sender), a life limit per bit, warnings and reset (see tool_wear.py)."""

# SPDX-License-Identifier: LGPL-2.1-or-later

import os
import sys

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui

import freeshapeoko_path
if freeshapeoko_path.mod_path() not in sys.path:
    sys.path.insert(0, freeshapeoko_path.mod_path())

import tool_wear

COLS = ["Bit", "Cutting time", "Cut distance (m)", "Jobs", "Life (cutting min, 0 = none)", "Used", "Last used"]


class ToolWearDialog(QtGui.QDialog):
    def __init__(self, parent=None, path=None):
        super().__init__(parent)
        self.setWindowTitle("Tool Wear")
        self.path = path
        self.resize(820, 380)
        lay = QtGui.QVBoxLayout(self)
        info = QtGui.QLabel("Cutting time and distance per bit (only moves below the stock top count). Jobs that "
                            "finish in Shapeoko Control are added automatically; use Record G-code file for jobs "
                            "you ran in Carbide Motion or another sender. Set a life to get warnings in Save "
                            "G-code; Reset when you change or resharpen the bit.")
        info.setWordWrap(True)
        lay.addWidget(info)
        self.table = QtGui.QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setSelectionBehavior(QtGui.QAbstractItemView.SelectionBehavior.SelectRows)
        lay.addWidget(self.table)
        self.warn = QtGui.QLabel("")
        self.warn.setWordWrap(True)
        self.warn.setStyleSheet("color: #c62828;")
        lay.addWidget(self.warn)
        row = QtGui.QHBoxLayout()
        for text, slot in (("Record G-code file...", self._record_file), ("Reset selected", self.reset_selected),
                           ("Forget selected", self.remove_selected)):
            b = QtGui.QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        row.addStretch(1)
        close = QtGui.QPushButton("Close")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        lay.addLayout(row)
        self.keys = []
        self.refresh()

    def refresh(self):
        data = tool_wear.load(self.path)
        self.keys = sorted(data["tools"], key=lambda k: data["tools"][k]["name"].lower())
        self.table.setRowCount(0)
        for r, k in enumerate(self.keys):
            t = data["tools"][k]
            self.table.insertRow(r)
            frac = tool_wear.used_fraction(t)
            vals = [t["name"], tool_wear.format_minutes(t.get("seconds", 0.0)),
                    "{:.2f}".format(t.get("cut_mm", 0.0) / 1000.0), str(t.get("jobs", 0)), None,
                    "-" if frac is None else "{:.0f}%".format(frac * 100),
                    str(t.get("last_used", "")).replace("T", " ")]
            for c, v in enumerate(vals):
                if v is None:
                    sb = QtGui.QDoubleSpinBox()
                    sb.setRange(0.0, 100000.0)
                    sb.setDecimals(1)
                    sb.setValue(float(t.get("life_minutes") or 0.0))
                    sb.editingFinished.connect(lambda key=k, w=sb: self.set_life(key, w.value()))
                    self.table.setCellWidget(r, c, sb)
                    continue
                it = QtGui.QTableWidgetItem(v)
                it.setFlags(it.flags() & ~QtCore.Qt.ItemFlag.ItemIsEditable)
                if c == 5 and frac is not None and frac >= tool_wear.WARN_FRACTION:
                    it.setForeground(QtGui.QBrush(QtGui.QColor("#c62828")))
                self.table.setItem(r, c, it)
        self.table.resizeColumnsToContents()
        self.warn.setText("\n".join(tool_wear.warnings(data)))

    def selected_key(self):
        r = self.table.currentRow()
        return self.keys[r] if 0 <= r < len(self.keys) else None

    def set_life(self, key, minutes):
        tool_wear.set_life(key, minutes, self.path)
        self.refresh()

    def reset_selected(self):
        k = self.selected_key()
        if k:
            tool_wear.reset(k, self.path)
            self.refresh()

    def remove_selected(self):
        k = self.selected_key()
        if k:
            tool_wear.remove(k, self.path)
            self.refresh()

    def record_file(self, fname, job=None):
        with open(fname, "r", errors="replace") as f:
            lines = f.read().splitlines()
        usage = tool_wear.usage_from_gcode(lines, job)
        if usage:
            tool_wear.record(usage, os.path.basename(fname), self.path)
        self.refresh()
        return usage

    def _record_file(self):
        f, _ = QtGui.QFileDialog.getOpenFileName(self, "Record a G-code file you ran", os.path.expanduser("~"),
                                                 "G-code (*.nc *.gcode *.ngc *.tap *.txt);;All files (*)")
        if f:
            u = self.record_file(f)
            if not u:
                QtGui.QMessageBox.information(self, "Tool Wear", "No cutting moves found in that file.")


def record_finished_job(lines, job_name, path=None):
    """Called by Shapeoko Control when a streamed job finishes. Returns log text (or '')."""
    try:
        usage = tool_wear.usage_from_gcode(lines)
        if not usage:
            return ""
        data = tool_wear.record(usage, job_name, path)
        parts = ["{}: {} cutting".format(u["name"], tool_wear.format_minutes(u["seconds"])) for u in usage.values()]
        out = "Tool wear recorded - " + "; ".join(parts)
        w = tool_wear.warnings(data, [u["name"] for u in usage.values()])
        return out + ("\n" + "\n".join(w) if w else "")
    except Exception as e:
        App.Console.PrintLog("FreeShapeoko: tool wear not recorded: {}\n".format(e))
        return ""


class ToolWearCommand:
    def GetResources(self):
        return {"Pixmap": freeshapeoko_path.resource_path("Resources", "icons", "ToolWear.svg"),
                "MenuText": "Tool Wear...",
                "ToolTip": "Cutting time per bit, life limits and warnings; reset after a bit change"}

    def IsActive(self):
        return True

    def Activated(self):
        ToolWearDialog(Gui.getMainWindow()).exec_()


Gui.addCommand("FreeShapeoko_ToolWear", ToolWearCommand())
