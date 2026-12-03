"""A 3D relief on a circle: the Circle draw tool makes a real circle, the relief only changes the stock inside
it ("Carve only inside the shapes"), the surroundings stay at the stock top, the 3D toolpaths cut below Z 0
inside the circle and nowhere else, and the simulator shows that removal. Run under FreeCADCmd."""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np  # noqa: E402

import tests.test_integration_freecad as _it  # noqa: E402
from tests.test_integration_freecad import _cut_points  # noqa: E402

R, CX, CY, PEAK = 25.0, 50.0, 50.0, 5.0     # the test stock is 100 x 100 x 20, top at Z 0


class TestCircleRelief(unittest.TestCase):
    setUp = _it.TestAdvancedOps.setUp
    tearDown = _it.TestAdvancedOps.tearDown

    def _circle(self):
        import drawing
        return drawing.create(self.doc, "circle", {"cx": CX, "cy": CY, "r": R}, "Circle")

    def _kw(self, **over):
        import relief
        kw = relief.wizard_kwargs("dome_h", PEAK, 45.0, 0.0, True, 0.0, "merge", True, 0.0, 1.0,
                                  inside_only=True)
        kw.update(cell=1.0)
        kw.update(over)
        return kw

    def test_circle_tool_makes_a_circle(self):
        sk = self._circle()
        edges = sk.Shape.Edges
        self.assertEqual(len(edges), 1)
        self.assertEqual(edges[0].Curve.__class__.__name__, "Circle")
        self.assertAlmostEqual(edges[0].Curve.Radius, R, 6)
        bb = sk.Shape.BoundBox
        self.assertEqual([round(v, 3) for v in (bb.XMin, bb.YMin, bb.XMax, bb.YMax)],
                         [CX - R, CY - R, CX + R, CY + R])
        faces = self.cam.faces_from_objects([sk])
        self.assertEqual(len(faces), 1)
        self.assertAlmostEqual(faces[0].Area, math.pi * R * R, 1)

    def test_relief_is_clipped_to_the_circle(self):
        import relief
        faces = self.cam.faces_from_objects([self._circle()])
        xs, ys, Z, info = relief.compute_relief(self.job, faces, **self._kw())
        top = info["stock_top"]
        self.assertAlmostEqual(info["peak_height"], PEAK, 4)
        self.assertAlmostEqual(float(Z.max()), top, 6)                       # dome peak is flush with the stock top
        self.assertLess(float(Z.min()), top - PEAK + 1.0)                    # the rim is `peak` lower (to a cell)
        self.assertGreaterEqual(float(Z.min()), top - PEAK - 1e-6)
        X, Y = np.meshgrid(xs, ys, indexing="ij")
        carved = Z < top - 1e-6
        self.assertTrue(carved.any())
        tol = 1.5                                                            # a couple of grid cells
        self.assertGreaterEqual(float(X[carved].min()), CX - R - tol)
        self.assertLessEqual(float(X[carved].max()), CX + R + tol)
        self.assertGreaterEqual(float(Y[carved].min()), CY - R - tol)
        self.assertLessEqual(float(Y[carved].max()), CY + R + tol)
        d = np.hypot(X - CX, Y - CY)
        self.assertTrue(np.all(Z[d > R + 1.5] == top))                       # surroundings untouched
        i0, j0 = int(abs(xs - CX).argmin()), int(abs(ys - CY).argmin())
        self.assertAlmostEqual(float(Z[i0, j0]), top, 3)                     # the dome's top is at its centre
        near_rim = (d > R - 4.0) & (d < R - 2.0)
        self.assertTrue(np.all(Z[near_rim] < top - 1.0))                     # a dome: lower toward the rim
        self.assertTrue(np.all(Z[d < R - 0.5] >= top - PEAK - 1e-6))

    def test_without_inside_only_the_surroundings_are_cut_down(self):
        import relief
        faces = self.cam.faces_from_objects([self._circle()])
        kw = self._kw()
        kw.pop("inside_only")
        xs, ys, Z, info = relief.compute_relief(self.job, faces, **kw)
        self.assertFalse(info["inside_only"])
        self.assertAlmostEqual(float(Z[0, 0]), info["stock_top"] - PEAK, 4)  # a corner of the stock is lowered
        # a stock-sized component list entry keeps the flag so Rebuild gives the same relief
        obj, _ = relief.create_relief(self.job, [self._circle()], **self._kw())
        self.assertTrue(relief.components(obj)[0]["kw"]["inside_only"])
        top = self.job.Stock.Shape.BoundBox.ZMax
        relief.rebuild_relief(self.job, obj, relief.components(obj))
        _x, _y, Z2 = relief.decode_grid(getattr(obj, relief.GRID_PROP))
        self.assertAlmostEqual(float(Z2[0, 0]), top, 6)

    def test_solid_is_sane(self):
        import relief
        obj, info = relief.create_relief(self.job, [self._circle()], **self._kw())
        shape = obj.Shape
        self.assertTrue(shape.isValid())
        self.assertGreater(shape.Volume, 0)
        sb = self.job.Stock.Shape.BoundBox
        self.assertAlmostEqual(shape.BoundBox.ZMax, sb.ZMax, 4)              # the dome reaches the stock top
        self.assertLess(len(shape.Faces), 12000)                             # a few thousand triangles, not tens
        # the solid is the stock minus the carved dome: smaller than the whole block by about
        # what the dome pocket removes (less than a full disc of `peak` depth)
        block = sb.XLength * sb.YLength * sb.ZLength
        removed = block - shape.Volume
        self.assertGreater(removed, 0.3 * math.pi * R * R * PEAK)
        self.assertLess(removed, math.pi * (R + 1.5) ** 2 * PEAK)
        self.assertIn(obj.Name, [m.Name for m in self.cam.model_objects(self.job)])

    def test_toolpath_cuts_inside_the_circle_and_the_simulator_shows_it(self):
        import relief
        import simulation
        if not self.cam.ocl_available():
            self.skipTest("OpenCamLib not installed")
        relief.create_relief(self.job, [self._circle()], **self._kw())
        rough, _ = self.cam.create_3d_rough(self.job, self.cam.find_tool("201"))
        fin, _ = self.cam.create_3d_finish(self.job, self.cam.find_tool("101"), quality="draft")
        for op in (rough, fin):
            pts = np.array(_cut_points(op))
            self.assertGreater(len(pts), 100, op.Label)
            d = np.hypot(pts[:, 0] - CX, pts[:, 1] - CY)
            inside_low = (pts[:, 2] < -0.5) & (d < R)
            self.assertGreater(int(inside_low.sum()), 50, "%s has no cuts below Z 0 inside the circle" % op.Label)
            far = d > R + 3.175 + 1.5                                        # beyond the bit's reach
            self.assertTrue(np.all(pts[far][:, 2] >= -0.05), "%s cuts the stock outside the circle" % op.Label)
        self.assertLess(min(p[2] for p in _cut_points(fin)), -2.0)           # the finish goes well down the dome
        sim = simulation.from_job(self.job, cell=1.0, corner=None, load=None)
        self.assertEqual(len(sim.toolpaths), 2)
        h = sim.state(sim.total_steps())
        xs, ys = h.xs(), h.ys()
        X, Y = np.meshgrid(xs, ys)
        d = np.hypot(X - CX, Y - CY)
        removed = h.z < h.top - 0.2
        self.assertGreater(int(removed.sum()), 300)                          # the simulator shows removal
        self.assertTrue(np.all(h.z[d > R + 3.175 + 1.5] >= h.top - 0.02))    # and only inside the circle
        self.assertLess(float(h.z[d < R - 1.0].min()), h.top - 2.0)          # well down the dome's sides
        self.assertAlmostEqual(h.z_at(CX, CY), h.top, delta=1.0)             # while the dome's top is left
        # every feed move stays over the circle (bbox + bit radius + margin), not the whole stock
        for op, dia in ((rough, 6.35), (fin, 3.175)):
            pts = np.array(_cut_points(op))
            margin = dia / 2.0 + self.cam.RELIEF_BOUND_MARGIN_MM + 2.0
            self.assertGreaterEqual(float(pts[:, 0].min()), CX - R - margin, op.Label)
            self.assertLessEqual(float(pts[:, 0].max()), CX + R + margin, op.Label)
            self.assertGreaterEqual(float(pts[:, 1].min()), CY - R - margin, op.Label)
            self.assertLessEqual(float(pts[:, 1].max()), CY + R + margin, op.Label)
        # much shorter than a full-stock raster: the 100 mm stock would take several times longer
        import simulation
        total = 0.0
        for op in (rough, fin):
            moves, _ = simulation.moves_from_commands(op.Path.Commands, (0, 0, 10), 1524)
            total += simulation.estimate_seconds(moves)
        self.assertLess(total, 15 * 60)                                       # under 15 minutes on this 50 mm circle

    def test_display_mesh_stays_inside_the_circle(self):
        import relief
        faces = self.cam.faces_from_objects([self._circle()])
        xs, ys, Z, info = relief.compute_relief(self.job, faces, **self._kw())
        tris = relief.carved_display_triangles(xs, ys, Z, info["stock_top"])
        self.assertGreater(len(tris), 20)
        pts = tris.reshape(-1, 3)
        margin = 2.0
        self.assertGreaterEqual(float(pts[:, 0].min()), CX - R - margin)
        self.assertLessEqual(float(pts[:, 0].max()), CX + R + margin)
        self.assertGreaterEqual(float(pts[:, 1].min()), CY - R - margin)
        self.assertLessEqual(float(pts[:, 1].max()), CY + R + margin)
        self.assertLess(float(pts[:, 2].min()), info["stock_top"] - 1.0)
        self.assertLessEqual(float(pts[:, 2].max()), info["stock_top"] + 1e-6)
        # the CAM solid still spans the stock (drop-cutter model is unchanged)
        obj, _ = relief.create_relief(self.job, [self._circle()], **self._kw())
        sb = self.job.Stock.Shape.BoundBox
        self.assertAlmostEqual(obj.Shape.BoundBox.XLength, sb.XLength, delta=0.1)
        disp = self.doc.getObject(getattr(obj, relief.DISPLAY_PROP, "") or "")
        self.assertIsNotNone(disp)
        bb = disp.Mesh.BoundBox
        self.assertGreaterEqual(bb.XMin, CX - R - margin)
        self.assertLessEqual(bb.XMax, CX + R + margin)

    def test_full_stock_mode_still_covers_the_stock(self):
        """With Carve only inside the shapes off, 3D Rough still rasters the whole stock."""
        import relief
        if not self.cam.ocl_available():
            self.skipTest("OpenCamLib not installed")
        kw = self._kw()
        kw.pop("inside_only")
        relief.create_relief(self.job, [self._circle()], **kw)
        rough, _ = self.cam.create_3d_rough(self.job, self.cam.find_tool("201"))
        self.assertFalse(getattr(rough, self.cam.BOUND_PROP, None))
        pts = np.array(_cut_points(rough))
        self.assertGreater(len(pts), 100)
        # reaches near the stock edges (the 100 x 100 test stock, inset by the 1/4" bit)
        self.assertLess(float(pts[:, 0].min()), 8.0)
        self.assertGreater(float(pts[:, 0].max()), 92.0)
        self.assertLess(float(pts[:, 1].min()), 8.0)
        self.assertGreater(float(pts[:, 1].max()), 92.0)


if __name__ == "__main__":
    unittest.main()
