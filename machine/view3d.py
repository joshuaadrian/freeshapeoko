"""What the Shapeoko Control panel draws in FreeCAD's 3D view (work coordinates = model
coordinates, since FreeShapeoko posts with Z 0 at the stock top and the job origin as X0 Y0):

* the bit: a small cone whose tip is at the machine's current work position,
* the machine's travel envelope at the current zero (orange; red when the job does not fit),
* the loaded G-code's extents (blue), so job vs. travel can be checked before running.

The geometry helpers are pure Python (tested headless); MachineOverlay needs the GUI (pivy).

SPDX-License-Identifier: LGPL-2.1-or-later
"""


def envelope_work_box(travel, wco, positive_space=False):
    """Machine envelope [-travel, 0] (or [0, travel]) in work coordinates at offset *wco*:
    ((xmin, ymin, zmin), (xmax, ymax, zmax)) or None."""
    if not travel or wco is None or not all(travel):
        return None
    lo, hi = [], []
    for i in range(3):
        a, b = (0.0, travel[i]) if positive_space else (-travel[i], 0.0)
        lo.append(a - wco[i])
        hi.append(b - wco[i])
    return tuple(lo), tuple(hi)


def job_box(info):
    """((min), (max)) of a gcode_check.GcodeInfo, or None."""
    if info is None or not info.has_motion:
        return None
    return tuple(info.min), tuple(info.max)


def box_fits(inner, outer, tol=1e-3):
    if inner is None or outer is None:
        return True
    return all(inner[0][i] >= outer[0][i] - tol and inner[1][i] <= outer[1][i] + tol for i in range(3))


def box_edges(box):
    """12 edges of an axis-aligned box as point pairs."""
    (x0, y0, z0), (x1, y1, z1) = box
    c = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
         (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    idx = [(0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4), (0, 4), (1, 5), (2, 6), (3, 7)]
    return [(c[a], c[b]) for a, b in idx]


ORANGE = (1.0, 0.55, 0.0)
RED = (0.85, 0.1, 0.1)
BLUE = (0.1, 0.4, 0.95)
BIT = (0.9, 0.1, 0.6)


class MachineOverlay:
    """Coin nodes added to the active 3D view's scene graph. Safe to call when no view exists."""

    def __init__(self):
        self.view = None
        self.root = None
        self.bit_xf = None
        self.env_sep = None
        self.job_sep = None
        self.position = None
        self.envelope = None
        self.job = None

    def _coin(self):
        from pivy import coin
        return coin

    def attach(self):
        import FreeCADGui as Gui
        if self.root is not None:
            return True
        doc = Gui.ActiveDocument
        view = doc.ActiveView if doc else None
        if view is None or not hasattr(view, "getSceneGraph"):
            return False
        coin = self._coin()
        self.view = view
        self.root = coin.SoSeparator()
        self.root.setName("FreeShapeokoMachine")
        bit = coin.SoSeparator()
        self.bit_xf = coin.SoTranslation()
        bit.addChild(self.bit_xf)
        mat = coin.SoMaterial()
        mat.diffuseColor.setValue(*BIT)
        mat.transparency.setValue(0.2)
        bit.addChild(mat)
        cone_xf = coin.SoTransform()          # SoCone points along +Y: turn it tip-down, tip at origin
        cone_xf.rotation.setValue(coin.SbVec3f(1, 0, 0), 3.14159265 / 2)
        cone_xf.translation.setValue(0, 0, 3.0)
        bit.addChild(cone_xf)
        cone = coin.SoCone()
        cone.bottomRadius.setValue(3.175)
        cone.height.setValue(6.0)
        bit.addChild(cone)
        self.root.addChild(bit)
        self.env_sep = coin.SoSeparator()
        self.job_sep = coin.SoSeparator()
        self.root.addChild(self.env_sep)
        self.root.addChild(self.job_sep)
        view.getSceneGraph().addChild(self.root)
        return True

    def _lines(self, sep, box, color, width):
        coin = self._coin()
        sep.removeAllChildren()
        if box is None:
            return
        mat = coin.SoMaterial()
        mat.diffuseColor.setValue(*color)
        mat.emissiveColor.setValue(*color)
        style = coin.SoDrawStyle()
        style.lineWidth.setValue(width)
        coords = coin.SoCoordinate3()
        pts = [p for e in box_edges(box) for p in e]
        coords.point.setValues(0, len(pts), pts)
        lines = coin.SoLineSet()
        lines.numVertices.setValues(0, 12, [2] * 12)
        for n in (mat, style, coords, lines):
            sep.addChild(n)

    def update(self, position=None, envelope=None, job=None):
        """position: work (x, y, z) of the bit tip; envelope / job: boxes or None."""
        if self.root is None and not self.attach():
            return False
        if position is not None and position != self.position:
            self.position = position
            self.bit_xf.translation.setValue(*position)
        if envelope != self.envelope or job != self.job:
            self.envelope, self.job = envelope, job
            self._lines(self.env_sep, envelope, ORANGE if box_fits(job, envelope) else RED, 2)
            self._lines(self.job_sep, job, BLUE, 1)
        return True

    def detach(self):
        if self.root is not None and self.view is not None:
            try:
                self.view.getSceneGraph().removeChild(self.root)
            except Exception:
                pass
        self.__init__()
