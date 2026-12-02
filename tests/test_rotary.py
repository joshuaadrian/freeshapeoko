"""Rotary (wrapped) jobs: flat layout and wrapping (needs numpy: run under FreeCAD's Python)."""

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import rotary  # noqa: E402

C = rotary.Cmd
S = {"enabled": True, "diameter": 50.0, "length": 150.0}


class TestRotary(unittest.TestCase):
    def test_flat_layout(self):
        c = math.pi * 50
        self.assertEqual([round(v, 3) for v in rotary.flat_size(S)], [150.0, round(c, 3), 25.0])
        self.assertEqual([round(v, 3) for v in rotary.flat_size(dict(S, axis="Y"))], [round(c, 3), 150.0, 25.0])
        self.assertEqual((rotary.wrapped_axis(S), rotary.letter(S)), ("Y", "A"))
        self.assertEqual(rotary.letter(dict(S, output="port")), "Y")
        self.assertEqual(rotary.letter(dict(S, axis="Y", output="port")), "X")
        self.assertEqual(rotary.z_offset(S), 25.0)
        self.assertEqual(rotary.z_offset(dict(S, zero="surface")), 0.0)
        self.assertAlmostEqual(rotary.to_degrees(c / 4, S), 90.0)
        n = rotary.normalized({"diameter": -1, "axis": "q", "output": "zz", "zero": "?", "x": 1})
        self.assertEqual((n["diameter"], n["axis"], n["output"], n["zero"]), (1.0, "X", "A", "axis"))
        self.assertIn("Y wrapped to A", rotary.describe(S))

    def test_wrap_line_and_feed_scaling(self):
        c = math.pi * 50
        cmds = [C("G0", {"X": 10, "Y": 0, "Z": 5}), C("G1", {"Z": -2, "F": 300}),
                C("G1", {"Y": c / 4, "F": 1000}), C("G1", {"X": 20, "F": 1000})]
        out, end = rotary.wrap_commands(cmds, (0, 0, 10), S)
        self.assertEqual([o.Name for o in out], ["G0", "G1", "G1", "G1"])
        self.assertTrue(all("Y" not in o.Parameters for o in out))
        self.assertEqual(out[0].Parameters, {"X": 10.0, "A": 0.0, "Z": 30.0})          # Z0 on the axis: +radius
        self.assertAlmostEqual(out[1].Parameters["Z"], 23.0)
        self.assertAlmostEqual(out[1].Parameters["F"], 300.0)                           # plunge: no angle change
        turn = out[2].Parameters
        self.assertAlmostEqual(turn["A"], 90.0)
        # 39.27 mm of surface at 1000 mm/min = 2.356 s; the controller sees 90 "units" -> F 2291.8
        self.assertAlmostEqual(turn["F"], 1000.0 * 90.0 / (c / 4), places=3)
        self.assertAlmostEqual(out[3].Parameters["F"], 1000.0)
        self.assertAlmostEqual(end[1], c / 4)

    def test_arcs_become_lines_and_others_pass(self):
        cmds = [C("G1", {"X": 10, "Y": 10, "Z": -1, "F": 800}), C("G2", {"X": 20, "Y": 10, "I": 5, "J": 0}),
                C("M3", {"S": 18000}), C("G81", {"X": 30, "Y": 5, "Z": -3, "R": 2, "F": 200})]
        out, _ = rotary.wrap_commands(cmds, (0, 0, 5), dict(S, zero="surface"))
        names = [o.Name for o in out]
        self.assertNotIn("G2", names)
        self.assertNotIn("G81", names)
        self.assertIn("M3", names)
        self.assertGreater(names.count("G1"), 10)
        self.assertAlmostEqual(min(o.Parameters.get("Z", 0) for o in out), -3.0)    # surface zero: Z unchanged
        a = [o.Parameters["A"] for o in out if "A" in o.Parameters]
        self.assertTrue(all(0 <= v <= 15 / (math.pi * 50) * 360 + 1e-6 for v in a))   # arc tops out at Y 15


if __name__ == "__main__":
    unittest.main()
