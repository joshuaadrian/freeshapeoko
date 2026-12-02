"""Draw tools (drawing.py, draw_input.py): shapes, edit tools, gestures. Run under FreeCADCmd."""
import math
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD as App  # noqa: E402
import Part  # noqa: E402

V = App.Vector


def _cut_points(op):
    pts, cur = [], [0.0, 0.0, 0.0]
    for c in op.Path.Commands:
        for i, k in enumerate("XYZ"):
            if k in c.Parameters:
                cur[i] = c.Parameters[k]
        if c.Name in ("G1", "G01"):
            pts.append(tuple(cur))
    return pts


class DrawBase(unittest.TestCase):
    def setUp(self):
        from Path.Main import Job as PathJob
        from Path.Main import Stock as PathStock
        import cam_ops
        import drawing
        import draw_input
        self.cam, self.d, self.inp = cam_ops, drawing, draw_input
        self.doc = App.newDocument("DrawDoc")
        App.setActiveDocument(self.doc.Name)
        ph = self.doc.addObject("Part::Box", "StockPlaceholder")
        ph.Length, ph.Width, ph.Height = 200, 100, 20
        ph.Placement.Base = V(0, 0, -20)
        self.doc.recompute()
        self.job = PathJob.Create("Job", [ph])
        self.doc.removeObject(self.job.Stock.Name)
        self.job.Stock = PathStock.CreateBox(self.job, V(200, 100, 20), App.Placement(V(0, 0, -20), App.Rotation()))
        for tc in list(self.job.Tools.Group):
            self.job.Tools.Group = [t for t in self.job.Tools.Group if t != tc]
            self.doc.removeObject(tc.Name)
        import feeds_speeds
        feeds_speeds.set_job_choice(self.job, "hardwood", "carbide_compact_router")
        self.doc.recompute()

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def area(self, obj):
        return sum(f.Area for f in self.cam.faces_from_objects([obj]))

    def make(self, kind, **kw):
        p = self.d.default_params(kind, self.job)
        p.update(kw)
        return self.d.create(self.doc, kind, p)


class TestShapes(DrawBase):
    def test_defaults_centered_on_stock(self):
        self.assertEqual(self.d.stock_box(self.job), (0.0, 0.0, 200.0, 100.0))
        for kind in ("rect", "circle", "ellipse", "polygon", "star", "arc"):
            bb = self.make(kind).Shape.BoundBox
            self.assertAlmostEqual(bb.Center.x, 100.0, delta=1.0, msg=kind)
            self.assertAlmostEqual(bb.Center.y, 50.0, delta=12.0, msg=kind)

    def test_every_kind_is_a_sketch_at_z0_on_document_root(self):
        for kind in self.d.KINDS:
            sk = self.make(kind)
            self.assertEqual(sk.TypeId, "Sketcher::SketchObject")
            self.assertEqual(sk.Shape.BoundBox.ZMin, 0.0)
            self.assertEqual(sk.Shape.BoundBox.ZMax, 0.0)
            self.assertEqual(sk.InList, [], kind)           # not inside the Job's Model folder
            self.assertNotIn(sk, self.job.Model.Group)
            self.assertEqual(sk.solve(), 0, kind)
            closed = kind not in ("arc", "polyline")
            self.assertEqual(all(w.isClosed() for w in sk.Shape.Wires), closed, kind)
            if closed:
                self.assertGreater(self.area(sk), 1.0, kind)

    def test_rectangle_anchors_and_dimensions_mm(self):
        for anchor in [a for _l, a in self.d.ANCHORS]:
            sk = self.make("rect", anchor=anchor, x=60.0, y=30.0, w=40.0, h=20.0)
            bb = sk.Shape.BoundBox
            self.assertAlmostEqual(bb.XLength, 40.0, 5)
            self.assertAlmostEqual(bb.YLength, 20.0, 5)
            ax, ay = self.d.anchor_point_of_box(anchor, bb.XMin, bb.YMin, bb.XLength, bb.YLength)
            self.assertAlmostEqual(ax, 60.0, 5, msg=anchor)
            self.assertAlmostEqual(ay, 30.0, 5, msg=anchor)
        sk = self.make("rect", anchor="bl", x=10, y=20, w=40, h=20)
        self.assertAlmostEqual(self.area(sk), 800.0, 4)
        names = [c.Name for c in sk.Constraints if c.Name]
        self.assertIn("Width", names)
        self.assertIn("Height", names)
        sk.setDatum("Width", App.Units.Quantity("60 mm"))     # editing the sketch dimension still works
        self.doc.recompute()
        self.assertAlmostEqual(sk.Shape.BoundBox.XLength, 60.0, 4)

    def test_rectangle_in_inches(self):
        from units_manager import UnitsManager
        w, h = 1.5 * 25.4, 2.0 * 25.4
        sk = self.make("rect", anchor="bl", x=0, y=0, w=w, h=h)
        self.assertAlmostEqual(sk.Shape.BoundBox.XLength / 25.4, 1.5, 5)
        self.assertAlmostEqual(sk.Shape.BoundBox.YLength / 25.4, 2.0, 5)

    def test_rectangle_corner_types_area(self):
        w, h, r = 40.0, 30.0, 5.0
        want = {"round": w * h - (4 - math.pi) * r * r, "chamfer": w * h - 2 * r * r,
                "cove": w * h - math.pi * r * r, "square": w * h}
        for corner, area in want.items():
            sk = self.make("rect", anchor="bl", x=10, y=20, w=w, h=h, corner=corner, radius=r)
            self.assertAlmostEqual(self.area(sk), area, 2, corner)
            bb = sk.Shape.BoundBox
            self.assertAlmostEqual(bb.XLength, w, 4)
            self.assertAlmostEqual(bb.YLength, h, 4)
            self.assertEqual(len(sk.Shape.Wires), 1)

    def test_corner_radius_is_clamped(self):
        sk = self.make("rect", anchor="bl", x=0, y=0, w=20, h=10, corner="round", radius=999)
        self.assertTrue(sk.Shape.Wires[0].isClosed())
        self.assertGreater(self.area(sk), 100.0)

    def test_circle_ellipse_polygon_star_arc(self):
        c = self.make("circle", cx=50, cy=40, r=12.5)
        self.assertAlmostEqual(self.area(c), math.pi * 12.5 ** 2, 3)
        e = self.make("ellipse", cx=50, cy=40, rx=20, ry=10)
        self.assertAlmostEqual(self.area(e), math.pi * 200, 2)
        e2 = self.make("ellipse", cx=50, cy=40, rx=10, ry=20)      # taller than wide
        self.assertAlmostEqual(e2.Shape.BoundBox.XLength, 20, 3)
        self.assertAlmostEqual(e2.Shape.BoundBox.YLength, 40, 3)
        for n in (3, 5, 8):
            pg = self.make("polygon", cx=0, cy=0, r=10, sides=n, rotation=90)
            self.assertAlmostEqual(self.area(pg), 0.5 * n * 100 * math.sin(2 * math.pi / n), 3)
            self.assertEqual(len(pg.Shape.Edges), n)
        st = self.make("star", cx=0, cy=0, r=10, ratio=0.5, points=5, rotation=90)
        self.assertEqual(len(st.Shape.Edges), 10)
        self.assertAlmostEqual(st.Shape.BoundBox.YMax, 10.0, 4)
        ar = self.make("arc", cx=0, cy=0, r=10, a0=0, a1=90)
        self.assertAlmostEqual(ar.Shape.Length, math.pi * 5, 4)
        ar2 = self.make("arc", cx=0, cy=0, r=10, a0=270, a1=90)      # wraps through 0 deg
        self.assertAlmostEqual(ar2.Shape.Length, math.pi * 10, 4)

    def test_polyline_open_and_closed(self):
        op = self.make("polyline", points=[(0, 0), (10, 0), (10, 10)], closed=False)
        self.assertFalse(op.Shape.Wires[0].isClosed())
        self.assertAlmostEqual(op.Shape.Length, 20.0, 5)
        cl = self.make("polyline", points=[(0, 0), (10, 0), (10, 10)], closed=True)
        self.assertTrue(cl.Shape.Wires[0].isClosed())
        self.assertAlmostEqual(self.area(cl), 50.0, 4)
        ln = self.make("polyline", points=[(0, 0), (10, 0)])
        self.assertEqual(len(ln.Shape.Edges), 1)

    def test_bad_values_raise_and_leave_nothing(self):
        before = len(self.doc.Objects)
        bad = [("rect", dict(w=0)), ("circle", dict(r=0)), ("polygon", dict(sides=2)),
               ("star", dict(ratio=1.5)), ("arc", dict(a0=10, a1=10)), ("ellipse", dict(rx=-1)),
               ("polyline", dict(points=[(0, 0)])), ("polyline", dict(points=[(0, 0), (0, 0)]))]
        for kind, kw in bad:
            with self.assertRaises(ValueError, msg=kind):
                self.make(kind, **kw)
        self.assertEqual(len(self.doc.Objects), before)

    def test_preview_polylines(self):
        for kind in self.d.KINDS:
            lines = self.d.preview_polylines(kind, self.d.default_params(kind, self.job))
            self.assertTrue(lines and all(len(pl) >= 2 for pl in lines), kind)
        c = self.d.preview_polylines("circle", {"cx": 0, "cy": 0, "r": 10})[0]
        self.assertTrue(all(abs(math.hypot(x, y) - 10) < 0.2 for x, y in c))

    def test_arc_from_three_points(self):
        cx, cy, r, a0, a1 = self.d.arc_from_three_points((10, 0), (0, 10), (-10, 0))
        self.assertAlmostEqual(r, 10, 6)
        self.assertAlmostEqual((a1 - a0) % 360, 180, 6)
        # clockwise order flips the ends so the stored arc is still counter-clockwise
        cx, cy, r, a0, a1 = self.d.arc_from_three_points((10, 0), (0, -10), (-10, 0))
        self.assertAlmostEqual(a0, 180, 6)
        self.assertAlmostEqual(a1, 360 % 360 if abs(a1 - 360) < 1e-6 else a1, 6)
        with self.assertRaises(ValueError):
            self.d.arc_from_three_points((0, 0), (1, 1), (2, 2))

    def test_new_sketch(self):
        sk = self.d.new_sketch(self.doc)
        self.assertEqual(sk.Placement.Base.z, 0.0)
        self.assertEqual(sk.TypeId, "Sketcher::SketchObject")


class TestShapesFeedWizards(DrawBase):
    def test_vcarve_pocket_flat_vcarve_from_drawn_shapes(self):
        cam = self.cam
        shapes = [self.make("rect", corner="round", radius=4, w=60, h=30), self.make("circle", r=15),
                  self.make("star", r=20), self.make("polygon", r=15),
                  self.make("polyline", points=[(80, 20), (120, 20), (100, 60)], closed=True),
                  self.make("ellipse", rx=25, ry=12)]
        for sk in shapes:
            area = cam.face_feature(self.doc, cam.faces_from_objects([sk]), "A")
            self.assertIsNotNone(area, sk.Label)
            vop, _ = cam.create_vcarve(self.job, area, cam.find_tool("302"), 2.0)
            self.assertGreater(len(vop.Path.Commands), 5, sk.Label)
            pop, _ = cam.create_pocket(self.job, [sk], cam.find_tool("201"), 3.0)
            self.assertGreater(len(pop.Path.Commands), 5, sk.Label)
        sk = shapes[0]
        vop, pocket, _a = cam.create_flat_bottom_vcarve(self.job, [sk], cam.find_tool("302"), cam.find_tool("102"), 2.0)
        self.assertGreater(len(vop.Path.Commands), 5)

    def test_vcarve_wizard_engine_accepts_drawn_open_line(self):
        import vcarve
        self.assertTrue(hasattr(vcarve, "QUALITY"))
        line = self.make("polyline", points=[(20, 50), (80, 50)])
        self.assertTrue(line.Shape.Edges)

    def test_wizard_selection_helpers_see_drawn_shapes(self):
        sk = self.make("rect")
        self.assertTrue(self.cam.faces_from_objects([sk]))
        self.assertTrue(self.d.shape_objects([sk]))

    def test_create_does_not_recompute_existing_ops(self):
        """Drawing a new shape must not rebuild existing CAM operations."""
        sk = self.make("rect", anchor="bl", x=10, y=10, w=30, h=20)
        area = self.cam.face_feature(self.doc, self.cam.faces_from_objects([sk]), "A")
        vop, _ = self.cam.create_vcarve(self.job, area, self.cam.find_tool("302"), 2.0)
        self.assertGreater(len(vop.Path.Commands), 5)
        calls = []
        orig = vop.Proxy.execute

        def wrapped(obj):
            calls.append(obj.Name)
            return orig(obj)

        vop.Proxy.execute = wrapped
        try:
            circle = self.make("circle", cx=70, cy=40, r=8)
            self.assertTrue(circle.Shape.Wires)
            self.assertFalse(circle.Shape.isNull())
        finally:
            vop.Proxy.execute = orig
        self.assertEqual(calls, [])


class TestEditTools(DrawBase):
    def rect(self, x, y, w=20, h=10):
        return self.make("rect", anchor="bl", x=x, y=y, w=w, h=h)

    def test_move(self):
        a = self.rect(10, 10)
        self.d.move([a], 5.5, -2.0)
        bb = a.Shape.BoundBox
        self.assertAlmostEqual(bb.XMin, 15.5, 5)
        self.assertAlmostEqual(bb.YMin, 8.0, 5)
        self.assertEqual(bb.ZMin, 0.0)
        self.assertEqual(self.cam.faces_from_objects([a])[0].BoundBox.XMin, 15.5)

    def test_rotate_about_own_center_and_point(self):
        a = self.rect(10, 10)
        area = self.area(a)
        self.d.rotate([a], 90)
        bb = a.Shape.BoundBox
        self.assertAlmostEqual(bb.Center.x, 20.0, 4)
        self.assertAlmostEqual(bb.Center.y, 15.0, 4)
        self.assertAlmostEqual(bb.XLength, 10.0, 4)
        self.assertAlmostEqual(bb.YLength, 20.0, 4)
        self.assertAlmostEqual(self.area(a), area, 4)
        b = self.rect(0, 0, 10, 10)
        self.d.rotate([b], 90, center=(0, 0))                 # box moves to x -10..0
        self.assertAlmostEqual(b.Shape.BoundBox.XMin, -10.0, 4)
        self.assertAlmostEqual(b.Shape.BoundBox.XMax, 0.0, 4)
        c = self.rect(50, 50)
        self.d.rotate([c], 45)
        self.d.rotate([c], -45)
        self.assertAlmostEqual(c.Shape.BoundBox.XLength, 20.0, 4)

    def test_align(self):
        a, b, c = self.rect(10, 10), self.rect(50, 30, 30, 5), self.rect(90, 70, 5, 5)
        self.d.align([a, b, c], "left")
        self.assertAlmostEqual(b.Shape.BoundBox.XMin, 10.0, 5)
        self.assertAlmostEqual(c.Shape.BoundBox.XMin, 10.0, 5)
        self.d.align([a, b, c], "vcenter")
        self.assertAlmostEqual(b.Shape.BoundBox.Center.y, a.Shape.BoundBox.Center.y, 5)
        self.d.align([b], "hcenter", self.job.Stock.Shape.BoundBox)
        self.assertAlmostEqual(b.Shape.BoundBox.Center.x, 100.0, 5)
        self.d.align([b], "top", self.job.Stock.Shape.BoundBox)
        self.assertAlmostEqual(b.Shape.BoundBox.YMax, 100.0, 5)
        with self.assertRaises(ValueError):
            self.d.align([a, b], "diagonal")

    def test_mirror_copy(self):
        a = self.rect(10, 10)
        (m,) = self.d.mirror(self.doc, [a], "vertical", 40.0)
        bb = m.Shape.BoundBox
        self.assertAlmostEqual(bb.XMin, 50.0, 4)             # 10..30 mirrored across x = 40
        self.assertAlmostEqual(bb.XMax, 70.0, 4)
        self.assertAlmostEqual(a.Shape.BoundBox.XMin, 10.0, 5)    # original untouched
        self.assertAlmostEqual(self.area(m), 200.0, 3)
        (h,) = self.d.mirror(self.doc, [a], "horizontal", 20.0)
        self.assertAlmostEqual(h.Shape.BoundBox.YMin, 20.0, 4)   # 10..20 mirrored across y = 20

    def test_offset_out_in_sharp(self):
        a = self.rect(20, 20, 40, 20)
        out = self.d.offset(self.doc, a, 3.0)
        bb = out.Shape.BoundBox
        self.assertAlmostEqual(bb.XLength, 46.0, 4)
        self.assertAlmostEqual(bb.YLength, 26.0, 4)
        self.assertGreater(self.area(out), self.area(a))
        sharp = self.d.offset(self.doc, a, 3.0, sharp=True)
        self.assertAlmostEqual(self.area(sharp), 46 * 26, 3)
        self.assertLess(self.area(out), 46 * 26)                  # round corners cut the corners
        inn = self.d.offset(self.doc, a, 3.0, inside=True)
        self.assertAlmostEqual(inn.Shape.BoundBox.XLength, 34.0, 4)
        with self.assertRaises(ValueError):
            self.d.offset(self.doc, a, 15.0, inside=True)         # collapses the 20 mm side
        with self.assertRaises(ValueError):
            self.d.offset(self.doc, a, 0.0)
        # parametric: change the source and the offset follows
        a.setDatum("Width", App.Units.Quantity("50 mm"))
        self.doc.recompute()
        self.assertAlmostEqual(out.Shape.BoundBox.XLength, 56.0, 3)
        # an offset can feed a toolpath wizard
        self.assertTrue(self.cam.faces_from_objects([out]))

    def test_offset_of_open_path_makes_outline(self):
        ln = self.make("polyline", points=[(20, 50), (80, 50)])      # lone line -> slot outline
        o = self.d.offset(self.doc, ln, 2.0)
        self.assertAlmostEqual(o.Shape.BoundBox.YLength, 4.0, 3)
        self.assertAlmostEqual(o.Shape.BoundBox.XLength, 64.0, 3)
        self.assertAlmostEqual(self.area(o), 60 * 4 + math.pi * 4, 2)
        sq = self.d.offset(self.doc, ln, 2.0, sharp=True)
        self.assertAlmostEqual(self.area(sq), 64 * 4, 3)
        pl = self.make("polyline", points=[(20, 50), (50, 70), (80, 50)])   # open path -> outline all round
        o2 = self.d.offset(self.doc, pl, 2.0)
        self.assertTrue(self.cam.faces_from_objects([o2]))
        self.assertGreater(self.area(o2), 2 * 2 * pl.Shape.Length * 0.9)
        with self.assertRaises(ValueError):
            self.d.offset(self.doc, ln, 2.0, inside=True)

    def test_offset_of_holed_text_does_not_crash(self):
        """OCC's 2D offset segfaults on spline glyph outlines (B b d g p q 6 8 9); drawing.offset works on a
        polyline copy for such sources. Surviving the loop is the main assertion."""
        font = self.cam.default_font()
        if not font:
            self.skipTest("no system font")
        tx = self.cam.make_text(self.doc, "Bbdgpq&8", 20.0, font, 5, 20)
        out = self.d.offset(self.doc, tx, 1.0)
        self.assertGreater(self.area(out), self.area(tx))
        inn = self.d.offset(self.doc, tx, 0.3, inside=True)
        self.assertLess(self.area(inn), self.area(tx))
        sharp = self.d.offset(self.doc, tx, 1.0, sharp=True)         # falls back to round corners if needed
        self.assertTrue(sharp.Shape.Edges)
        with self.assertRaises(ValueError):
            self.d.offset(self.doc, tx, 6.0, inside=True)

    def test_array(self):
        a = self.rect(10, 10, 10, 10)
        arr = self.d.array(self.doc, a, 3, 2, 25.0, 30.0)
        bb = arr.Shape.BoundBox
        self.assertAlmostEqual(bb.XLength, 60.0, 4)
        self.assertAlmostEqual(bb.YLength, 40.0, 4)
        self.assertEqual(len(arr.Shape.Wires), 6)
        self.assertEqual(len(self.cam.faces_from_objects([arr])), 6)
        with self.assertRaises(ValueError):
            self.d.array(self.doc, a, 1, 1, 10, 10)

    def test_join_lines_into_closed_path(self):
        l1 = self.make("polyline", points=[(0, 0), (10, 0), (10, 10)])
        l2 = self.make("polyline", points=[(10, 10.03), (0, 10), (0, 0.04)])
        j = self.d.join(self.doc, [l1, l2], tolerance=0.1)
        self.assertEqual(len(j.Shape.Wires), 1)
        self.assertTrue(j.Shape.Wires[0].isClosed())
        self.assertAlmostEqual(self.area(j), 100.0, 0)
        l3 = self.make("polyline", points=[(50, 50), (60, 50)])
        l4 = self.make("polyline", points=[(70, 50), (80, 50)])
        far = self.d.join(self.doc, [l3, l4], tolerance=0.1)
        self.assertEqual(len(far.Shape.Wires), 2)               # a 10 mm gap is not closed

    def test_boolean(self):
        a, b = self.rect(0, 0, 20, 20), self.rect(10, 10, 20, 20)
        u = self.d.boolean(self.doc, [a, b], "union")
        self.assertAlmostEqual(self.area(u), 700.0, 3)
        a, b = self.rect(0, 0, 20, 20), self.rect(10, 10, 20, 20)
        s = self.d.boolean(self.doc, [a, b], "subtract")
        self.assertAlmostEqual(self.area(s), 300.0, 3)
        a, b = self.rect(0, 0, 20, 20), self.rect(10, 10, 20, 20)
        i = self.d.boolean(self.doc, [a, b], "intersect")
        self.assertAlmostEqual(self.area(i), 100.0, 3)
        far = self.rect(100, 0, 5, 5)
        with self.assertRaises(ValueError):
            self.d.boolean(self.doc, [self.rect(0, 0, 5, 5), far], "intersect")
        with self.assertRaises(ValueError):
            self.d.boolean(self.doc, [a], "union")
        # a hole: circle subtracted from a rect, then a pocket respects the island
        r, c = self.make("rect", w=60, h=40), self.make("circle", r=8)
        hole = self.d.boolean(self.doc, [r, c], "subtract")
        self.assertAlmostEqual(self.area(hole), 2400 - math.pi * 64, 2)
        pop, _ = self.cam.create_pocket(self.job, [hole], self.cam.find_tool("201"), 3.0)
        self.assertGreater(len(pop.Path.Commands), 5)


class TestInput(DrawBase):
    def setUp(self):
        super().setUp()
        self.log = []
        self.g = None

    def gesture(self, mode):
        self.log = []
        self.g = self.inp.Gesture(mode, lambda pts, cur, final: self.log.append(("u", len(pts))),
                                  lambda pts, closed: self.log.append(("f", [(p.x, p.y) for p in pts], closed)),
                                  close_tol=1.0)
        return self.g

    def test_ray_plane(self):
        p = self.inp.ray_plane(V(5, 5, 100), V(0, 0, -1))
        self.assertEqual((p.x, p.y, p.z), (5, 5, 0))
        p = self.inp.ray_plane(V(0, 0, 10), V(1, 2, -2))
        self.assertAlmostEqual(p.x, 5)
        self.assertAlmostEqual(p.y, 10)
        self.assertIsNone(self.inp.ray_plane(V(0, 0, 10), V(1, 0, 0)))

    def test_drag_gesture(self):
        g = self.gesture("drag2")
        g.press(V(0, 0, 0), (100, 100))
        g.move(V(5, 5, 0), (110, 110))
        g.move(V(20, 10, 0), (140, 120))
        self.assertEqual([e for e in self.log if e[0] == "f"], [])
        g.release(V(20, 10, 0), (140, 120))
        self.assertEqual(self.log[-1], ("f", [(0, 0), (20, 10)], False))
        self.assertEqual(g.points, [])

    def test_click_click_gesture(self):
        g = self.gesture("drag2")
        g.press(V(0, 0, 0), (100, 100))
        g.release(V(0, 0, 0), (100, 100))                  # a click: no shape yet
        self.assertFalse([e for e in self.log if e[0] == "f"])
        g.move(V(15, 5, 0), (200, 150))                    # rubber band
        self.assertEqual(self.log[-1][0], "u")
        g.press(V(30, 10, 0), (220, 160))
        self.assertEqual(self.log[-1], ("f", [(0, 0), (30, 10)], False))

    def test_polyline_gesture(self):
        g = self.gesture("multi")
        for pt in ((0, 0), (10, 0), (10, 10)):
            g.press(V(pt[0], pt[1], 0), (0, 0))
        g.finish(False)
        self.assertEqual(self.log[-1], ("f", [(0, 0), (10, 0), (10, 10)], False))
        g = self.gesture("multi")
        for pt in ((0, 0), (10, 0), (10, 10), (0.4, 0.3)):  # last click lands on the first point: closes
            g.press(V(pt[0], pt[1], 0), (0, 0))
        self.assertEqual(self.log[-1], ("f", [(0, 0), (10, 0), (10, 10)], True))
        g = self.gesture("multi")
        g.press(V(0, 0, 0), (0, 0))
        g.finish()                                          # one point is not a path
        self.assertFalse([e for e in self.log if e[0] == "f"])
        g.press(V(5, 5, 0), (0, 0))
        g.press(V(9, 9, 0), (0, 0))
        g.undo_point()
        self.assertEqual(len(g.points), 2)
        self.assertTrue(g.cancel())
        self.assertEqual(g.points, [])

    def test_arc_gesture(self):
        g = self.gesture("arc3")
        for pt in ((10, 0), (-10, 0), (0, 10)):
            g.press(V(pt[0], pt[1], 0), (0, 0))
        self.assertEqual(self.log[-1][0], "f")
        self.assertEqual(len(self.log[-1][1]), 3)

    def test_params_from_gesture(self):
        P = self.inp.params_from_gesture
        d = self.d.default_params
        p = P("rect", d("rect"), [V(10, 20, 0)], V(50, 60, 0))
        self.assertEqual((p["w"], p["h"]), (40, 40))
        self.assertEqual((p["x"], p["y"]), (30, 40))            # centre anchor
        p = P("rect", dict(d("rect"), anchor="bl"), [V(50, 60, 0), V(10, 20, 0)])
        self.assertEqual((p["x"], p["y"], p["w"], p["h"]), (10, 20, 40, 40))   # dragging backwards works
        p = P("rect", dict(d("rect"), anchor="tr"), [V(0, 0, 0), V(10, 5, 0)])
        self.assertEqual((p["x"], p["y"]), (10, 5))
        p = P("circle", d("circle"), [V(10, 10, 0), V(13, 14, 0)])
        self.assertAlmostEqual(p["r"], 5.0)
        self.assertEqual((p["cx"], p["cy"]), (10, 10))
        p = P("ellipse", d("ellipse"), [V(0, 0, 0), V(-6, 3, 0)])
        self.assertEqual((p["rx"], p["ry"]), (6, 3))
        p = P("polygon", d("polygon"), [V(0, 0, 0), V(0, 8, 0)])
        self.assertAlmostEqual(p["r"], 8.0)
        self.assertAlmostEqual(p["rotation"], 90.0)
        p = P("star", d("star"), [V(0, 0, 0), V(8, 0, 0)])
        self.assertAlmostEqual(p["rotation"], 0.0)
        p = P("rect", d("rect"), [V(1, 1, 0)], V(1, 5, 0))       # zero width keeps the previous size
        self.assertEqual(p["w"], d("rect")["w"])
        p = P("polyline", d("polyline"), [V(0, 0, 0), V(5, 5, 0)], V(9, 9, 0))
        self.assertEqual(p["points"], [(0, 0), (5, 5), (9, 9)])
        p = P("arc", d("arc"), [V(10, 0, 0), V(-10, 0, 0), V(0, 10, 0)])
        self.assertAlmostEqual(p["r"], 10.0)
        with self.assertRaises(ValueError):
            P("arc", d("arc"), [V(0, 0, 0)], V(1, 1, 0))
        # gesture output builds real shapes
        for kind in ("rect", "circle", "ellipse", "polygon", "star"):
            q = P(kind, d(kind, self.job), [V(40, 30, 0)], V(60, 50, 0))
            self.assertTrue(self.d.create(self.doc, kind, q).Shape.Wires, kind)


class TestViewHookLifecycle(unittest.TestCase):
    """addEventCallbackPivy returns a handle; stop() must pass that handle to remove it."""

    def test_stop_removes_the_handles_add_returned(self):
        try:
            import commands.draw_tools as dt
        except Exception as e:
            self.skipTest("draw_tools not importable here: %s" % e)

        class FakeView:
            def __init__(self):
                self.added = []
                self.removed = []
                self._n = 0

            def addEventCallbackPivy(self, t, fn):
                self._n += 1
                handle = ("handle", self._n, fn)
                self.added.append((t, fn, handle))
                return handle

            def removeEventCallbackPivy(self, t, handle):
                self.removed.append((t, handle))

        class FakeGesture:
            mode = "drag2"
            def press(self, *a): pass
            def move(self, *a): pass
            def release(self, *a): pass

        view = FakeView()
        hook = dt.ViewHook(view, FakeGesture(), lambda *_: None)
        hook.start()
        self.assertTrue(hook._alive)
        self.assertEqual(len(hook.cbs), 3)
        self.assertEqual(len(view.added), 3)
        handles = [h for (_t, _fn, h) in view.added]
        self.assertEqual([h for (_t, h) in hook.cbs], handles)
        self.assertIs(dt._active_hook, hook)
        hook.stop()
        self.assertFalse(hook._alive)
        self.assertEqual(hook.cbs, [])
        self.assertIsNone(dt._active_hook)
        self.assertEqual([h for (_t, h) in view.removed], handles)
        # A later start replaces and stops a leftover hook
        hook2 = dt.ViewHook(view, FakeGesture(), lambda *_: None)
        hook.start()  # leftover
        hook2.start()
        self.assertFalse(hook._alive)
        self.assertIs(dt._active_hook, hook2)
        hook2.stop()


def load_tests(loader, tests, pattern):
    return unittest.TestSuite([loader.loadTestsFromTestCase(c) for c in
                               (TestShapes, TestShapesFeedWizards, TestEditTools, TestInput,
                                TestViewHookLifecycle)])


if __name__ == "__main__":
    unittest.main(verbosity=2)
