"""Collision / gouge checks (rapid through stock, low rapids, flute depth, shank, below stock bottom)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    import numpy as np
    import simulation as sim
    import collisions as col
except ImportError:                                           # pragma: no cover
    np = None


class Cmd:
    def __init__(self, name, **params):
        self.Name, self.Parameters = name, params


def tp(cmds, bit=None, label="Cut", start=(0, 0, 10)):
    mv, _ = sim.moves_from_commands(cmds, start)
    return sim.Toolpath(label, bit or sim.Bit("EndMill", 6.35, flute_length=25.4, shank_diameter=6.35),
                        sim.split_moves(mv, 4.0))


def run(toolpaths, bottom=-20.0, settings=None):
    s = sim.Simulation(toolpaths, (0, 0, 100, 60), 0.0, bottom, 0.5)
    return col.check_simulation(s, settings or col.Settings())


def kinds(issues):
    return sorted(i.kind for i in issues)


GOOD = [Cmd("G0", X=10, Y=30, Z=5), Cmd("G0", Z=1), Cmd("G1", Z=-3, F=500), Cmd("G1", X=80, F=1000),
        Cmd("G0", Z=5), Cmd("G0", X=10, Y=10)]


@unittest.skipIf(np is None, "numpy not available")
class TestCollisions(unittest.TestCase):
    def test_clean_toolpath_has_no_issues(self):
        self.assertEqual(run([tp(GOOD)]), [])

    def test_retract_out_of_own_slot_is_not_a_collision(self):
        cmds = GOOD[:4] + [Cmd("G0", Z=5)]
        self.assertEqual(run([tp(cmds)]), [])
        # a canned drill cycle retracting up its own hole
        self.assertEqual(run([tp([Cmd("G98"), Cmd("G83", X=20, Y=20, Z=-8, R=2, Q=2, F=300)])]), [])

    def test_rapid_through_stock(self):
        bad = [Cmd("G0", X=10, Y=30, Z=5), Cmd("G0", Z=-4),                 # G0 plunge into stock
               Cmd("G0", X=60, Y=30)]                                       # and a sideways G0 through it
        issues = run([tp(bad)])
        self.assertEqual(kinds(issues), ["rapid-stock"])
        self.assertEqual(issues[0].count, 2)
        self.assertEqual(issues[0].severity, "error")
        self.assertAlmostEqual(issues[0].worst, 4.0, delta=0.05)
        self.assertIn("Rapid move through stock", issues[0].message())
        # a sideways G0 that is *under* an earlier cut and clear of the walls is fine, one across uncut stock is not
        cut_then_rapid = GOOD[:4] + [Cmd("G0", X=20, Y=30)]
        self.assertEqual(run([tp(cut_then_rapid)]), [])               # low, but inside the slot it just cut (cleared)
        across = GOOD[:4] + [Cmd("G0", X=20, Y=50)]
        self.assertEqual(kinds(run([tp(across)])), ["rapid-stock"])

    def test_tapered_bit_backing_out_of_its_own_groove_is_fine(self):
        # Flat V-carve walls: a V-bit cuts a deep thin groove, then rapids straight up out of it. The groove is
        # only as wide as the bit is at that depth, so this must not read as "rapid through stock".
        for bit in (sim.Bit("VBit", 12.7, angle=60, flute_length=20, shank_diameter=6.35),
                    sim.Bit("VBit", 6.35, angle=90, flute_length=10, shank_diameter=6.35),
                    sim.Bit("BallEnd", 6.35, flute_length=20, shank_diameter=6.35)):
            cmds = [Cmd("G0", X=10, Y=30, Z=3), Cmd("G1", Z=-7, F=250), Cmd("G1", X=60, F=1200), Cmd("G0", Z=3),
                    Cmd("G0", X=62, Y=30), Cmd("G1", Z=-7, F=250), Cmd("G1", X=62, Y=45, F=1200), Cmd("G0", Z=3)]
            self.assertEqual(run([tp(cmds, bit)]), [], bit.kind)

    def test_tapered_bit_rapid_through_stock_is_still_caught(self):
        for bit in (sim.Bit("VBit", 12.7, angle=60, flute_length=20, shank_diameter=6.35),
                    sim.Bit("BallEnd", 6.35, flute_length=20, shank_diameter=6.35)):
            plunge = [Cmd("G0", X=10, Y=30, Z=5), Cmd("G0", Z=-4)]            # G0 plunge into uncut stock
            self.assertEqual(kinds(run([tp(plunge, bit)])), ["rapid-stock"], bit.kind)
            across = [Cmd("G0", X=10, Y=30, Z=3), Cmd("G1", Z=-7, F=250), Cmd("G1", X=60, F=1200),
                      Cmd("G0", X=60, Y=50)]                                  # sideways rapid at depth through uncut stock
            self.assertEqual(kinds(run([tp(across, bit)])), ["rapid-stock"], bit.kind)

    def test_rapid_outside_the_stock_is_free(self):
        out = [Cmd("G0", X=-30, Y=-30, Z=-10), Cmd("G0", X=-30, Y=90)]
        self.assertEqual(run([tp(out, start=(-30, -30, 10))]), [])

    def test_low_rapid_over_stock(self):
        low = [Cmd("G0", X=10, Y=30, Z=5), Cmd("G0", Z=0.4), Cmd("G0", X=50, Y=30)]
        issues = run([tp(low)])
        self.assertEqual(kinds(issues), ["rapid-low"])
        self.assertEqual(issues[0].severity, "warning")
        self.assertAlmostEqual(issues[0].worst, 0.6, delta=0.01)
        self.assertEqual(run([tp(low)], settings=col.Settings(clearance=0.2)), [])      # allowed with a smaller clearance
        # vertical-only approach to just above the stock is not a sideways low rapid
        self.assertEqual(run([tp([Cmd("G0", X=10, Y=30, Z=5), Cmd("G0", Z=0.5)])]), [])

    def test_cut_deeper_than_flute(self):
        short = sim.Bit("EndMill", 3.175, flute_length=6.0, shank_diameter=3.175)
        cmds = [Cmd("G0", X=20, Y=30, Z=5), Cmd("G1", Z=-10, F=300)]
        issues = run([tp(cmds, short)])
        self.assertIn("flute", kinds(issues))
        f = [i for i in issues if i.kind == "flute"][0]
        self.assertAlmostEqual(f.worst, 10.0, delta=0.1)
        self.assertEqual(f.severity, "warning")
        ok = [Cmd("G0", X=20, Y=30, Z=5), Cmd("G1", Z=-5.5, F=300)]
        self.assertEqual(run([tp(ok, short)]), [])
        none = sim.Bit("EndMill", 3.175)            # no flute data: cannot tell, no flute / shank warnings
        self.assertEqual(run([tp(cmds, none)]), [])

    def test_shank_wider_than_the_cut(self):
        # Carbide 3D #061: 1.5875 mm bit on a 3.175 mm shank, 6.35 mm of flutes. Past the flutes the shank is
        # inside a hole only the bit's width wide.
        tiny = sim.Bit("EndMill", 1.5875, flute_length=6.35, shank_diameter=3.175)
        cmds = [Cmd("G0", X=20, Y=30, Z=5), Cmd("G1", Z=-8, F=300)]
        issues = run([tp(cmds, tiny)])
        self.assertIn("shank", kinds(issues))
        sh = [i for i in issues if i.kind == "shank"][0]
        self.assertEqual(sh.severity, "error")
        self.assertAlmostEqual(sh.worst, 8 - 6.35, delta=0.3)
        shallow = [Cmd("G0", X=20, Y=30, Z=5), Cmd("G1", Z=-5.5, F=300)]
        self.assertEqual(run([tp(shallow, tiny)]), [])
        # a V-bit whose shank is no wider than its cut is not a shank problem, just a deep cut
        vbit = sim.Bit("VBit", 6.35, 60.0, 0.25, flute_length=12.7, shank_diameter=6.35)
        deep = [Cmd("G0", X=20, Y=30, Z=5), Cmd("G1", Z=-14, F=300)]
        self.assertEqual(kinds(run([tp(deep, vbit)])), ["flute"])

    def test_below_stock_bottom(self):
        cmds = [Cmd("G0", X=20, Y=30, Z=5), Cmd("G1", Z=-20.3, F=300)]
        self.assertEqual(run([tp(cmds)], bottom=-20.0), [])                    # within the 0.5 tolerance
        deep = [Cmd("G0", X=20, Y=30, Z=5), Cmd("G1", Z=-21.0, F=300)]
        issues = run([tp(deep)], bottom=-20.0)
        self.assertEqual([i.kind for i in issues if i.kind == "bottom"], ["bottom"])
        b = [i for i in issues if i.kind == "bottom"][0]
        self.assertAlmostEqual(b.worst, 1.0, places=3)
        self.assertEqual(run([tp(deep)], bottom=-20.0, settings=col.Settings(bottom_tol=1.5)), [])

    def test_aggregation_per_toolpath_and_order(self):
        a = tp([Cmd("G0", X=10, Y=30, Z=5), Cmd("G0", Z=-2)], label="A")
        b = tp([Cmd("G0", X=70, Y=30, Z=5), Cmd("G0", Z=-2)], label="B", start=(10, 30, -2))
        issues = run([a, b])
        self.assertEqual([i.label for i in issues], ["A", "B"])
        self.assertLess(issues[0].step, issues[1].step)
        self.assertEqual(issues[0].step, 2)           # the second move of A
        self.assertEqual(len(col.messages(issues)), 2)
        self.assertTrue(issues[0].message().startswith("A: "))
        self.assertEqual(run([a, b], settings=col.Settings(enabled=False)), [])

    def test_hidden_toolpath_is_not_checked(self):
        a = tp(GOOD, label="A")
        bad = tp([Cmd("G0", X=10, Y=50, Z=5), Cmd("G0", Z=-2)], label="Bad", start=(10, 10, 5))
        s = sim.Simulation([a, bad], (0, 0, 100, 60), 0.0, -20.0, 0.5)
        self.assertEqual(kinds(col.check_simulation(s)), ["rapid-stock"])
        s.set_enabled({"A"})
        self.assertEqual(col.check_simulation(s), [])


@unittest.skipIf(np is None, "numpy not available")
class TestGcodeCheck(unittest.TestCase):
    BIT = sim.Bit("EndMill", 6.35, flute_length=25.4, shank_diameter=6.35) if np is not None else None

    def test_gcode_toolpaths_units_incremental_and_tools(self):
        lines = ["G21 G90", "T1 M6", "G0 X10 Y10 Z5", "G1 Z-2 F500", "G91", "G1 X10 F800", "G90",
                 "T2 M6", "G20", "G0 Z0.2", "G0 X1 Y1", "G1 Z-0.1 F20"]
        tps = col.gcode_toolpaths(lines)
        self.assertEqual([t.label for t in tps], ["T1", "T2"])
        t1 = tps[0]
        self.assertEqual(t1.moves[-1].p1, (20.0, 10.0, -2.0))
        self.assertTrue(any(abs(m.feed - 800) < 1e-9 for m in t1.moves if not m.rapid))
        t2 = tps[1]
        self.assertAlmostEqual(t2.moves[-1].p1[0], 25.4)                 # inches -> mm
        self.assertAlmostEqual(t2.moves[-1].p1[2], -2.54)
        self.assertAlmostEqual(t2.moves[-1].feed, 20 * 25.4)
        self.assertEqual(t1.moves[-1].line, 6)                           # source line numbers kept

    def test_gcode_clean_and_bad(self):
        good = ["G21 G90", "G0 X10 Y10 Z5", "G1 Z-2 F500", "G1 X50 F1000", "G0 Z5", "G0 X0 Y0"]
        self.assertEqual(col.check_gcode(good, settings=col.Settings()), [])
        bad = ["G21 G90", "G0 X10 Y10 Z5", "G1 Z-2 F500", "G1 X50 F1000", "G1 Y50", "G0 X10 Y30"]   # G0 across at Z-2
        issues = col.check_gcode(bad, settings=col.Settings())
        self.assertEqual([i.kind for i in issues], ["rapid-stock"])
        self.assertEqual(issues[0].line, 6)
        self.assertIn("line 6", issues[0].message())

    def test_rotary_gcode_is_skipped(self):
        bad = ["G21 G90", "G0 X10 Y10 Z5", "G1 Z-2 F500", "G1 X50 F1000", "G1 Y50", "G0 X10 Y30"]
        self.assertEqual(len(col.check_gcode(bad, settings=col.Settings())), 1)
        self.assertTrue(col.is_rotary_gcode(["G21", "G0 X10 A90 Z5"]))
        self.assertTrue(col.is_rotary_gcode(["G21", "N20 G1 X1 A-12.5 F100"]))
        self.assertTrue(col.is_rotary_gcode(["; Rotary: diameter 50 mm", "G0 Y10"]))        # port mode: header only
        self.assertFalse(col.is_rotary_gcode(["G21", "G0 X10 Y10", "(A90 in a comment)", "; A5", "M3 S18000"]))
        self.assertEqual(col.check_gcode(["; Rotary: diameter 50 mm"] + bad, settings=col.Settings()), [])
        self.assertEqual(col.check_gcode([l.replace("Y50", "A50") for l in bad], settings=col.Settings()), [])

    def test_gcode_bits_by_tool_number(self):
        short = sim.Bit("EndMill", 3.175, flute_length=4.0, shank_diameter=3.175)
        lines = ["G21 G90", "T3 M6", "G0 X10 Y10 Z5", "G1 Z-6 F300", "G0 Z5"]
        self.assertEqual(col.check_gcode(lines, settings=col.Settings()), [])
        tps = col.gcode_toolpaths(lines, {3: short})
        self.assertIs(tps[0].bit, short)
        s = sim.Simulation(tps, (0, 0, 40, 40), 0.0, -30.0, 0.5)
        self.assertIn("flute", [i.kind for i in col.check_simulation(s)])


if __name__ == "__main__":
    unittest.main()
