"""Chamfer / round-over edge toolpath: size by width or depth, V-bit, chamfer mill and round-over bits.
Run under FreeCADCmd."""
import math
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD as App  # noqa: E402,F401

from tests.test_drawing import DrawBase  # noqa: E402


def _xy_z(op):
    pts = [(float(m.group(1)), float(m.group(2))) for ln in op.Gcode
           for m in [re.match(r"G1 X(-?[\d.]+) Y(-?[\d.]+)", ln)] if m]
    zs = [float(ln.split("Z")[1].split()[0]) for ln in op.Gcode if ln.startswith("G1 Z")]
    return pts, zs


class TestChamferSize(unittest.TestCase):
    def setUp(self):
        import cam_ops
        self.cam = cam_ops

    def test_vbit_width_and_depth(self):
        vbit = self.cam.find_tool("301")                        # 90 deg: depth == width
        d, w, off, capped = self.cam.chamfer_size(vbit, 2.0, "width")
        self.assertAlmostEqual(d, 2.0, places=4)
        self.assertAlmostEqual(w, 2.0, places=4)
        self.assertAlmostEqual(off, 0.125, places=4)
        self.assertFalse(capped)
        v60 = self.cam.find_tool("302")
        d, w, _o, _c = self.cam.chamfer_size(v60, 1.5, "depth")
        self.assertAlmostEqual(d, 1.5, places=4)
        self.assertAlmostEqual(w, 1.5 * math.tan(math.radians(30)), places=4)
        d, w, _o, capped = self.cam.chamfer_size(vbit, 20.0, "depth")
        self.assertTrue(capped)
        self.assertAlmostEqual(d, self.cam.vbit_limits(vbit)[2], places=4)
        with self.assertRaises(ValueError):
            self.cam.chamfer_size(vbit, 1.0, "sideways")

    def test_roundover_geometry(self):
        ro = self.cam.find_tool("RO-125")
        self.assertEqual(ro["type"], "RoundOver")
        r, tip = self.cam.roundover_limits(ro)
        self.assertAlmostEqual(r, 3.175, places=3)
        self.assertAlmostEqual(tip, 3.175 / 2, places=3)
        d, w, off, capped = self.cam.chamfer_size(ro, 3.175, "width")      # full radius
        self.assertAlmostEqual(d, 3.175, places=3)
        self.assertAlmostEqual(w, 3.175, places=3)
        self.assertAlmostEqual(off, tip, places=4)
        self.assertFalse(capped)
        d, w, _o, _c = self.cam.chamfer_size(ro, 1.0, "depth")             # partial round
        self.assertAlmostEqual(w, r - math.sqrt(r * r - 1.0), places=4)
        d2, w2, _o, _c = self.cam.chamfer_size(ro, w, "width")             # width <-> depth round trip
        self.assertAlmostEqual(d2, 1.0, places=4)
        _d, _w, _o, capped = self.cam.chamfer_size(ro, 5.0, "width")
        self.assertTrue(capped)

    def test_roundover_fallback_radius_from_diameter(self):
        r, tip = self.cam.roundover_limits({"type": "RoundOver", "geometry": {"diameter": 10.0, "tip_diameter": 2.0}})
        self.assertAlmostEqual(r, 4.0)
        self.assertAlmostEqual(tip, 1.0)

    def test_simulated_roundover_profile(self):
        import simulation as sim
        bit = sim.Bit.from_tool(self.cam.find_tool("RO-125"))
        self.assertEqual(bit.kind, "RoundOver")
        r, tip = 3.175, 3.175 / 2
        hs = bit.height([0.0, tip, tip + r / 2, tip + r, tip + r + 1])
        self.assertAlmostEqual(float(hs[0]), 0.0)
        self.assertAlmostEqual(float(hs[1]), 0.0, places=6)
        self.assertAlmostEqual(float(hs[2]), math.sqrt(r * r - (r / 2) ** 2), places=4)
        self.assertAlmostEqual(float(hs[3]), r, places=4)
        self.assertAlmostEqual(float(hs[4]), r, places=4)


class TestChamferToolpaths(DrawBase):
    def setUp(self):
        super().setUp()
        self.rect = self.make("rect", anchor="bl", x=30, y=20, w=40, h=30)        # 30..70 x 20..50
        self.doc.recompute()
        self.top = self.job.Stock.Shape.BoundBox.ZMax

    def test_depth_mode_on_vbit(self):
        op, used = self.cam.create_chamfer(self.job, [self.rect], self.cam.find_tool("302"), 1.2, "Outside",
                                           by="depth")
        _pts, zs = _xy_z(op)
        self.assertEqual([round(self.top - z, 3) for z in zs], [1.2])
        self.assertAlmostEqual(used, 1.2 * math.tan(math.radians(30)), places=3)
        self.assertIn("deep", op.Comment)

    def test_roundover_outside_and_inside(self):
        ro = self.cam.find_tool("RO-125")
        tip = 3.175 / 2
        op, used = self.cam.create_chamfer(self.job, [self.rect], ro, 3.175, "Outside", stepdown_mm=1.6,
                                           name="Round")
        self.doc.recompute()
        pts, zs = _xy_z(op)
        self.assertAlmostEqual(min(x for x, _ in pts), 30 - tip, places=2)          # tip edge on the outline
        self.assertAlmostEqual(max(x for x, _ in pts), 70 + tip, places=2)
        self.assertEqual([round(self.top - z, 2) for z in zs], [1.59, 3.17])     # two passes to full radius
        self.assertAlmostEqual(used, 3.175, places=3)
        self.assertTrue(op.Comment.startswith("Round-over"))
        inside, _ = self.cam.create_chamfer(self.job, [self.rect], ro, 1.0, "Inside", name="RoundIn")
        pts, _zs = _xy_z(inside)
        self.assertAlmostEqual(min(x for x, _ in pts), 30 + tip, places=2)
        import simulation as sim
        labels = [tp.label for tp in sim.from_job(self.job, corner=None, load=None).toolpaths]
        self.assertIn("Round", labels)
        self.assertIn("RoundIn", labels)


if __name__ == "__main__":
    unittest.main()
