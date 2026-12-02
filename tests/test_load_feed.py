# -*- coding: utf-8 -*-
"""Load-based adaptive feed: engagement on the height map -> feed factor."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import load_feed as lf  # noqa: E402
import simulation as sim  # noqa: E402
from corner_feed import Cmd  # noqa: E402

ON = {"enabled": True, "min_pct": 60, "max_pct": 150, "nominal": 50, "step": 2.0}


def pass_at(y, z=-2.0, x0=10.0, x1=90.0):
    return [Cmd("G0", {"X": x0, "Y": y, "Z": 5.0}), Cmd("G1", {"Z": z, "F": 300.0}),
            Cmd("G1", {"X": x1, "F": 1000.0}), Cmd("G0", {"Z": 5.0})]


def feeds(cmds):
    return [c.Parameters["F"] for c in cmds if c.Name == "G1" and abs(c.Parameters.get("X", 0) - 10) > 1e-9]


class TestLoadFeed(unittest.TestCase):
    def setUp(self):
        self.bit = sim.Bit("EndMill", 6.35)
        self.lf = lf.LoadFeed(ON, (0, 0, 100, 100), top=0.0, bottom=-10.0, cell=0.5)

    def test_factor(self):
        s = lf.normalized(ON)
        self.assertAlmostEqual(lf.factor_for(1.0, s), 0.70)
        self.assertAlmostEqual(lf.factor_for(0.5, s), 1.0)
        self.assertAlmostEqual(lf.factor_for(0.1, s), 1.5)
        self.assertAlmostEqual(lf.factor_for(0.0, s), 1.5)
        self.assertAlmostEqual(lf.factor_for(1.0, dict(s, nominal=10)), 0.6)
        self.assertEqual(lf.normalized({"min_pct": 1, "max_pct": 999})["min_pct"], 20.0)
        self.assertEqual(lf.normalized({"min_pct": 1, "max_pct": 999})["max_pct"], 300.0)

    def test_slot_then_side_cut_then_air(self):
        slot, st = self.lf.apply(pass_at(50.0), (0, 0, 10), self.bit, 1000.0)
        f = feeds(slot)
        self.assertTrue(all("F" in c.Parameters for c in slot if c.Name in ("G1",)))
        self.assertEqual(slot[1].Parameters["F"], 300.0)                 # plunge keeps its feed
        cut = [c for c in slot if c.Name == "G1"][1:]
        self.assertLessEqual(len(cut), 4)                                 # pieces with one feed are merged
        self.assertAlmostEqual(cut[-1].Parameters["X"], 90.0)
        self.assertIn(700.0, f)                                           # full slot: sqrt(0.5) -> 70 %
        # 50 % stepover next to the slot: about the nominal engagement
        side, _ = self.lf.apply(pass_at(50.0 + 3.175), (90, 50, 5), self.bit, 1000.0)
        fs = [c.Parameters["F"] for c in side if c.Name == "G1"][1:]
        mid = fs[len(fs) // 2]
        self.assertTrue(850.0 <= mid <= 1200.0, fs)
        # the same pass again cuts air: fastest
        air, st = self.lf.apply(pass_at(50.0 + 3.175), (90, 53, 5), self.bit, 1000.0)
        self.assertEqual([c.Parameters["F"] for c in air if c.Name == "G1"][1:], [1500.0])
        self.assertEqual((st["min"], st["max"]), (0.7, 1.5))

    def test_arc_and_passthrough(self):
        cmds = [Cmd("G0", {"X": 40.0, "Y": 50.0, "Z": 5.0}), Cmd("G1", {"Z": -1.0, "F": 200.0}),
                Cmd("G2", {"X": 60.0, "Y": 50.0, "I": 10.0, "J": 0.0, "F": 800.0}), Cmd("M3", {"S": 10000})]
        out, _ = self.lf.apply(cmds, (0, 0, 10), self.bit, 800.0)
        arcs = [c for c in out if c.Name == "G2"]
        self.assertEqual(len(arcs), 1)
        self.assertEqual(arcs[0].Parameters["F"], 560.0)                 # fresh stock: slotting
        self.assertEqual(out[-1].Name, "M3")
        self.assertLess(self.lf.hm.z_at(50.0, 60.0), -0.9)                # the arc was cut on the map

    def test_off(self):
        self.assertIsNone(lf.for_job(None, dict(ON, enabled=False)))
        self.assertIsNone(lf.for_job(None, ON))                          # no stock


if __name__ == "__main__":
    unittest.main()
