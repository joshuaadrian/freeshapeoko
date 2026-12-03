"""Toolpaths turn with rotated shapes (select_move.rotate_objects; Rotate and Nest Parts). Run under FreeCADCmd."""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD as App  # noqa: E402

from tests.test_drawing import DrawBase  # noqa: E402


def feed_box(op):
    xs, ys, cur = [], [], {"X": 0.0, "Y": 0.0}
    for c in op.Path.Commands:
        for k in "XY":
            if k in c.Parameters:
                cur[k] = c.Parameters[k]
        if c.Name in ("G1", "G01", "G2", "G02", "G3", "G03"):
            xs.append(cur["X"])
            ys.append(cur["Y"])
    return min(xs), min(ys), max(xs), max(ys)


class TestRotateGcode(unittest.TestCase):
    def test_points_modal_words_and_arcs(self):
        import select_move as sm
        out = sm.rotate_gcode(["(start)", "G0 X10 Y0", "G1 X20 F500", "G2 X0 Y10 I-10 J0", "G1 Z-1"], 90, 0, 0)
        self.assertEqual(out[0], "(start)")
        self.assertEqual(out[1], "G0 X0.0000 Y10.0000")
        self.assertEqual(out[2], "G1 F500 X0.0000 Y20.0000")          # Y was modal: both words written
        self.assertEqual(out[3], "G2 X-10.0000 Y0.0000 I0.0000 J-10.0000")
        self.assertEqual(out[4], "G1 Z-1")
        lines = ["G1 X12.5 Y-3 F800", "G3 X5 Y5 I1 J2 (arc)"]
        back = lines
        for _ in range(4):
            back = sm.rotate_gcode(back, 90, 7, 3)
        for a, b in zip(lines, back):
            wa = [float(t[1:]) for t in a.split() if t[0] in "XYIJ"]
            wb = [float(t[1:]) for t in b.split() if t[0] in "XYIJ"]
            self.assertEqual(len(wa), len(wb))
            for p, q in zip(wa, wb):
                self.assertAlmostEqual(p, q, places=3)
        self.assertIn("(arc)", back[1])


class TestRotateFollow(DrawBase):
    def setUp(self):
        super().setUp()
        import select_move
        self.sm = select_move
        self.rect = self.make("rect", anchor="bl", x=40, y=30, w=60, h=20)       # 40..100 x 30..50, centre 70, 40
        self.doc.recompute()
        self.doc.UndoMode = 1

    def test_pocket_profile_tabs_and_chamfer_turn_with_the_shape(self):
        pocket, _ = self.cam.create_pocket(self.job, [self.rect], self.cam.find_tool("201"), 2.0, name="P")
        prof = self.cam.create_profile(self.job, [self.rect], self.cam.find_tool("201"), 4.0, side="Outside",
                                       name="Cut")
        prof = prof[0] if isinstance(prof, tuple) else prof
        tabs, _rep = self.cam.add_tabs(self.job, prof, [(70, 30), (70, 50)], 6.0, 2.0)
        cham, _w = self.cam.create_chamfer(self.job, [self.rect], self.cam.find_tool("301"), 1.0, name="Ch")
        self.doc.recompute()
        self.doc.openTransaction("Rotate")
        self.sm.rotate_objects([self.rect], 90)
        self.doc.commitTransaction()
        b = self.rect.Shape.BoundBox
        self.assertAlmostEqual(b.XMin, 60.0, places=4)                           # now 60..80 x 10..70
        self.assertAlmostEqual(b.YMin, 10.0, places=4)
        x0, y0, x1, y1 = feed_box(pocket)
        self.assertTrue(60 < x0 < x1 < 80 and 10 < y0 < y1 < 70, (x0, y0, x1, y1))
        x0, y0, x1, y1 = feed_box(prof if prof in self.job.Operations.Group else tabs)
        self.assertTrue(55 < x0 < 61 and 79 < x1 < 85 and 5 < y0 < 11 and 69 < y1 < 75, (x0, y0, x1, y1))
        tp = sorted((round(p.x, 3), round(p.y, 3)) for p in tabs.Positions)
        self.assertTrue(all(abs(y - 40) < 1e-3 for _x, y in tp), tp)            # on the cut path, a tool radius out
        self.assertEqual([x for x, _y in tp], [round(60 - 3.175, 3), round(80 + 3.175, 3)])
        x0, y0, x1, y1 = feed_box(cham)
        self.assertTrue(abs(x0 - 60) < 2 and abs(x1 - 80) < 2 and abs(y0 - 10) < 2 and abs(y1 - 70) < 2,
                        (x0, y0, x1, y1))
        self.doc.undo()
        self.doc.recompute()
        x0, y0, x1, y1 = feed_box(pocket)
        self.assertTrue(40 < x0 < x1 < 100 and 30 < y0 < y1 < 50, "undo turns the toolpath back")

    def test_nesting_turns_and_moves_toolpaths(self):
        import nesting
        tall = self.make("rect", anchor="bl", x=150, y=2, w=20, h=96)          # only fits on its side
        self.doc.recompute()
        pocket, _ = self.cam.create_pocket(self.job, [tall], self.cam.find_tool("201"), 2.0, name="TallPocket")
        other, _ = self.cam.create_pocket(self.job, [self.rect], self.cam.find_tool("201"), 2.0, name="Other")
        box = App.BoundBox(0, 0, -20, 200, 60, 0)
        plan, unplaced = nesting.plan([tall, self.rect], box, spacing=4.0, margin=2.0, rotation_step=90)
        self.assertEqual(unplaced, [])
        rotated = nesting.apply(self.doc, plan)
        self.assertIn(tall, rotated)
        for shape, op in ((tall, pocket), (self.rect, other)):
            b = shape.Shape.BoundBox
            x0, y0, x1, y1 = feed_box(op)
            self.assertTrue(b.XMin < x0 < x1 < b.XMax and b.YMin < y0 < y1 < b.YMax,
                            (op.Label, (x0, y0, x1, y1), (b.XMin, b.YMin, b.XMax, b.YMax)))
        self.assertGreater(feed_box(pocket)[2] - feed_box(pocket)[0], 60.0)    # the pocket is lying down too


if __name__ == "__main__":
    unittest.main()
