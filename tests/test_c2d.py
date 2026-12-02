"""Carbide Create (.c2d) reader: both file layouts, vector geometry, toolpath classification."""
import math
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import c2d
import c2d_fixture as fx


class TestC2D(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _json(self, data=None):
        p = os.path.join(self.dir, "p.c2d")
        fx.write_json(p, data or fx.project())
        return p

    def test_json_with_trailing_blob(self):
        d = c2d.load(self._json())
        self.assertEqual(d["format"], "json")
        self.assertEqual(len(d["CURVE_OBJECTS"]), 3)
        info = c2d.document_info(d)
        self.assertEqual((info["width"], info["height"], info["thickness"]), (200.0, 150.0, 12.7))
        self.assertEqual(info["material"], "Softwood caf\u00e9")          # UTF-8 survives
        self.assertEqual(info["machine"], "Shapeoko 4")

    def test_rejects_other_files(self):
        p = os.path.join(self.dir, "x.c2d")
        with open(p, "w") as f:
            f.write("hello")
        with self.assertRaises(c2d.C2DError):
            c2d.load(p)
        with open(p, "w") as f:
            f.write('{"foo": 1}')
        with self.assertRaises(c2d.C2DError):
            c2d.load(p)

    def test_rectangle_and_circle_geometry(self):
        d = c2d.load(self._json())
        vs = {v["id"]: v for v in c2d.vectors(d)}
        r, c = vs["{r1}"], vs["{c1}"]
        self.assertTrue(r["closed"] and c["closed"])
        self.assertEqual(r["bounds"], (20, 20, 120, 100))
        self.assertEqual(len(r["subpaths"][0]["segments"]), 4)
        self.assertTrue(all(s[0] == "L" for s in r["subpaths"][0]["segments"]))       # degenerate handles = lines
        self.assertEqual([s[0] for s in c["subpaths"][0]["segments"]], ["C"] * 4)      # zero-length 5th dropped
        pts = c2d.subpath_polyline(c["subpaths"][0], 32)
        self.assertAlmostEqual(abs(c2d.polygon_area(pts)), math.pi * 100, delta=0.5)   # r = 10
        self.assertAlmostEqual(c["bounds"][2] - c["bounds"][0], 20.0, delta=0.01)

    def test_marker_point_is_not_geometry(self):
        d = c2d.load(self._json())
        for v in c2d.vectors(d):
            ys = [y for sp in v["subpaths"] for _x, y in c2d.subpath_polyline(sp, 4)]
            self.assertGreater(min(ys), 0)                  # the type-4 marker sits 100 mm below the start

    def test_open_line_and_position_offset(self):
        line = fx.open_line("{l}", 0, 0, 10, 5)
        line["position"] = [100, 200]
        d = c2d.load(self._json(fx.project([line], [])))
        v = c2d.vectors(d)[0]
        self.assertFalse(v["closed"])
        self.assertEqual(v["bounds"], (100, 200, 110, 205))

    def test_multiple_subpaths(self):
        c = fx.rect("{m}", 0, 0, 10, 10)
        # second start point (type 0) inside the same vector
        c["points"][-1:-1] = [[20, 20], [30, 20], [30, 30], [20, 20]]
        c["cp1"][-1:-1] = [[20, 20], [30, 20], [30, 30], [20, 20]]
        c["cp2"][-1:-1] = [[20, 20], [30, 20], [30, 30], [20, 20]]
        c["point_type"][-1:-1] = [0, 3, 3, 3]
        c["smooth"][-1:-1] = [1, 1, 1, 1]
        sps = c2d.curve_subpaths(c)
        self.assertEqual(len(sps), 2)
        self.assertTrue(all(sp["closed"] for sp in sps))
        self.assertEqual(len(sps[1]["segments"]), 3)

    def test_toolpath_classification(self):
        d = c2d.load(self._json())
        infos = [c2d.toolpath_info(t) for t in c2d.toolpaths(d)]
        self.assertEqual([i["kind"] for i in infos], ["contour", "contour", "pocket"])
        self.assertEqual([i["side"] for i in infos], ["Inside", "Outside", ""])
        self.assertEqual(infos[0]["end_depth"], 12.7)
        self.assertEqual((infos[2]["tool_number"], infos[2]["feed"], infos[2]["plunge"]), (102, 1800, 300))
        self.assertEqual(c2d.contour_side({"ofset_dir": 0}), "On")
        self.assertEqual(c2d.toolpath_kind({"type": "vcarve_toolpath"}), "vcarve")
        self.assertEqual(c2d.toolpath_kind({"type": "drill_toolpath"}), "drill")
        self.assertEqual(c2d.toolpath_kind({"type": "mystery"}), "unknown")
        self.assertEqual(c2d.toolpath_kind({}), "unknown")
        self.assertEqual(infos[0]["element_ids"], ["{c1}"])

    def test_end_depth_sign_and_tabs(self):
        tp = fx.toolpath("t", ["{r1}"], depth=-5.0)
        tp["elements"][0]["tab_u"] = [0.1, 0.6]
        i = c2d.toolpath_info(tp)
        self.assertEqual(i["end_depth"], 5.0)
        self.assertTrue(i["tabs"])

    def test_tab_points_follow_arc_length(self):
        v = c2d.vectors(fx.project([fx.rect("{r1}", 20, 20, 120, 100)]))[0]
        el = {"tab_index": [0, 0, 0, 0], "tab_u": [0.0, 100.0 / 360.0, 0.5, 0.75]}
        pts = [(round(x, 3), round(y, 3)) for x, y in c2d.tab_points(v, el)]
        # start (20,20), then 100 mm right, 80 up, 100 left, 80 down
        self.assertEqual(pts, [(20.0, 20.0), (120.0, 20.0), (120.0, 100.0), (30.0, 100.0)])
        # a missing tab_index means the first sub-path, a bad one is skipped
        self.assertEqual(len(c2d.tab_points(v, {"tab_u": [0.2, 0.4]})), 2)
        self.assertEqual(c2d.tab_points(v, {"tab_index": [5], "tab_u": [0.2]}), [])
        self.assertEqual(len(c2d.tab_points(v, {"tab_index": [0, 0], "tab_u": [0.2, 0.2]})), 1)   # a duplicate entry
        info = c2d.toolpath_info(fx.toolpath("t", ["{r1}"]))
        self.assertEqual((info["tab_width"], info["tab_height"]), (12.0, 3.0))

    def test_sqlite_layout(self):
        p = os.path.join(self.dir, "v7.c2d")
        fx.write_sqlite(p, fx.project())
        d = c2d.load(p)
        self.assertEqual(d["format"], "sqlite")
        self.assertEqual(len(c2d.vectors(d)), 3)
        self.assertEqual(c2d.document_info(d)["width"], 200.0)
        self.assertEqual(sorted(i["name"] for i in map(c2d.toolpath_info, c2d.toolpaths(d))),
                         ["Hole", "Outside", "Pocket C2"])
        with self.assertRaises(c2d.C2DError):
            import sqlite3
            q = os.path.join(self.dir, "empty.c2d")
            sqlite3.connect(q).execute("create table t(a)").connection.close()
            c2d.load(q)

    def test_summary_text(self):
        s = c2d.summary(c2d.load(self._json()))
        self.assertIn("200.0 x 150.0 x 12.7 mm", s)
        self.assertIn("3 vector(s) (3 closed)", s)
        self.assertIn("Hole: contour inside, T201", s)
        self.assertIn("Pocket C2: pocket, T102", s)


if __name__ == "__main__":
    unittest.main()
