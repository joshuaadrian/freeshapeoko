"""Tiled Post: post the active Job and split it into Y bands for parts longer than the bed."""

import os
import sys

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtGui

import freeshapeoko_path

if freeshapeoko_path.mod_path() not in sys.path:
    sys.path.insert(0, freeshapeoko_path.mod_path())

import post_settings
import tiling
from units_manager import get_units_manager


def _bed_y_mm():
    try:
        import machine_profiles
        return float(machine_profiles.get_profile_manager().get_active_profile().work_area_y)
    except Exception:
        return 400.0


class TiledPostDialog(QtGui.QDialog):
    def __init__(self, job, parent=None):
        super().__init__(parent or Gui.getMainWindow())
        self.setWindowTitle("Tiled Post (larger than the bed)")
        self.job = job
        self.um = get_units_manager()
        self.stock_y = job.Stock.Shape.BoundBox.YLength
        lay = QtGui.QVBoxLayout(self)
        intro = QtGui.QLabel(
            "Splits the job into bands along Y. Run tile 1, slide the board toward the front (-Y) "
            "by the pitch, set Y zero again at the same machine spot, run tile 2, and so on. X and Z "
            "zero stay the same. Uses your Post Settings.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        form = QtGui.QFormLayout()
        lay.addLayout(form)
        unit = self.um.get_unit_label().strip()
        self.tile = QtGui.QDoubleSpinBox()
        self.overlap = QtGui.QDoubleSpinBox()
        for s in (self.tile, self.overlap):
            s.setDecimals(4)
            s.setRange(0.0, 10000.0)
            s.setSuffix(" " + unit)
            s.valueChanged.connect(self._update)
        self.tile.setValue(self.um.mm_to_display(min(_bed_y_mm() - 25.0, self.stock_y)))
        self.tile.setToolTip("Length of each band along Y; keep it under your machine's Y travel")
        self.overlap.setToolTip("Cut this much of the previous band again so seams blend")
        form.addRow("Part length (Y):", QtGui.QLabel("%.3f %s" % (self.um.mm_to_display(self.stock_y), unit)))
        form.addRow("Tile length (Y):", self.tile)
        form.addRow("Overlap:", self.overlap)
        self.info = QtGui.QLabel("")
        form.addRow(self.info)
        box = QtGui.QDialogButtonBox(QtGui.QDialogButtonBox.Ok | QtGui.QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)
        self._update()

    def values_mm(self):
        return self.um.display_to_mm(self.tile.value()), self.um.display_to_mm(self.overlap.value())

    def _update(self, *_a):
        t, o = self.values_mm()
        try:
            bands = tiling.plan_tiles(self.stock_y, t, o)
            self.info.setText("%d tile(s), pitch %.3f %s" % (
                len(bands), self.um.mm_to_display(t - o), self.um.get_unit_label().strip()))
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
                "ToolTip": "Post the job as several files, one per Y band, for parts longer than the bed"}

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        job = _active_job()
        if job is None:
            QtGui.QMessageBox.warning(None, "No Job", "Create a project or job first.")
            return
        d = TiledPostDialog(job)
        if not d.exec_():
            return
        tile, overlap = d.values_mm()
        settings = post_settings.load()
        ext = settings.get("extension", ".nc")
        default = os.path.join(os.path.dirname(job.Document.FileName or os.path.expanduser("~")),
                               (job.Document.Label or "job") + ext)
        path, _ = QtGui.QFileDialog.getSaveFileName(None, "Save tiles as (base name)", default,
                                                    "G-code (*%s);;All files (*)" % ext)
        if not path:
            return
        try:
            paths = tiling.tile_job(job, tile, overlap, path, settings)
        except Exception as e:
            App.Console.PrintError("FreeShapeoko tiled post: %s\n" % e)
            QtGui.QMessageBox.critical(None, "Tiled Post", "Could not create tiles:\n%s" % e)
            return
        App.Console.PrintMessage("FreeShapeoko: wrote %d tiles\n" % len(paths))
        QtGui.QMessageBox.information(None, "Tiled Post", "Wrote %d files:\n%s" % (
            len(paths), "\n".join(os.path.basename(p) for p in paths)))


Gui.addCommand("FreeShapeoko_TiledPost", TiledPostCommand())
