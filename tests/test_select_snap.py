"""Select tool upgrades: box select (window / crossing), snapping (grid + endpoints / midpoints / centres)
and align / distribute / centre in stock (select_move.py, snapping.py, arrange.py). Run under FreeCADCmd."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD as App  # noqa: E402

from tests.test_select_move import SelectBase, FakeSel, bb  # noqa: E402

V = App.Vector


class TestBoxSelect(SelectBase):
    def setUp(self):
        super().setUp()
        self.sel = FakeSel()
        self.ctl = self.sm.SelectController(self.doc, self.designs, self.sel.get, self.sel.set, tol=lambda xy: 0.5,
                                            on_preview=lambda *a: self.previews.append(a[0]))
        self.previews = []

    def box(self, a, b, xa, xb, additive=False):
        self.ctl.press(V(a[0], a[1], 0), (xa, 0), additive)
        self.ctl.move(V(b[0], b[1], 0), (xb, 0))
        self.ctl.release(V(b[0], b[1], 0), (xb, 0))

    def test_window_and_crossing_helpers(self):
        d = self.designs()
        self.assertEqual(self.sm.box_select(d, (0, 0), (50, 40)), [self.rect])
        self.assertEqual(self.sm.box_select(d, (0, 0), (35, 40)), [])                       # cuts the rect
        self.assertEqual(self.sm.box_select(d, (0, 0), (35, 40), crossing=True), [self.rect])
        self.assertEqual({o.Name for o in self.sm.box_select(d, (0, 0), (200, 100))},
                         {self.rect.Name, self.circle.Name})
        # a box wholly inside the rectangle touches it (crossing), a box between them touches nothing
        self.assertEqual(self.sm.box_select(d, (20, 15), (25, 20), crossing=True), [self.rect])
        self.assertEqual(self.sm.box_select(d, (50, 0), (80, 100), crossing=True), [])
        # crossing through the circle's bounding-box corner but not the circle itself
        self.assertEqual(self.sm.box_select(d, (89, 39), (91.5, 41.5), crossing=True), [])

    def test_drag_left_to_right_is_window(self):
        self.box((0, 0), (35, 40), 10, 100)
        self.assertEqual(self.sel.items, [])
        self.box((0, 0), (50, 40), 10, 100)
        self.assertEqual(self.sel.items, [self.rect])
        self.assertIsNone(self.previews[-1])                 # rubber band cleared
        self.assertEqual(len(self.previews[-2][0]), 5)      # closed rectangle while dragging
        self.assertEqual(bb(self.rect), (10.0, 10.0, 40.0, 30.0))    # nothing moved

    def test_drag_right_to_left_is_crossing_and_shift_adds(self):
        self.box((112, 44), (35, 25), 100, 10)
        self.assertEqual({o.Name for o in self.sel.items}, {self.rect.Name, self.circle.Name})
        self.sel.set([self.circle])
        self.box((0, 0), (50, 40), 10, 100, additive=True)
        self.assertEqual([o.Name for o in self.sel.items], [self.circle.Name, self.rect.Name])

    def test_click_on_empty_space_still_clears(self):
        self.sel.set([self.rect])
        self.ctl.press(V(60, 80, 0), (0, 0)); self.ctl.release(V(60, 80, 0), (0, 0))
        self.assertEqual(self.sel.items, [])

    def test_escape_cancels_the_box(self):
        self.ctl.press(V(0, 0, 0), (0, 0)); self.ctl.move(V(50, 40, 0), (100, 0))
        self.assertTrue(self.ctl.cancel())
        self.ctl.release(V(50, 40, 0), (100, 0))
        self.assertEqual(self.sel.items, [])


class TestSnapping(SelectBase):
    def snapper(self, moving, grid=False, objects=True, grid_mm=5.0):
        import snapping
        others = [o for o in self.designs() if o not in moving]
        return snapping.Snapper(moving, others, self.job, grid=grid, grid_mm=grid_mm, objects=objects)

    def test_snap_points_of_a_rectangle_and_a_circle(self):
        import snapping
        pts = snapping.snap_points(self.rect)
        ends = {(round(x, 3), round(y, 3)) for k, x, y in pts if k == "end"}
        mids = {(round(x, 3), round(y, 3)) for k, x, y in pts if k == "mid"}
        self.assertTrue({(10, 10), (40, 10), (40, 30), (10, 30)} <= ends)
        self.assertTrue({(25, 10), (40, 20), (25, 30), (10, 20)} <= mids)
        cpts = snapping.snap_points(self.circle)
        self.assertIn((100.0, 50.0), {(round(x, 3), round(y, 3)) for k, x, y in cpts if k == "center"})

    def test_object_snap_pulls_a_corner_onto_another_shapes_point(self):
        s = self.snapper([self.rect])
        # rect's right-bottom corner (40,10) moved by (49.7, 30.2) -> (89.7, 40.2): circle's... no point there;
        # its centre (25,20) +(75.3, 29.8) -> (100.3, 49.8) lands near the circle's centre (100,50)
        dx, dy, kind, at = s.snap(75.3, 29.8, 0.5)
        self.assertEqual(kind, "center")
        self.assertAlmostEqual(dx, 75.0, places=6); self.assertAlmostEqual(dy, 30.0, places=6)
        self.assertEqual((round(at[0], 6), round(at[1], 6)), (100.0, 50.0))
        # far from everything: no snap
        dx, dy, kind, at = s.snap(53.3, 51.7, 0.5)
        self.assertIsNone(kind); self.assertEqual((dx, dy), (53.3, 51.7))

    def test_stock_corner_is_a_target(self):
        s = self.snapper([self.rect])
        dx, dy, kind, at = s.snap(-9.8, -10.3, 0.5)          # rect's lower-left (10,10) near the stock's (0,0)
        self.assertEqual(kind, "end")
        self.assertAlmostEqual(dx, -10.0); self.assertAlmostEqual(dy, -10.0)

    def test_grid_snap_lands_the_lower_left_corner_on_the_grid(self):
        s = self.snapper([self.rect], grid=True, objects=False, grid_mm=5.0)
        dx, dy, kind, at = s.snap(13.1, 6.9, 0.5)
        self.assertEqual(kind, "grid")
        self.assertAlmostEqual(10 + dx, 25.0); self.assertAlmostEqual(10 + dy, 15.0)

    def test_object_snap_beats_grid_and_both_off_is_raw(self):
        s = self.snapper([self.rect], grid=True, objects=True, grid_mm=7.0)
        self.assertEqual(s.snap(75.2, 30.1, 0.5)[2], "center")
        s = self.snapper([self.rect], grid=False, objects=False)
        self.assertEqual(s.snap(1.234, 5.678, 0.5), (1.234, 5.678, None, None))

    def test_controller_drag_uses_the_snapper(self):
        import snapping
        sel = FakeSel()
        statuses = []
        ctl = self.sm.SelectController(
            self.doc, self.designs, sel.get, sel.set, tol=lambda xy: 0.5, on_status=statuses.append,
            snapper=lambda moving, others: snapping.Snapper(moving, others, self.job))
        ctl.press(V(25, 20, 0), (0, 0))
        ctl.move(V(60, 30, 0), (30, 0))
        ctl.move(V(100.3, 49.8, 0), (60, 0))
        ctl.release(V(100.3, 49.8, 0), (60, 0))
        self.assertEqual(bb(self.rect), (85.0, 40.0, 115.0, 60.0))         # rect centre on the circle centre
        self.assertTrue(any("snap: centre" in s for s in statuses))
        self.doc.undo()
        self.assertEqual(bb(self.rect), (10.0, 10.0, 40.0, 30.0))

    def test_settings_have_safe_defaults(self):
        import snapping
        cfg = snapping.settings()
        self.assertIn("grid", cfg); self.assertGreater(cfg["grid_mm"], 0); self.assertIn("objects", cfg)
        with self.assertRaises(ValueError):
            snapping.set_grid_size(0)


class TestArrange(SelectBase):
    def setUp(self):
        super().setUp()
        import arrange
        self.ar = arrange
        self.tri = self.make("rect", anchor="bl", x=150, y=70, w=10, h=10)        # 150..160 x 70..80
        self.doc.recompute()

    def test_align_left_right_top_bottom_centres(self):
        objs = [self.rect, self.circle, self.tri]
        self.ar.apply_moves(self.doc, self.ar.align_moves(objs, "left"))
        self.assertEqual([bb(o)[0] for o in objs], [10.0, 10.0, 10.0])
        self.doc.undo()
        self.assertEqual(bb(self.circle)[0], 90.0)
        self.ar.apply_moves(self.doc, self.ar.align_moves(objs, "right"))
        self.assertEqual([bb(o)[2] for o in objs], [160.0, 160.0, 160.0])
        self.doc.undo()
        self.ar.apply_moves(self.doc, self.ar.align_moves(objs, "top"))
        self.assertEqual([bb(o)[3] for o in objs], [80.0, 80.0, 80.0])
        self.doc.undo()
        self.ar.apply_moves(self.doc, self.ar.align_moves(objs, "bottom"))
        self.assertEqual([bb(o)[1] for o in objs], [10.0, 10.0, 10.0])
        self.doc.undo()
        self.ar.apply_moves(self.doc, self.ar.align_moves(objs, "hcenter"))
        self.assertEqual({round(o.Shape.BoundBox.Center.x, 3) for o in objs}, {85.0})
        self.doc.undo()
        self.ar.apply_moves(self.doc, self.ar.align_moves(objs, "vcenter"))
        self.assertEqual({round(o.Shape.BoundBox.Center.y, 3) for o in objs}, {45.0})
        self.doc.undo()
        self.assertEqual(bb(self.rect), (10.0, 10.0, 40.0, 30.0))
        with self.assertRaises(ValueError):
            self.ar.align_moves(objs, "diagonal")

    def test_single_shape_aligns_to_the_stock(self):
        stock = self.job.Stock.Shape.BoundBox
        self.ar.apply_moves(self.doc, self.ar.align_moves([self.circle], "right", stock))
        self.assertEqual(bb(self.circle)[2], 200.0)
        self.ar.apply_moves(self.doc, self.ar.align_moves([self.circle], "top", stock))
        self.assertEqual(bb(self.circle)[3], 100.0)

    def test_distribute_gives_equal_gaps_and_keeps_the_ends(self):
        objs = [self.tri, self.rect, self.circle]
        self.ar.apply_moves(self.doc, self.ar.distribute_moves(objs, "x"), "Distribute")
        boxes = sorted(bb(o) for o in objs)
        gaps = [round(boxes[i + 1][0] - boxes[i][2], 6) for i in range(2)]
        self.assertAlmostEqual(gaps[0], gaps[1], places=6)
        self.assertEqual(boxes[0][0], 10.0); self.assertEqual(boxes[-1][2], 160.0)
        self.assertEqual(self.ar.distribute_moves(objs[:2], "y"), [])
        self.doc.undo()
        self.assertEqual(bb(self.circle), (90.0, 40.0, 110.0, 60.0))
        self.ar.apply_moves(self.doc, self.ar.distribute_moves(objs, "y"))
        boxes = sorted((bb(o) for o in objs), key=lambda b: b[1])
        self.assertAlmostEqual(boxes[1][1] - boxes[0][3], boxes[2][1] - boxes[1][3], places=6)

    def test_center_in_stock_moves_the_group(self):
        stock = self.job.Stock.Shape.BoundBox
        objs = [self.rect, self.circle]
        self.ar.apply_moves(self.doc, self.ar.center_in_stock_moves(objs, stock), "Centre in Stock")
        import snapping
        box = snapping.selection_box(objs)
        self.assertAlmostEqual(box.Center.x, 100.0, places=6); self.assertAlmostEqual(box.Center.y, 50.0, places=6)
        self.assertEqual(round(bb(self.circle)[0] - bb(self.rect)[0], 6), 80.0)     # spacing kept

    def test_toolpaths_follow_an_align(self):
        op, _ = self.cam.create_pocket(self.job, [self.rect], self.cam.find_tool("201"), 3.0)
        self.doc.recompute()
        self.ar.apply_moves(self.doc, self.ar.align_moves([self.rect, self.circle], "right"))
        self.assertEqual(bb(self.rect)[2], 110.0)
        xs = [c.Parameters["X"] for c in op.Path.Commands if c.Name in ("G1", "G01") and "X" in c.Parameters]
        self.assertGreater(min(xs), 75.0)            # the pocket moved with its shape (rect is now 80..110)


if __name__ == "__main__":
    unittest.main()
