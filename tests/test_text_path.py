# -*- coding: utf-8 -*-
"""Text on a path: letters follow the curve."""
import math
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import FreeCAD as App  # noqa: E402
import Part  # noqa: E402
import cam_ops  # noqa: E402
import text_path  # noqa: E402


class TestTextPath(unittest.TestCase):
    def setUp(self):
        self.font = cam_ops.default_font()
        if not self.font:
            self.skipTest("no font")
        self.line = Part.Wire([Part.makeLine(App.Vector(0, 0, 0), App.Vector(100, 0, 0))])

    def test_straight_path_upright_and_flipped(self):
        comp, n, dropped = text_path.layout("HI", self.font, 10.0, self.line, start_pct=0, align="start")
        bb = comp.BoundBox
        self.assertEqual((n, dropped), (2, 0))
        self.assertGreaterEqual(bb.XMin, -0.01)
        self.assertGreater(bb.YMin, -0.5)
        self.assertTrue(6.0 < bb.YMax < 12.0, bb)
        self.assertTrue(all(f.isValid() and f.Area > 1 for f in comp.Faces))
        fl, n2, _ = text_path.layout("HI", self.font, 10.0, self.line, start_pct=0, align="start", flip=True)
        fb = fl.BoundBox
        self.assertEqual(n2, 2)
        self.assertLess(fb.YMax, 0.5)                    # upside down, below the line, from the far end
        self.assertGreater(fb.XMin, 80.0)
        # centred, raised by an offset
        cc, _, _ = text_path.layout("HI", self.font, 10.0, self.line, start_pct=50, align="center", offset_mm=5)
        b = cc.BoundBox
        self.assertAlmostEqual((b.XMin + b.XMax) / 2, 50.0, delta=1.5)
        self.assertGreater(b.YMin, 4.4)

    def test_circle_letters_follow_curve(self):
        circle = Part.Wire([Part.makeCircle(40, App.Vector(50, 50, 0))])
        comp, n, dropped = text_path.layout("ABCDEFGH", self.font, 8.0, circle, start_pct=75, align="center",
                                            offset_mm=1.0)
        self.assertEqual((n, dropped), (8, 0))
        for f in comp.Faces:
            c = f.CenterOfMass
            r = math.hypot(c.x - 50, c.y - 50)
            self.assertTrue(40.5 < r < 50.0, r)            # upright, outside the rim
        angs = sorted(math.degrees(math.atan2(f.CenterOfMass.y - 50, f.CenterOfMass.x - 50)) for f in comp.Faces)
        self.assertTrue(40 < angs[0] < 90 < angs[-1] < 140, angs)   # spread round the top
        inside, _, _ = text_path.layout("ABC", self.font, 8.0, circle, start_pct=25, align="center", flip=True)
        for f in inside.Faces:
            c = f.CenterOfMass
            self.assertLess(math.hypot(c.x - 50, c.y - 50), 40.0)    # flipped: along the inside

    def test_open_path_drops_overflow_and_feature(self):
        short = Part.Wire([Part.makeLine(App.Vector(0, 0, 0), App.Vector(20, 0, 0))])
        _c, n, dropped = text_path.layout("LONG TEXT HERE", self.font, 10.0, short, start_pct=0)
        self.assertGreater(dropped, 0)
        self.assertGreater(n, 0)
        doc = App.newDocument("TP")
        try:
            ln = doc.addObject("Part::Feature", "L")
            ln.Shape = self.line
            feat, n, _d = text_path.make_text_on_path(doc, "OK", self.font, 10.0, ln, start_pct=10)
            self.assertEqual(n, 2)
            self.assertEqual(len(cam_ops.faces_from_objects([feat])), 2)    # ready for the wizards
            with self.assertRaises(RuntimeError):
                text_path.make_text_on_path(doc, "  ", self.font, 10.0, ln)
        finally:
            App.closeDocument(doc.Name)


if __name__ == "__main__":
    unittest.main()
