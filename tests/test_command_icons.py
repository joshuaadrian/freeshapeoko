"""Every FreeShapeoko toolbar / menu command resolves its icon (Pixmap) to an existing SVG,
and the toolbar commands do not share one generic icon. Run under FreeCADCmd (no GUI needed):

  /Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd tests/test_command_icons.py
"""
import os
import sys
import unittest
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
GENERIC = "FreeShapeoko.svg"      # workbench icon / fallback: only the workbench itself may use it
# Menu-only checkable toggle with no icon by design (text + check mark in the FreeShapeoko menu)
TEXT_ONLY = {"FreeShapeoko_WizardsInTaskPanel", "FreeShapeoko_AutoCheckUpdates", "FreeShapeoko_About"}


def _collect():
    """Import the commands package while capturing every Gui.addCommand registration."""
    import FreeCADGui as Gui
    captured = {}
    orig = getattr(Gui, "addCommand", None)

    def capture(name, obj, *a, **k):
        captured[name] = obj
        if orig:
            try:
                return orig(name, obj, *a, **k)
            except Exception:
                pass
    Gui.addCommand = capture
    try:
        for m in [k for k in list(sys.modules) if k.split(".")[0] == "commands"]:
            del sys.modules[m]
        import commands
        return commands, captured
    finally:
        if orig:
            Gui.addCommand = orig


class CommandIcons(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.commands, cls.captured = _collect()

    def names(self, which):
        c = self.commands
        lists = {"toolbar": c.get_toolbar_commands(), "menu": c.get_menu_commands(),
                 "draw": c.get_draw_commands(), "edit": c.get_edit_commands()}
        return [n for n in lists[which] if n != "Separator" and n not in TEXT_ONLY]

    def pixmap(self, name):
        self.assertIn(name, self.captured, "{} is listed but never registered".format(name))
        return self.captured[name].GetResources().get("Pixmap")

    def test_every_listed_command_has_an_existing_icon(self):
        seen = set()
        for which in ("toolbar", "menu", "draw", "edit"):
            for n in self.names(which):
                if n in seen:
                    continue
                seen.add(n)
                p = self.pixmap(n)
                self.assertTrue(p, "{} has no Pixmap".format(n))
                self.assertTrue(os.path.isfile(p), "{}: icon file missing: {}".format(n, p))
                self.assertTrue(os.path.abspath(p).startswith(os.path.join(ROOT, "Resources", "icons")),
                                "{}: icon outside Resources/icons: {}".format(n, p))
                ET.parse(p)       # well-formed SVG
        self.assertGreater(len(seen), 30)

    def test_toolbar_commands_have_their_own_icon(self):
        by_icon = {}
        for n in self.names("toolbar"):
            by_icon.setdefault(os.path.basename(self.pixmap(n)), []).append(n)
        shared = {i: c for i, c in by_icon.items() if len(c) > 1}
        self.assertFalse(shared, "toolbar commands sharing an icon: {}".format(shared))
        self.assertNotIn(GENERIC, by_icon, "toolbar commands on the generic icon: {}".format(by_icon.get(GENERIC)))

    def test_mapped_icons(self):
        want = {"FreeShapeoko_ImportArtwork": "ImportArtwork.svg", "FreeShapeoko_Contour": "Contour.svg",
                "FreeShapeoko_Adaptive": "Adaptive.svg", "FreeShapeoko_Drilling": "Drilling.svg",
                "FreeShapeoko_FlatVCarve": "FlatVCarve.svg", "FreeShapeoko_AddText": "AddText.svg",
                "FreeShapeoko_Relief": "Relief.svg", "FreeShapeoko_PostGcode": "PostGcode.svg",
                "FreeShapeoko_PostSettings": "PostSettings.svg", "FreeShapeoko_TiledPost": "TiledPost.svg",
                "FreeShapeoko_ToggleToolbars": "ToggleToolbars.svg",
                "FreeShapeoko_CheckUpdates": "CheckUpdates.svg", "FreeShapeoko_ImportC2D": "ImportC2D.svg"}
        for n, f in want.items():
            self.assertEqual(os.path.basename(self.pixmap(n)), f, n)

    def test_draw_edit_and_toolbar_icons_are_all_distinct(self):
        cmds = []
        for w in ("toolbar", "draw", "edit"):
            cmds += [n for n in self.names(w) if n not in cmds]
        by_icon = {}
        for n in cmds:
            by_icon.setdefault(os.path.basename(self.pixmap(n)), []).append(n)
        self.assertEqual({i: c for i, c in by_icon.items() if len(c) > 1}, {})
        for n in self.names("draw") + self.names("edit"):
            self.assertNotEqual(os.path.basename(self.pixmap(n)), GENERIC, n)

    def test_draw_and_edit_commands_report(self):
        """Draw/Edit toolbar commands: each must resolve to an existing file; list generic-icon users."""
        generic = [n for w in ("draw", "edit") for n in self.names(w)
                   if os.path.basename(self.pixmap(n)) == GENERIC]
        print("Draw/Edit commands on the generic icon:", generic or "none")


if __name__ == "__main__":
    unittest.main(verbosity=2)
