"""On-the-line contours: FreeCAD 1.1 Profile.Side has no 'On'. Run under FreeCADCmd."""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD as App  # noqa: E402,F401

from tests.test_drawing import DrawBase  # noqa: E402


def _feed_points(op):
    pts, cur = [], [0.0, 0.0, 0.0]
    for c in op.Path.Commands:
        for i, k in enumerate("XYZ"):
            if k in c.Parameters:
                cur[i] = c.Parameters[k]
        if c.Name in ("G1", "G01", "G2", "G02", "G3", "G03") and (
                "X" in c.Parameters or "Y" in c.Parameters):
            pts.append(tuple(cur))
    return pts


class _ConsoleCatch:
    """Capture PrintError / PrintWarning (Path.Log.ERROR goes through PrintError)."""

    def __init__(self):
        self.lines = []

    def __enter__(self):
        self._err = App.Console.PrintError
        self._wrn = App.Console.PrintWarning

        def hook(orig):
            def wrapped(msg):
                self.lines.append(str(msg))
                return orig(msg)
            return wrapped

        App.Console.PrintError = hook(self._err)
        App.Console.PrintWarning = hook(self._wrn)
        return self

    def __exit__(self, *exc):
        App.Console.PrintError = self._err
        App.Console.PrintWarning = self._wrn

    def errors(self):
        return [l for l in self.lines if "ERROR" in l or l.lower().startswith("error")
                or "Traceback" in l or "enumeration" in l]


class TestProfileSide(unittest.TestCase):
    def test_normalize_never_returns_on(self):
        import cam_ops
        self.assertEqual(cam_ops.normalize_profile_side("On"), ("Outside", False))
        self.assertEqual(cam_ops.normalize_profile_side("on"), ("Outside", False))
        self.assertEqual(cam_ops.normalize_profile_side("on line"), ("Outside", False))
        self.assertEqual(cam_ops.normalize_profile_side("Inside"), ("Inside", True))
        self.assertEqual(cam_ops.normalize_profile_side("Outside"), ("Outside", True))

    def test_wizard_does_not_assign_side_on(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        src = open(os.path.join(root, "commands", "contour_wizard.py"), encoding="utf-8").read()
        self.assertNotIn("profile_op.Side =", src)
        self.assertIn("cam_ops.create_profile", src)


class TestOnLineContour(DrawBase):
    def test_open_line_with_ball_nose_follows_the_line(self):
        ball = self.cam.find_tool("101")
        self.assertIsNotNone(ball)
        self.assertEqual(ball.get("type"), "BallEnd")
        line = self.make("polyline", points=[(20.0, 30.0), (80.0, 30.0)], closed=False)
        depth = 2.0
        with _ConsoleCatch() as log:
            op, _rec = self.cam.create_profile(self.job, [line], ball, depth, side="On",
                                               stepdown_mm=depth, name="OnLine")
        self.assertFalse(any("enumeration" in l for l in log.lines), log.lines)
        self.assertFalse(any("Profile.ERROR" in l or "open edge" in l.lower() for l in log.lines), log.lines)
        typ = type(op.Proxy).__name__ if getattr(op, "Proxy", None) else ""
        self.assertIn(typ, ("ObjectEngrave", "ObjectProfile"), typ)
        if "UseComp" in op.PropertiesList:
            self.assertFalse(op.UseComp)
            self.assertIn(op.Side, ("Outside", "Inside"))
        pts = _feed_points(op)
        self.assertGreater(len(pts), 0, "expected feed moves along the line")
        zmin = min(p[2] for p in pts)
        self.assertAlmostEqual(zmin, -depth, places=3)
        # XY of the lowest pass stays on the line (y=30, x between the ends)
        on_line = [p for p in pts if abs(p[2] + depth) < 0.05]
        self.assertGreater(len(on_line), 0, pts[:5])
        xs = [p[0] for p in on_line]
        self.assertGreaterEqual(min(xs), 20.0 - 0.2)
        self.assertLessEqual(max(xs), 80.0 + 0.2)
        self.assertTrue(all(abs(p[1] - 30.0) < 0.2 for p in on_line), on_line)
        self.assertGreater(max(xs) - min(xs), 50.0)

    def test_closed_circle_on_line_follows_the_circle(self):
        ball = self.cam.find_tool("101")
        cx, cy, r = 80.0, 40.0, 15.0
        circle = self.make("circle", cx=cx, cy=cy, r=r)
        depth = 1.5
        op, _rec = self.cam.create_profile(self.job, [circle], ball, depth, side="On",
                                           stepdown_mm=depth, name="OnCircle")
        self.assertIn("UseComp", op.PropertiesList)
        self.assertFalse(op.UseComp)
        self.assertIn(op.Side, ("Outside", "Inside"))
        pts = _feed_points(op)
        self.assertGreaterEqual(len(pts), 3)
        zmin = min(p[2] for p in pts)
        self.assertAlmostEqual(zmin, -depth, places=3)
        lowest = [p for p in pts if abs(p[2] + depth) < 0.05]
        self.assertGreaterEqual(len(lowest), 3)
        rads = [math.hypot(p[0] - cx, p[1] - cy) for p in lowest]
        # tool centre on the circle, not offset by the bit radius (3.175/2)
        self.assertTrue(all(abs(d - r) < 0.35 for d in rads), (min(rads), max(rads)))
        self.assertAlmostEqual(sum(rads) / len(rads), r, delta=0.15)

    def test_inside_and_outside_still_work(self):
        bit = self.cam.find_tool("201")
        sq = self.make("rect", anchor="c", x=60.0, y=40.0, w=40.0, h=40.0, corner="square")
        inside, _ = self.cam.create_profile(self.job, [sq], bit, 3.0, side="Inside",
                                            stepdown_mm=3.0, name="In")
        outside, _ = self.cam.create_profile(self.job, [sq], bit, 3.0, side="Outside",
                                             stepdown_mm=3.0, name="Out")
        self.assertTrue(inside.UseComp and outside.UseComp)
        self.assertEqual(inside.Side, "Inside")
        self.assertEqual(outside.Side, "Outside")
        self.assertGreater(len(_feed_points(inside)), 3)
        self.assertGreater(len(_feed_points(outside)), 3)

    def test_inside_on_an_open_line_is_rejected(self):
        line = self.make("polyline", points=[(10.0, 10.0), (40.0, 10.0)], closed=False)
        with self.assertRaises(RuntimeError) as ctx:
            self.cam.create_profile(self.job, [line], self.cam.find_tool("101"), 1.0, side="Inside")
        self.assertIn("On Line", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
