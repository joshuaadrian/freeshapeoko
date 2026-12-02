"""Material-removal simulation, run-time estimate and wood shading (pure numpy, no FreeCAD objects)."""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    import numpy as np
    import simulation as sim
except ImportError:                                           # pragma: no cover
    np = None


class Cmd:
    def __init__(self, name, **params):
        self.Name, self.Parameters = name, params


def slot(depth=2.0, x1=60.0, feed=1000.0, plunge=500.0):
    moves, pos = sim.moves_from_commands(
        [Cmd("G0", X=10, Y=20, Z=5), Cmd("G1", Z=-depth, F=plunge), Cmd("G1", X=x1, F=feed), Cmd("G0", Z=5)],
        (0, 0, 10))
    return moves


@unittest.skipIf(np is None, "numpy not available")
class TestSimulation(unittest.TestCase):
    def test_moves_and_times(self):
        mv = slot()
        self.assertEqual([m.rapid for m in mv], [True, False, False, True])
        # 20 mm... rapid (0,0,10)->(10,20,5): 22.6 mm @5000, plunge 7 mm @500, cut 50 mm @1000, retract 7 mm @5000
        want = (math.dist((0, 0, 10), (10, 20, 5)) + 7) / 5000 * 60 + 7 / 500 * 60 + 50 / 1000 * 60
        self.assertAlmostEqual(sim.estimate_seconds(mv), want, places=6)
        self.assertEqual(sim.format_duration(75), "1:15")
        self.assertEqual(sim.format_duration(3725), "1:02:05")

    def test_arcs_dwell_and_drill_cycles(self):
        mv, pos = sim.moves_from_commands(
            [Cmd("G0", X=10, Y=0, Z=0), Cmd("G3", X=-10, Y=0, Z=0, I=-10, J=0, F=600), Cmd("G4", P=2.5)],
            (10, 0, 0))
        arc = [m for m in mv if not m.rapid]
        self.assertAlmostEqual(sum(m.length() for m in arc), math.pi * 10, delta=0.1)
        self.assertTrue(all(abs(math.hypot(*m.p1[:2]) - 10) < 1e-6 for m in arc))
        self.assertEqual(sum(m.dwell for m in mv), 2.5)
        cw, _ = sim.moves_from_commands([Cmd("G2", X=-10, Y=0, Z=0, I=-10, J=0, F=600)], (10, 0, 0))
        self.assertLess(min(m.p1[1] for m in cw), -9.9)                    # clockwise from +X passes -Y
        self.assertGreater(max(m.p1[1] for m in arc), 9.9)                 # counter-clockwise passes +Y
        drill, _ = sim.moves_from_commands([Cmd("G98"), Cmd("G83", X=5, Y=5, Z=-6, R=2, Q=2, F=300)], (0, 0, 10))
        self.assertTrue(any(not m.rapid and m.p1[2] == -6 for m in drill))
        self.assertEqual(drill[-1].p1[2], 2)

    def test_flat_slot_volume_and_width(self):
        h = sim.HeightMap(0, 0, 100, 40, 0.0, -10.0, 0.25)
        bit = sim.Bit("EndMill", 6.35)
        for m in slot():
            h.cut(bit, m)
        expected = (50 * 6.35 + math.pi * 3.175 ** 2) * 2.0
        self.assertAlmostEqual(h.volume_removed(), expected, delta=expected * 0.03)
        self.assertAlmostEqual(h.z_at(35, 20), -2.0, places=3)               # floor of the slot
        self.assertAlmostEqual(h.z_at(35, 20 + 3.0), -2.0, places=3)
        self.assertEqual(h.z_at(35, 20 + 3.6), 0.0)                          # beyond the radius: untouched
        self.assertEqual(h.z_at(80, 20), 0.0)

    def test_rapids_do_not_cut(self):
        h = sim.HeightMap(0, 0, 100, 40, 0.0, -10.0, 0.5)
        m = sim.Move((0, 0, -5), (50, 0, -5), True, 0)
        h.cut(sim.Bit("EndMill", 6.35), m)
        self.assertEqual(h.volume_removed(), 0.0)

    def test_ball_and_vbit_profiles(self):
        ball = sim.Bit("BallEnd", 6.35)
        self.assertAlmostEqual(float(ball.height(0.0)), 0.0)
        self.assertAlmostEqual(float(ball.height(3.175)), 3.175, places=6)
        v = sim.Bit("VBit", 6.35, 90.0, 0.0)
        self.assertAlmostEqual(float(v.height(2.0)), 2.0, places=6)          # 90 degree: 45 degree walls
        v60 = sim.Bit("VBit", 6.35, 60.0, 0.0)
        self.assertAlmostEqual(float(v60.height(1.0)), 1.0 / math.tan(math.radians(30)), places=6)
        h = sim.HeightMap(0, 0, 40, 40, 0.0, -10.0, 0.1)
        h.stamp(v, 20, 20, -2.0)
        # a 90 degree V-bit 2 mm deep leaves a 2 mm radius crater
        self.assertAlmostEqual(h.z_at(20, 20), -2.0, places=3)
        self.assertAlmostEqual(h.z_at(21, 20), -1.0, delta=0.12)
        self.assertEqual(h.z_at(22.4, 20), 0.0)
        h2 = sim.HeightMap(0, 0, 40, 40, 0.0, -10.0, 0.1)
        h2.stamp(ball, 20, 20, -3.175)
        self.assertAlmostEqual(h2.z_at(20, 20), -3.175, places=3)
        self.assertAlmostEqual(h2.z_at(21.5, 20), -3.175 + ball.height(1.5), delta=0.1)

    def test_bottom_clamp(self):
        h = sim.HeightMap(0, 0, 40, 40, 0.0, -3.0, 0.5)
        h.stamp(sim.Bit("EndMill", 3), 20, 20, -9.0)
        self.assertEqual(h.z_at(20, 20), -3.0)

    def test_cell_cap(self):
        h = sim.HeightMap(0, 0, 2000, 2000, 0.0, -10.0, 0.1, max_cells=100_000)
        self.assertLessEqual(h.nx * h.ny, 100_000 * 1.6)
        self.assertGreater(h.cell, 0.1)

    def test_steps_checkpoints_and_enable(self):
        bit = sim.Bit("EndMill", 6.35)
        a = sim.Toolpath("slot A", bit, slot(), "TC: 201", 1)
        b_moves, _ = sim.moves_from_commands([Cmd("G0", X=10, Y=30, Z=5), Cmd("G1", Z=-1, F=500),
                                              Cmd("G1", X=60, F=1000), Cmd("G0", Z=5)], (60, 20, 5))
        b = sim.Toolpath("slot B", sim.Bit("EndMill", 3.0), b_moves, "TC: 102", 2)
        s = sim.Simulation([a, b], (0, 0, 100, 40), 0.0, -10.0, 0.5)
        total = s.total_steps()
        self.assertEqual(total, len(a.moves) + len(b.moves))
        vols = [s.state(k).volume_removed() for k in range(0, total + 1)]
        self.assertEqual(vols[0], 0.0)
        self.assertTrue(all(vols[i] <= vols[i + 1] + 1e-6 for i in range(len(vols) - 1)))   # monotonic
        # scrubbing backwards gives the same answer as forwards (checkpoints)
        again = [s.state(k).volume_removed() for k in reversed(range(0, total + 1))][::-1]
        self.assertEqual(vols, again)
        self.assertEqual(s.locate(len(a.moves)), (0, len(a.moves)))
        self.assertEqual(s.locate(len(a.moves) + 2), (1, 2))
        tp, mv = s.current_move(len(a.moves) + 2)
        self.assertIs(tp, b)
        # hiding toolpath A removes its cut and its steps
        full = vols[-1]
        s.set_enabled({"slot B"})
        self.assertEqual(s.total_steps(), len(b.moves))
        only_b = s.state(s.total_steps()).volume_removed()
        self.assertLess(only_b, full)
        self.assertGreater(only_b, 0)
        s.set_enabled(set())
        self.assertEqual(s.total_steps(), 0)
        self.assertEqual(s.state(0).volume_removed(), 0.0)

    def test_times_with_tool_change(self):
        bit = sim.Bit("EndMill", 6.35)
        a = sim.Toolpath("A", bit, slot(), "TC: 201", 1)
        b = sim.Toolpath("B", bit, slot(), "TC: 201", 1)
        c = sim.Toolpath("C", bit, slot(), "TC: 102", 2)
        s = sim.Simulation([a, b, c], (0, 0, 100, 40), tool_change_s=30, spinup_s=3)
        t = [sec for _tp, sec in s.times()]
        base = a.seconds(s.rapid)
        self.assertAlmostEqual(t[0], base + 3, places=6)               # first bit: spin-up only
        self.assertAlmostEqual(t[1], base, places=6)                   # same bit: nothing extra
        self.assertAlmostEqual(t[2], base + 33, places=6)              # new bit: change + spin-up
        self.assertAlmostEqual(s.total_seconds(), sum(t), places=6)
        s.set_enabled({"A", "C"})
        self.assertAlmostEqual(s.total_seconds(), 2 * base + 3 + 33, places=6)

    def test_wood_shading(self):
        h = sim.HeightMap(0, 0, 100, 40, 0.0, -10.0, 0.5)
        h.stamp(sim.Bit("EndMill", 6.35), 50, 20, -4.0)
        col = sim.shade(h, (0.8, 0.6, 0.4))
        self.assertEqual(col.shape, (h.ny, h.nx, 3))
        self.assertTrue(0.0 <= col.min() and col.max() <= 1.0)
        top = col[0:5, :, :].reshape(-1, 3)
        self.assertGreater(top[:, 0].std(), 0.01)                          # grain: not a flat colour
        self.assertTrue(np.all(top[:, 0] > top[:, 2]))                      # brown: red above blue
        i, j = int(round(50 / h.cell)), int(round(20 / h.cell))
        self.assertFalse(np.allclose(col[j, i], col[2, i]))                # cut area is tinted differently
        deeper = sim.HeightMap(0, 0, 100, 40, 0.0, -10.0, 0.5)
        deeper.stamp(sim.Bit("EndMill", 6.35), 50, 20, -8.0)
        c2 = sim.shade(deeper, (0.8, 0.6, 0.4))
        self.assertLess(c2[j, i].sum(), col[j, i].sum())                   # deeper = darker
        self.assertTrue(np.array_equal(sim.shade(h), sim.shade(h)))        # deterministic

    def test_mesh(self):
        h = sim.HeightMap(0, 0, 10, 10, 0.0, -5.0, 1.0)
        v, t, c = sim.mesh(h, sim.shade(h))
        self.assertEqual(len(v), len(c))
        self.assertEqual(int(t.max()) < len(v), True)
        self.assertEqual(len(t), 2 * (h.nx - 1) * (h.ny - 1) + 4 * 2 * (h.nx - 1))
        self.assertEqual(float(v[:, 2].min()), -5.0)                        # skirt reaches the bottom
        v2, t2, _ = sim.mesh(h, sim.shade(h), skirt=False)
        self.assertEqual(len(v2), h.nx * h.ny)
        self.assertEqual(len(t2), 2 * (h.nx - 1) * (h.ny - 1))

    def test_split_moves_keeps_geometry_and_time(self):
        mv = slot()
        parts = sim.split_moves(mv, 4.0)
        self.assertGreater(len(parts), len(mv))
        self.assertAlmostEqual(sum(m.length() for m in parts), sum(m.length() for m in mv), places=6)
        self.assertAlmostEqual(sim.estimate_seconds(parts), sim.estimate_seconds(mv), places=6)
        self.assertTrue(all(m.length() <= 4.0 + 1e-9 for m in parts if not m.rapid))
        self.assertEqual(parts[-1].p1, mv[-1].p1)
        for a, b in zip(parts, parts[1:]):
            self.assertEqual(a.p1, b.p0)

    def test_grain_for_material(self):
        self.assertEqual(sim.grain_for_material("softwood"), 1.0)
        self.assertEqual(sim.grain_for_material("hardwood_oak"), 1.0)
        self.assertLess(sim.grain_for_material("aluminum"), 0.3)
        h = sim.HeightMap(0, 0, 100, 40, 0.0, -10.0, 0.5)
        wood = sim.shade(h, grain_strength=1.0)
        alu = sim.shade(h, grain_strength=0.15)
        self.assertGreater(wood[:, :, 0].std(), alu[:, :, 0].std() * 3)

    def _two_path_sim(self):
        a = sim.Toolpath("slot A", sim.Bit("EndMill", 6.35), sim.split_moves(slot(), 4.0), "TC: 201", 1)
        mv, _ = sim.moves_from_commands([Cmd("G0", X=10, Y=30, Z=5), Cmd("G1", Z=-1, F=500),
                                         Cmd("G1", X=60, F=1000), Cmd("G0", Z=5)], (60, 20, 5))
        b = sim.Toolpath("slot B", sim.Bit("EndMill", 3.0), sim.split_moves(mv, 4.0), "TC: 102", 2)
        return sim.Simulation([a, b], (0, 0, 100, 40), 0.0, -10.0, 0.5, tool_change_s=30, spinup_s=3), a, b

    def test_advance_matches_state(self):
        s, a, b = self._two_path_sim()
        n = s.total_steps()
        for lo, hi in ((0, 5), (3, len(a.moves) + 4), (len(a.moves) - 2, n), (0, n)):
            h = s.state(lo)
            s.advance(h, lo, hi)
            self.assertTrue(np.array_equal(h.z, s.state(hi).z), (lo, hi))

    def test_cumulative_time_matches_totals(self):
        s, a, b = self._two_path_sim()
        cum = s.cumulative()
        self.assertEqual(len(cum), s.total_steps() + 1)
        self.assertEqual(cum[0], 0.0)
        self.assertTrue(all(x <= y for x, y in zip(cum, cum[1:])))
        self.assertAlmostEqual(cum[-1], s.total_seconds(), places=6)
        self.assertEqual(s.starts(), [0, len(a.moves)])
        self.assertAlmostEqual(cum[len(a.moves)], s.times()[0][1], places=6)    # end of A = A's time

    def test_controller_play_seek_and_toggle(self):
        s, a, b = self._two_path_sim()
        c = sim.SimController(s, speed=50)
        self.assertEqual(c.step, 0)
        self.assertIsNone(c.current())
        self.assertIsNone(c.position())
        self.assertFalse(c.advance_time(0.1))                    # not playing
        c.playing = True
        steps = []
        for _ in range(100000):
            if not c.advance_time(0.05):
                if not c.playing:
                    break
            steps.append(c.step)
        self.assertFalse(c.playing)
        self.assertEqual(c.step, c.total_steps)
        self.assertTrue(all(x <= y for x, y in zip(steps, steps[1:])))
        self.assertTrue(np.array_equal(c.live.z, s.state(c.total_steps).z))
        self.assertAlmostEqual(c.elapsed(), c.total_seconds(), places=6)
        # scrub back into toolpath A, then forward again: identical pictures
        mid = len(a.moves) // 2
        c.seek(mid)
        self.assertTrue(np.array_equal(c.live.z, s.state(mid).z))
        idx, within, tp, mv = c.current()
        self.assertEqual((idx, within, tp), (0, mid - 1, a))
        c.seek(len(a.moves) + 3)
        idx, within, tp, mv = c.current()
        self.assertEqual((idx, tp), (1, b))
        self.assertEqual(c.position(), mv.p1)
        # seek by time lands on the matching step
        c.seek_time(c.cum[7] + 1e-9)
        self.assertEqual(c.step, 7)
        # hiding A rebuilds the picture without its cut; the time shrinks
        full = c.total_seconds()
        c.seek(c.total_steps)
        c.set_enabled({"slot B"})
        self.assertLess(c.total_seconds(), full)
        self.assertEqual(c.total_steps, len(b.moves))
        self.assertEqual(c.step, len(b.moves))                       # clamped to the end of what is left
        self.assertTrue(np.array_equal(c.live.z, s.state(c.total_steps).z))
        self.assertEqual(c.sim.state(c.total_steps).z.min(), -1.0)
        c.restart()
        self.assertEqual((c.step, c.live.volume_removed()), (0, 0.0))


class TestWrap(unittest.TestCase):
    def test_flat_stock_onto_cylinder(self):
        import simulation as sim
        c = math.pi * 40
        w = sim.Wrap({"enabled": True, "diameter": 40, "length": 100}, (0, 0, 100, c))
        top = w.point((10, 0, 0))
        self.assertEqual([round(v, 6) for v in top], [10.0, round(c / 2, 6), 0.0])     # seam on top, Z0
        quarter = w.point((10, c / 4, 0))
        self.assertEqual([round(v, 6) for v in quarter], [10.0, round(c / 2 + 20, 6), -20.0])
        half = w.point((10, c / 2, -5))                                                    # 5 mm deep, underneath
        self.assertEqual([round(v, 6) for v in half], [10.0, round(c / 2, 6), -20.0 - 15.0])
        axis = w.point((50, 7, -20))                                                       # full radius: the axis
        self.assertEqual([round(v, 6) for v in axis], [50.0, round(c / 2, 6), -20.0])
        self.assertEqual(w.bit_rotation((0, c / 4, 0)), ((1.0, 0.0, 0.0), -math.pi / 2))
        wy = sim.Wrap({"enabled": True, "diameter": 40, "length": 100, "axis": "Y"}, (0, 0, c, 100))
        p = wy.point((c / 4, 30, 0))
        self.assertEqual([round(v, 6) for v in p], [round(c / 2 + 20, 6), 30.0, -20.0])

    def test_wrapped_mesh_is_a_cylinder(self):
        import numpy as np
        import simulation as sim
        c = math.pi * 40
        h = sim.HeightMap(0, 0, 100, c, top=0.0, bottom=-20.0, cell=2.0)
        w = sim.Wrap({"enabled": True, "diameter": 40, "length": 100}, (0, 0, 100, c))
        verts, tris, cols = sim.mesh(h, np.zeros(h.z.shape + (3,)))
        v = w.points(verts)
        r = np.hypot(v[:, 1] - c / 2, v[:, 2] + 20)
        self.assertAlmostEqual(float(r.max()), 20.0, places=6)
        self.assertAlmostEqual(float(r.min()), 0.0, places=6)          # end discs close at the axis
        self.assertLess(float(v[:, 2].max()), 1e-9)


if __name__ == "__main__":
    unittest.main()
