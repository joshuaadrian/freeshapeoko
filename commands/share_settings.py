"""Tools & Sharing: a custom tool library (added to the Carbide 3D bits) and export / import of machine
profiles, custom tools and post settings as one .fsbundle file (see sharing.py)."""

# SPDX-License-Identifier: LGPL-2.1-or-later

import os
import sys

import FreeCAD as App  # noqa: F401
import FreeCADGui as Gui
from PySide import QtGui, QtCore

import freeshapeoko_path
if freeshapeoko_path.mod_path() not in sys.path:
    sys.path.insert(0, freeshapeoko_path.mod_path())

import sharing

TYPES = ["EndMill", "BallEnd", "VBit", "Chamfer", "RoundOver", "Surfacing", "Drill"]
COLS = ["Part #", "Name", "Type", "Diameter (mm)", "Flutes", "Flute length (mm)", "Shank (mm)", "Angle (deg)"]


class ShareDialog(QtGui.QDialog):
    def __init__(self, parent=None, tools_path=None):
        super().__init__(parent)
        self.setWindowTitle("Tools & Sharing")
        self.tools_path = tools_path
        lay = QtGui.QVBoxLayout(self)
        tb = QtGui.QGroupBox("Custom tools (added to the Carbide 3D library in every wizard)")
        tl = QtGui.QVBoxLayout(tb)
        self.table = QtGui.QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        self.table.horizontalHeader().setStretchLastSection(True)
        tl.addWidget(self.table)
        row = QtGui.QHBoxLayout()
        add = QtGui.QPushButton("Add tool")
        add.clicked.connect(lambda: self.add_row())
        rem = QtGui.QPushButton("Remove selected")
        rem.clicked.connect(self.remove_row)
        feeds = QtGui.QPushButton("Feeds...")
        feeds.setToolTip("This bit's own feeds and speeds, per material")
        feeds.clicked.connect(self.edit_feeds)
        save = QtGui.QPushButton("Save tools")
        save.clicked.connect(self.save_tools)
        for b in (add, rem, feeds, save):
            row.addWidget(b)
        row.addStretch(1)
        tl.addLayout(row)
        lay.addWidget(tb)
        sb = QtGui.QGroupBox("Share with another computer or a friend")
        sl = QtGui.QVBoxLayout(sb)
        self.inc_profiles = QtGui.QCheckBox("Machine profiles (size, accessories)")
        self.inc_tools = QtGui.QCheckBox("Custom tools")
        self.inc_post = QtGui.QCheckBox("Post settings (sender, custom G-code, corner feed)")
        for c in (self.inc_profiles, self.inc_tools, self.inc_post):
            c.setChecked(True)
            sl.addWidget(c)
        self.overwrite = QtGui.QCheckBox("When importing, replace profiles and tools with the same name")
        sl.addWidget(self.overwrite)
        br = QtGui.QHBoxLayout()
        exp = QtGui.QPushButton("Export...")
        exp.clicked.connect(self._export_clicked)
        imp = QtGui.QPushButton("Import...")
        imp.clicked.connect(self._import_clicked)
        br.addWidget(exp)
        br.addWidget(imp)
        br.addStretch(1)
        sl.addLayout(br)
        self.result = QtGui.QLabel("")
        self.result.setWordWrap(True)
        sl.addWidget(self.result)
        lay.addWidget(sb)
        bb = QtGui.QDialogButtonBox(QtGui.QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        bb.accepted.connect(self.accept)
        lay.addWidget(bb)
        self.load_tools()
        self.resize(820, 520)

    # -- custom tools -----------------------------------------------------------------------
    def add_row(self, t=None):
        t = t or {"part_number": "", "name": "", "type": "EndMill", "geometry": {"diameter": 3.175, "flutes": 2}}
        g = t.get("geometry", {})
        r = self.table.rowCount()
        self.table.insertRow(r)
        vals = [t.get("part_number", ""), t.get("name", ""), None, g.get("diameter", ""), g.get("flutes", ""),
                g.get("cutting_edge_height", ""), g.get("shank_diameter", ""), g.get("angle", "")]
        for c, v in enumerate(vals):
            if c == 2:
                combo = QtGui.QComboBox()
                combo.addItems(TYPES)
                if t.get("type") in TYPES:
                    combo.setCurrentIndex(TYPES.index(t["type"]))
                self.table.setCellWidget(r, c, combo)
            else:
                self.table.setItem(r, c, QtGui.QTableWidgetItem("" if v in (None, "") else str(v)))
        self.set_feeds(r, t.get("feeds") or {})
        return r

    def set_feeds(self, r, feeds):
        it = self.table.item(r, 0)
        it.setData(QtCore.Qt.UserRole, dict(feeds))
        n = len(feeds)
        it.setToolTip("Own feeds for %d material(s)" % n if n else "Feeds from the material library")

    def get_feeds(self, r):
        it = self.table.item(r, 0)
        return dict(it.data(QtCore.Qt.UserRole) or {}) if it is not None else {}

    def edit_feeds(self, accept=None):
        """Open the per-material feeds editor for the selected tool. *accept* (tests) edits the dialog and
        returns True instead of showing it."""
        r = self.table.currentRow()
        if r < 0:
            self.result.setText("Select a tool row first.")
            return None
        import commands.materials_editor as me
        d = me.ToolFeedsDialog(self._cell(r, 1) or self._cell(r, 0) or "tool", self.get_feeds(r), self)
        if not (accept(d) if accept else d.exec_()):
            return None
        feeds = d.feeds()
        self.set_feeds(r, feeds)
        self.result.setText("Feeds set for %d material(s); press Save tools to keep them." % len(feeds))
        return feeds

    def remove_row(self):
        r = self.table.currentRow()
        if r >= 0:
            self.table.removeRow(r)

    def _cell(self, r, c):
        it = self.table.item(r, c)
        return it.text().strip() if it is not None else ""

    def tools(self):
        """(valid tools, rows with problems)"""
        out, bad = [], []
        for r in range(self.table.rowCount()):
            try:
                g = {"diameter": float(self._cell(r, 3))}
                for key, c, typ in (("flutes", 4, int), ("cutting_edge_height", 5, float),
                                    ("shank_diameter", 6, float), ("angle", 7, float)):
                    if self._cell(r, c):
                        g[key] = typ(float(self._cell(r, c)))
                t = {"part_number": self._cell(r, 0), "name": self._cell(r, 1) or self._cell(r, 0),
                     "type": self.table.cellWidget(r, 2).currentText(), "geometry": g, "custom": True}
                if self.get_feeds(r):
                    t["feeds"] = self.get_feeds(r)
            except ValueError:
                bad.append(r + 1)
                continue
            (out if sharing.valid_tool(t) else bad).append(t if sharing.valid_tool(t) else r + 1)
        return out, bad

    def load_tools(self):
        self.table.setRowCount(0)
        for t in sharing.load_user_tools(self.tools_path):
            self.add_row(t)

    def save_tools(self):
        tools, bad = self.tools()
        sharing.save_user_tools(tools, self.tools_path)
        msg = "Saved {} custom tool(s).".format(len(tools))
        if bad:
            msg += " Rows {} need a part number and a diameter, not saved.".format(", ".join(map(str, bad)))
        self.result.setText(msg)
        return tools, bad

    # -- bundles ----------------------------------------------------------------------------
    def export_to(self, path):
        tools, _bad = self.tools()
        rep = sharing.export_bundle(path, self.inc_profiles.isChecked(), self.inc_tools.isChecked(),
                                    self.inc_post.isChecked(), tools=tools)
        self.result.setText("Exported {} profile(s), {} tool(s){} to {}".format(
            rep["profiles"], rep["tools"], " and post settings" if rep["post"] else "", rep["path"]))
        return rep

    def import_from(self, path, **kw):
        try:
            rep = sharing.import_bundle(path, self.inc_profiles.isChecked(), self.inc_tools.isChecked(),
                                        self.inc_post.isChecked(), self.overwrite.isChecked(),
                                        tools_path=self.tools_path, **kw)
        except Exception as e:
            self.result.setText("Could not import: {}".format(e))
            return None
        self.load_tools()
        self.result.setText(sharing.describe_report(rep))
        return rep

    def _export_clicked(self):
        path, _f = QtGui.QFileDialog.getSaveFileName(self, "Export FreeShapeoko settings",
                                                     os.path.expanduser("~/freeshapeoko" + sharing.EXTENSION),
                                                     "FreeShapeoko bundle (*.fsbundle *.json)")
        if path:
            self.export_to(path)

    def _import_clicked(self):
        path, _f = QtGui.QFileDialog.getOpenFileName(self, "Import FreeShapeoko settings", os.path.expanduser("~"),
                                                     "FreeShapeoko bundle (*.fsbundle *.json);;All files (*)")
        if path:
            self.import_from(path)


class ShareSettingsCommand:
    def GetResources(self):
        return {"Pixmap": freeshapeoko_path.resource_path("Resources", "icons", "Share.svg"),
                "MenuText": "Tools && Sharing...",
                "ToolTip": "Your own tools (added to the Carbide 3D library) and export / import of machine "
                           "profiles, tools and post settings as one file"}

    def IsActive(self):
        return True

    def Activated(self):
        ShareDialog(Gui.getMainWindow()).exec_()


Gui.addCommand("FreeShapeoko_ShareSettings", ShareSettingsCommand())
