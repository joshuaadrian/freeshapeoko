"""Printable setup sheet (setup_sheet.py). Run under FreeCADCmd."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD as App  # noqa: E402

from tests.test_drawing import DrawBase  # noqa: E402


class TestZero(unittest.TestCase):
    def test_zero_words(self):
        import setup_sheet as ss
        self.assertEqual(ss.zero_description(App.BoundBox(0, 0, -20, 200, 100, 0)),
                         "front-left corner; Z0 at the top of the stock")
        self.assertEqual(ss.zero_description(App.BoundBox(-100, -50, 0, 100, 50, 20)),
                         "centre of the stock; Z0 at the bottom (spoilboard)")
        self.assertIn("X 5.00, Y 7.00", ss.zero_description(App.BoundBox(-5, -7, -10, 95, 93, 0)))


class TestSetupSheet(DrawBase):
    def setUp(self):
        super().setUp()
        import setup_sheet
        self.ss = setup_sheet
        self.rect = self.make("rect", anchor="bl", x=30, y=20, w=40, h=30)
        self.doc.recompute()

    def build(self):
        a, _ = self.cam.create_pocket(self.job, [self.rect], self.cam.find_tool("201"), 3.0, name="Clear")
        b = self.cam.create_profile(self.job, [self.rect], self.cam.find_tool("201"), 6.0, side="Outside",
                                    name="Cutout")
        b = b[0] if isinstance(b, tuple) else b
        c, _ = self.cam.create_pocket(self.job, [self.rect], self.cam.find_tool("102"), 1.0, name="Detail")
        return a, b, c

    def test_collect_ops_bits_and_time(self):
        a, b, c = self.build()
        info = self.ss.collect(self.job, rapid_mm_min=5000.0, tool_change_s=30.0, spinup_s=3.0)
        self.assertEqual([o["label"] for o in info["ops"]], ["Clear", "Cutout", "Detail"])
        self.assertEqual(len(info["changes"]), 2)
        self.assertEqual(info["changes"][0]["ops"], ["Clear", "Cutout"])
        self.assertEqual(info["changes"][1]["ops"], ["Detail"])
        self.assertAlmostEqual(info["ops"][0]["bottom"], -3.0, places=3)
        self.assertAlmostEqual(info["ops"][1]["bottom"], -6.0, places=3)
        self.assertAlmostEqual(info["deepest"], -6.0, places=3)
        self.assertAlmostEqual(info["ops"][0]["diameter"], 6.35, places=2)
        self.assertGreater(info["ops"][0]["feed"], 0)
        self.assertTrue(all(o["seconds"] > 0 for o in info["ops"]))
        self.assertAlmostEqual(info["overhead_s"], 2 * 3.0 + 30.0)
        self.assertAlmostEqual(info["total_s"], info["cutting_s"] + info["overhead_s"])
        self.assertEqual((round(info["stock"]["x"], 3), round(info["stock"]["z"], 3)), (200.0, 20.0))
        c.Active = False                                             # inactive toolpaths are left off
        self.doc.recompute()
        info2 = self.ss.collect(self.job)
        self.assertEqual([o["label"] for o in info2["ops"]], ["Clear", "Cutout"])
        self.assertEqual(len(info2["changes"]), 1)

    def test_html_and_write(self):
        self.build()
        info = self.ss.collect(self.job, rapid_mm_min=5000.0)
        h = self.ss.render_html(info)
        for s in ("Setup sheet: ", "Clear", "Cutout", "Detail", "front-left corner", "Bit changes (2)",
                  "-6.00 mm", "<ol><li><b>T"):
            self.assertIn(s, h)
        hi = self.ss.render_html(info, units="in")
        self.assertIn("-0.236 in", hi)
        self.assertIn("in/min", hi)
        info["ops"][0]["label"] = "<b>x</b>"
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", self.ss.render_html(info))
        with tempfile.TemporaryDirectory() as d:
            p, info3 = self.ss.write(self.job, os.path.join(d, "s.html"))
            self.assertTrue(open(p, encoding="utf-8").read().startswith("<!DOCTYPE html>"))
            self.assertEqual(len(info3["ops"]), 3)


if __name__ == "__main__":
    unittest.main()
