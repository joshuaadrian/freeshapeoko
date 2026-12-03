"""Design layers (show / hide / lock / colour) and guide lines (snapping). Run under FreeCADCmd."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD as App  # noqa: E402
import Part  # noqa: E402


class _Doc(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("LayersT")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def sq(self, name, x0, y0, s=10):
        o = self.doc.addObject("Part::Feature", name)
        pts = [App.Vector(x0 + x, y0 + y, 0) for x, y in ((0, 0), (s, 0), (s, s), (0, s), (0, 0))]
        o.Shape = Part.Face(Part.makePolygon(pts))
        self.doc.recompute()
        return o


class TestLayers(_Doc):
    def test_create_move_show_lock_delete(self):
        import layers
        import select_move
        a, b, c = self.sq("A", 0, 0), self.sq("B", 20, 0), self.sq("C", 40, 0)
        self.assertEqual(layers.layers(self.doc), [])
        cut = layers.create_layer(self.doc, "Cut")
        eng = layers.create_layer(self.doc, "Engrave", color=(1.0, 0.0, 0.0))
        self.assertEqual([l.Label for l in layers.layers(self.doc)], ["Cut", "Engrave"])
        self.assertNotEqual(tuple(cut.LayerColor)[:3], tuple(eng.LayerColor)[:3])     # palette colours
        layers.move_to_layer([a, b], cut)
        layers.move_to_layer([c], eng)
        self.assertIs(layers.layer_of(a), cut)
        self.assertEqual(sorted(o.Name for o in layers.unlayered(self.doc)), [])
        # move b to the other layer: it leaves the first
        layers.move_to_layer([b], eng)
        self.assertEqual([o.Name for o in cut.Group], ["A"])
        self.assertEqual(sorted(o.Name for o in eng.Group), ["B", "C"])
        # hide: shapes hidden and not design objects any more
        layers.set_visible(eng, False)
        self.assertFalse(b.Visibility)
        self.assertEqual([o.Name for o in select_move.design_objects(self.doc)], ["A"])
        layers.set_visible(eng, True)
        self.assertTrue(c.Visibility)
        # lock: visible but not pickable by the Select tool
        layers.set_locked(cut, True)
        self.assertTrue(layers.is_locked(a) and a.Visibility)
        self.assertFalse(layers.is_hidden(a))
        self.assertEqual(sorted(o.Name for o in select_move.design_objects(self.doc)), ["B", "C"])
        self.assertTrue(select_move.is_design_object(a, include_locked=True))
        self.assertEqual(layers.summary(self.doc), [("Cut", 1, True, True), ("Engrave", 2, True, False)])
        # take off layers, delete a layer: shapes stay, shown and unlocked
        layers.move_to_layer([c], None)
        self.assertIsNone(layers.layer_of(c))
        self.assertEqual([o.Name for o in layers.unlayered(self.doc)], ["C"])
        layers.set_visible(cut, False)
        objs = layers.delete_layer(cut)
        self.assertEqual([o.Name for o in objs], ["A"])
        self.assertTrue(a.Visibility and not layers.is_locked(a))
        self.assertEqual([l.Label for l in layers.layers(self.doc)], ["Engrave"])

    def test_layer_of_non_objects(self):
        import layers
        self.assertIsNone(layers.layer_of(object()))
        self.assertFalse(layers.is_layer(None))


class TestGuides(_Doc):
    def test_add_snap_move_clear(self):
        import guides
        import select_move
        self.sq("A", 0, 0)
        gx = guides.add_guide(self.doc, "x", 50.0)
        gy = guides.add_guide(self.doc, "y", 25.0)
        self.assertEqual(guides.guides(self.doc), [("x", 50.0), ("y", 25.0)])
        self.assertAlmostEqual(gx.Shape.BoundBox.XMin, 50.0, 6)
        self.assertGreater(gx.Shape.BoundBox.YLength, 100)
        self.assertEqual(gx.Label, "Guide X = 50")
        self.assertEqual([o.Name for o in select_move.design_objects(self.doc)], ["A"])     # not a shape
        self.assertEqual(guides.snap_point(self.doc, 49.2, 10.0, 1.0), (50.0, 10.0, ["x"]))
        self.assertEqual(guides.snap_point(self.doc, 49.2, 25.6, 1.0), (50.0, 25.0, ["x", "y"]))
        self.assertEqual(guides.snap_point(self.doc, 45.0, 10.0, 1.0), (45.0, 10.0, []))
        guides.move_guide(gy, 30.0)
        self.assertEqual(guides.guides(self.doc)[1], ("y", 30.0))
        with self.assertRaises(ValueError):
            guides.add_guide(self.doc, "z", 1.0)
        self.assertEqual(len([o for o in self.doc.Objects if o.Label == guides.GROUP_NAME]), 1)
        guides.add_guide(self.doc, "x", 0.0)
        self.assertEqual(len([o for o in self.doc.Objects if o.Label == guides.GROUP_NAME]), 1)   # one group
        guides.clear_guides(self.doc)
        self.assertEqual(guides.guides(self.doc), [])
        self.assertIsNotNone(self.doc.getObject("A"))

    def test_snapper_guides(self):
        import snapping
        a = self.sq("A", 0, 0, 10)
        sn = snapping.Snapper([a], [], None, grid=False, objects=False, guides=[("x", 30.0), ("y", 52.0)])
        # dragging right by 19.6: the right edge (10 + 19.6) lands on X = 30
        dx, dy, kind, at = sn.snap(19.6, 0.0, 1.0)
        self.assertAlmostEqual(dx, 20.0, 9)
        self.assertEqual((dy, kind), (0.0, "guide"))
        # the centre (5, 5) moved by 25.3 / 46.6 lands on X = 30 and Y = 52 at the same time
        dx, dy, kind, at = sn.snap(25.3, 46.6, 0.5)
        self.assertAlmostEqual(dx, 25.0, 9)
        self.assertAlmostEqual(dy, 47.0, 9)
        self.assertEqual(at, (30.0, 52.0))
        self.assertEqual(sn.snap(12.0, 0.0, 0.5)[2], None)
        # object snap still wins over guides
        b = self.sq("B", 40, 0, 10)
        sn = snapping.Snapper([a], [b], None, grid=False, objects=True, guides=[("x", 30.0)])
        self.assertNotEqual(sn.snap(29.8, 0.0, 0.5)[2], "guide")


if __name__ == "__main__":
    unittest.main()
