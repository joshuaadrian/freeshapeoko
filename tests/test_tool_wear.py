# -*- coding: utf-8 -*-
"""Tool wear: usage from G-code, the log, life limits and warnings."""
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import tool_wear  # noqa: E402

GCODE = """G21
G90
; Operation: TC: #201 1/4in flat end mill
M6 T1
G0 Z5
G0 X0 Y0
G1 Z-2 F500
G1 X100 F1000
G0 Z5
G1 X0 Y0 Z5 F1000
; Operation: TC: #301 90 deg V-bit
M6 T2
G0 X0 Y10
G1 Z-1 F600
G1 X60 F1200
G0 Z5
M30
""".splitlines()


class TestToolWear(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "wear.json")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_usage_from_gcode(self):
        self.assertEqual(tool_wear.tool_names(GCODE), {1: "#201 1/4in flat end mill", 2: "#301 90 deg V-bit"})
        u = tool_wear.usage_from_gcode(GCODE)
        self.assertEqual(sorted(u), [1, 2])
        self.assertAlmostEqual(u[1]["cut_mm"], 102.0, places=3)        # plunge + cut, not the air move
        self.assertAlmostEqual(u[1]["seconds"], 2 / 500 * 60 + 100 / 1000 * 60, places=3)
        self.assertAlmostEqual(u[2]["cut_mm"], 61.0, places=3)
        self.assertEqual(u[2]["name"], "#301 90 deg V-bit")

    def test_inch_gcode_counts_in_mm(self):
        inch = ["G20", "M6 T1", "G0 Z0.2", "G1 Z-0.1 F20", "G1 X4 F40", "G0 Z0.2"]
        u = tool_wear.usage_from_gcode(inch)
        self.assertAlmostEqual(u[1]["cut_mm"], (0.1 + 4) * 25.4, places=2)
        self.assertAlmostEqual(u[1]["seconds"], 0.1 / 20 * 60 + 4 / 40 * 60, places=2)

    def test_log_life_and_reset(self):
        u = tool_wear.usage_from_gcode(GCODE)
        tool_wear.record(u, "sign", self.path)
        d = tool_wear.record(u, "sign", self.path)
        t = d["tools"]["#201"]
        self.assertEqual(t["jobs"], 2)
        self.assertAlmostEqual(t["cut_mm"], 204.0, places=2)
        self.assertEqual(len(d["history"]), 4)
        self.assertEqual(tool_wear.warnings(path=self.path), [])        # no life set
        life = t["seconds"] / 60.0 / 0.9                                 # 90 % used
        tool_wear.set_life("#201", life, self.path)
        w = tool_wear.warnings(path=self.path)
        self.assertEqual(len(w), 1)
        self.assertIn("near its life", w[0])
        self.assertEqual(tool_wear.warnings(path=self.path, names=["TC: #301 90 deg V-bit"]), [])
        self.assertEqual(len(tool_wear.warnings(path=self.path, names=["TC: #201 1/4in flat end mill"])), 1)
        tool_wear.record(u, "again", self.path)
        self.assertIn("past its life", tool_wear.warnings(path=self.path)[0])
        d = tool_wear.reset("#201", self.path)
        self.assertEqual(d["tools"]["#201"]["seconds"], 0.0)
        self.assertEqual(d["tools"]["#201"]["life_minutes"], life)
        self.assertEqual(tool_wear.warnings(path=self.path), [])
        d = tool_wear.remove("#301", self.path)
        self.assertNotIn("#301", d["tools"])

    def test_keys(self):
        self.assertEqual(tool_wear.key_for("TC: #201 flat"), "#201")
        self.assertEqual(tool_wear.key_for("201 flat"), "#201")
        self.assertEqual(tool_wear.key_for("My Bit"), "my bit")
        self.assertEqual(tool_wear.load(os.path.join(self.dir, "none.json")), {"tools": {}, "history": []})


if __name__ == "__main__":
    unittest.main()
