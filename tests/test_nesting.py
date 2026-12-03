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
        plan, unplaced = self.n.plan(self.parts, self.box, spacing=5.0, margin=4.0, rotation_step=90, mode="box")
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
        plan, unplaced = self.n.plan(extra, self.box, spacing=5.0, margin=2.0, rotation_step=0, mode="box")
        self.assertEqual(len(plan), 4)
        self.assertEqual(len(unplaced), 1)
        with self.assertRaises(ValueError):
            self.n.plan(extra, self.box, margin=60.0, mode="box")
        with self.assertRaises(ValueError):
            self.n.plan(extra, self.box, margin=60.0)
        with self.assertRaises(ValueError):
            self.n.plan(extra, self.box, mode="hex")

    def test_toolpaths_follow_moved_parts(self):
        op, _ = self.cam.create_pocket(self.job, [self.parts[3]], self.cam.find_tool("201"), 2.0, name="CirclePocket")
        plan, _u = self.n.plan([self.parts[3]], self.box, spacing=0, margin=10.0, rotation_step=0, mode="box")
        self.n.apply(self.doc, plan)
        xs = [c.Parameters["X"] for c in op.Path.Commands if "X" in c.Parameters]
        self.assertLess(max(xs), 10.0 + 30.0)                         # circle now at 10..40 in X
        self.assertGreater(min(xs), 10.0)


def _triangle(doc, name, legs):
    import Part
    o = doc.addObject("Part::Feature", name)
    o.Shape = Part.Face(Part.makePolygon([App.Vector(0, 0, 0), App.Vector(legs, 0, 0), App.Vector(0, legs, 0),
                                          App.Vector(0, 0, 0)]))
    return o


class TestRaster(unittest.TestCase):
    def setUp(self):
        import nesting
        self.n = nesting

    def test_rasterise_fills_and_keeps_holes(self):
        sq = [((0, 0), (10, 0), (10, 10), (0, 10), (0, 0))]
        hole = [((3, 3), (7, 3), (7, 7), (3, 7), (3, 3))]
        m = self.n.rasterise([(sq[0], True), (hole[0], True)], 0, 0, 1.0, 10, 10)
        self.assertTrue(m[0, 0] and m[9, 9] and m[1, 5])
        self.assertFalse(m[5, 5])                                   # hole stays free
        self.assertEqual(int(m.sum()), 100 - 9)                   # hole cells the outline doesn't touch

    def test_dilate_grows_by_the_gap(self):
        import numpy as np
        m = np.zeros((3, 3), dtype=bool)
        m[1, 1] = True
        d = self.n.dilate(m, 2)
        self.assertEqual(d.shape, (7, 7))
        self.assertTrue(d[3, 1] and d[3, 5] and d[1, 3] and d[5, 3])
        self.assertFalse(d[0, 0])

    def test_pack_raster_interlocks(self):
        import numpy as np
        t = np.tril(np.ones((40, 40), dtype=bool))[::-1]            # right triangle, legs along the bottom-left
        opts = [(0, t), (180, t[::-1, ::-1])]
        placed, unplaced = self.n.pack_raster([("a", opts), ("b", opts)], 48, 48, 2)
        self.assertEqual(unplaced, [])
        self.assertEqual({placed["a"][0], placed["b"][0]}, {0, 180})


class TestTrueShapeNesting(DrawBase):
    def setUp(self):
        super().setUp()
        import nesting
        self.n = nesting

    def test_triangles_pair_up_where_boxes_cannot(self):
        tris = [_triangle(self.doc, "Tri%d" % i, 80.0) for i in range(2)]
        self.doc.recompute()
        box = App.BoundBox(0, 0, -10, 100, 100, 0)
        _p, un_box = self.n.plan(tris, box, spacing=2.0, margin=2.0, rotation_step=90, mode="box")
        self.assertEqual(len(un_box), 1)                            # two 80 x 80 boxes don't fit
        plan, unplaced = self.n.plan(tris, box, spacing=2.0, margin=2.0, rotation_step=90)
        self.assertEqual(unplaced, [])
        self.n.apply(self.doc, plan)
        self.assertGreaterEqual(self.n.min_gap(tris), 2.0 - 0.05)
        import snapping
        for o in tris:
            b = snapping.tight_box(o.Shape)
            self.assertTrue(b.XMin >= 2.0 - 1e-3 and b.YMin >= 2.0 - 1e-3 and b.XMax <= 98.0 + 1e-3
                            and b.YMax <= 98.0 + 1e-3, (b.XMin, b.YMin, b.XMax, b.YMax))

    def test_circles_keep_the_true_gap_and_beat_boxes(self):
        circles = [self.make("circle", cx=0, cy=0, r=10) for _ in range(14)]
        self.doc.recompute()
        box = App.BoundBox(0, 0, -10, 90, 90, 0)
        _p, un_box = self.n.plan(circles, box, spacing=1.0, margin=0.0, rotation_step=0, mode="box")
        plan, unplaced = self.n.plan(circles, box, spacing=1.0, margin=0.0, rotation_step=0)
        self.assertLessEqual(len(unplaced), len(un_box))
        self.n.apply(self.doc, plan)
        placed = [o for o in circles if o in plan]
        self.assertGreaterEqual(self.n.min_gap(placed), 1.0 - 0.05)

    def test_fifty_parts_in_reasonable_time(self):
        import time
        parts = []
        for i in range(50):
            k = i % 3
            if k == 0:
                parts.append(self.make("rect", anchor="bl", x=0, y=0, w=40 + i % 5 * 10, h=25))
            elif k == 1:
                parts.append(self.make("circle", cx=0, cy=0, r=12 + i % 4 * 3))
            else:
                parts.append(_triangle(self.doc, "T%d" % i, 50.0))
        self.doc.recompute()
        stock = App.BoundBox(0, 0, -18, 1220, 610, 0)                  # 4 x 2 ft sheet
        t0 = time.time()
        plan, unplaced = self.n.plan(parts, stock, spacing=6.35, margin=10.0, rotation_step=90)
        took = time.time() - t0
        self.assertLess(took, 30.0, took)
        self.assertEqual(unplaced, [])
        self.n.apply(self.doc, plan)
        self.assertGreaterEqual(self.n.min_gap(parts), 6.35 - 0.05)


if __name__ == "__main__":
    unittest.main()
