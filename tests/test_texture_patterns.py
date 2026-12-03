"""Texture toolpath patterns (scoops, waves) and bits (ball-end, V-bit). Run under FreeCADCmd."""
import math
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD as App  # noqa: E402,F401

from tests.test_drawing import DrawBase  # noqa: E402


def _moves(op):
    out = []
    for ln in op.Gcode:
        m = re.match(r"G1 X(-?[\d.]+) Y(-?[\d.]+) Z(-?[\d.]+)", ln)
        if m:
            out.append(tuple(float(g) for g in m.groups()))
    return out


class TestTextureHelpers(unittest.TestCase):
    def setUp(self):
        import cam_ops
        self.cam = cam_ops

    def test_inset_per_bit(self):
        self.assertAlmostEqual(self.cam.texture_inset(self.cam.find_tool("101"), 1.0), 3.175 / 2)
        v = self.cam.find_tool("301")                                   # 90 deg, 0.25 mm tip
        self.assertAlmostEqual(self.cam.texture_inset(v, 1.0), 0.125 + 1.0, places=4)
        self.assertAlmostEqual(self.cam.texture_inset(v, 10.0), 3.175, places=4)   # never wider than the bit

    def test_point_in_polys_with_hole(self):
        sq = [(0, 0), (10, 0), (10, 10), (0, 10), (0, 0)]
        hole = [(4, 4), (6, 4), (6, 6), (4, 6), (4, 4)]
        self.assertTrue(self.cam._inside_polys(1, 1, [sq, hole]))
        self.assertFalse(self.cam._inside_polys(5, 5, [sq, hole]))
        self.assertFalse(self.cam._inside_polys(11, 5, [sq, hole]))

    def test_wave_runs_split_and_depth(self):
        sq = [(0, 0), (40, 0), (40, 10), (0, 10), (0, 0)]
        hole = [(15, 0), (25, 0), (25, 10), (15, 10), (15, 0)]          # cuts the row in two
        runs = self.cam.wave_runs([sq, hole], -5, 45, 5.0, 1.0, 8.0, 0.0, 1.0, 0.0, lambda u, v: (u, v))
        self.assertEqual(len(runs), 2)
        for run in runs:
            ys = [p[1] for p in run]
            self.assertLessEqual(max(ys), 6.0 + 1e-6)
            self.assertGreaterEqual(min(ys), 4.0 - 1e-6)
            self.assertTrue(all(0.5 <= p[2] <= 1.0 + 1e-9 for p in run))
        self.assertTrue(all(not (15 < p[0] < 25) for r in runs for p in r))


class TestTextureToolpaths(DrawBase):
    def setUp(self):
        super().setUp()
        self.rect = self.make("rect", anchor="bl", x=30, y=20, w=40, h=30)        # 30..70 x 20..50
        self.doc.recompute()
        self.top = self.job.Stock.Shape.BoundBox.ZMax

    def test_waves_stay_inside_and_are_continuous(self):
        ball = self.cam.find_tool("101")
        op, n = self.cam.create_texture(self.job, [self.rect], ball, depth_mm=0.8, spacing_mm=4.0, stroke_mm=10.0,
                                        randomness=0.3, seed=7, pattern="waves")
        mv = _moves(op)
        r = 3.175 / 2
        self.assertGreater(n, 3)
        self.assertGreater(len(mv) / n, 40)                         # long continuous runs, not short scoops
        self.assertTrue(all(30 + r - 0.05 <= x <= 70 - r + 0.05 and 20 + r - 0.05 <= y <= 50 - r + 0.05
                            for x, y, _z in mv))
        self.assertTrue(all(self.top - 0.8 - 1e-3 <= z < self.top for _x, _y, z in mv))
        self.assertIn("(waves)", op.Comment)
        ys = {round(y, 1) for _x, y, _z in mv}
        self.assertGreater(len(ys), 20)                             # it really swings sideways
        again, _ = self.cam.create_texture(self.job, [self.rect], ball, depth_mm=0.8, spacing_mm=4.0,
                                           stroke_mm=10.0, randomness=0.3, seed=7, pattern="waves", name="Again")
        self.assertEqual(list(op.Gcode), list(again.Gcode))         # same seed, same pattern

    def test_vbit_scoops_use_groove_margin(self):
        v = self.cam.find_tool("302")                               # 60 deg
        op, n = self.cam.create_texture(self.job, [self.rect], v, depth_mm=0.5, spacing_mm=2.0, stroke_mm=6.0,
                                        randomness=0.0, seed=1)
        inset = 0.125 + 0.5 * math.tan(math.radians(30))
        mv = _moves(op)
        self.assertGreater(n, 10)
        self.assertGreaterEqual(min(x for x, _y, _z in mv), 30 + inset - 0.05)
        self.assertLess(min(x for x, _y, _z in mv), 30 + 3.175)     # closer to the edge than a full bit radius
        import simulation as sim
        labels = [tp.label for tp in sim.from_job(self.job, corner=None, load=None).toolpaths]
        self.assertIn(op.Label, labels)

    def test_texture_on_rectangle_has_no_profile_error_and_cuts_inside(self):
        """Texture must not build (or re-run) a Profile on open edges, and scoops stay in the rect."""
        logged = []
        orig_err, orig_wrn = App.Console.PrintError, App.Console.PrintWarning

        def hook(orig):
            def wrapped(msg):
                logged.append(str(msg))
                return orig(msg)
            return wrapped

        App.Console.PrintError = hook(orig_err)
        App.Console.PrintWarning = hook(orig_wrn)
        try:
            op, n = self.cam.create_texture(self.job, [self.rect], self.cam.find_tool("101"),
                                            depth_mm=1.0, spacing_mm=4.0, stroke_mm=10.0,
                                            randomness=0.0, seed=1, name="TexQuiet")
        finally:
            App.Console.PrintError = orig_err
            App.Console.PrintWarning = orig_wrn
        err = [l for l in logged if "ERROR" in l or "open edge" in l.lower() or "enumeration" in l]
        self.assertEqual(err, [], logged)
        self.assertGreater(n, 3)
        mv = _moves(op)
        r = 3.175 / 2
        # TestTextureToolpaths.setUp draws a 40 x 30 mm rect at (30, 20)
        self.assertTrue(mv, "expected feed moves")
        self.assertTrue(all(30 + r - 0.05 <= x <= 70 - r + 0.05 and 20 + r - 0.05 <= y <= 50 - r + 0.05
                            for x, y, _z in mv), (min(x for x, y, z in mv), max(x for x, y, z in mv)))
        zmin = min(z for _x, _y, z in mv)
        self.assertAlmostEqual(zmin, self.top - 1.0, places=3)
        typ = type(op.Proxy).__name__ if getattr(op, "Proxy", None) else ""
        self.assertEqual(typ, "ObjectCustom", typ)

    def test_bad_pattern(self):
        with self.assertRaises(ValueError):
            self.cam.create_texture(self.job, [self.rect], self.cam.find_tool("101"), pattern="plaid")


if __name__ == "__main__":
    unittest.main()
