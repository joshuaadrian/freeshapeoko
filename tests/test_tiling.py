"""Unit tests for tiling.py (no FreeCAD needed)."""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tiling  # noqa: E402

COORD = re.compile(r"([XYZF])(-?\d+\.?\d*)")


def moves(text):
    """[(g, x, y, z)] with modal positions, for G0/G1 lines."""
    out, pos = [], {"X": None, "Y": None, "Z": None}
    for line in text.splitlines():
        line = re.sub(r"^N\d+\s*", "", line).split(";")[0]
        m = re.match(r"^(G[01])\b", line)
        if not m:
            continue
        for k, v in COORD.findall(line):
            if k in pos:
                pos[k] = float(v)
        out.append((m.group(1), pos["X"], pos["Y"], pos["Z"]))
    return out


SRC = """G90 G21 G17
M3 S18000
G0 Z10.0000
G0 X10.0000 Y5.0000
G1 Z-1.0000 F300.0
G1 X10.0000 Y95.0000 F1000.0
G1 X20.0000
G1 Y5.0000
G0 Z10.0000
M5
M30
"""


class TestTiling(unittest.TestCase):
    def test_plan(self):
        self.assertEqual(tiling.plan_tiles(80, 100), [(0.0, 100.0)])
        self.assertEqual(tiling.plan_tiles(250, 100), [(0, 100), (100, 200), (200, 300)])
        self.assertEqual(tiling.plan_tiles(250, 100, 10), [(0, 100), (90, 190), (180, 280)])
        with self.assertRaises(ValueError):
            tiling.plan_tiles(100, 50, 50)

    def test_split_lines(self):
        bands = tiling.plan_tiles(100, 40, 0)
        tiles = tiling.split_gcode(SRC, bands)
        self.assertEqual(len(tiles), 3)
        for t, (b0, b1) in zip(tiles, bands):
            mv = moves(t)
            cuts = [m for m in mv if m[0] == "G1"]
            self.assertTrue(cuts)
            self.assertTrue(all(-1e-6 <= m[2] <= (b1 - b0) + 1e-6 for m in mv if m[2] is not None), t)
            self.assertTrue(all(m[3] >= -1.0 - 1e-9 for m in mv))
            self.assertIn("M3 S18000", t)
            self.assertTrue(t.rstrip().endswith("M30"))
            # every tile cuts both the up stroke (X10) and the down stroke (X20)
            self.assertTrue(any(abs(m[1] - 10) < 1e-6 and m[3] == -1 for m in cuts))
            self.assertTrue(any(abs(m[1] - 20) < 1e-6 and m[3] == -1 for m in cuts))
            # never feeds or rapids sideways below the clearance unless cutting
            prev = None
            for m in mv:
                if m[0] == "G0" and prev is not None and m[3] is not None and m[3] < 10 and \
                        (m[1], m[2]) != (prev[1], prev[2]):
                    self.fail("rapid sideways at Z%s in %s" % (m[3], t))
                prev = m
        # middle tile: line from Y40 to Y80 shifted to 0..40
        mid = [m for m in moves(tiles[1]) if m[0] == "G1" and abs(m[1] - 10) < 1e-6]
        self.assertAlmostEqual(min(m[2] for m in mid), 0.0, 4)
        self.assertAlmostEqual(max(m[2] for m in mid), 40.0, 4)
        # the M5 is preceded by a retract to the clearance height
        lines = tiles[1].splitlines()
        i = lines.index("M5")
        self.assertTrue(any(l.startswith("G0") and "Z10" in l for l in lines[max(0, i - 3):i]))

    def test_arcs_are_clipped(self):
        src = """G90 G21 G17
G0 Z5.0000
G0 X60.0000 Y50.0000
G1 Z-1.0000 F200.0
G2 X40.0000 Y50.0000 I-10.0000 J0.0000 F800.0
G2 X60.0000 Y50.0000 I10.0000 J0.0000
G0 Z5.0000
M30
"""
        tiles = tiling.split_gcode(src, [(0, 50), (50, 100)])
        lo = [m for m in moves(tiles[0]) if m[0] == "G1" and m[3] == -1]
        hi = [m for m in moves(tiles[1]) if m[0] == "G1" and m[3] == -1]
        self.assertTrue(lo and hi)
        for m in lo + hi:
            self.assertTrue(-1e-6 <= m[2] <= 50 + 1e-6)
        # circle radius 10 at (50, 50): band 0 holds the lower half (y 40..50 -> 40..50),
        # band 1 the upper half shifted down by 50 (0..10)
        self.assertAlmostEqual(min(m[2] for m in lo), 40.0, 1)
        self.assertAlmostEqual(max(m[2] for m in hi), 10.0, 1)
        for m in lo:
            self.assertAlmostEqual(((m[1] - 50) ** 2 + (m[2] - 50) ** 2) ** 0.5, 10.0, 3)

    def test_line_numbers_and_g91(self):
        numbered = "\n".join("N%d %s" % ((i + 1) * 10, l) for i, l in enumerate(SRC.splitlines()))
        t = tiling.split_gcode(numbered, [(0, 50), (50, 100)])[0]
        self.assertTrue(all(re.match(r"^N\d+ ", l) for l in t.splitlines() if l))
        with self.assertRaises(ValueError):
            tiling.split_gcode("G91\nG1 X1 Y1 Z-1 F100\n", [(0, 10)])

    def test_plan_grid(self):
        self.assertEqual(tiling.plan_grid(250, 80, 100, None, 0, "X"),
                         [((0, 100), None), ((100, 200), None), ((200, 300), None)])
        g = tiling.plan_grid(150, 150, 100, 100, 10, "XY")
        self.assertEqual(len(g), 4)
        self.assertEqual(g[0], ((0, 100), (0, 100)))
        self.assertEqual(g[1], ((90, 190), (0, 100)))      # row by row, X first
        self.assertEqual(g[2], ((0, 100), (90, 190)))
        with self.assertRaises(ValueError):
            tiling.plan_grid(10, 10, 5, 5, 0, "Z")

    def _cut_length(self, text, sx=0.0, sy=0.0):
        mv = [m for m in moves(text)]
        total, prev = 0.0, None
        for m in mv:
            if prev is not None and m[0] == "G1" and m[3] == -1 and prev[3] == -1:
                total += ((m[1] - prev[1]) ** 2 + (m[2] - prev[2]) ** 2) ** 0.5
            prev = m
        return total

    def test_split_along_x_and_grid(self):
        # zig-zag 10..90 in X at Y 5..95: cut length 90 + 10 + 90 + 80 = 270
        src = SRC.replace("G1 X20.0000", "G1 X90.0000")
        full = self._cut_length(src)
        for axis, tiles in (("X", tiling.plan_grid(100, 100, 40, None, 0, "X")),
                            ("XY", tiling.plan_grid(100, 100, 40, 40, 0, "XY"))):
            parts = tiling.split_gcode_tiles(src, tiles)
            self.assertEqual(len(parts), len(tiles))
            total = 0.0
            for text, (xb, yb) in zip(parts, tiles):
                mv = moves(text)
                for m in mv:
                    if m[0] == "G1" and m[3] == -1:
                        self.assertTrue(-1e-6 <= m[1] <= (xb[1] - xb[0]) + 1e-6, (axis, m, text))
                        if yb is not None:
                            self.assertTrue(-1e-6 <= m[2] <= (yb[1] - yb[0]) + 1e-6, (axis, m))
                        else:
                            self.assertTrue(5 - 1e-6 <= m[2] <= 95 + 1e-6)    # Y untouched
                self.assertIn("set X zero", text)
                self.assertEqual("set Y zero" in text, yb is not None)
                total += self._cut_length(text)
            self.assertAlmostEqual(total, full, 3, axis)
        # Y-only through the new entry point equals the old one
        bands = tiling.plan_tiles(100, 40, 0)
        self.assertEqual(tiling.split_gcode(SRC, bands),
                         tiling.split_gcode_tiles(SRC, tiling.plan_grid(30, 100, None, 40, 0, "Y")))

    def test_names(self):
        self.assertEqual(tiling.tile_file_names("/a/sign.nc", 2), ["/a/sign_tile1of2.nc", "/a/sign_tile2of2.nc"])


if __name__ == "__main__":
    unittest.main()
