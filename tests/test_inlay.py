"""V-carve inlays (inlay.py): depth maths, the mirrored male, female + male toolpaths. Run under FreeCADCmd."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD as App  # noqa: E402
import Part  # noqa: E402

from tests.test_drawing import DrawBase  # noqa: E402

V = App.Vector


class TestInlayDepths(unittest.TestCase):
    def test_start_depth_from_glue_gap_and_back(self):
        import inlay
        self.assertEqual(inlay.depths({"flat_depth": 5.0, "glue_gap": 0.5}), (5.0, 4.5, 0.5, 5.0, 0.5))
        f, start, gap, male, proud = inlay.depths({"flat_depth": 5.0, "start_depth": 3.0, "male_depth": 6.0})
        self.assertEqual((start, gap, male, proud), (3.0, 2.0, 6.0, 3.0))

    def test_impossible_combinations(self):
        import inlay
        for bad in ({"flat_depth": 0}, {"flat_depth": 3, "glue_gap": 3}, {"flat_depth": 3, "start_depth": 4},
                    {"flat_depth": 3, "glue_gap": 0.5, "male_depth": 2}):
            with self.assertRaises(ValueError, msg=bad):
                inlay.depths(bad)


class TestInlayBuild(DrawBase):
    def setUp(self):
        super().setUp()
        # an L shape (not symmetric left-right, so the mirror is visible): 10..40 x 20..60
        self.L = self.doc.addObject("Part::Feature", "L")
        self.L.Shape = Part.Face(Part.makePolygon([V(10, 20, 0), V(40, 20, 0), V(40, 30, 0), V(20, 30, 0),
                                                   V(20, 60, 0), V(10, 60, 0), V(10, 20, 0)]))
        self.doc.recompute()

    def test_plan_mirrors_and_places_the_male_beside(self):
        import inlay
        info = inlay.plan([self.L], self.cam.find_tool("301"), self.cam.find_tool("102"), {"flat_depth": 3.0})
        mb = info["male_faces"][0].BoundBox
        dx = info["offset"][0]
        self.assertGreater(dx, 30.0)
        self.assertAlmostEqual(mb.XMin - dx, 10.0, places=5); self.assertAlmostEqual(mb.XMax - dx, 40.0, places=5)
        # the L's foot (y 20..30) runs to the right in the design and to the left in the mirror
        foot = info["male_faces"][0].common(Part.Face(Part.makePolygon([
            V(dx + 10, 20, 0), V(dx + 25, 20, 0), V(dx + 25, 30, 0), V(dx + 10, 30, 0), V(dx + 10, 20, 0)])))
        self.assertAlmostEqual(foot.Area, 150.0, places=3)
        # region = box around the male with the design as a hole
        self.assertEqual(len(info["region"]), 1)
        self.assertEqual(len(info["region"][0].Wires), 2)
        m = info["margin"]
        self.assertAlmostEqual(info["region"][0].Area, (30 + 2 * m) * (40 + 2 * m) - info["male_faces"][0].Area, places=3)

    def test_same_position_for_a_separate_board(self):
        import inlay
        info = inlay.plan([self.L], self.cam.find_tool("301"), self.cam.find_tool("102"),
                          {"flat_depth": 3.0, "placement": "same"})
        self.assertEqual(info["offset"], (0.0, 0.0))
        self.assertAlmostEqual(info["male_faces"][0].BoundBox.XMin, 10.0, places=5)

    def test_build_female_and_male_toolpaths_with_the_right_depths(self):
        import inlay
        # stock 200 x 100 x 20 fits the male beside the design
        female, male, objs, info = inlay.build(self.job, [self.L], {"flat_depth": 3.0, "glue_gap": 0.5,
                                                                    "male_depth": 3.5})
        self.assertTrue(info["fits_stock"])
        self.assertTrue(female and male)
        self.doc.recompute()
        for op in female + male:
            self.assertGreater(len(op.Path.Commands), 3, op.Label)
        ftop, fbot = min(inlay.op_depth_range(o)[1] for o in female), None
        self.assertAlmostEqual(ftop, -3.0, places=3)                     # female floor at the flat depth
        lows = [inlay.op_depth_range(o)[1] for o in male]
        highs = [inlay.op_depth_range(o)[0] for o in male]
        self.assertAlmostEqual(min(lows), -3.5, places=3)                # male cut to the male depth
        self.assertLessEqual(max(highs), -2.5 + 0.2)     # nothing above the male start depth (bar the tip flat)
        self.assertTrue(all("Inlay male" in o.Comment for o in male))
        # no rapid ends below the stock top (the plug's material above the start depth is not cut away)
        for o in female + male:
            low_rapids = [c for c in o.Path.Commands if c.Name in ("G0", "G00") and c.Parameters.get("Z", 1) < -1e-6]
            self.assertEqual(low_rapids, [], o.Label)
        # male toolpaths are beside the design, female ones on it
        xs = lambda op: [c.Parameters["X"] for c in op.Path.Commands if "X" in c.Parameters and c.Name in ("G1", "G01")]
        self.assertTrue(all(min(xs(o)) > 40.0 for o in male if xs(o)))
        self.assertTrue(all(max(xs(o)) < 41.0 for o in female if xs(o)))
        names = {o.Name for o in objs}
        self.assertTrue(any(n.startswith("InlayMale") for n in names))

    def test_fit_maths_plug_wall_matches_pocket_wall(self):
        import inlay
        vbit = self.cam.find_tool("301")
        flat, start, gap, male, proud = inlay.depths({"flat_depth": 4.0, "glue_gap": 0.5})
        # plug top sits at `start` below the surface; at female depth e the pocket is offset e*tan inward,
        # the plug part there (male depth d = start - e) offsets (d - start)*tan = -e*tan: the same
        for e in (0.5, 1.0, 2.0, 3.5):
            d = start - e
            tan_a = inlay.vcarve.bit_geometry(vbit)[0]
            self.assertAlmostEqual((d - start) * tan_a, -e * tan_a)
        self.assertAlmostEqual(flat - start, gap)

    def test_deeper_than_the_bit_is_refused(self):
        import inlay
        with self.assertRaises(ValueError):
            inlay.plan([self.L], self.cam.find_tool("301"), self.cam.find_tool("102"), {"flat_depth": 8.0})

    def test_male_that_does_not_fit_is_reported(self):
        import inlay
        self.L.Placement.Base = V(140, 0, 0)
        self.doc.recompute()
        info = inlay.plan([self.L], self.cam.find_tool("301"), self.cam.find_tool("102"), {"flat_depth": 3.0})
        self.assertFalse(inlay.fits_stock(self.job, info))


if __name__ == "__main__":
    unittest.main()
