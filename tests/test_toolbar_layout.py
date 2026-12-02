"""Draw/Edit toolbars must land on their own row so the icons are not overflowed.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import os
import sys
import unittest
from unittest.mock import MagicMock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

# toolbar_visibility imports FreeCAD / preferences on load
sys.modules.setdefault("FreeCAD", MagicMock())
sys.modules.setdefault("FreeCADGui", MagicMock())
sys.modules.setdefault("PySide", MagicMock())
sys.modules.setdefault("PySide.QtGui", MagicMock())
sys.modules.setdefault("PySide.QtCore", MagicMock())

import importlib.util
_spec = importlib.util.spec_from_file_location(
    "fs_toolbar_visibility",
    os.path.join(ROOT, "commands", "toolbar_visibility.py"),
)
_mod = importlib.util.module_from_spec(_spec)
# Avoid running Gui.addCommand at import time against the real (mocked) Gui
sys.modules["fs_toolbar_visibility"] = _mod
_spec.loader.exec_module(_mod)
DRAW_TOOLBAR = _mod.DRAW_TOOLBAR
EDIT_TOOLBAR = _mod.EDIT_TOOLBAR
TOOLS_TOOLBAR = _mod.TOOLS_TOOLBAR
plan_top_toolbar_layout = _mod.plan_top_toolbar_layout


class PlanTopToolbarLayout(unittest.TestCase):
    def test_packed_with_tools_after_standard_gets_two_breaks(self):
        # Saved layout from the first look at this machine: all FS toolbars
        # after Help, no Break — Draw/Edit overflow off the right of Tools.
        src = [
            "File", "Edit", "Workbench", "View", "Structure", "Help",
            TOOLS_TOOLBAR, DRAW_TOOLBAR, EDIT_TOOLBAR,
        ]
        self.assertEqual(plan_top_toolbar_layout(src), [
            "File", "Edit", "Workbench", "View", "Structure", "Help",
            "Break", DRAW_TOOLBAR, EDIT_TOOLBAR,
            "Break", TOOLS_TOOLBAR,
        ])

    def test_draw_edit_sharing_the_standard_row_get_their_own_row(self):
        # Later saved layout: Draw+Edit on the File/View row, Tools already
        # on a second row. The first row is still too crowded at 1800 px.
        src = [
            "File", "Edit", "Workbench", "View", "Structure", "Help",
            DRAW_TOOLBAR, EDIT_TOOLBAR, "Break", TOOLS_TOOLBAR,
        ]
        self.assertEqual(plan_top_toolbar_layout(src), [
            "File", "Edit", "Workbench", "View", "Structure", "Help",
            "Break", DRAW_TOOLBAR, EDIT_TOOLBAR,
            "Break", TOOLS_TOOLBAR,
        ])

    def test_already_arranged_is_stable(self):
        wanted = [
            "File", "Edit", "Workbench", "View", "Structure", "Help",
            "Break", DRAW_TOOLBAR, EDIT_TOOLBAR,
            "Break", TOOLS_TOOLBAR,
        ]
        self.assertEqual(plan_top_toolbar_layout(wanted), wanted)

    def test_ignores_empty_tokens_and_missing_toolbars(self):
        self.assertEqual(plan_top_toolbar_layout(["File", "Break", "", None]), ["File"])
        self.assertEqual(
            plan_top_toolbar_layout([DRAW_TOOLBAR, EDIT_TOOLBAR]),
            [DRAW_TOOLBAR, EDIT_TOOLBAR],
        )

    def test_preserves_other_top_toolbars_in_front(self):
        src = ["File", "Macro", TOOLS_TOOLBAR]
        self.assertEqual(plan_top_toolbar_layout(src), ["File", "Macro", "Break", TOOLS_TOOLBAR])


if __name__ == "__main__":
    unittest.main()
