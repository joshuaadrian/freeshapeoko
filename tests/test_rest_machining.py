"""Rest machining (cam_ops.create_rest_pocket with FreeCAD CAM's UseRestMachining, and the Rest Machining
command's selection helpers). Run under FreeCADCmd."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD as App  # noqa: E402,F401

from tests.test_drawing import DrawBase  # noqa: E402


def feed_xy(op):
    import simulation
    moves, _ = simulation.moves_from_commands(op.Path.Commands, (0.0, 0.0, 100.0))
    return [m for m in moves if not m.rapid]


class TestRestMachining(DrawBase):
    def setUp(self):
        super().setUp()
        self.rect = self.make("rect", anchor="bl", x=10, y=10, w=60, h=40)        # 10..70 x 10..50
        self.doc.recompute()

    def test_needs_an_earlier_toolpath(self):
        with self.assertRaises(RuntimeError):
            self.cam.create_rest_pocket(self.job, [self.rect], self.cam.find_tool("102"), 3.0)

    def test_rest_pocket_cuts_far_less_than_a_full_pocket_and_only_near_the_walls(self):
        big, _ = self.cam.create_pocket(self.job, [self.rect], self.cam.find_tool("201"), 3.0)
        full, _ = self.cam.create_pocket(self.job, [self.rect], self.cam.find_tool("102"), 3.0, name="Full")
        full_len = self.cam.cut_length(full)
        self.job.Operations.Group = [o for o in self.job.Operations.Group if o is not full]
        self.doc.removeObject(full.Name)
        rest, _rec, earlier = self.cam.create_rest_pocket(self.job, [self.rect], self.cam.find_tool("102"), 3.0)
        self.assertTrue(rest.UseRestMachining)
        self.assertEqual([o.Name for o, _d in earlier], [big.Name])
        self.assertIn(big.Label, rest.Comment)
        self.assertIs(self.job.Operations.Group[-1], rest)            # runs after the big bit
        rest_len = self.cam.cut_length(rest)
        self.assertGreater(rest_len, 0.0)
        self.assertLess(rest_len, 0.6 * full_len, (rest_len, full_len))
        # nothing in the middle of the pocket: the 1/4" bit cleared it
        mids = [m for m in feed_xy(rest) if 25 < m.p1[0] < 55 and 22 < m.p1[1] < 38]
        self.assertEqual(mids, [])
        # but the corners are reached by the 1/8" bit (radius 1.5875 from the walls)
        corner = [m for m in feed_xy(rest) if m.p1[0] < 13 and m.p1[1] < 13]
        self.assertTrue(corner)

    def test_earlier_ops_stop_at_the_given_op_and_skip_inactive(self):
        a, _ = self.cam.create_pocket(self.job, [self.rect], self.cam.find_tool("201"), 3.0, name="A")
        b, _ = self.cam.create_pocket(self.job, [self.rect], self.cam.find_tool("102"), 3.0, name="B")
        self.assertEqual([o.Name for o, _d in self.cam.earlier_clearing_ops(self.job, b)], [a.Name])
        a.Active = False
        self.assertEqual([o.Name for o, _d in self.cam.earlier_clearing_ops(self.job)], [b.Name])
        dia = dict((o.Name, d) for o, d in self.cam.earlier_clearing_ops(self.job))
        self.assertAlmostEqual(dia[b.Name], 3.175, places=3)

    def test_selection_helpers_take_shapes_from_a_toolpath(self):
        cam = self.cam
        big, _ = self.cam.create_pocket(self.job, [self.rect], self.cam.find_tool("201"), 4.0)
        shapes, op = cam.rest_source_from_selection([big])
        self.assertIs(op, big)
        self.assertTrue(shapes and shapes[0].TypeId == "Part::Feature")
        self.assertAlmostEqual(cam.op_depth_mm(big), 4.0, places=3)
        self.assertEqual(cam.op_library_tool(big)["part_number"], "201")
        rest, _r, _e = self.cam.create_rest_pocket(self.job, shapes, self.cam.find_tool("102"), 4.0)
        self.assertGreater(self.cam.cut_length(rest), 0.0)
        shapes2, op2 = cam.rest_source_from_selection([self.rect])
        self.assertEqual(shapes2, [self.rect]); self.assertIsNone(op2)


if __name__ == "__main__":
    unittest.main()
