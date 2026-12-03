"""3D components: revolve profiles and the component list (record, edit, reorder, delete, rebuild).
Run under FreeCADCmd."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import FreeCAD as App  # noqa: E402
import Part  # noqa: E402
import numpy as np  # noqa: E402

import tests.test_integration_freecad as _it  # noqa: E402


class TestRevolveCurve(unittest.TestCase):
    def test_builtin_profiles(self):
        import relief
        u = np.array([0.0, 0.5, 1.0])
        for name in relief.REVOLVE_PROFILES:
            f = relief.revolve_curve(u, name)
            self.assertAlmostEqual(float(f[0]), 0.0, 6)
            self.assertAlmostEqual(float(f[-1]), 1.0, 6)
        self.assertAlmostEqual(float(relief.revolve_curve(0.5, "cone")), 0.5)
        self.assertGreater(float(relief.revolve_curve(0.5, "round")), 0.5)     # convex
        self.assertLess(float(relief.revolve_curve(0.5, "cove")), 0.5)         # concave
        self.assertAlmostEqual(float(relief.revolve_curve(0.5, "ogee")), 0.5)
        with self.assertRaises(ValueError):
            relief.revolve_curve(0.5, "zigzag")

    def test_drawn_profile(self):
        import relief
        path = Part.makePolygon([App.Vector(10, 0, 0), App.Vector(20, 8, 0), App.Vector(30, 8, 0)])
        pts = relief.profile_from_path(path)
        self.assertAlmostEqual(pts[0][0], 0.0)
        self.assertAlmostEqual(pts[-1][0], 1.0)
        self.assertAlmostEqual(float(relief.revolve_curve(0.25, pts)), 0.5, 2)
        self.assertAlmostEqual(float(relief.revolve_curve(0.9, pts)), 1.0, 4)
        with self.assertRaises(ValueError):
            relief.profile_from_path(Part.makeLine(App.Vector(0, 0, 0), App.Vector(0, 5, 0)))


class TestComponents(unittest.TestCase):
    setUp = _it.TestAdvancedOps.setUp
    tearDown = _it.TestAdvancedOps.tearDown

    def _obj(self, shape, name):
        o = self.doc.addObject("Part::Feature", name)
        o.Shape = shape
        self.doc.recompute()
        return o

    def _circle(self, r=25, c=(50, 50), name="Circle"):
        return self._obj(Part.Face(Part.Wire(Part.makeCircle(r, App.Vector(c[0], c[1], 0)))), name)

    def test_revolve_cone_is_radial(self):
        import relief
        faces = self.cam.faces_from_objects([self._circle()])
        xs, ys, Z, info = relief.compute_relief(self.job, faces, kind="revolve", height=10.0,
                                                revolve_profile="cone", cell=1.0)
        self.assertAlmostEqual(info["peak_height"], 10.0, 4)
        i0, j0 = int(abs(xs - 50).argmin()), int(abs(ys - 50).argmin())
        self.assertAlmostEqual(float(xs[i0]), 50.0, 6)                       # grid line through the centre
        i = int(abs(xs - 62.5).argmin())
        j = int(abs(ys - 62.5).argmin())
        bg = info["background_z"]
        # cone: height falls linearly with the distance from the centre, the same in every direction
        self.assertAlmostEqual(float(Z[i, j0]) - bg, 10.0 * (1 - abs(xs[i] - 50) / 25.0), 1)
        self.assertAlmostEqual(float(Z[i0, j]) - bg, 10.0 * (1 - abs(ys[j] - 50) / 25.0), 1)

    def test_record_edit_reorder_delete_rebuild(self):
        import relief
        a = self._circle(20, (35, 50), "A")
        b = self._circle(15, (70, 50), "B")
        obj, _ = relief.create_relief(self.job, [a], kind="dome", height=6.0, cell=1.5)
        obj2, _ = relief.create_relief(self.job, [b], kind="revolve", height=4.0, revolve_profile="cove",
                                       combine="add", cell=1.5)
        self.assertIs(obj, obj2)
        comps = relief.components(obj)
        self.assertEqual([c["objects"] for c in comps], [["A"], ["B"]])
        self.assertEqual(comps[1]["kw"]["revolve_profile"], "cove")
        self.assertIn("Revolve (cove)", relief.describe_component(self.doc, comps[1]))
        top_before = obj.Shape.BoundBox.ZMax
        # edit the dome higher and rebuild: same object, still two components, new shape
        comps[0]["kw"]["height"] = 9.0
        relief.rebuild_relief(self.job, obj, comps)
        self.assertEqual(len(relief.components(obj)), 2)
        xs, ys, Z = relief.decode_grid(getattr(obj, relief.GRID_PROP))
        ia, ib, j = int(abs(xs - 35).argmin()), int(abs(xs - 70).argmin()), int(abs(ys - 50).argmin())
        self.assertGreater(float(Z[ia, j]) - float(Z[ib, j]), 0.5)          # dome now clearly taller
        reliefs = [m for m in self.cam.model_objects(self.job) if relief.GRID_PROP in m.PropertiesList]
        self.assertEqual(len(reliefs), 1)                                    # rebuilt in place, not added
        # reorder and delete
        relief.rebuild_relief(self.job, obj, list(reversed(relief.components(obj))))
        self.assertEqual([c["objects"] for c in relief.components(obj)], [["B"], ["A"]])
        relief.rebuild_relief(self.job, obj, relief.components(obj)[1:])
        self.assertEqual([c["objects"] for c in relief.components(obj)], [["A"]])
        self.assertTrue(obj.Shape.isValid())
        self.assertNotEqual(round(obj.Shape.BoundBox.ZMax, 4), round(top_before - 100, 4))
        # a component whose shape was deleted is skipped; none left is an error
        comps = relief.components(obj) + [{"objects": ["Gone"], "kw": {"kind": "flat", "height": 2.0}}]
        _o, skipped = relief.rebuild_relief(self.job, obj, comps)
        self.assertEqual(skipped, 1)
        with self.assertRaises(ValueError):
            relief.rebuild_relief(self.job, obj, [])

    def test_wizard_kwargs_revolve(self):
        import relief
        kw = relief.wizard_kwargs("revolve", 5.0, 45.0, 0.0, True, 0.0, "merge", True, 0.0,
                                  revolve_profile="ogee")
        self.assertEqual((kw["kind"], kw["revolve_profile"]), ("revolve", "ogee"))
        self.assertNotIn("revolve_profile", relief.wizard_kwargs("flat", 5, 45, 0, True, 0, "add", True, 0))


if __name__ == "__main__":
    unittest.main()
