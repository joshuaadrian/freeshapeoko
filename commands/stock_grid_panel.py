"""Grid & Rulers: show or hide the stock grid and the X / Y rulers, set the spacing, regenerate them for the
current stock (stock_grid.py). Show / hide applies straight away.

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
import stock_grid
from units_manager import get_units_manager


class StockGridDialog(QtGui.QDialog):
    def __init__(self, doc, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Grid & Rulers")
        self.doc = doc
        self.um = get_units_manager()
        self.job = cam_ops.find_job(doc)
        if stock_grid.is_stale(doc, self.job):
            stock_grid.refresh(doc, self.job)          # the stock changed since the grid was made
        g = stock_grid.grid_group(doc)
        minor, major = (g.MinorSpacing, g.MajorSpacing) if g is not None else stock_grid.default_spacing(
            self.um.get_units())
        lay = QtGui.QVBoxLayout(self)
        self.info = QtGui.QLabel("")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        self.show_grid = QtGui.QCheckBox("Show grid over the stock")
        self.show_rulers = QtGui.QCheckBox("Show X and Y rulers and the work zero marker")
        self.show_grid.setChecked(g.GridVisible if g is not None else True)
        self.show_rulers.setChecked(g.RulersVisible if g is not None else True)
        self.show_grid.toggled.connect(lambda on: self.toggle(grid=on))
        self.show_rulers.toggled.connect(lambda on: self.toggle(rulers=on))
        lay.addWidget(self.show_grid)
        lay.addWidget(self.show_rulers)
        form = QtGui.QFormLayout()
        self.minor = self._spin(minor)
        self.major = self._spin(major)
        self.major.setToolTip("Rounded to a whole number of minor steps")
        form.addRow("Minor spacing:", self.minor)
        form.addRow("Major spacing:", self.major)
        lay.addLayout(form)
        row = QtGui.QHBoxLayout()
        self.regen = QtGui.QPushButton("Regenerate")
        self.regen.setToolTip("Redraw the grid and rulers for the current stock and spacing")
        self.regen.clicked.connect(lambda _c=False: self.regenerate())
        self.remove_btn = QtGui.QPushButton("Remove")
        self.remove_btn.setToolTip("Delete the grid and rulers from this document")
        self.remove_btn.clicked.connect(lambda _c=False: self.remove())
        row.addWidget(self.regen)
        row.addWidget(self.remove_btn)
        row.addStretch(1)
        lay.addLayout(row)
        bb = QtGui.QDialogButtonBox(QtGui.QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        bb.accepted.connect(self.accept)
        lay.addWidget(bb)
        self.update_info()

    def _spin(self, mm):
        s = QtGui.QDoubleSpinBox()
        s.setDecimals(max(self.um.get_decimal_places(), 3))
        s.setRange(0.001, 100000.0)
        s.setSuffix(self.um.get_unit_label())
        s.setValue(self.um.mm_to_display(mm))
        return s

    def update_info(self):
        g = stock_grid.grid_group(self.doc)
        box = stock_grid.stock_box(self.doc, self.job)
        if box is None:
            text = "This document has no Shapeoko job with stock. Create a project first."
        else:
            text = "Stock %s x %s. Work zero X0 Y0 (where the G-code starts); the rulers read the distance from it." % (
                self._fmt(box[2] - box[0]), self._fmt(box[3] - box[1]))
            if g is None:
                text += " No grid yet: press Regenerate to draw it."
            else:
                minor, major, _r = stock_grid.effective_spacing(box, g.MinorSpacing, g.MajorSpacing)
                text += " Drawn with %s minor and %s major spacing." % (self._fmt(minor), self._fmt(major))
        self.info.setText(text)
        has = g is not None
        self.show_grid.setEnabled(has)
        self.show_rulers.setEnabled(has)
        self.remove_btn.setEnabled(has)
        self.regen.setEnabled(box is not None)

    def _fmt(self, mm):
        return "%.*f%s" % (self.um.get_decimal_places(), self.um.mm_to_display(mm), self.um.get_unit_label())

    def toggle(self, grid=None, rulers=None):
        stock_grid.set_visible(self.doc, grid=grid, rulers=rulers)

    def regenerate(self):
        g = stock_grid.generate(
            self.doc, self.job, minor_mm=self.um.display_to_mm(self.minor.value()),
            major_mm=self.um.display_to_mm(self.major.value()),
            grid=self.show_grid.isChecked() if stock_grid.grid_group(self.doc) is not None else None,
            rulers=self.show_rulers.isChecked() if stock_grid.grid_group(self.doc) is not None else None)
        if g is not None:
            self.show_grid.setChecked(g.GridVisible)
            self.show_rulers.setChecked(g.RulersVisible)
        self.update_info()
        return g

    def remove(self):
        stock_grid.remove(self.doc)
        self.update_info()


class StockGridCommand:
    def GetResources(self):
        return {"Pixmap": freeshapeoko_path.resource_path("Resources", "icons", "Grid.svg"),
                "MenuText": "Grid && Rulers...",
                "ToolTip": "Show or hide the grid and the X / Y rulers over the stock, set their spacing and "
                           "redraw them for the current stock"}

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        doc = App.ActiveDocument
        d = StockGridDialog(doc, parent=Gui.getMainWindow())
        doc.openTransaction("Grid & Rulers")
        try:
            d.exec_()
        finally:
            doc.commitTransaction()
            doc.recompute()


Gui.addCommand("FreeShapeoko_StockGrid", StockGridCommand())
