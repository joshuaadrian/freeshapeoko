"""Export to Carbide Motion (carbide_motion.py): the .nc file's form, folder memory and the optional
open - with a fake opener, nothing is ever launched. Run under FreeCADCmd."""
import os
import re
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD as App  # noqa: E402

import carbide_motion as cm  # noqa: E402
from tests.test_drawing import DrawBase  # noqa: E402


class FakeRun:
    def __init__(self, code=0, err=""):
        self.calls, self.code, self.err = [], code, err

    def __call__(self, args, **kw):
        self.calls.append(list(args))

        class R:
            pass
        r = R()
        r.returncode, r.stdout, r.stderr = self.code, "", self.err
        return r


def boom(*a, **k):
    raise AssertionError("must not run anything")


class TestPieces(unittest.TestCase):
    def test_comments_become_parentheses(self):
        self.assertEqual(cm.comments_to_parens("G90 ; Absolute positioning"), "G90 (Absolute positioning)")
        self.assertEqual(cm.comments_to_parens("; note (with brackets)"), "(note [with brackets])")
        self.assertEqual(cm.comments_to_parens("G1 X1 Y2"), "G1 X1 Y2")
        self.assertEqual(cm.comments_to_parens("M3 S1000 ;"), "M3 S1000")

    def test_open_in_app(self):
        run = FakeRun()
        ok, _m = cm.open_in_app("/x/job.nc", platform="darwin", runner=run, exists=lambda p: True)
        self.assertTrue(ok)
        self.assertEqual(run.calls, [["open", "-a", "Carbide Motion", "/x/job.nc"]])
        ok, msg = cm.open_in_app("/x/job.nc", platform="darwin", runner=boom, exists=lambda p: False)
        self.assertFalse(ok)
        self.assertIn("isn't on this computer", msg)
        self.assertFalse(cm.open_in_app("/x/job.nc", platform="linux", runner=boom, exists=lambda p: True)[0])
        ok, msg = cm.open_in_app("/x/j.nc", platform="darwin", runner=FakeRun(1, "LSOpen"), exists=lambda p: True)
        self.assertFalse(ok)
        self.assertIn("LSOpen", msg)
        self.assertTrue(cm.app_installed("darwin", lambda p: p == "/Applications/Carbide Motion.app"))
        self.assertFalse(cm.app_installed("win32", lambda p: True))


class TestExport(DrawBase):
    def setUp(self):
        super().setUp()
        self.p = App.ParamGet(cm.PARAM_PATH)
        self.saved = self.p.GetString("LastFolder", "")
        self.tmp = tempfile.mkdtemp(prefix="fs_cm_")
        self.rect = self.make("rect", anchor="bl", x=30, y=20, w=40, h=30)
        self.doc.recompute()
        self.cam.create_pocket(self.job, [self.rect], self.cam.find_tool("201"), 3.0, name="Clear")
        prof = self.cam.create_profile(self.job, [self.rect], self.cam.find_tool("102"), 6.0, side="Outside",
                                       name="Cutout")
        self.doc.recompute()

    def tearDown(self):
        if self.saved:
            self.p.SetString("LastFolder", self.saved)
        else:
            self.p.RemString("LastFolder")
        super().tearDown()

    def export(self, name="sub/job.nc"):
        path, info = cm.export(self.job, os.path.join(self.tmp, name))
        return path, info, open(path, encoding="utf-8").read()

    def test_one_file_in_carbide_motion_form(self):
        path, info, text = self.export()
        lines = text.splitlines()
        self.assertEqual(lines[0], "(FreeShapeoko export for Carbide Motion)")
        self.assertIn("(Job: {})".format(self.job.Label), lines)
        self.assertIn("(stockMin:0.00mm, 0.00mm, -20.00mm)", lines)
        self.assertIn("(stockMax:200.00mm, 100.00mm, 0.00mm)", lines)
        self.assertIn("(STOCK/BLOCK,200.00, 100.00, 20.00,0.00, 0.00, 20.00)", lines)
        self.assertIn("(Zero: front-left corner, Z0 at the top of the stock)", lines)
        # toolpaths in order, each with its bit, and a tool change for each bit
        tp = [l for l in lines if l.startswith("(Toolpath: ")]
        self.assertEqual(tp, ["(Toolpath: Clear)", "(Toolpath: Cutout)"])
        self.assertLess(text.index("(Toolpath: Clear)"), text.index("(Toolpath: Cutout)"))
        m6 = [l for l in lines if re.match(r"^M6 T\d+$", l)]
        self.assertEqual(len(m6), 2, m6)
        for i, l in enumerate(lines):
            if re.match(r"^M6 T\d+$", l):
                self.assertTrue(any(x.startswith("(TOOL/MILL,") for x in lines[max(0, i - 3):i]), lines[i - 3:i])
        self.assertIn("(TOOL/MILL,6.35, 0.00, 0.00, 0.00)", lines)
        self.assertTrue(any(l.startswith("(Bit: T") for l in lines))
        self.assertFalse(any(";" in l for l in lines), [l for l in lines if ";" in l][:3])
        self.assertTrue(any(l.startswith(("M30", "M2")) for l in lines))
        self.assertEqual(len(info["ops"]), 2)

    def test_last_folder_is_remembered_and_job_args_kept(self):
        args = self.job.PostProcessorArgs
        path, _i, _t = self.export("usb/A.nc")
        self.assertEqual(self.job.PostProcessorArgs, args)
        self.assertEqual(cm.last_folder(), os.path.dirname(path))
        self.assertEqual(os.path.dirname(cm.default_path(self.job)), os.path.dirname(path))
        self.assertTrue(cm.default_path(self.job).endswith(".nc"))

    def test_empty_job_refuses(self):
        self.job.Operations.Group = []
        self.doc.recompute()
        with self.assertRaises(ValueError):
            cm.export(self.job, os.path.join(self.tmp, "e.nc"))


if __name__ == "__main__":
    unittest.main()
