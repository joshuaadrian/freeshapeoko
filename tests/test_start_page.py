"""Start page offers New Shapeoko Project and Open File, not per-type new-project cards."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# freecadcmd has no display; an offscreen platform is enough to build the widget.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide import QtGui  # FreeCAD 1.1
except ImportError:
    try:
        from PySide2 import QtGui
    except ImportError:
        from PySide6 import QtWidgets as QtGui

import start_page  # noqa: E402


def _label_texts(widget):
    texts = []
    for label in widget.findChildren(QtGui.QLabel):
        texts.append(label.text())
    return texts


def _plain(html_or_text):
    # Strip simple HTML so assertions can use the visible title
    import re
    return re.sub(r"<[^>]+>", "", html_or_text)


class TestStartPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app = QtGui.QApplication.instance()
        if app is None:
            cls._app = QtGui.QApplication([])
        else:
            cls._app = app

    def setUp(self):
        self.widget = start_page.StartPageWidget()

    def tearDown(self):
        self.widget.close()
        self.widget.deleteLater()

    def test_two_primary_actions(self):
        new_btn = self.widget.findChild(QtGui.QPushButton, "FreeShapeokoStartNewProject")
        open_btn = self.widget.findChild(QtGui.QPushButton, "FreeShapeokoStartOpenFile")
        self.assertIsNotNone(new_btn)
        self.assertIsNotNone(open_btn)

        plain = " ".join(_plain(t) for t in _label_texts(self.widget))
        self.assertIn("New Shapeoko Project", plain)
        self.assertIn("Open File", plain)
        self.assertIn("Recent Files", plain)
        for removed in (
            "2D Carving Project",
            "3D Carving Project",
            "V-Carve / Sign Project",
            "Start a New Project",
        ):
            self.assertNotIn(removed, plain)

    def test_no_removed_project_type_cards(self):
        names = [b.objectName() for b in self.widget.findChildren(QtGui.QPushButton)]
        self.assertIn("FreeShapeokoStartNewProject", names)
        self.assertIn("FreeShapeokoStartOpenFile", names)
        self.assertEqual(
            names.count("FreeShapeokoStartNewProject")
            + names.count("FreeShapeokoStartOpenFile"),
            2,
        )


if __name__ == "__main__":
    unittest.main()
