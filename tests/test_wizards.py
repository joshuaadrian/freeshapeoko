"""
Unit tests for wizard commands (Import, Contour, Pocket, Post G-code)

Tests the new 2D workflow wizard commands without requiring FreeCAD GUI.
"""

# SPDX-License-Identifier: LGPL-2.1-or-later

import sys
import os
import unittest
import json

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class TestImportArtwork(unittest.TestCase):
    """Test Import SVG/DXF wizard functionality."""

    def test_import_command_file_exists(self):
        """Test that the import artwork command file exists."""
        import_path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "commands", "import_artwork.py"
        )
        self.assertTrue(os.path.exists(import_path), "import_artwork.py not found")

    def test_import_has_required_classes(self):
        """Test that import artwork file has required class definitions."""
        import_path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "commands", "import_artwork.py"
        )
        
        with open(import_path, 'r') as f:
            source = f.read()
        
        self.assertIn("class ImportArtworkCommand", source)
        self.assertIn("class ImportArtworkDialog", source)


class TestContourWizard(unittest.TestCase):
    """Test Contour (Profile) wizard functionality."""

    def test_contour_command_file_exists(self):
        """Test that the contour wizard command file exists."""
        contour_path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "commands", "contour_wizard.py"
        )
        self.assertTrue(os.path.exists(contour_path), "contour_wizard.py not found")

    def test_contour_has_required_classes(self):
        """Test that contour wizard file has required class definitions."""
        contour_path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "commands", "contour_wizard.py"
        )
        
        with open(contour_path, 'r') as f:
            source = f.read()
        
        self.assertIn("class ContourWizardCommand", source)
        self.assertIn("class ContourWizardDialog", source)

    def test_tool_library_loads(self):
        """Test that the Carbide 3D tool library can be loaded."""
        tools_path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "Resources", "tools", "carbide3d_tools.json"
        )
        
        self.assertTrue(os.path.exists(tools_path), "Tool library JSON not found")
        
        with open(tools_path, "r") as f:
            data = json.load(f)
        
        self.assertIn("tools", data)
        self.assertGreater(len(data["tools"]), 0)
        
        # Check that we have end mills suitable for profiling
        end_mills = [t for t in data["tools"] if t["type"] in ["EndMill", "BallEnd"]]
        self.assertGreater(len(end_mills), 0, "No end mills found in tool library")

    def test_tool_data_structure(self):
        """Test that tool data has required fields."""
        tools_path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "Resources", "tools", "carbide3d_tools.json"
        )
        
        with open(tools_path, "r") as f:
            data = json.load(f)
        
        for tool in data["tools"]:
            # Required fields
            self.assertIn("name", tool)
            self.assertIn("type", tool)
            self.assertIn("geometry", tool)
            self.assertIn("feeds_speeds", tool)
            
            # Geometry fields
            self.assertIn("diameter", tool["geometry"])
            self.assertIn("flutes", tool["geometry"])
            self.assertIn("cutting_edge_height", tool["geometry"])
            
            # Feeds and speeds
            feeds = tool["feeds_speeds"]
            self.assertIn("speed_rpm", feeds)
            self.assertIn("feed_rate_mm_min", feeds)
            self.assertIn("plunge_rate_mm_min", feeds)


class TestPocketWizard(unittest.TestCase):
    """Test Pocket wizard functionality."""

    def test_pocket_command_file_exists(self):
        """Test that the pocket wizard command file exists."""
        pocket_path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "commands", "pocket_wizard.py"
        )
        self.assertTrue(os.path.exists(pocket_path), "pocket_wizard.py not found")

    def test_pocket_has_required_classes(self):
        """Test that pocket wizard file has required class definitions."""
        pocket_path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "commands", "pocket_wizard.py"
        )
        
        with open(pocket_path, 'r') as f:
            source = f.read()
        
        self.assertIn("class PocketWizardCommand", source)
        self.assertIn("class PocketWizardDialog", source)

    def test_end_mills_available_for_pocketing(self):
        """Test that suitable end mills are available for pocketing."""
        tools_path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "Resources", "tools", "carbide3d_tools.json"
        )
        
        with open(tools_path, "r") as f:
            data = json.load(f)
        
        # Check for end mills (not ball end, not V-bits)
        end_mills = [t for t in data["tools"] if t["type"] == "EndMill"]
        self.assertGreater(len(end_mills), 0, "No suitable end mills for pocketing")


class TestPostGcode(unittest.TestCase):
    """Test Post and Save G-code command functionality."""

    def test_post_command_file_exists(self):
        """Test that the post g-code command file exists."""
        post_path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "commands", "post_gcode.py"
        )
        self.assertTrue(os.path.exists(post_path), "post_gcode.py not found")

    def test_post_has_required_class(self):
        """Test that post g-code file has required class definition."""
        post_path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "commands", "post_gcode.py"
        )
        
        with open(post_path, 'r') as f:
            source = f.read()
        
        self.assertIn("class PostGcodeCommand", source)

    def test_post_processor_file_exists(self):
        """Test that the FreeShapeoko GRBL post-processor exists."""
        post_path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "post", "freeshapeoko_grbl_post.py"
        )
        
        self.assertTrue(os.path.exists(post_path), "Post-processor file not found")


class TestStockPresets(unittest.TestCase):
    """Test stock size presets in New Project dialog."""

    def test_new_project_has_preset_code(self):
        """Test that the new project module has preset support."""
        new_project_path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "commands", "new_project.py"
        )
        
        with open(new_project_path, 'r') as f:
            source = f.read()
        
        # Check for preset-related code
        self.assertIn("preset_combo", source)
        self.assertIn("on_preset_changed", source)
        self.assertIn("last_used", source)
        self.assertIn('Plywood', source)  # Check for imperial presets
        self.assertIn('3/4', source)  # Check for fractional inches


class TestMachineProfilesLastUsed(unittest.TestCase):
    """Test last-used stock dimensions in machine profiles."""

    def test_profile_manager_has_last_used_code(self):
        """Test that profile manager has last-used dimensions code."""
        profiles_path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "machine_profiles.py"
        )
        
        with open(profiles_path, 'r') as f:
            source = f.read()
        
        # Check for last-used methods
        self.assertIn("save_last_stock_dimensions", source)
        self.assertIn("get_last_stock_dimensions", source)
        self.assertIn("_last_stock_dimensions", source)


class TestCommandRegistration(unittest.TestCase):
    """Test that all commands are properly registered."""

    def test_all_command_files_exist(self):
        """Test that all command files exist."""
        commands_dir = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "commands"
        )
        
        required_files = [
            "import_artwork.py",
            "contour_wizard.py",
            "pocket_wizard.py",
            "post_gcode.py"
        ]
        
        for filename in required_files:
            filepath = os.path.join(commands_dir, filename)
            self.assertTrue(os.path.exists(filepath), f"{filename} not found")

    def test_commands_registered_in_init(self):
        """Test that commands are registered in __init__.py."""
        init_path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "commands", "__init__.py"
        )
        
        with open(init_path, 'r') as f:
            source = f.read()
        
        # Check that imports are present
        self.assertIn("import commands.import_artwork", source)
        self.assertIn("import commands.contour_wizard", source)
        self.assertIn("import commands.pocket_wizard", source)
        self.assertIn("import commands.post_gcode", source)
        
        # Check that command names are in toolbar/menu
        self.assertIn("FreeShapeoko_ImportArtwork", source)
        self.assertIn("FreeShapeoko_Contour", source)
        self.assertIn("FreeShapeoko_Pocket", source)
        self.assertIn("FreeShapeoko_PostGcode", source)


class TestUnitsHandling(unittest.TestCase):
    """Test that units are properly handled in wizards."""

    def test_units_manager_integration(self):
        """Test that units manager is used in wizards."""
        contour_path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "commands", "contour_wizard.py"
        )
        
        with open(contour_path, 'r') as f:
            source = f.read()
        
        # Verify units_manager is imported and used
        self.assertIn("from units_manager import get_units_manager", source)
        self.assertIn("self.units_manager = get_units_manager()", source)
        self.assertIn("display_to_mm", source)


def run_tests():
    """Run all wizard tests."""
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    
    # Add all test classes
    suite.addTests(loader.loadTestsFromTestCase(TestImportArtwork))
    suite.addTests(loader.loadTestsFromTestCase(TestContourWizard))
    suite.addTests(loader.loadTestsFromTestCase(TestPocketWizard))
    suite.addTests(loader.loadTestsFromTestCase(TestPostGcode))
    suite.addTests(loader.loadTestsFromTestCase(TestStockPresets))
    suite.addTests(loader.loadTestsFromTestCase(TestMachineProfilesLastUsed))
    suite.addTests(loader.loadTestsFromTestCase(TestCommandRegistration))
    suite.addTests(loader.loadTestsFromTestCase(TestUnitsHandling))
    
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(run_tests())
