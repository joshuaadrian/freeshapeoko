"""No command name is registered twice (a stub that shares a name with a real command shadows it).

FreeCAD keeps the first Gui.addCommand for a name. commands/stub_commands.py is imported before the real
modules, so a stub registering "FreeShapeoko_VCarveWizard" made the V-Carve toolbar button and menu entry
open a "Coming Soon" message. This test reads the sources, so it needs no FreeCAD.
"""
import collections
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CALL = re.compile(r"""^\s*Gui\.addCommand\(\s*["']([A-Za-z0-9_]+)["']""", re.M)


def registrations():
    found = collections.defaultdict(list)
    for base, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in ("tests", ".git", "__pycache__") and not d.startswith("MagicMock")]
        for name in files:
            if name.endswith(".py"):
                path = os.path.join(base, name)
                with open(path, encoding="utf-8") as fh:
                    for cmd in CALL.findall(fh.read()):
                        found[cmd].append(os.path.relpath(path, ROOT))
    return found


class TestCommandNames(unittest.TestCase):
    def test_every_name_registered_once(self):
        dupes = {k: v for k, v in registrations().items() if len(v) > 1}
        self.assertEqual(dupes, {}, "command registered in more than one place")

    def test_stub_names_are_not_real_commands(self):
        found = registrations()
        stubs = [k for k, v in found.items() if "commands/stub_commands.py" in v]
        for name in stubs:
            self.assertEqual(found[name], ["commands/stub_commands.py"], name)

    def test_no_leftover_stub_registrations(self):
        """Every stub was replaced by a real command; a registered "Coming Soon" stub is a leftover (the old
        FreeShapeoko_PocketWizard sat in no menu, but still showed up in Tools > Customize)."""
        found = registrations()
        self.assertNotIn("FreeShapeoko_PocketWizard", found)
        self.assertEqual(found["FreeShapeoko_Pocket"], ["commands/pocket_wizard.py"])
        self.assertEqual([k for k, v in found.items() if "commands/stub_commands.py" in v], [])

    def test_scan_sees_commands(self):
        found = registrations()
        self.assertIn("FreeShapeoko_VCarveWizard", found)
        self.assertEqual(found["FreeShapeoko_VCarveWizard"], ["commands/vcarve_wizard.py"])
        self.assertGreater(len(found), 30)
        self.assertEqual(found["FreeShapeoko_NewJob"], ["commands/new_project.py"])
        self.assertEqual(found["FreeShapeoko_NewProject"], ["commands/new_project.py"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
