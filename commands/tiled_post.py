"""Tiled Post: post the active Job and split it into tiles (Y bands, X bands or a grid) for parts
bigger than the bed."""

import os
import sys

import FreeCAD as App
from commands import task_dock
import FreeCADGui as Gui
from PySide import QtGui

import freeshapeoko_path

if freeshapeoko_path.mod_path() not in sys.path:
    sys.path.insert(0, freeshapeoko_path.mod_path())

import post_settings
import tiling
from units_manager import get_units_manager


def _bed_mm(axis="y"):
    try:
        import machine_profiles
        p = machine_profiles.get_profile_manager().get_active_profile()
        return float(getattr(p, "work_area_" + axis))
    except Exception:
        return 400.0


def _bed_y_mm():
    return _bed_mm("y")


class TiledPostDialog(QtGui.QDialog):
    def __init__(self, job, parent=None):
        super().__init__(parent or Gui.getMainWindow())
        self.setWindowTitle("Tiled Post (larger than the bed)")
        self.job = job
        self.um = get_units_manager()
        self.stock_y = job.Stock.Shape.BoundBox.YLength
        self.stock_x = job.Stock.Shape.BoundBox.XLength
        lay = QtGui.QVBoxLayout(self)
        intro = QtGui.QLabel(
            "Splits the job into tiles. Run tile 1, slide the board by the pitch (toward the front for Y "
            "bands, to the left for X bands), set that axis's zero again at the same machine spot, run "
            "tile 2, and so on. Z zero (and the other axis) stay the same. Each file starts with what to "
            "do before it. Uses your Post Settings.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        form = QtGui.QFormLayout()
        self.form = form
        lay.addLayout(form)
        unit = self.um.get_unit_label().strip()
        self.axis = QtGui.QComboBox()
        self.axis.addItem("Along Y (long parts)", "Y")
        self.axis.addItem("Along X (wide parts)", "X")
        self.axis.addItem("Grid (X and Y)", "XY")
        self.axis.currentIndexChanged.connect(self._update)
        self.tile = QtGui.QDoubleSpinBox()
        self.tile_x = QtGui.QDoubleSpinBox()
        self.overlap = QtGui.QDoubleSpinBox()
        for s in (self.tile, self.tile_x, self.overlap):
            s.setDecimals(4)
            s.setRange(0.0, 10000.0)
            s.setSuffix(" " + unit)
            s.valueChanged.connect(self._update)
        self.tile.setValue(self.um.mm_to_display(min(_bed_y_mm() - 25.0, self.stock_y)))
        self.tile_x.setValue(self.um.mm_to_display(min(_bed_mm("x") - 25.0, self.stock_x)))
        self.tile.setToolTip("Length of each tile along Y; keep it under your machine's Y travel")
        self.tile_x.setToolTip("Width of each tile along X; keep it under your machine's X travel")
        self.overlap.setToolTip("Cut this much of the previous tile again so seams blend")
        form.addRow("Split:", self.axis)
        form.addRow("Part size (X x Y):", QtGui.QLabel("%.3f x %.3f %s" % (
            self.um.mm_to_display(self.stock_x), self.um.mm_to_display(self.stock_y), unit)))
        form.addRow("Tile length (Y):", self.tile)
        form.addRow("Tile width (X):", self.tile_x)
        form.addRow("Overlap:", self.overlap)
        self.info = QtGui.QLabel("")
        form.addRow(self.info)
        box = QtGui.QDialogButtonBox(QtGui.QDialogButtonBox.Ok | QtGui.QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)
        self._update()

    def values_mm(self):
        """(main tile length, overlap) - Y length, or the X width when splitting along X only."""
        main = self.tile_x if self.axis.currentData() == "X" else self.tile
        return self.um.display_to_mm(main.value()), self.um.display_to_mm(self.overlap.value())

    def tile_x_mm(self):
        return self.um.display_to_mm(self.tile_x.value())

    def _set_row(self, w, visible):
        lab = self.form.labelForField(w)
        for x in (w, lab):
            if x is not None:
                x.setVisible(visible)

    def _update(self, *_a):
        axis = self.axis.currentData() or "Y"
        self._set_row(self.tile, "Y" in axis)
        self._set_row(self.tile_x, "X" in axis)
        o = self.um.display_to_mm(self.overlap.value())
        ty = self.um.display_to_mm(self.tile.value()) if "Y" in axis else None
        tx = self.tile_x_mm() if "X" in axis else None
        try:
            tiles = tiling.plan_grid(self.stock_x, self.stock_y, tx, ty, o, axis)
            pitch = (ty if ty is not None else tx) - o
            self.info.setText("%d tile(s), pitch %.3f %s" % (
                len(tiles), self.um.mm_to_display(pitch), self.um.get_unit_label().strip()))
        except ValueError as e:
            self.info.setText(str(e))


def _active_job():
    doc = App.ActiveDocument
    if not doc:
        return None
    for o in Gui.Selection.getSelection():
        if hasattr(o, "Operations") and hasattr(o, "Stock"):
            return o
    jobs = [o for o in doc.Objects if hasattr(o, "Operations") and hasattr(o, "Stock")]
    return jobs[0] if jobs else None


class TiledPostCommand:
    def GetResources(self):
        return {"Pixmap": freeshapeoko_path.resource_path("Resources", "icons", "FreeShapeoko.svg"),
                "MenuText": "Tiled Post (larger than bed)...",
                "ToolTip": "Post the job as several files (Y bands, X bands or a grid) for parts bigger than the bed"}

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        job = _active_job()
        if job is None:
            QtGui.QMessageBox.warning(None, "No Job", "Create a project or job first.")
            return
        d = TiledPostDialog(job)
        if not task_dock.exec_dialog(d):
            return
        tile, overlap = d.values_mm()
        axis = d.axis.currentData() or "Y"
        settings = post_settings.load()
        ext = settings.get("extension", ".nc")
        default = os.path.join(os.path.dirname(job.Document.FileName or os.path.expanduser("~")),
                               (job.Document.Label or "job") + ext)
        path, _ = QtGui.QFileDialog.getSaveFileName(None, "Save tiles as (base name)", default,
                                                    "G-code (*%s);;All files (*)" % ext)
        if not path:
            return
        try:
            paths = tiling.tile_job(job, tile, overlap, path, settings, axis=axis, tile_x_mm=d.tile_x_mm())
        except Exception as e:
            App.Console.PrintError("FreeShapeoko tiled post: %s\n" % e)
            QtGui.QMessageBox.critical(None, "Tiled Post", "Could not create tiles:\n%s" % e)
            return
        App.Console.PrintMessage("FreeShapeoko: wrote %d tiles\n" % len(paths))
        QtGui.QMessageBox.information(None, "Tiled Post", "Wrote %d files:\n%s" % (
            len(paths), "\n".join(os.path.basename(p) for p in paths)))


Gui.addCommand("FreeShapeoko_TiledPost", TiledPostCommand())
