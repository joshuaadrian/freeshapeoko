"""Toolpath templates: recipes on cam_ops ops, capture, save / load, apply to other shapes. Run under
FreeCADCmd."""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import FreeCAD as App  # noqa: E402
import Part  # noqa: E402

import tests.test_integration_freecad as _it  # noqa: E402


class TestTemplates(unittest.TestCase):
    def setUp(self):
        _it.TestAdvancedOps.setUp(self)
        import templates
        self.t = templates
        self.tdir = tempfile.mkdtemp(prefix="fs_tpl_")
        self._old = templates.TEMPLATES_DIR
        templates.TEMPLATES_DIR = self.tdir

    def tearDown(self):
        self.t.TEMPLATES_DIR = self._old
        shutil.rmtree(self.tdir, ignore_errors=True)
        _it.TestAdvancedOps.tearDown(self)

    def _sq(self, a, b, name="Sq"):
        sk = self.doc.addObject("Sketcher::SketchObject", name)
        pts = [App.Vector(a, a, 0), App.Vector(b, a, 0), App.Vector(b, b, 0), App.Vector(a, b, 0)]
        for i in range(4):
            sk.addGeometry(Part.LineSegment(pts[i], pts[(i + 1) % 4]))
        self.doc.recompute()
        return sk

    def _tool(self, part):
        return self.cam.find_tool(part)

    def _design(self):
        cam = self.cam
        a = self._sq(20, 50, "Inner")
        b = self._sq(10, 80, "Outer")
        pocket, _ = cam.create_pocket(self.job, [a], self._tool("201"), 3.0, stepdown_mm=1.5, name="Pocket")
        prof, _ = cam.create_profile(self.job, [b], self._tool("201"), 6.0, side="Outside", name="Cutout")
        cham, _ = cam.create_chamfer(self.job, [b], self._tool("301"), 1.5, side="Outside", name="Edge")
        return a, b, pocket, prof, cham

    def test_recipe_recorded(self):
        import json
        _a, _b, pocket, _p, cham = self._design()
        r = json.loads(getattr(pocket, self.cam.RECIPE_PROP))
        self.assertEqual((r["fn"], r["geom"], r["geometry"]), ("create_pocket", "objs", ["Inner"]))
        self.assertEqual(r["args"][1], 3.0)
        self.assertEqual(r["kwargs"]["stepdown_mm"], 1.5)
        self.assertEqual(json.loads(getattr(cham, self.cam.RECIPE_PROP))["fn"], "create_chamfer")

    def test_capture_save_load_apply(self):
        self._design()
        path, t = self.t.save_job(self.job, "Sign: pocket + cutout", note="test")
        self.assertTrue(os.path.exists(path))
        self.assertEqual([n for n, _p in self.t.list_templates()], ["Sign: pocket + cutout"])
        t = self.t.load(path)
        self.assertEqual([o["label"] for o in t["ops"]], ["Pocket", "Cutout", "Edge"])
        self.assertEqual([s["names"] for s in t["slots"]], [["Inner"], ["Outer"]])
        self.assertEqual([o["slot"] for o in t["ops"]], [0, 1, 1])
        self.assertIn("Cutout - ", self.t.describe(t)[1])
        # a new design: different shapes, slot 0 -> small square, slot 1 -> big one
        n0 = len(self.job.Operations.Group)
        small, big = self._sq(30, 45, "S2"), self._sq(5, 95, "B2")
        made, skipped = self.t.apply(self.job, t, {0: [small], 1: [big]})
        self.assertEqual(skipped, [])
        self.assertEqual([o.Label.rstrip("0123456789") for o in made], ["Pocket", "Cutout", "Edge"])
        self.assertEqual(len(self.job.Operations.Group), n0 + 3)
        for op in made:
            self.assertGreater(len(op.Path.Commands), 5, op.Label)
        p2 = made[0]
        self.assertAlmostEqual(p2.FinalDepth.Value, -3.0, 6)                  # 3 mm into the stock top (Z0)
        import json
        self.assertEqual(json.loads(getattr(p2, self.cam.RECIPE_PROP))["geometry"], ["S2"])
        self.assertAlmostEqual(p2.StepDown.Value, 1.5, 6)
        # slot left empty: its ops are skipped
        made, skipped = self.t.apply(self.job, t, {0: [small]})
        self.assertEqual(len(made), 1)
        self.assertEqual([s[0] for s in skipped], ["Cutout", "Edge"])

    def test_generic_op_and_dressup(self):
        """An op made straight from FreeCAD CAM (like the Pocket wizard does) is captured by its settings."""
        from Path.Op import PocketShape
        from Path.Dressup import Tags  # noqa: F401
        sk = self.cam.face_feature(self.doc, self.cam.faces_from_objects([self._sq(20, 60, "Raw")]), "RawFace")
        tc = self.cam.get_or_create_tc(self.job, self._tool("102"), self.cam.rec_for(self.job, self._tool("102")))
        op = self.cam.new_op(PocketShape.Create, "RawPocket", self.job, tc)
        op.Base = [(sk, ("Face1",))]                          # the Pocket wizard pockets a face object
        self.cam.set_depths(op, 0.0, -4.0, 2.0)
        op.StepOver = 33
        self.cam.finalize(self.job, op)
        t = self.t.capture(self.job, "raw")
        self.assertEqual(len(t["ops"]), 1)
        g = t["ops"][0]
        self.assertEqual((g["kind"], g["module"], g["subs"]), ("generic", "Path.Op.PocketShape", ["Face"]))
        self.assertEqual(g["props"]["FinalDepth"], -4.0)
        self.assertEqual(g["tc"]["name"], tc.Label[4:])
        other = self._sq(25, 40, "Raw2")
        made, skipped = self.t.apply(self.job, t, {0: [other]})
        self.assertEqual(skipped, [])
        new = made[0]
        self.assertEqual(new.Base[0][0].Name, "Raw2_face")              # a sketch gets a face object
        self.assertEqual(new.Base[0][1], ("Face1",))
        self.assertAlmostEqual(new.FinalDepth.Value, -4.0, 6)
        self.assertEqual(new.StepOver, 33)
        self.assertIs(new.ToolController, tc)                 # same bit: its controller is reused
        P = sorted(round(c.Parameters.get("Z", 99), 3) for c in op.Path.Commands)
        Q = sorted(round(c.Parameters.get("Z", 99), 3) for c in new.Path.Commands)
        self.assertEqual((len(op.Path.Commands) > 5, min(P)), (True, -4.0), len(op.Path.Commands))
        self.assertEqual(min(Q), -4.0)
        self.assertGreater(len(new.Path.Commands), 5)

    def test_errors(self):
        with self.assertRaises(ValueError):
            self.t.save_job(self.job, "empty")
        bad = os.path.join(self.tdir, "bad.json")
        with open(bad, "w") as f:
            f.write('{"a": 1}')
        with self.assertRaises(ValueError):
            self.t.load(bad)
        self.assertEqual(self.t.list_templates(), [])
        self.assertEqual(self.t._file_name("My / template!"), "My_template.json")


if __name__ == "__main__":
    unittest.main()
