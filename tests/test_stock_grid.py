"""Stock grid and rulers: the geometry for a given stock and origin, the document objects, and that they never
leak into jobs, selection or models. Run under FreeCADCmd as part of the full suite."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD as App  # noqa: E402
import FreeCADGui as Gui  # noqa: E402

if not hasattr(Gui, "addCommand"):
    Gui.addCommand = lambda *args, **kwargs: None

import stock_grid  # noqa: E402
import job_setup  # noqa: E402


def xs(segs):
    return sorted({round(a[0], 6) for a, b in segs if abs(a[0] - b[0]) < 1e-9 and abs(a[1] - b[1]) > 1e-9})


def ys(segs):
    return sorted({round(a[1], 6) for a, b in segs if abs(a[1] - b[1]) < 1e-9 and abs(a[0] - b[0]) > 1e-9})


class TestLayout(unittest.TestCase):
    def test_imperial_default_on_a_12_by_8_inch_stock(self):
        box = (0.0, 0.0, 304.8, 203.2)
        lay = stock_grid.layout(box, (0.0, 0.0), 6.35, 25.4, 25.4)
        major, minor = lay["major"], lay["minor"]
        # 1 in lines: x = 0..12 (13 lines), y = 0..8 (9 lines); the other 1/4 in lines are minor
        self.assertEqual(len(xs(major)), 13)
        self.assertEqual(len(ys(major)), 9)
        self.assertEqual(len(xs(minor)), 49 - 13)
        self.assertEqual(len(ys(minor)), 33 - 9)
        self.assertEqual(len(major) + len(minor), 49 + 33)
        for (a, b) in major + minor:                                  # every line lies on the stock top
            self.assertTrue(0.0 - 1e-6 <= min(a[0], b[0]) and max(a[0], b[0]) <= 304.8 + 1e-6)
            self.assertTrue(0.0 - 1e-6 <= min(a[1], b[1]) and max(a[1], b[1]) <= 203.2 + 1e-6)
        self.assertAlmostEqual(xs(major)[1], 25.4)
        # vertical lines span the stock depth, horizontal ones its width
        vert = [s for s in major if abs(s[0][0] - s[1][0]) < 1e-9]
        self.assertTrue(all(abs(abs(a[1] - b[1]) - 203.2) < 1e-6 for a, b in vert))

    def test_metric_defaults_and_a_moved_origin(self):
        box = (0.0, 0.0, 300.0, 200.0)
        lay = stock_grid.layout(box, (50.0, 25.0), 10.0, 50.0, 1.0)
        # x = 50 + 10 k inside 0..300: k = -5..25 (31 lines), major when k % 5 == 0 (x = 0, 50, ..., 300)
        self.assertEqual(xs(lay["major"]), [0.0, 50.0, 100.0, 150.0, 200.0, 250.0, 300.0])
        self.assertEqual(len(xs(lay["minor"])), 31 - 7)
        # y = 25 + 10 k inside 0..200: k = -2..17 (20 lines), major y = 25, 75, 125, 175
        self.assertEqual(ys(lay["major"]), [25.0, 75.0, 125.0, 175.0])
        self.assertEqual(len(ys(lay["minor"])), 20 - 4)
        # the work zero marker sits on the origin
        o = lay["origin"]
        self.assertTrue(all(abs(a[0] - 50.0) < 20 and abs(a[1] - 25.0) < 20 for a, b in o))
        self.assertIn(50.0, xs(o))

    def test_rulers_are_outside_the_stock_front_and_left(self):
        box = (10.0, 20.0, 310.0, 220.0)
        lay = stock_grid.layout(box, (10.0, 20.0), 10.0, 50.0, 1.0)
        for (a, b) in lay["ruler_x"]:
            self.assertLess(max(a[1], b[1]), 20.0)                      # in front of (below) the stock
        for (a, b) in lay["ruler_y"]:
            if max(a[0], b[0]) < 10.0 + 1e-9:
                continue
            self.assertGreater(min(a[1], b[1]), 220.0 - 1e-9)           # only the "Y" letter, above the end
        self.assertTrue(all(max(a[0], b[0]) < 10.0 for a, b in lay["ruler_y"] if a[1] < 220.0))
        # tick marks: one per grid line, majors longer than minors
        base = 20.0 - 0.5 * stock_grid.ruler_unit(box)
        ticks = [s for s in lay["ruler_x"] if s[0][1] == base and s[1][1] < base and abs(s[0][0] - s[1][0]) < 1e-9]
        self.assertEqual(len(ticks), 31)
        lens = sorted({round(base - s[1][1], 6) for s in ticks})
        self.assertEqual(len(lens), 2)
        self.assertAlmostEqual(lens[1], 2 * lens[0])

    def test_labels_read_distance_from_the_work_zero(self):
        self.assertEqual(stock_grid.fmt_number(25.4 * 3 / 25.4), "3")
        self.assertEqual(stock_grid.fmt_number(0.5), "0.5")
        self.assertEqual(stock_grid.fmt_number(-0.0), "0")
        self.assertEqual(stock_grid.fmt_number(-2.0), "-2")
        # numbers are strokes: "88" is 2 glyphs wide, and centring puts the middle on x
        segs = stock_grid.stroke_text("88", 100.0, 0.0, 10.0)
        self.assertAlmostEqual(min(p[0] for s in segs for p in s), 100.0 - stock_grid.text_width("88", 10.0) / 2.0)
        self.assertAlmostEqual(max(p[0] for s in segs for p in s), 100.0 + stock_grid.text_width("88", 10.0) / 2.0)
        self.assertEqual(len(stock_grid.stroke_text("1", 0, 0, 1)), 2)       # the seven-segment "1"
        self.assertEqual(len(stock_grid.stroke_text("8", 0, 0, 1)), 7)
        # a ruler with origin in the middle has a negative number on its left side
        box = (-100.0, -50.0, 100.0, 50.0)
        lay = stock_grid.layout(box, (0.0, 0.0), 10.0, 50.0, 1.0)
        base = -50.0 - 0.5 * stock_grid.ruler_unit(box)
        self.assertTrue(any(s[0][1] < base - 1.2 * stock_grid.ruler_unit(box) and s[0][0] < -90 for s in lay["ruler_x"]))

    def test_big_stock_gets_wider_spacing(self):
        box = (0.0, 0.0, 2440.0, 1220.0)                      # 4 x 8 ft sheet with 10 mm minor lines
        minor, major, ratio = stock_grid.effective_spacing(box, 10.0, 50.0)
        self.assertEqual(minor, 40.0)
        self.assertEqual(major, 40.0 * round(50.0 / 40.0))
        lay = stock_grid.layout(box, (0.0, 0.0), 10.0, 50.0, 1.0)
        self.assertLessEqual(len(xs(lay["major"] + lay["minor"])), stock_grid.MAX_LINES + 1)
        # major is always a whole number of minor steps
        m, M, r = stock_grid.effective_spacing((0, 0, 100, 100), 7.0, 50.0)
        self.assertAlmostEqual(M, r * m)

    def test_tick_range_is_exact_at_the_edges(self):
        self.assertEqual(list(stock_grid.tick_range(0.0, 304.8, 0.0, 6.35))[-1], 48)      # 304.8 / 6.35 = 48
        self.assertEqual(list(stock_grid.tick_range(0.0, 100.0, 0.0, 10.0)), list(range(0, 11)))

    def test_default_spacing(self):
        self.assertEqual(stock_grid.default_spacing("imperial"), (6.35, 25.4))
        self.assertEqual(stock_grid.default_spacing("metric"), (10.0, 50.0))


class _JobDoc(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("StockGridT")
        App.setActiveDocument(self.doc.Name)

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def job(self, length=300.0, width=200.0, **kw):
        return job_setup.create_shapeoko_job(self.doc, {"length": length, "width": width, "height": 19.05}, **kw)


class TestDocumentObjects(_JobDoc):
    def test_new_job_gets_a_grid_group_with_parts_on_the_stock(self):
        job = self.job()
        g = stock_grid.grid_group(self.doc)
        self.assertIsNotNone(g)
        self.assertEqual(g.Label, "Grid & Rulers")
        parts = {getattr(o, stock_grid.GRID_PROP): o for o in stock_grid.grid_objects(self.doc)}
        self.assertEqual(sorted(parts), sorted(stock_grid.PARTS))
        bb = job.Stock.Shape.BoundBox
        gb = parts["major"].Shape.BoundBox          # grid lines stay on the stock top
        self.assertAlmostEqual(gb.XMin, bb.XMin, places=4)
        self.assertAlmostEqual(gb.XMax, bb.XMax, places=4)
        self.assertAlmostEqual(gb.YMin, bb.YMin, places=4)
        self.assertAlmostEqual(gb.YMax, bb.YMax, places=4)
        self.assertEqual((gb.ZMin, gb.ZMax), (0.0, 0.0))
        self.assertLess(parts["ruler_x"].Shape.BoundBox.YMin, bb.YMin)
        self.assertLess(parts["ruler_y"].Shape.BoundBox.XMin, bb.XMin)
        ob = parts["origin"].Shape.BoundBox          # work zero marker centred on X0 Y0
        self.assertAlmostEqual((ob.XMin + ob.XMax) / 2.0, 0.0, places=4)
        self.assertAlmostEqual((ob.YMin + ob.YMax) / 2.0, 0.0, places=4)
        # edge counts match the layout: major + minor lines, in the compounds
        lay = stock_grid.layout((bb.XMin, bb.YMin, bb.XMax, bb.YMax), (0, 0), g.MinorSpacing, g.MajorSpacing, g.UnitMM)
        self.assertEqual(len(parts["major"].Shape.Edges), len(lay["major"]))
        self.assertEqual(len(parts["minor"].Shape.Edges), len(lay["minor"]))
        self.assertEqual(len(parts["ruler_x"].Shape.Edges), len(lay["ruler_x"]))

    def test_grid_false_and_documents_without_a_grid_are_left_alone(self):
        self.job(grid=False)
        self.assertIsNone(stock_grid.grid_group(self.doc))
        self.assertFalse(stock_grid.refresh(self.doc))               # never adds a grid on its own
        self.assertFalse(stock_grid.refresh(self.doc, force=True))
        self.assertIsNone(stock_grid.grid_group(self.doc))
        self.assertFalse(stock_grid.set_visible(self.doc, grid=False))

    def test_no_stock_no_grid(self):
        self.assertIsNone(stock_grid.generate(self.doc))

    def test_show_hide_spacing_regenerate_remove(self):
        job = self.job()
        g = stock_grid.grid_group(self.doc)
        by = lambda: {getattr(o, stock_grid.GRID_PROP): o for o in stock_grid.grid_objects(self.doc)}  # noqa: E731
        stock_grid.set_visible(self.doc, grid=False)
        self.assertFalse(by()["minor"].Visibility or by()["major"].Visibility)
        self.assertTrue(by()["ruler_x"].Visibility and by()["origin"].Visibility)
        stock_grid.set_visible(self.doc, rulers=False)
        self.assertFalse(by()["ruler_y"].Visibility)
        # settings survive a regenerate; new spacing replaces the lines
        n = len(by()["major"].Shape.Edges)
        stock_grid.generate(self.doc, job, minor_mm=50.0, major_mm=100.0)
        self.assertFalse(by()["minor"].Visibility)
        self.assertEqual(len(stock_grid.grid_objects(self.doc)), len(stock_grid.PARTS))        # no duplicates
        self.assertEqual(len([o for o in self.doc.Objects if stock_grid.is_grid_group(o)]), 1)
        self.assertLess(len(by()["major"].Shape.Edges), n)
        stock_grid.generate(self.doc, job, grid=True, rulers=True, origin=(10.0, 10.0))
        self.assertTrue(by()["major"].Visibility and by()["ruler_x"].Visibility)
        self.assertEqual((g.OriginX, g.OriginY), (10.0, 10.0))
        self.assertTrue(stock_grid.remove(self.doc))
        self.assertIsNone(stock_grid.grid_group(self.doc))
        self.assertEqual([o for o in self.doc.Objects if stock_grid.is_grid_object(o)], [])

    def test_regenerates_when_the_stock_changes(self):
        job = self.job()
        self.assertFalse(stock_grid.is_stale(self.doc))
        self.assertFalse(stock_grid.refresh(self.doc))
        job.Stock.Length = 450.0
        self.doc.recompute()
        self.assertTrue(stock_grid.is_stale(self.doc))
        self.assertTrue(stock_grid.refresh(self.doc))
        major = [o for o in stock_grid.grid_objects(self.doc) if getattr(o, stock_grid.GRID_PROP) == "major"][0]
        self.assertAlmostEqual(major.Shape.BoundBox.XMax, 450.0, places=3)
        self.assertFalse(stock_grid.is_stale(self.doc))

    def test_repair_command_redraws_only_an_existing_stale_grid(self):
        from commands.repair_jobs import RepairJobsCommand
        job = self.job()
        job.Stock.Width = 120.0
        self.doc.recompute()
        self.assertTrue(stock_grid.is_stale(self.doc))
        from unittest import mock
        with mock.patch("PySide.QtGui.QMessageBox.information"):      # no QApplication under FreeCADCmd
            RepairJobsCommand().Activated()
        self.assertFalse(stock_grid.is_stale(self.doc))

    def test_new_project_command_draws_it(self):
        from commands.new_project import NewProjectCommand
        NewProjectCommand().create_project("2d_carving", {"length": 304.8, "width": 203.2, "height": 19.05})
        doc = App.ActiveDocument
        try:
            self.assertIsNotNone(stock_grid.grid_group(doc))
        finally:
            App.closeDocument(doc.Name)
            App.setActiveDocument(self.doc.Name)


class TestNotLeaking(_JobDoc):
    def test_grid_is_not_in_the_job_selection_models_or_layers(self):
        import guides
        import layers
        import select_move
        import workflow
        job = self.job()
        guides.add_guide(self.doc, "x", 100.0, job)
        helpers = [o for o in self.doc.Objects if stock_grid.is_helper(o)]
        self.assertGreaterEqual(len(helpers), len(stock_grid.PARTS) + 2)       # parts, group, guide group + guide
        for o in helpers:
            self.assertFalse(select_move.is_design_object(o, job, include_hidden=True, include_locked=True), o.Name)
            self.assertFalse(job_setup.is_usable_model(o), o.Name)
        self.assertEqual(select_move.design_objects(self.doc, job), [])
        self.assertEqual(layers.unlayered(self.doc, job), [])
        self.assertFalse([o for o in workflow._shapes(self.doc, job) if stock_grid.is_helper(o)])
        names = {o.Name for o in stock_grid.grid_objects(self.doc)}
        self.assertFalse(names & {o.Name for o in job.Model.Group})
        self.assertFalse(names & {o.Name for o in job.OutListRecursive})
        self.assertEqual(list(job.Operations.Group), [])
        # a second job in the same document does not take the grid as its model, and keeps one grid
        models = job_setup.job_models_from_document(self.doc, selected=[])
        self.assertFalse(names & {o.Name for o in models})
        job_setup.create_shapeoko_job(self.doc, {"length": 100, "width": 80, "height": 19.05}, models=models)
        self.assertEqual(len([o for o in self.doc.Objects if stock_grid.is_grid_group(o)]), 1)
        self.assertEqual(len(stock_grid.grid_objects(self.doc)), len(stock_grid.PARTS))

    def test_grid_is_not_selectable_in_the_3d_view_when_styled(self):
        # headless there is no view object; with a GUI style() makes the parts unselectable, line coloured
        self.job()
        for o in stock_grid.grid_objects(self.doc):
            stock_grid.style(o, getattr(o, stock_grid.GRID_PROP))      # no-op without a ViewObject, must not raise
        for part in stock_grid.PARTS:
            self.assertNotEqual(stock_grid.COLORS[part], (0.0, 0.67, 0.85))   # distinct from the guide blue


class TestCommandRegistered(unittest.TestCase):
    def test_on_toolbar_and_menu_with_layers(self):
        import commands
        for lst in (commands.get_toolbar_commands(), commands.get_menu_commands()):
            self.assertIn("FreeShapeoko_StockGrid", lst)
            self.assertIn("FreeShapeoko_Layers", lst)
        self.assertTrue(os.path.exists(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                                    "Resources", "icons", "Grid.svg")))


if __name__ == "__main__":
    unittest.main()
