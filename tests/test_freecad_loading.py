"""
Test FreeCAD's exec() loading pattern

FreeCAD loads addon Init.py and InitGui.py files using exec() rather than import,
which means __file__ is not defined and relative imports don't work. This test
simulates that loading pattern to catch compatibility issues.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import os
import sys
import unittest
import tempfile
from unittest.mock import MagicMock, patch
from io import StringIO

# Add parent directory to path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))


class TestFreeCADLoading(unittest.TestCase):
    """Test that the addon loads correctly with FreeCAD's exec() pattern."""

    def setUp(self):
        """Set up test fixtures."""
        # Mock FreeCAD modules
        self.mock_app = MagicMock()
        self.mock_app.getUserAppDataDir.return_value = tempfile.gettempdir()
        self.mock_app.getUserConfigDir.return_value = tempfile.gettempdir()
        self.mock_app.Console = MagicMock()
        self.mock_app.Console.PrintLog = MagicMock()
        self.mock_app.Console.PrintMessage = MagicMock()
        self.mock_app.Console.PrintError = MagicMock()
        
        self.mock_gui = MagicMock()
        
        sys.modules["FreeCAD"] = self.mock_app
        sys.modules["FreeCADGui"] = self.mock_gui
        sys.modules["Path"] = MagicMock()
        sys.modules["PathScripts"] = MagicMock()
        sys.modules["PathScripts.PathJob"] = MagicMock()
        sys.modules["PathScripts.PathJobGui"] = MagicMock()
        sys.modules["PathScripts.PostUtils"] = MagicMock()
        sys.modules["PySide"] = MagicMock()
        sys.modules["PySide.QtGui"] = MagicMock()
        sys.modules["PySide.QtCore"] = MagicMock()

    def test_path_helper_works_without_file(self):
        """Test that freeshapeoko_path works when __file__ is not defined."""
        # Import the path helper
        import freeshapeoko_path
        
        # It should be able to get a mod path
        mod_path = freeshapeoko_path.mod_path()
        self.assertIsNotNone(mod_path)
        self.assertTrue(os.path.isabs(mod_path))

    def test_initgui_exec_loading(self):
        """Test that InitGui.py works when exec'd without __file__."""
        # Get the addon directory
        addon_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        
        # Add to sys.path like FreeCAD does
        if addon_dir not in sys.path:
            sys.path.insert(0, addon_dir)
        
        # Read InitGui.py
        initgui_path = os.path.join(addon_dir, "InitGui.py")
        with open(initgui_path, "r") as f:
            initgui_code = f.read()
        
        # Create an exec environment WITHOUT __file__
        exec_globals = {
            "__name__": "InitGui",
            "__builtins__": __builtins__,
            "FreeCAD": self.mock_app,
            "FreeCADGui": self.mock_gui,
        }
        
        # This simulates how FreeCAD loads the file
        try:
            exec(compile(initgui_code, "InitGui.py", "exec"), exec_globals)
            
            # Check that the workbench was added
            self.mock_gui.addWorkbench.assert_called_once()
            
            # Get the workbench instance
            workbench_class = self.mock_gui.addWorkbench.call_args[0][0].__class__
            self.assertEqual(workbench_class.__name__, "FreeShapeokoWorkbench")
            
            # Verify Icon was set (should not raise AttributeError)
            self.assertIsNotNone(workbench_class.Icon)
            
        except NameError as e:
            if "__file__" in str(e):
                self.fail(f"InitGui.py still uses __file__: {e}")
            raise
        except Exception as e:
            self.fail(f"InitGui.py failed to exec: {e}")

    def test_init_exec_loading(self):
        """Test that Init.py works when exec'd."""
        addon_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        
        if addon_dir not in sys.path:
            sys.path.insert(0, addon_dir)
        
        init_path = os.path.join(addon_dir, "Init.py")
        with open(init_path, "r") as f:
            init_code = f.read()
        
        exec_globals = {
            "__name__": "Init",
            "__builtins__": __builtins__,
            "FreeCAD": self.mock_app,
        }
        
        try:
            exec(compile(init_code, "Init.py", "exec"), exec_globals)
            # Init.py should run without errors
        except Exception as e:
            self.fail(f"Init.py failed to exec: {e}")

    def test_workbench_initialize(self):
        """Test that workbench Initialize() works without relative imports."""
        addon_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        
        if addon_dir not in sys.path:
            sys.path.insert(0, addon_dir)
        
        # Import after setting up sys.path
        import freeshapeoko_path
        from InitGui import FreeShapeokoWorkbench
        
        # Create workbench instance
        wb = FreeShapeokoWorkbench()
        
        # Mock the append methods
        wb.appendToolbar = MagicMock()
        wb.appendMenu = MagicMock()
        
        # Try to initialize
        try:
            wb.Initialize()
            
            # Should have called appendToolbar and appendMenu
            wb.appendToolbar.assert_called_once()
            wb.appendMenu.assert_called_once()
            
        except ImportError as e:
            if "relative import" in str(e) or "from ." in str(e):
                self.fail(f"Initialize() still uses relative imports: {e}")
            raise
        except Exception as e:
            self.fail(f"Initialize() failed: {e}")

    def test_commands_import_without_relative(self):
        """Test that commands can be imported without relative imports."""
        addon_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        
        if addon_dir not in sys.path:
            sys.path.insert(0, addon_dir)
        
        try:
            # These should work with absolute imports
            import commands.new_shapeoko_job
            import commands.stub_commands
            import commands.machine_settings
            from commands import get_toolbar_commands, get_menu_commands
            
            # Verify they loaded
            self.assertIsNotNone(get_toolbar_commands)
            self.assertIsNotNone(get_menu_commands)
            
            # Commands should be lists
            toolbar = get_toolbar_commands()
            menu = get_menu_commands()
            self.assertIsInstance(toolbar, list)
            self.assertIsInstance(menu, list)
            
        except ImportError as e:
            if "relative import" in str(e) or "from ." in str(e):
                self.fail(f"Commands still use relative imports: {e}")
            raise

    def test_resource_path_helper(self):
        """Test that resource_path helper works correctly."""
        import freeshapeoko_path
        
        # Test resource path generation
        icon_path = freeshapeoko_path.resource_path("Resources", "icons", "FreeShapeoko.svg")
        
        self.assertTrue(os.path.isabs(icon_path))
        self.assertTrue("Resources" in icon_path)
        self.assertTrue("FreeShapeoko.svg" in icon_path)
        
        # Verify the actual icon file exists
        self.assertTrue(os.path.exists(icon_path), f"Icon file not found: {icon_path}")


def run_tests():
    """Run all tests."""
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromModule(sys.modules[__name__])
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    return result.wasSuccessful()


if __name__ == "__main__":
    success = run_tests()
    sys.exit(0 if success else 1)
