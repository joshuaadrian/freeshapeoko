"""Adaptive corner feed (pure Python)."""

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import corner_feed as cf  # noqa: E402

C = cf.Cmd
S = {"enabled": True, "min_pct": 50, "angle": 60, "distance": 2.0, "radius": 2.0}


def feeds(cmds):
    return [(c.Name, round(c.Parameters.get("X", float("nan")), 3), round(c.Parameters.get("Y", float("nan")), 3),
             c.Parameters.get("F")) for c in cmds]


class TestCornerFeed(unittest.TestCase):
    def test_square_corner_is_split_and_slowed(self):
        cmds = [C("G1", {"X": 10, "Y": 0, "F": 1000}), C("G1", {"X": 10, "Y": 10})]
        out, st = cf.apply(cmds, (0, 0, -1), S)
        self.assertEqual(st["corners"], 1)
        self.assertEqual(feeds(out), [("G1", 8.0, 0.0, 1000), ("G1", 10.0, 0.0, 500.0),
                                      ("G1", 10.0, 2.0, 500.0), ("G1", 10.0, 10.0, 1000)])
        self.assertTrue(all(c.Parameters["Z"] == -1 for c in out))

    def test_gentle_bend_untouched_and_restore_feed(self):
        a = math.radians(30)
        cmds = [C("G1", {"X": 10, "Y": 0, "F": 1000}), C("G1", {"X": 10 + 10 * math.cos(a), "Y": 10 * math.sin(a)}),
                C("G0", {"Z": 5})]
        out, st = cf.apply(cmds, (0, 0, -1), S)
        self.assertEqual(st["corners"], 0)
        self.assertEqual([c.Parameters for c in out], [c.Parameters for c in cmds])

    def test_short_segments_run_slow_whole_and_next_gets_feed_back(self):
        cmds = [C("G1", {"X": 10, "Y": 0, "F": 1200}), C("G1", {"X": 10, "Y": 3}), C("G1", {"X": 0, "Y": 3}),
                C("G1", {"X": -5, "Y": 3})]
        out, st = cf.apply(cmds, (0, 0, 0), S)
        self.assertEqual(st["corners"], 2)
        f = feeds(out)
        self.assertIn(("G1", 10.0, 3.0, 600.0), f)              # 3 mm leg: both ends slow -> whole leg slow
        self.assertEqual(f[-2], ("G1", 0.0, 3.0, 1200))           # back to full feed after the slow 2 mm
        self.assertEqual(f[-1], ("G1", -5, 3, None))              # straight on: untouched (modal F 1200)

    def test_rapid_or_plunge_breaks_the_chain(self):
        cmds = [C("G1", {"X": 10, "Y": 0, "F": 1000}), C("G0", {"Z": 5}), C("G0", {"X": 10, "Y": 10}),
                C("G1", {"Z": -1, "F": 300}), C("G1", {"X": 0, "Y": 10, "F": 1000})]
        out, st = cf.apply(cmds, (0, 0, -1), S)
        self.assertEqual(st["corners"], 0)

    def test_small_arc_slowed_large_arc_kept(self):
        small = [C("G1", {"X": 0, "Y": 0, "F": 900}), C("G2", {"X": 2, "Y": 0, "I": 1, "J": 0})]
        out, st = cf.apply(small, (-5, 0, 0), S)
        self.assertEqual(st["arcs"], 1)
        self.assertEqual(out[-1].Parameters["F"], 450.0)
        big = [C("G1", {"X": 0, "Y": 0, "F": 900}), C("G2", {"X": 20, "Y": -20, "I": 0, "J": -20})]
        out, st = cf.apply(big, (-5, 0, 0), S)
        self.assertEqual((st["arcs"], st["corners"]), (0, 0))      # tangent entry, big radius
        self.assertNotIn("F", out[-1].Parameters)

    def test_arc_tangents(self):
        # ccw quarter circle from (1,0) around the origin: starts heading +Y, ends heading -X
        r, length, t0, t1 = cf._arc((1, 0, 0), (0, 1, 0), {"I": -1, "J": 0}, cw=False)
        self.assertAlmostEqual(length, math.pi / 2)
        self.assertEqual((round(t0[0], 6), round(t0[1], 6)), (0.0, 1.0))
        self.assertEqual((round(t1[0], 6), round(t1[1], 6)), (-1.0, 0.0))

    def test_settings_clamped(self):
        s = cf.normalized({"min_pct": 1, "angle": 500, "distance": -3, "bogus": 1})
        self.assertEqual((s["min_pct"], s["angle"], s["distance"]), (10.0, 170.0, 0.1))
        self.assertNotIn("bogus", s)
        self.assertEqual(cf.min_feed_fraction({"enabled": False}), 1.0)
        self.assertEqual(cf.min_feed_fraction(S), 0.5)


if __name__ == "__main__":
    unittest.main()
