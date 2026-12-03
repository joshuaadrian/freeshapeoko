"""Dogbone / T-bone corners (dogbone.py) on profiles and pockets. Run under FreeCADCmd."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD as App  # noqa: E402,F401

from tests.test_drawing import DrawBase  # noqa: E402

CORNERS = [(30, 20), (70, 20), (70, 50), (30, 50)]
R = 6.35 / 2


class TestDogbone(DrawBase):
    def setUp(self):
        super().setUp()
        import dogbone
        self.db = dogbone
        self.rect = self.make("rect", anchor="bl", x=30, y=20, w=40, h=30)        # 30..70 x 20..50
        self.doc.recompute()
        self.tool = self.cam.find_tool("201")                                      # 1/4" end mill

    def reach(self, op):
        return [round(self.db.closest_reach(op, c), 3) for c in CORNERS]

    def test_inside_profile_corners_are_reached(self):
        op = self.cam.create_profile(self.job, [self.rect], self.tool, 3.0, side="Inside")
        op = op[0] if isinstance(op, tuple) else op
        before = self.reach(op)
        self.assertTrue(all(r > R + 1.0 for r in before), before)                  # round bit leaves radii
        d = self.db.add_dogbones(self.job, op)
        after = self.reach(d)
        self.assertTrue(all(abs(r - R) < 0.02 for r in after), after)              # tool edge touches the corner
        self.assertGreaterEqual(self.db.bone_count(d), 4)
        self.assertIn(d, self.job.Operations.Group)
        self.assertNotIn(op, self.job.Operations.Group)
        self.assertFalse(self.db.can_dress(d))                                     # no double dogbones

    def test_pocket_corners_and_tbone_style(self):
        op, _ = self.cam.create_pocket(self.job, [self.rect], self.tool, 3.0)
        d = self.db.add_dogbones(self.job, op, style="tbone_h")
        self.assertEqual(d.Style, "T-bone horizontal")
        after = self.reach(d)
        self.assertTrue(all(r < R + 0.02 for r in after), after)
        xs = [c.Parameters["X"] for c in d.Path.Commands if "X" in c.Parameters]
        ys = [c.Parameters["Y"] for c in d.Path.Commands if "Y" in c.Parameters]
        self.assertAlmostEqual(min(xs), 30.0, places=2)            # horizontal T-bone: runs on in X into the end wall
        self.assertAlmostEqual(min(ys), 20.0 + R, places=2)        # ... and never into the side walls
        self.assertTrue(self.db.can_dress(self.cam.create_pocket(self.job, [self.rect], self.tool, 1.0)[0]))

    def test_outside_profile_of_a_rectangle_gets_no_bones_and_options(self):
        op = self.cam.create_profile(self.job, [self.rect], self.tool, 3.0, side="Outside")
        op = op[0] if isinstance(op, tuple) else op
        n = len(op.Path.Commands)
        d = self.db.add_dogbones(self.job, op, length="custom", custom_mm=1.5)
        self.assertEqual(self.db.bone_count(d), 0)
        self.assertEqual(len(d.Path.Commands), n)
        self.assertEqual((d.Incision, round(d.Custom.Value, 3)), ("custom", 1.5))
        with self.assertRaises(ValueError):
            self.db.add_dogbones(self.job, d)
        with self.assertRaises(ValueError):
            self.db.add_dogbones(self.job, op)                     # already replaced by its dressup
        op2, _ = self.cam.create_pocket(self.job, [self.rect], self.tool, 1.0)
        with self.assertRaises(ValueError):
            self.db.add_dogbones(self.job, op2, style="zigzag")
        self.assertIn(op2, self.job.Operations.Group)


if __name__ == "__main__":
    unittest.main()
