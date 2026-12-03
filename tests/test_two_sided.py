"""Two-sided jobs (two_sided.py): flip maths, alignment pins, side 2 shapes, posting one side. Run under FreeCADCmd."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD as App  # noqa: E402

from tests.test_drawing import DrawBase  # noqa: E402

V = App.Vector


class TestFlipMaths(unittest.TestCase):
    def setUp(self):
        import two_sided
        self.ts = two_sided
        self.box = App.BoundBox(0, 0, -20, 200, 100, 0)

    def test_flip_and_back_is_identity(self):
        for axis in ("x", "y"):
            for p in ((10, 20), (150, 90), (100, 50)):
                q = self.ts.flip_xy(p[0], p[1], axis, self.box)
                self.assertEqual(self.ts.flip_xy(q[0], q[1], axis, self.box), p)
        self.assertEqual(self.ts.flip_xy(10, 20, "x", self.box), (10, 80))
        self.assertEqual(self.ts.flip_xy(10, 20, "y", self.box), (190, 20))
        with self.assertRaises(ValueError):
            self.ts.flip_xy(0, 0, "z", self.box)

    def test_pins_sit_on_the_flip_line_and_map_onto_themselves(self):
        for axis in ("x", "y"):
            pins = self.ts.pin_positions(self.box, axis, 12.0)
            self.assertEqual(len(pins), 2)
            flipped = sorted(self.ts.flip_xy(x, y, axis, self.box) for x, y in pins)
            self.assertEqual(flipped, sorted(pins))
        self.assertEqual(self.ts.pin_positions(self.box, "y", 12.0), [(100.0, 12.0), (100.0, 88.0)])
        self.assertEqual(self.ts.pin_positions(self.box, "x", 12.0), [(12.0, 50.0), (188.0, 50.0)])
        with self.assertRaises(ValueError):
            self.ts.pin_positions(self.box, "y", 60.0)

    def test_pin_gcode_pecks_or_helix(self):
        g = self.ts.pin_gcode([(10, 10)], 6.35, 6.35, 21.0, 0.0, 5.0, 5.0, 1000, 300)
        plunges = [l for l in g if l.startswith("G1 Z")]
        self.assertEqual([l.split()[1] for l in plunges], ["Z-5.0000", "Z-10.0000", "Z-15.0000", "Z-20.0000", "Z-21.0000"])
        h = self.ts.pin_gcode([(10, 10)], 10.0, 6.35, 6.0, 0.0, 5.0, 2.0, 1000, 300)
        arcs = [l for l in h if l.startswith("G2")]
        self.assertEqual(len(arcs), 4)                      # 3 helix turns + a flat circle at the bottom
        self.assertIn("I-1.8250", arcs[0])
        with self.assertRaises(ValueError):
            self.ts.pin_gcode([(0, 0)], 3.0, 6.35, 5.0, 0.0, 5.0, 1.0, 1000, 300)


class TestTwoSidedJob(DrawBase):
    def setUp(self):
        super().setUp()
        import two_sided
        self.ts = two_sided
        self.rect = self.make("rect", anchor="bl", x=30, y=20, w=40, h=30)        # 30..70 x 20..50
        self.doc.recompute()

    def test_create_pins_drills_through_into_the_spoilboard(self):
        op, pins = self.ts.create_pins(self.job, "y", 6.35, 10.0, 3.0, self.cam.find_tool("201"))
        self.assertEqual(pins, [(100.0, 10.0), (100.0, 90.0)])
        self.assertEqual(self.ts.side_of(op), 0)
        zs = [c.Parameters["Z"] for c in op.Path.Commands if "Z" in c.Parameters]
        self.assertAlmostEqual(min(zs), -23.0, places=4)               # 20 mm stock + 3 mm spoilboard
        centres = set(self.ts.hole_centres(op))
        self.assertEqual(centres, {(100.0, 10.0), (100.0, 90.0)})
        self.assertIn("flip about Y", op.Comment)
        self.assertEqual(self.ts.pins_clear_of(pins, 6.35, [self.rect]), [])
        self.assertEqual(self.ts.pins_clear_of([(50, 35)], 6.35, [self.rect]), [self.rect])

    def test_side2_shapes_are_mirrored_into_their_folder(self):
        box = self.ts.stock_box(self.job)
        s2 = self.ts.make_side2_shapes(self.doc, [self.rect], "y", box)
        b = s2[0].Shape.BoundBox
        self.assertEqual((round(b.XMin, 6), round(b.XMax, 6), round(b.YMin, 6)), (130.0, 170.0, 20.0))
        self.assertIn(s2[0], self.doc.getObject("Side2Shapes").Group)
        s2x = self.ts.make_side2_shapes(self.doc, [self.rect], "x", box)
        bx = s2x[0].Shape.BoundBox
        self.assertEqual((round(bx.YMin, 6), round(bx.YMax, 6), round(bx.XMin, 6)), (50.0, 80.0, 30.0))
        import select_move
        self.assertTrue(select_move.is_design_object(s2[0], self.job))       # pickable / movable like a drawn shape

    def test_posting_one_side_at_a_time(self):
        pins, _ = self.ts.create_pins(self.job, "y", 6.35, 10.0, 3.0, self.cam.find_tool("201"))
        top, _ = self.cam.create_pocket(self.job, [self.rect], self.cam.find_tool("201"), 3.0, name="Top")
        s2 = self.ts.make_side2_shapes(self.doc, [self.rect], "y", self.ts.stock_box(self.job))
        bottom, _ = self.cam.create_pocket(self.job, s2, self.cam.find_tool("201"), 3.0, name="Bottom")
        self.ts.tag_side(bottom, 2)
        on, off = self.ts.set_active_side(self.job, 1)
        self.assertEqual(set(off), {bottom.Label})
        self.assertTrue(pins.Active and top.Active and not bottom.Active)
        self.assertLess(len(bottom.Path.Commands), 3)                  # inactive: posts nothing
        self.assertEqual(self.ts.active_side(self.job), 1)
        self.ts.set_active_side(self.job, 2)
        self.assertTrue(pins.Active and bottom.Active and not top.Active)
        self.assertGreater(len(bottom.Path.Commands), 5)
        self.assertEqual(self.ts.active_side(self.job), 2)
        xs = [c.Parameters["X"] for c in bottom.Path.Commands if c.Name in ("G1", "G01") and "X" in c.Parameters]
        self.assertGreater(min(xs), 125.0)                              # cut where the mirrored shape is
        with self.assertRaises(ValueError):
            self.ts.set_active_side(self.job, 3)


if __name__ == "__main__":
    unittest.main()
