"""Select tool logic (select_move.py): which shapes can be picked, hit testing, moving shapes and the
toolpaths made from them, and the press / drag / release controller. Run under FreeCADCmd."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD as App  # noqa: E402

from tests.test_drawing import DrawBase  # noqa: E402

V = App.Vector


def bb(o):
    b = o.Shape.BoundBox
    return (round(b.XMin, 3), round(b.YMin, 3), round(b.XMax, 3), round(b.YMax, 3))


class SelectBase(DrawBase):
    def setUp(self):
        super().setUp()
        import select_move
        self.sm = select_move
        self.doc.UndoMode = 1
        self.rect = self.make("rect", anchor="bl", x=10, y=10, w=30, h=20)          # 10..40 x 10..30
        self.circle = self.make("circle", cx=100, cy=50, r=10)                      # 90..110 x 40..60
        self.doc.recompute()

    def designs(self):
        return self.sm.design_objects(self.doc, self.job)


class TestPicking(SelectBase):
    def test_design_objects_are_the_drawn_shapes_only(self):
        names = {o.Name for o in self.designs()}
        self.assertEqual(names, {self.rect.Name, self.circle.Name})
        for o in [self.job, self.job.Stock] + list(self.job.Operations.Group):
            self.assertFalse(self.sm.is_design_object(o, self.job), o.Name)
        self.assertFalse(self.sm.is_design_object(self.doc.getObject("StockPlaceholder"), self.job))

    def test_toolpath_face_copies_are_not_pickable(self):
        self.cam.create_pocket(self.job, [self.rect], self.cam.find_tool("201"), 3.0)
        names = {o.Name for o in self.designs()}
        self.assertEqual(names, {self.rect.Name, self.circle.Name})

    def test_pick_on_outline_and_inside(self):
        d = self.designs()
        self.assertIs(self.sm.pick(d, 10.0, 20.0, 0.5), self.rect)       # on the left edge
        self.assertIs(self.sm.pick(d, 10.3, 20.0, 0.5), self.rect)       # within tolerance
        self.assertIs(self.sm.pick(d, 25.0, 20.0, 0.5), self.rect)       # inside
        self.assertIs(self.sm.pick(d, 100.0, 50.0, 0.5), self.circle)
        self.assertIsNone(self.sm.pick(d, 60.0, 20.0, 0.5))              # empty space
        self.assertIsNone(self.sm.pick(d, 9.0, 20.0, 0.5))               # just outside the tolerance

    def test_inner_shape_wins_inside_and_edge_wins_over_fill(self):
        big = self.make("rect", anchor="bl", x=0, y=60, w=60, h=60)       # 0..60 x 60..120
        small = self.make("circle", cx=30, cy=90, r=5)
        d = self.designs()
        self.assertIs(self.sm.pick(d, 30.0, 90.0, 0.5), small)
        self.assertIs(self.sm.pick(d, 0.0, 90.0, 0.5), big)
        self.assertIs(self.sm.pick(d, 10.0, 70.0, 0.5), big)

    def test_hole_in_text_is_empty_space(self):
        try:
            ss = self.cam.make_text(self.doc, "O", 40.0, x=60, y=60)
        except RuntimeError:
            self.skipTest("no font")
        b = ss.Shape.BoundBox
        cx, cy = b.Center.x, b.Center.y
        d = self.designs()
        self.assertIn(ss, d)
        self.assertIsNone(self.sm.pick([ss], cx, cy, 0.3))               # the hole of the O
        # a point inside the ring of the O
        hit = [self.sm.pick([ss], b.XMin + 1.0, cy, 0.3)]
        self.assertIs(hit[0], ss)


class TestMove(SelectBase):
    def test_move_changes_placement_and_geometry(self):
        self.sm.move_objects([self.rect], 5.0, -3.0)
        self.assertEqual(bb(self.rect), (15.0, 7.0, 45.0, 27.0))
        self.assertEqual(self.rect.Placement.Base, V(5, -3, 0))
        self.assertEqual(bb(self.circle), (90.0, 40.0, 110.0, 60.0))      # untouched

    def test_multi_select_moves_all(self):
        self.sm.move_objects([self.rect, self.circle], 2.0, 4.0)
        self.assertEqual(bb(self.rect), (12.0, 14.0, 42.0, 34.0))
        self.assertEqual(bb(self.circle), (92.0, 44.0, 112.0, 64.0))

    def test_an_offset_follows_its_source_and_is_not_moved_twice(self):
        off = self.d.offset(self.doc, self.rect, 2.0)
        b0 = bb(off)
        mv = self.sm.move_objects([self.rect, off], 7.0, 1.0)
        self.assertEqual([o.Name for o in mv], [self.rect.Name])
        b1 = bb(off)
        self.assertEqual(b1, tuple(round(v, 3) for v in (b0[0] + 7, b0[1] + 1, b0[2] + 7, b0[3] + 1)))

    def test_a_text_shape_moves_by_placement(self):
        try:
            ss = self.cam.make_text(self.doc, "Hi", 20.0, x=50, y=70)
        except RuntimeError:
            self.skipTest("no font")
        b0 = ss.Shape.BoundBox
        self.sm.move_objects([ss], -10.0, 5.0)
        b1 = ss.Shape.BoundBox
        self.assertAlmostEqual(b1.XMin - b0.XMin, -10.0, places=4)
        self.assertAlmostEqual(b1.YMin - b0.YMin, 5.0, places=4)

    def _attached_sketch(self, face):
        import Part
        box = self.doc.addObject("Part::Box", "Block")
        box.Length, box.Width, box.Height = 30, 30, 5
        box.Placement.Base = V(300, 0, 0)
        self.doc.recompute()
        sk = self.doc.addObject("Sketcher::SketchObject", "Attached")
        sk.AttachmentSupport = [(box, face)]
        sk.MapMode = "FlatFace"
        sk.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), 3.0), False)
        self.doc.recompute()
        return sk

    def test_sketch_attached_to_a_top_face_moves_through_its_attachment_offset(self):
        sk = self._attached_sketch("Face6")
        b0 = sk.Shape.BoundBox
        off0 = App.Placement(sk.AttachmentOffset)
        self.sm.move_objects([sk], 4.0, -2.5)
        b1 = sk.Shape.BoundBox
        self.assertAlmostEqual(b1.XMin - b0.XMin, 4.0, places=4)
        self.assertAlmostEqual(b1.YMin - b0.YMin, -2.5, places=4)
        self.assertAlmostEqual(b1.ZMin, b0.ZMin, places=4)
        self.assertNotEqual(sk.AttachmentOffset.Base, off0.Base)          # the move is stored in the offset
        self.doc.recompute()                                              # ... so it survives a recompute
        self.assertAlmostEqual(sk.Shape.BoundBox.XMin - b0.XMin, 4.0, places=4)

    def test_sketch_attached_to_a_vertical_face_still_moves_by_the_global_delta(self):
        sk = self._attached_sketch("Face1")                               # the x = 300 side face
        b0 = sk.Shape.BoundBox
        self.sm.move_objects([sk], 0.0, 6.0)
        b1 = sk.Shape.BoundBox
        self.assertAlmostEqual(b1.YMin - b0.YMin, 6.0, places=4)
        self.assertAlmostEqual(b1.XMin - b0.XMin, 0.0, places=4)
        self.assertAlmostEqual(b1.ZMin - b0.ZMin, 0.0, places=4)


class TestToolpathsFollow(SelectBase):
    def cut_bbox(self, op):
        return self.sm._path_bbox(op)

    def test_pocket_and_profile_follow_the_shape(self):
        cam = self.cam
        pocket, _ = cam.create_pocket(self.job, [self.rect], cam.find_tool("201"), 3.0)
        prof, _ = cam.create_profile(self.job, [self.rect], cam.find_tool("201"), 3.0)
        other, _ = cam.create_pocket(self.job, [self.circle], cam.find_tool("201"), 3.0)
        b_pocket, b_other = self.cut_bbox(pocket), self.cut_bbox(other)
        self.sm.move_objects([self.rect], 12.0, 8.0)
        a_pocket, a_other = self.cut_bbox(pocket), self.cut_bbox(other)
        self.assertAlmostEqual(a_pocket.XMin - b_pocket.XMin, 12.0, places=3)
        self.assertAlmostEqual(a_pocket.YMax - b_pocket.YMax, 8.0, places=3)
        self.assertAlmostEqual(a_other.XMin, b_other.XMin, places=3)      # the circle's pocket stays
        self.assertAlmostEqual(a_other.YMin, b_other.YMin, places=3)
        self.assertEqual(self.sm.follower_count(), 2)
        self.assertGreater(len(prof.Path.Commands), 5)

    def test_custom_gcode_toolpaths_follow(self):
        cam = self.cam
        vop, pocket, _a = cam.create_flat_bottom_vcarve(self.job, [self.rect], cam.find_tool("302"),
                                                        cam.find_tool("102"), 2.0)
        b0 = self.cut_bbox(vop)
        self.sm.move_objects([self.rect], -5.0, 9.0)
        b1 = self.cut_bbox(vop)
        self.assertAlmostEqual(b1.XMin - b0.XMin, -5.0, places=3)
        self.assertAlmostEqual(b1.YMax - b0.YMax, 9.0, places=3)
        self.assertGreaterEqual(self.sm.follower_count(), 2)              # walls + floor copy

    def test_chamfer_and_holding_tabs_follow(self):
        cam = self.cam
        ch, _w = cam.create_chamfer(self.job, [self.rect], cam.find_tool("302"), 1.0)
        prof, _ = cam.create_profile(self.job, [self.rect], cam.find_tool("201"), 3.0)
        cam.add_tabs(self.job, prof, [(25.0, 8.0)], 4.0, 1.0)
        tags = [o for o in self.doc.Objects if hasattr(o, "Positions")]
        self.assertEqual(len(tags), 1)
        p0 = tags[0].Positions[0]
        c0 = self.cut_bbox(ch)
        self.sm.move_objects([self.rect], 6.0, -4.0)
        c1 = self.cut_bbox(ch)
        self.assertAlmostEqual(c1.XMin - c0.XMin, 6.0, places=3)
        self.assertAlmostEqual(c1.YMin - c0.YMin, -4.0, places=3)
        p1 = tags[0].Positions[0]
        self.assertAlmostEqual(p1.x - p0.x, 6.0, places=3)
        self.assertAlmostEqual(p1.y - p0.y, -4.0, places=3)

    def test_move_and_undo_is_one_step(self):
        cam = self.cam
        pocket, _ = cam.create_pocket(self.job, [self.rect], cam.find_tool("201"), 3.0)
        b0, s0 = self.cut_bbox(pocket), bb(self.rect)
        self.sm.move_in_transaction(self.doc, [self.rect], 20.0, 0.0)
        self.assertAlmostEqual(self.cut_bbox(pocket).XMin - b0.XMin, 20.0, places=3)
        self.doc.undo()
        self.assertEqual(bb(self.rect), s0)
        self.assertAlmostEqual(self.cut_bbox(pocket).XMin, b0.XMin, places=3)

    def test_dressup_walk_does_not_loop_on_a_mock(self):
        # The same unittest.mock trap that hung CI in cam_ops / the post (PR #7).
        from unittest.mock import Mock
        m = Mock()
        op, chain = self.sm._unwrap_dressup(m)
        self.assertIs(op, m)
        self.assertEqual(chain, [])
        follow = self.sm.toolpath_followers(m, [self.rect], [self.rect, self.circle])
        self.assertEqual(follow, {"features": [], "custom": [], "tags": []})

    def test_gcode_shift_leaves_comments_and_arc_offsets_alone(self):
        s = self.sm.shift_gcode_line
        self.assertEqual(s("G1 X10 Y-2.5 Z-1 F300", 1, 2), "G1 X11.0000 Y-0.5000 Z-1 F300")
        self.assertEqual(s("G3 X0 Y0 I5 J0", 3, 3), "G3 X3.0000 Y3.0000 I5 J0")
        self.assertEqual(s("(move X5 Y5)", 3, 3), "(move X5 Y5)")
        self.assertEqual(s("G0 Z5 (X1)", 3, 3), "G0 Z5 (X1)")


class FakeSel:
    def __init__(self):
        self.items = []

    def get(self):
        return list(self.items)

    def set(self, objs):
        self.items = list(objs)


class TestController(SelectBase):
    def setUp(self):
        super().setUp()
        self.sel = FakeSel()
        self.events = []
        self.status = []
        self.ctl = self.sm.SelectController(
            self.doc, self.designs, self.sel.get, self.sel.set, tol=lambda xy: 0.5,
            on_preview=lambda lines, dx, dy: self.events.append((lines, dx, dy)),
            on_status=self.status.append)

    def drag(self, p0, p1, additive=False, steps=3):
        self.ctl.press(V(p0[0], p0[1], 0), (0, 0), additive)
        for i in range(1, steps + 1):
            t = i / steps
            self.ctl.move(V(p0[0] + (p1[0] - p0[0]) * t, p0[1] + (p1[1] - p0[1]) * t, 0), (50 * t, 0))
        return self.ctl.release(V(p1[0], p1[1], 0), (50, 0))

    def test_click_selects_shift_adds_empty_clears(self):
        self.ctl.press(V(25, 20, 0), (0, 0)); self.ctl.release(V(25, 20, 0), (0, 0))
        self.assertEqual(self.sel.items, [self.rect])
        self.ctl.press(V(100, 50, 0), (0, 0), True); self.ctl.release(V(100, 50, 0), (0, 0))
        self.assertEqual(self.sel.items, [self.rect, self.circle])
        # a plain click on one of several selected shapes keeps just that one
        self.ctl.press(V(100, 50, 0), (0, 0)); self.ctl.release(V(100, 50, 0), (0, 0))
        self.assertEqual(self.sel.items, [self.circle])
        # shift-click on a selected shape removes it
        self.ctl.press(V(25, 20, 0), (0, 0), True); self.ctl.release(V(25, 20, 0), (0, 0))
        self.ctl.press(V(25, 20, 0), (0, 0), True); self.ctl.release(V(25, 20, 0), (0, 0))
        self.assertEqual(self.sel.items, [self.circle])
        self.ctl.press(V(70, 5, 0), (0, 0)); self.ctl.release(V(70, 5, 0), (0, 0))
        self.assertEqual(self.sel.items, [])

    def test_drag_moves_the_shape_by_the_expected_delta_and_undo_restores_it(self):
        before = bb(self.rect)
        moved = self.drag((25, 20), (45.5, 12.25))
        self.assertEqual([o.Name for o in moved], [self.rect.Name])
        self.assertEqual(bb(self.rect), (before[0] + 20.5, before[1] - 7.75, before[2] + 20.5, before[3] - 7.75))
        self.assertEqual(self.sel.items, [self.rect])
        self.assertEqual(bb(self.circle), (90.0, 40.0, 110.0, 60.0))
        # the live outline moved with the cursor and was cleared on release
        lines, dx, dy = [e for e in self.events if e[0]][-1]
        self.assertAlmostEqual(dx, 20.5); self.assertAlmostEqual(dy, -7.75)
        self.assertIsNone(self.events[-1][0])
        self.assertTrue(any("dX" in s for s in self.status))
        self.doc.undo()
        self.assertEqual(bb(self.rect), before)

    def test_drag_moves_every_selected_shape(self):
        self.sel.set([self.rect, self.circle])
        self.drag((25, 20), (35, 30))
        self.assertEqual(bb(self.rect), (20.0, 20.0, 50.0, 40.0))
        self.assertEqual(bb(self.circle), (100.0, 50.0, 120.0, 70.0))
        self.doc.undo()                                                    # one step restores both
        self.assertEqual(bb(self.rect), (10.0, 10.0, 40.0, 30.0))
        self.assertEqual(bb(self.circle), (90.0, 40.0, 110.0, 60.0))

    def test_drag_on_an_unselected_shape_selects_and_moves_just_it(self):
        self.sel.set([self.circle])
        self.drag((25, 20), (26, 20))
        self.assertEqual(self.sel.items, [self.rect])
        self.assertEqual(bb(self.circle), (90.0, 40.0, 110.0, 60.0))

    def test_a_tiny_wobble_is_a_click_not_a_move(self):
        self.ctl.press(V(25, 20, 0), (10, 10))
        self.ctl.move(V(25.4, 20.2, 0), (12, 11))
        self.assertIsNone(self.ctl.release(V(25.4, 20.2, 0), (12, 11)))
        self.assertEqual(bb(self.rect), (10.0, 10.0, 40.0, 30.0))

    def test_escape_cancels_a_drag(self):
        self.ctl.press(V(25, 20, 0), (0, 0))
        self.ctl.move(V(45, 20, 0), (60, 0))
        self.assertTrue(self.ctl.cancel())
        self.assertIsNone(self.ctl.release(V(45, 20, 0), (60, 0)))
        self.assertEqual(bb(self.rect), (10.0, 10.0, 40.0, 30.0))
        self.assertFalse(self.ctl.cancel())

    def test_nudge_moves_the_selection_one_undo_step(self):
        self.sel.set([self.rect])
        self.ctl.nudge(0.0, 1.0)
        self.ctl.nudge(0.0, 1.0)
        self.assertEqual(bb(self.rect), (10.0, 12.0, 40.0, 32.0))
        self.doc.undo()
        self.assertEqual(bb(self.rect), (10.0, 11.0, 40.0, 31.0))
        self.sel.set([])
        self.assertIsNone(self.ctl.nudge(1.0, 0.0))

    def test_stock_and_toolpaths_are_never_picked_or_moved(self):
        self.cam.create_pocket(self.job, [self.rect], self.cam.find_tool("201"), 3.0)
        self.ctl.press(V(100, 50, 0), (0, 0)); self.ctl.release(V(100, 50, 0), (0, 0))
        self.sel.set([self.job.Stock, self.circle])
        moved = self.drag((100, 50), (110, 50))
        self.assertEqual([o.Name for o in moved], [self.circle.Name])
        self.assertEqual(self.job.Stock.Placement.Base, V(0, 0, -20))


if __name__ == "__main__":
    unittest.main()
