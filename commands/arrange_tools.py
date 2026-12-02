"""Snap toggles and one-click align / distribute commands (Draw and Edit toolbars).

* Snap to Grid / Snap to Objects - checkable buttons next to Select; the Select tool reads them when a
  drag starts. Snap Grid Size... sets the grid spacing.
* Align Left / Right / Top / Bottom / Centres, Distribute Horizontally / Vertically, Centre in Stock -
  act on the selected drawn shapes at once (one undo step each); the toolpaths made from them follow.
  The logic is in arrange.py and snapping.py.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import sys

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtGui

import freeshapeoko_path
sys.path.insert(0, freeshapeoko_path.mod_path())

import arrange
import cam_ops
import select_move
import snapping
from commands.advanced_wizards import _icon
from units_manager import get_units_manager


def selected_shapes():
    doc = App.ActiveDocument
    if doc is None:
        return doc, []
    job = cam_ops.find_job(doc)
    objs = [o for o in Gui.Selection.getSelection(doc.Name) if select_move.is_design_object(o, job)]
    return doc, objs


def _status(text):
    try:
        Gui.getMainWindow().statusBar().showMessage(text, 4000)
    except Exception:
        pass


class _SnapToggle:
    key = ""
    menu = ""
    tip = ""
    icon = ""

    def current(self):
        return snapping.settings()[self.key]

    def GetResources(self):
        return {"Pixmap": _icon(self.icon), "MenuText": self.menu, "ToolTip": self.tip,
                "Checkable": bool(self.current())}

    def IsActive(self):
        return True

    def Activated(self, checked=None):
        on = (not self.current()) if checked is None else bool(checked)
        (snapping.set_grid if self.key == "grid" else snapping.set_objects)(on)
        _status("%s %s" % (self.menu, "on" if on else "off"))


class SnapGridCommand(_SnapToggle):
    key = "grid"
    menu = "Snap to Grid"
    tip = "While dragging with Select, land the selection's lower-left corner on the grid (Snap Grid Size sets it)"
    icon = "SnapGrid.svg"


class SnapObjectsCommand(_SnapToggle):
    key = "objects"
    menu = "Snap to Objects"
    tip = "While dragging with Select, snap to other shapes' endpoints, midpoints and centres and to the stock"
    icon = "SnapObjects.svg"


class SnapGridSizeCommand:
    menu = "Snap Grid Size..."
    tip = "Set the grid spacing used by Snap to Grid"

    def GetResources(self):
        return {"Pixmap": _icon("SnapGridSize.svg"), "MenuText": self.menu, "ToolTip": self.tip}

    def IsActive(self):
        return True

    def Activated(self):
        um = get_units_manager()
        cur = snapping.settings()["grid_mm"]
        try:
            val, ok = QtGui.QInputDialog.getDouble(
                None, self.menu, "Grid spacing (%s):" % um.get_unit_label(), um.mm_to_display(cur),
                0.001, 10000.0, max(um.get_decimal_places(), 3))
        except Exception:
            return
        if ok and val > 0:
            snapping.set_grid_size(um.display_to_mm(val))
            _status("Snap grid: %.3f %s" % (val, um.get_unit_label()))


class _ArrangeCmd:
    menu = ""
    tip = ""
    icon = ""
    min_sel = 1
    needs = "Select a shape (or several) first."

    def GetResources(self):
        return {"Pixmap": _icon(self.icon), "MenuText": self.menu, "ToolTip": self.tip}

    def IsActive(self):
        return App.ActiveDocument is not None

    def moves(self, doc, objs):
        raise NotImplementedError

    def Activated(self):
        doc, objs = selected_shapes()
        if doc is None:
            return
        if len(objs) < self.min_sel:
            QtGui.QMessageBox.information(None, self.menu, self.needs)
            return
        try:
            moved = arrange.apply_moves(doc, self.moves(doc, objs), self.menu)
        except Exception as e:
            QtGui.QMessageBox.warning(None, self.menu, str(e))
            return
        Gui.Selection.clearSelection()
        for o in objs:
            Gui.Selection.addSelection(o)
        _status("%s: moved %d shape%s" % (self.menu, len(moved), "" if len(moved) == 1 else "s"))


def _stock_box(doc):
    job = cam_ops.find_job(doc)
    if job is None or getattr(job, "Stock", None) is None:
        return None
    return snapping.tight_box(job.Stock.Shape)


class AlignCmd(_ArrangeCmd):
    def __init__(self, mode, menu, tip, icon):
        self.mode, self.menu, self.tip, self.icon = mode, menu, tip, icon

    def moves(self, doc, objs):
        return arrange.align_moves(objs, self.mode, _stock_box(doc))


class DistributeCmd(_ArrangeCmd):
    min_sel = 3
    needs = "Select three or more shapes to distribute."

    def __init__(self, axis, menu, tip, icon):
        self.axis, self.menu, self.tip, self.icon = axis, menu, tip, icon

    def moves(self, doc, objs):
        return arrange.distribute_moves(objs, self.axis)


class CenterInStockCmd(_ArrangeCmd):
    menu = "Centre in Stock"
    tip = "Move the selected shapes, as a group, to the middle of the stock"
    icon = "CenterInStock.svg"

    def moves(self, doc, objs):
        box = _stock_box(doc)
        if box is None:
            raise RuntimeError("There is no job (stock) to centre on")
        return arrange.center_in_stock_moves(objs, box)


_SEL = " of the selection (a single shape lines up with the stock)"
SNAP_COMMANDS = [
    ("FreeShapeoko_SnapGrid", SnapGridCommand()),
    ("FreeShapeoko_SnapObjects", SnapObjectsCommand()),
    ("FreeShapeoko_SnapGridSize", SnapGridSizeCommand()),
]
ARRANGE_COMMANDS = [
    ("FreeShapeoko_AlignLeft", AlignCmd("left", "Align Left", "Line up the left edges" + _SEL, "AlignLeft.svg")),
    ("FreeShapeoko_AlignHCenter", AlignCmd("hcenter", "Align Centres Horizontally",
                                           "Line up the centres left-right" + _SEL, "AlignHCenter.svg")),
    ("FreeShapeoko_AlignRight", AlignCmd("right", "Align Right", "Line up the right edges" + _SEL,
                                         "AlignRight.svg")),
    ("FreeShapeoko_AlignTop", AlignCmd("top", "Align Top", "Line up the top edges" + _SEL, "AlignTop.svg")),
    ("FreeShapeoko_AlignVCenter", AlignCmd("vcenter", "Align Centres Vertically",
                                           "Line up the centres top-bottom" + _SEL, "AlignVCenter.svg")),
    ("FreeShapeoko_AlignBottom", AlignCmd("bottom", "Align Bottom", "Line up the bottom edges" + _SEL,
                                          "AlignBottom.svg")),
    ("FreeShapeoko_DistributeH", DistributeCmd("x", "Distribute Horizontally",
                                               "Equal gaps left to right between three or more shapes",
                                               "DistributeH.svg")),
    ("FreeShapeoko_DistributeV", DistributeCmd("y", "Distribute Vertically",
                                               "Equal gaps bottom to top between three or more shapes",
                                               "DistributeV.svg")),
    ("FreeShapeoko_CenterInStock", CenterInStockCmd()),
]

for _name, _cmd in SNAP_COMMANDS + ARRANGE_COMMANDS:
    try:
        Gui.addCommand(_name, _cmd)
    except Exception as e:
        App.Console.PrintError("FreeShapeoko: failed to register command %s: %s\n" % (_name, e))
