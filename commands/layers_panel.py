"""Layers & Guides: colour-coded design layers with show / hide / lock, and guide lines to snap to
(layers.py, guides.py). Changes apply straight away.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import sys

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui

import freeshapeoko_path
if freeshapeoko_path.mod_path() not in sys.path:
    sys.path.insert(0, freeshapeoko_path.mod_path())

import cam_ops
import guides
import layers
from units_manager import get_units_manager

COLS = ["Layer", "Colour", "Show", "Lock", "Shapes"]


def _qcolor(c):
    return QtGui.QColor.fromRgbF(float(c[0]), float(c[1]), float(c[2]))


class LayersDialog(QtGui.QDialog):
    def __init__(self, doc, selection=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Layers & Guides")
        self.doc = doc
        self.selection = selection or (lambda: list(Gui.Selection.getSelection(doc.Name)))
        self.um = get_units_manager()
        self._filling = False
        lay = QtGui.QVBoxLayout(self)
        lb = QtGui.QGroupBox("Layers")
        ll = QtGui.QVBoxLayout(lb)
        self.table = QtGui.QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setSelectionBehavior(QtGui.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.itemChanged.connect(self._renamed)
        ll.addWidget(self.table)
        row = QtGui.QHBoxLayout()
        for text, fn in (("New layer", self.new_layer), ("Delete layer", self.delete_layer),
                         ("Move selection here", self.move_selection), ("Take selection off layers",
                                                                        self.unlayer_selection)):
            b = QtGui.QPushButton(text)
            b.clicked.connect(lambda _c=False, f=fn: f())
            row.addWidget(b)
        row.addStretch(1)
        ll.addLayout(row)
        self.loose = QtGui.QLabel("")
        ll.addWidget(self.loose)
        lay.addWidget(lb)
        gb = QtGui.QGroupBox("Guides (the Select and Draw tools snap to them)")
        gl = QtGui.QVBoxLayout(gb)
        self.glist = QtGui.QListWidget()
        gl.addWidget(self.glist)
        grow = QtGui.QHBoxLayout()
        self.gpos = QtGui.QDoubleSpinBox()
        self.gpos.setDecimals(self.um.get_decimal_places())
        self.gpos.setRange(-10000.0, 10000.0)
        self.gpos.setSuffix(self.um.get_unit_label())
        grow.addWidget(QtGui.QLabel("At:"))
        grow.addWidget(self.gpos)
        for text, fn in (("Add vertical (X)", lambda: self.add_guide("x")),
                         ("Add horizontal (Y)", lambda: self.add_guide("y")),
                         ("Move to", self.move_guide), ("Remove", self.remove_guide), ("Clear all", self.clear)):
            b = QtGui.QPushButton(text)
            b.clicked.connect(lambda _c=False, f=fn: f())
            grow.addWidget(b)
        gl.addLayout(grow)
        lay.addWidget(gb)
        bb = QtGui.QDialogButtonBox(QtGui.QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        bb.accepted.connect(self.accept)
        lay.addWidget(bb)
        self.fill()
        self.setMinimumSize(640, 460)

    # -- layers ---------------------------------------------------------------------------
    def layers(self):
        return layers.layers(self.doc)

    def fill(self):
        self._filling = True
        self.table.setRowCount(0)
        for i, lay in enumerate(self.layers()):
            self.table.insertRow(i)
            self.table.setItem(i, 0, QtGui.QTableWidgetItem(lay.Label))
            btn = QtGui.QPushButton("")
            btn.setStyleSheet("background-color: %s;" % _qcolor(lay.LayerColor).name())
            btn.clicked.connect(lambda _c=False, l=lay: self.pick_color(l))
            self.table.setCellWidget(i, 1, btn)
            for col, prop, fn in ((2, "LayerVisible", layers.set_visible), (3, "LayerLocked", layers.set_locked)):
                cb = QtGui.QCheckBox()
                cb.setChecked(bool(getattr(lay, prop)))
                cb.toggled.connect(lambda on, l=lay, f=fn: (f(l, on), self.doc.recompute()))
                self.table.setCellWidget(i, col, cb)
            it = QtGui.QTableWidgetItem(str(len(lay.Group)))
            it.setFlags(it.flags() & ~QtCore.Qt.ItemIsEditable)
            self.table.setItem(i, 4, it)
        n = len(layers.unlayered(self.doc, cam_ops.find_job(self.doc)))
        self.loose.setText("%d shape(s) on no layer." % n)
        row = self.glist.currentRow()
        self.glist.clear()
        for o in guides.guide_objects(self.doc):
            self.glist.addItem("%s %s" % ("Vertical at X =" if o.GuideAxis == "x" else "Horizontal at Y =",
                                          self._fmt(o.GuidePosition)))
        if 0 <= row < self.glist.count():
            self.glist.setCurrentRow(row)              # keep the guide picked after Move to
        self._filling = False

    def _fmt(self, mm):
        return "%.*f%s" % (self.um.get_decimal_places(), self.um.mm_to_display(mm), self.um.get_unit_label())

    def current(self):
        r = self.table.currentRow()
        ls = self.layers()
        return ls[r] if 0 <= r < len(ls) else None

    def _renamed(self, item):
        if self._filling or item.column() != 0:
            return
        ls = self.layers()
        if item.row() < len(ls) and item.text().strip():
            layers.rename(ls[item.row()], item.text().strip())

    def new_layer(self, name=None):
        lay = layers.create_layer(self.doc, name or "Layer %d" % (len(self.layers()) + 1))
        self.fill()
        self.table.selectRow(len(self.layers()) - 1)
        return lay

    def delete_layer(self):
        lay = self.current()
        if lay is not None:
            layers.delete_layer(lay)
            self.fill()

    def move_selection(self):
        lay = self.current()
        if lay is None:
            return 0
        objs = [o for o in self.selection() if hasattr(o, "Shape") and not layers.is_layer(o)
                and not guides.is_guide(o)]
        layers.move_to_layer(objs, lay)
        self.doc.recompute()
        self.fill()
        return len(objs)

    def unlayer_selection(self):
        layers.move_to_layer([o for o in self.selection() if layers.layer_of(o) is not None], None)
        self.doc.recompute()
        self.fill()

    def pick_color(self, lay, color=None):
        if color is None:
            c = QtGui.QColorDialog.getColor(_qcolor(lay.LayerColor), self, "Layer colour")
            if not c.isValid():
                return
            color = (c.redF(), c.greenF(), c.blueF())
        layers.set_color(lay, color)
        self.fill()

    # -- guides ---------------------------------------------------------------------------
    def add_guide(self, axis):
        o = guides.add_guide(self.doc, axis, self.um.display_to_mm(self.gpos.value()))
        self.fill()
        return o

    def _current_guide(self):
        r = self.glist.currentRow()
        gs = guides.guide_objects(self.doc)
        return gs[r] if 0 <= r < len(gs) else None

    def move_guide(self):
        g = self._current_guide()
        if g is not None:
            guides.move_guide(g, self.um.display_to_mm(self.gpos.value()))
            self.fill()

    def remove_guide(self):
        g = self._current_guide()
        if g is not None:
            guides.remove_guide(g)
            self.doc.recompute()
            self.fill()

    def clear(self):
        guides.clear_guides(self.doc)
        self.fill()


class LayersCommand:
    def GetResources(self):
        return {"Pixmap": freeshapeoko_path.resource_path("Resources", "icons", "Layers.svg"),
                "MenuText": "Layers && Guides...",
                "ToolTip": "Colour-coded design layers you can show, hide or lock, and guide lines the Select "
                           "and Draw tools snap to"}

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        doc = App.ActiveDocument
        d = LayersDialog(doc, parent=Gui.getMainWindow())
        doc.openTransaction("Layers & Guides")
        try:
            d.exec_()
        finally:
            doc.commitTransaction()
            doc.recompute()


Gui.addCommand("FreeShapeoko_Layers", LayersCommand())
