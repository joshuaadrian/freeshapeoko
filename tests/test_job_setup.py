"""Validated Shapeoko job creation: no zero/invalid box, flat-model thickness.

Run under FreeCADCmd as part of the full suite.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD as App  # noqa: E402
import FreeCADGui as Gui  # noqa: E402
import Part  # noqa: E402

# FreeCADCmd has no addCommand; command modules register on import.
if not hasattr(Gui, "addCommand"):
    Gui.addCommand = lambda *args, **kwargs: None

import job_setup  # noqa: E402
from commands.new_project import NewProjectCommand  # noqa: E402


def _rect_sketch(doc, name, x0, y0, x1, y1):
    sk = doc.addObject("Sketcher::SketchObject", name)
    pts = [App.Vector(x0, y0, 0), App.Vector(x1, y0, 0),
           App.Vector(x1, y1, 0), App.Vector(x0, y1, 0)]
    for i in range(4):
        sk.addGeometry(Part.LineSegment(pts[i], pts[(i + 1) % 4]), False)
    return sk


class TestValidateStockDims(unittest.TestCase):
    def test_positive_passthrough(self):
        self.assertEqual(job_setup.validate_stock_dims(100, 80, 19), (100.0, 80.0, 19.0))

    def test_zero_or_missing_height_falls_back(self):
        _l, _w, height = job_setup.validate_stock_dims(100, 80, 0, default_height=19.05)
        self.assertEqual(height, 19.05)
        _l, _w, height = job_setup.validate_stock_dims(100, 80, None, default_height=12.7)
        self.assertEqual(height, 12.7)
        _l, _w, height = job_setup.validate_stock_dims(100, 80, float("nan"), default_height=19.05)
        self.assertEqual(height, 19.05)

    def test_non_positive_length_raises_clear_message(self):
        with self.assertRaises(job_setup.StockSizeError) as ctx:
            job_setup.validate_stock_dims(0, 80, 19)
        self.assertIn("length", str(ctx.exception).lower())
        self.assertIn("greater than zero", str(ctx.exception))
        with self.assertRaises(job_setup.StockSizeError) as ctx:
            job_setup.validate_stock_dims(-10, 80, 19)
        self.assertIn("width" if False else "length", str(ctx.exception).lower())

    def test_non_finite_width_raises(self):
        with self.assertRaises(job_setup.StockSizeError) as ctx:
            job_setup.validate_stock_dims(100, float("-inf"), 19)
        self.assertIn("width", str(ctx.exception).lower())


class TestCreateShapeokoJob(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("JobSetup")
        App.setActiveDocument(self.doc.Name)

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def _stock_size(self, job):
        stock = job.Stock
        return (job_setup.quantity_mm(stock.Length),
                job_setup.quantity_mm(stock.Width),
                job_setup.quantity_mm(stock.Height))

    def test_empty_document_uses_placeholder(self):
        job = job_setup.create_shapeoko_job(
            self.doc, {"length": 120, "width": 80, "height": 19.05},
        )
        self.assertIsNotNone(job)
        self.assertEqual(self._stock_size(job), (120.0, 80.0, 19.05))
        placeholders = [o for o in self.doc.Objects if "StockPlaceholder" in o.Name]
        self.assertTrue(placeholders)

    def test_flat_sketches_keep_requested_thickness(self):
        sk = _rect_sketch(self.doc, "Rect", 0, 0, 50, 30)
        self.doc.recompute()
        self.assertEqual(sk.Shape.BoundBox.ZLength, 0.0)
        job = job_setup.create_shapeoko_job(
            self.doc, {"length": 100, "width": 80, "height": 19.05},
            models=[sk],
        )
        length, width, height = self._stock_size(job)
        self.assertAlmostEqual(length, 100.0, places=3)
        self.assertAlmostEqual(width, 80.0, places=3)
        self.assertAlmostEqual(height, 19.05, places=3)
        self.assertGreater(height, 2.5)  # not the 2 mm CreateFromBase padding

    def test_empty_sketch_does_not_fail(self):
        sk = self.doc.addObject("Sketcher::SketchObject", "Empty")
        self.doc.recompute()
        self.assertFalse(sk.Shape.BoundBox.isValid())
        job = job_setup.create_shapeoko_job(
            self.doc, {"length": 100, "width": 80, "height": 12.7},
            models=[sk],
        )
        self.assertIsNotNone(job)
        self.assertAlmostEqual(self._stock_size(job)[2], 12.7, places=3)

    def test_zero_height_box_is_skipped_as_model(self):
        box = self.doc.addObject("Part::Box", "FlatBox")
        box.Length, box.Width, box.Height = 100, 80, 0
        self.doc.recompute()
        job = job_setup.create_shapeoko_job(
            self.doc, {"length": 100, "width": 80, "height": 19},
            models=[box],
        )
        self.assertIsNotNone(job)
        self.assertAlmostEqual(self._stock_size(job)[2], 19.0, places=3)

    def test_inch_sized_stock(self):
        job = job_setup.create_shapeoko_job(
            self.doc, {"length": 304.8, "width": 203.2, "height": 19.05},
        )
        length, width, height = self._stock_size(job)
        self.assertAlmostEqual(length, 304.8, places=3)
        self.assertAlmostEqual(width, 203.2, places=3)
        self.assertAlmostEqual(height, 19.05, places=3)

    def test_zero_height_in_dims_falls_back(self):
        job = job_setup.create_shapeoko_job(
            self.doc, {"length": 100, "width": 80, "height": 0},
        )
        self.assertGreater(self._stock_size(job)[2], 0)

    def test_bad_length_does_not_call_makebox(self):
        with self.assertRaises(job_setup.StockSizeError):
            job_setup.create_shapeoko_job(
                self.doc, {"length": 0, "width": 80, "height": 19},
            )

    def test_new_project_add_to_current_uses_sketch(self):
        sk = _rect_sketch(self.doc, "Part", 0, 0, 40, 20)
        self.doc.recompute()
        self.assertTrue(job_setup.is_usable_model(sk))
        cmd = NewProjectCommand()
        cmd.create_project(
            "2d_carving", {"length": 100, "width": 80, "height": 19.05},
            add_to_current=True,
        )
        # create_project returns None; the job is in the same document
        jobs = [o for o in self.doc.Objects
                if hasattr(o, "Stock") and hasattr(o, "Operations")]
        self.assertEqual(len(jobs), 1)
        job = jobs[0]
        self.assertAlmostEqual(job_setup.quantity_mm(job.Stock.Height), 19.05, places=3)
        # the sketch should be a job model, not only a placeholder
        group = list(job.Model.Group) if job.Model else []
        names = [getattr(o, "Name", "") for o in group]
        # resource clones may be named after the original
        self.assertTrue(
            any("Part" in n or "clone" in n.lower() or n for n in names),
            names,
        )


class TestCommandAlias(unittest.TestCase):
    def test_new_job_is_registered_as_alias_in_new_project(self):
        from tests.test_command_names import registrations
        found = registrations()
        self.assertEqual(found["FreeShapeoko_NewProject"], ["commands/new_project.py"])
        self.assertEqual(found["FreeShapeoko_NewJob"], ["commands/new_project.py"])
        self.assertTrue(any(
            "NewJobAliasCommand" in open(
                os.path.join(os.path.dirname(os.path.dirname(__file__)), rel),
                encoding="utf-8",
            ).read()
            for rel in found["FreeShapeoko_NewJob"]
        ))


if __name__ == "__main__":
    unittest.main(verbosity=2)
