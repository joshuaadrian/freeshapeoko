"""Nesting (nesting.py): packing maths and parts placed on the stock. pack() tests run anywhere; the rest
under FreeCADCmd."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD as App  # noqa: E402

from tests.test_drawing import DrawBase  # noqa: E402


def _no_overlap(placed, sizes, spacing):
    rects = []
    for k, (a, x, y) in placed.items():
        w, h = sizes[k][a]
        rects.append((x, y, w, h))
    for i, r in enumerate(rects):
        for s in rects[i + 1:]:
            if not (r[0] + r[2] + spacing <= s[0] + 1e-6 or s[0] + s[2] + spacing <= r[0] + 1e-6
                    or r[1] + r[3] + spacing <= s[1] + 1e-6 or s[1] + s[3] + spacing <= r[1] + 1e-6):
                return False
    return True


class TestPack(unittest.TestCase):
    def setUp(self):
        import nesting
        self.n = nesting

    def test_angles(self):
        self.assertEqual(self.n.angles(90), [0.0, 90.0, 180.0, 270.0])
        self.assertEqual(self.n.angles(0), [0.0])
        self.assertEqual(len(self.n.angles(15)), 24)

    def test_pack_fits_inside_without_overlap_and_reports_misfits(self):
        sizes = {k: {0: (w, h), 90: (h, w)} for k, w, h in
                 [("a", 60, 20), ("b", 60, 20), ("c", 45, 45), ("d", 30, 30), ("e", 300, 5)]}
        parts = [(k, [(a, w, h) for a, (w, h) in v.items()]) for k, v in sizes.items()]
        placed, unplaced = self.n.pack(parts, 100, 100, spacing=4)
        self.assertEqual(unplaced, ["e"])
        self.assertEqual(set(placed), {"a", "b", "c", "d"})
        self.assertTrue(_no_overlap(placed, sizes, 4))
        for k, (a, x, y) in placed.items():
            w, h = sizes[k][a]
            self.assertTrue(x >= 0 and y >= 0 and x + w <= 100 + 1e-6 and y + h <= 100 + 1e-6, (k, x, y, w, h))

    def test_rotation_makes_a_long_part_fit(self):
        placed, unplaced = self.n.pack([("tall", [(0, 20, 90), (90, 90, 20)]), ("wide", [(0, 90, 20)])],
                                       100, 45, spacing=2)
        self.assertEqual(unplaced, [])
        self.assertEqual(placed["tall"][0], 90)
        self.assertEqual(self.n.pack([("tall", [(0, 20, 90)])], 100, 45)[1], ["tall"])

    def test_many_small_parts_fill_the_sheet(self):
        parts = [("p%d" % i, [(0, 18, 18)]) for i in range(30)]
        placed, unplaced = self.n.pack(parts, 100, 100, spacing=2)      # 5 x 5 grid of 20 mm cells
        self.assertEqual(len(placed), 25)
        self.assertEqual(len(unplaced), 5)


class TestNestJob(DrawBase):
    def setUp(self):
        super().setUp()
        import nesting
        self.n = nesting
        self.box = self.job.Stock.Shape.BoundBox                       # 200 x 100
        mk = self.make
        self.parts = [mk("rect", anchor="bl", x=10, y=10, w=80, h=40),
                      mk("rect", anchor="bl", x=20, y=20, w=80, h=40),   # overlapping on purpose
                      mk("rect", anchor="bl", x=30, y=30, w=30, h=95),   # only fits rotated (92 mm between margins)
                      mk("circle", cx=50, cy=50, r=15)]
        self.doc.recompute()

    def test_nest_places_everything_apart_inside_the_stock(self):
        self.doc.UndoMode = 1                                            # as in the GUI
        plan, unplaced = self.n.plan(self.parts, self.box, spacing=5.0, margin=4.0, rotation_step=90)
        self.assertEqual(unplaced, [])
        rotated = self.n.apply(self.doc, plan)
        self.assertIn(self.parts[2], rotated)
        self.assertEqual(set(rotated), {o for o, (a, _x, _y) in plan.items() if a})
        self.assertEqual(self.n.overlaps(self.parts, spacing=5.0 - 0.01), [])
        import snapping
        for o in self.parts:
            b = snapping.tight_box(o.Shape)
            self.assertGreaterEqual(b.XMin, self.box.XMin + 4.0 - 1e-3)
            self.assertGreaterEqual(b.YMin, self.box.YMin + 4.0 - 1e-3)
            self.assertLessEqual(b.XMax, self.box.XMax - 4.0 + 1e-3)
            self.assertLessEqual(b.YMax, self.box.YMax - 4.0 + 1e-3)
        b2 = snapping.tight_box(self.parts[2].Shape)
        self.assertAlmostEqual(b2.XLength, 95.0, places=3)             # turned on its side
        self.doc.undo()
        self.doc.recompute()
        self.assertAlmostEqual(snapping.tight_box(self.parts[0].Shape).XMin, 10.0, places=3)

    def test_too_many_parts_reports_the_rest(self):
        extra = [self.make("rect", anchor="bl", x=0, y=0, w=90, h=45) for _ in range(5)]
        self.doc.recompute()
        plan, unplaced = self.n.plan(extra, self.box, spacing=5.0, margin=2.0, rotation_step=0)
        self.assertEqual(len(plan), 4)
        self.assertEqual(len(unplaced), 1)
        with self.assertRaises(ValueError):
            self.n.plan(extra, self.box, margin=60.0)

    def test_toolpaths_follow_moved_parts(self):
        op, _ = self.cam.create_pocket(self.job, [self.parts[3]], self.cam.find_tool("201"), 2.0, name="CirclePocket")
        plan, _u = self.n.plan([self.parts[3]], self.box, spacing=0, margin=10.0, rotation_step=0)
        self.n.apply(self.doc, plan)
        xs = [c.Parameters["X"] for c in op.Path.Commands if "X" in c.Parameters]
        self.assertLess(max(xs), 10.0 + 30.0)                         # circle now at 10..40 in X
        self.assertGreater(min(xs), 10.0)


if __name__ == "__main__":
    unittest.main()
