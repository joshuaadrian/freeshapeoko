# -*- coding: utf-8 -*-
"""Bitmap image trace: pixel outlines -> simplified loops -> faces."""
import os
import shutil
import sys
import tempfile
import unittest

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import trace_image as ti  # noqa: E402


def ring(n=60):
    m = np.zeros((n, n), dtype=bool)
    m[10:50, 10:50] = True          # 40 x 40 square
    m[20:40, 20:40] = False         # 20 x 20 hole
    m[27:33, 27:33] = True          # 6 x 6 island in the hole
    m[2, 2] = True                  # speck
    return m


class TestTrace(unittest.TestCase):
    def test_loops_orientation_and_area(self):
        loops, scale = ti.trace(ring(), width_mm=60.0, despeckle_px=4)
        self.assertAlmostEqual(scale, 1.0)
        areas = sorted(round(ti.signed_area(l), 3) for l in loops)
        self.assertEqual(areas, [-400.0, 36.0, 1600.0])            # hole CW, island + outer CCW
        sq = [l for l in loops if ti.signed_area(l) > 1000][0]
        self.assertEqual(len(sq), 4)                               # straight sides simplified to corners
        self.assertEqual(sorted(sq), [(10.0, 10.0), (10.0, 50.0), (50.0, 10.0), (50.0, 50.0)])

    def test_circle_simplified(self):
        n = 200
        yy, xx = np.mgrid[0:n, 0:n]
        m = (xx - 100) ** 2 + (yy - 100) ** 2 < 80 ** 2
        loops, _ = ti.trace(m, width_mm=200.0, tolerance_px=0.8)
        self.assertEqual(len(loops), 1)
        self.assertLess(len(loops[0]), 200)                       # far fewer points than the 640 pixel steps
        self.assertAlmostEqual(ti.signed_area(loops[0]), 3.14159 * 80 ** 2, delta=3.14159 * 80 ** 2 * 0.01)

    def test_diagonal_pixels_stay_separate(self):
        m = np.zeros((10, 10), dtype=bool)
        m[2:5, 2:5] = True
        m[5:8, 5:8] = True             # touching at one corner only
        loops, _ = ti.trace(m, width_mm=10.0, despeckle_px=0)
        self.assertEqual(sorted(round(ti.signed_area(l)) for l in loops), [9, 9])

    def test_threshold_invert(self):
        g = np.array([[0.1, 0.9], [0.4, 0.6]])
        self.assertEqual(ti.mask_from_gray(g, 0.5).tolist(), [[True, False], [True, False]])
        self.assertEqual(ti.mask_from_gray(g, 0.5, invert=True).tolist(), [[False, True], [False, True]])

    def test_image_file_to_faces(self):
        try:
            import FreeCAD as App
            from PySide import QtGui
        except ImportError:
            self.skipTest("needs FreeCAD")
        d = tempfile.mkdtemp()
        try:
            img = QtGui.QImage(120, 60, QtGui.QImage.Format.Format_RGB32)
            img.fill(QtGui.QColor(255, 255, 255))
            p = QtGui.QPainter(img)
            p.fillRect(10, 10, 40, 40, QtGui.QColor(0, 0, 0))
            p.fillRect(20, 20, 20, 20, QtGui.QColor(255, 255, 255))
            p.fillRect(70, 10, 30, 30, QtGui.QColor(30, 30, 30))
            p.end()
            path = os.path.join(d, "art.png")
            self.assertTrue(img.save(path))
            gray = ti.load_gray(path)
            self.assertEqual(gray.shape, (60, 120))
            doc = App.newDocument("Tr")
            try:
                feat, n = ti.make_trace_feature(doc, path, width_mm=240.0)
                self.assertEqual(n, 3)
                faces = feat.Shape.Faces
                self.assertEqual(len(faces), 2)
                self.assertAlmostEqual(sum(f.Area for f in faces), (1600 - 400 + 900) * 4.0, delta=1.0)
                bb = feat.Shape.BoundBox
                self.assertAlmostEqual(bb.XMin, 20.0, places=3)
                self.assertAlmostEqual(bb.YMax, (60 - 10) * 2.0, places=3)   # image rows flipped: y up
                with self.assertRaises(RuntimeError):
                    ti.make_trace_feature(doc, path, threshold=0.0)
            finally:
                App.closeDocument(doc.Name)
        finally:
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
