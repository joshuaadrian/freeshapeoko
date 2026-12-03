"""Vector editing extras: round / chamfer corners, edit nodes (shape -> sketch), weld. Run under FreeCADCmd."""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD as App  # noqa: E402
import Part  # noqa: E402

import vector_edit as ve  # noqa: E402

V = App.Vector


def poly(*pts):
    return Part.Face(Part.makePolygon([V(x, y, 0) for x, y in pts] + [V(*pts[0], 0)]))


SQ = [(0, 0), (40, 0), (40, 30), (0, 30)]
ELL = [(0, 0), (40, 0), (40, 10), (10, 10), (10, 30), (0, 30)]


class TestCorners(unittest.TestCase):
    def test_fillet_and_chamfer_areas(self):
        r, done, skipped = ve.corner_shape(poly(*SQ), 5.0, "round")
        self.assertEqual((done, skipped), (4, 0))
        self.assertAlmostEqual(r.Area, 1200 - (4 - math.pi) * 25, places=4)
        self.assertEqual(sum(1 for e in r.Edges if type(e.Curve).__name__ == "Circle"), 4)
        c, done, _ = ve.corner_shape(poly(*SQ), 5.0, "chamfer")
        self.assertAlmostEqual(c.Area, 1200 - 4 * 12.5, places=4)

    def test_convex_and_concave_corners(self):
        base = poly(*ELL).Area
        conv, d1, _ = ve.corner_shape(poly(*ELL), 2.0, "round", "convex")
        conc, d2, _ = ve.corner_shape(poly(*ELL), 2.0, "round", "concave")
        self.assertEqual((d1, d2), (5, 1))
        self.assertLess(conv.Area, base)           # rounding outside corners removes material
        self.assertGreater(conc.Area, base)        # rounding the inside corner adds it
        self.assertAlmostEqual(conc.Area - base, (4 - math.pi) * 4 / 4, places=4)

    def test_hole_corners_count_as_concave(self):
        f = poly(*SQ).cut(poly((10, 10), (20, 10), (20, 20), (10, 20)))
        _r, done, _ = ve.corner_shape(f, 2.0, "round", "concave")
        self.assertEqual(done, 4)                  # the hole's corners are inside corners of the part
        r, done, _ = ve.corner_shape(f, 2.0, "round", "convex")
        self.assertEqual((done, len(r.Wires)), (4, 2))

    def test_too_big_corners_are_skipped_and_curves_kept(self):
        _r, done, skipped = ve.corner_shape(poly(*SQ), 30.0, "round")
        self.assertGreater(skipped, 0)
        self.assertLess(done, 4)
        d = Part.Face(Part.Wire([Part.makeLine(V(0, 0, 0), V(20, 0, 0)),
                                 Part.Arc(V(20, 0, 0), V(30, 10, 0), V(20, 20, 0)).toShape(),
                                 Part.makeLine(V(20, 20, 0), V(0, 20, 0)), Part.makeLine(V(0, 20, 0), V(0, 0, 0))]))
        r, done, _ = ve.corner_shape(d, 2.0, "round")
        self.assertEqual(done, 2)                  # only the two line-line corners
        self.assertTrue(r.isValid())

    def test_open_path_and_bad_input(self):
        w = Part.makePolygon([V(0, 0, 0), V(20, 0, 0), V(20, 20, 0)])
        r, done, _ = ve.corner_shape(w, 3.0, "round")
        self.assertEqual(done, 1)
        self.assertFalse(r.isClosed())
        self.assertAlmostEqual(r.Length, 40 - 6 + math.pi * 3 / 2, places=4)
        with self.assertRaises(ValueError):
            ve.corner_shape(w, 0.0)
        with self.assertRaises(ValueError):
            ve.corner_shape(w, 1.0, "wavy")


class TestSketchAndWeld(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("VEDoc")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def test_to_sketch_keeps_shape_and_closes(self):
        shape, _d, _s = ve.corner_shape(poly(*SQ), 5.0, "round")
        sk = ve.to_sketch(self.doc, shape)
        self.assertEqual(len(sk.Geometry), 8)
        self.assertEqual(len(sk.Shape.Wires), 1)
        self.assertTrue(sk.Shape.Wires[0].isClosed())
        self.assertAlmostEqual(Part.Face(sk.Shape.Wires[0]).Area, shape.Area, places=3)
        self.assertGreaterEqual(len(sk.Constraints), 8)              # end points glued together

    def test_to_sketch_circle_spline_and_rejects_3d(self):
        c = Part.Wire([Part.makeCircle(5, V(50, 0, 0))])
        e = Part.Ellipse(V(0, 0, 0), 10, 5).toShape()
        sk = ve.to_sketch(self.doc, Part.makeCompound([c, e]))
        kinds = sorted(type(g).__name__ for g in sk.Geometry)
        self.assertIn("Circle", kinds)
        self.assertEqual(len(sk.Shape.Wires), 2)
        with self.assertRaises(ValueError):
            ve.to_sketch(self.doc, Part.makeLine(V(0, 0, 0), V(0, 0, 5)))

    def test_edit_nodes_and_weld_objects(self):
        a = self.doc.addObject("Part::Feature", "A")
        a.Shape = Part.Face(Part.Wire([Part.makeCircle(8, V(0, 0, 0))]))
        b = self.doc.addObject("Part::Feature", "B")
        b.Shape = Part.Face(Part.Wire([Part.makeCircle(8, V(10, 0, 0))]))
        c = self.doc.addObject("Part::Feature", "C")
        c.Shape = poly((40, 0), (50, 0), (50, 10), (40, 10))
        self.doc.recompute()
        w = ve.weld_objects(self.doc, [a, b, c])
        self.assertEqual(len(w.Shape.Faces), 2)                     # A+B merged, C separate
        self.assertLess(w.Shape.Area, a.Shape.Area + b.Shape.Area + c.Shape.Area - 1)
        sk = ve.edit_nodes(self.doc, w)
        self.assertEqual(sk.TypeId, "Sketcher::SketchObject")
        self.assertEqual(len(sk.Shape.Wires), 2)
        self.assertIs(ve.edit_nodes(self.doc, sk), sk)              # a sketch is edited as it is
        with self.assertRaises(ValueError):
            ve.weld([a])
        import cam_ops
        self.assertEqual(len(cam_ops.faces_from_objects([sk])), 2)  # the wizards still see closed shapes


if __name__ == "__main__":
    unittest.main()
