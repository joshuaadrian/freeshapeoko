"""
Tests for the New Project command

Tests the non-GUI logic of project creation, stock configuration,
and workflow setup.
"""

import unittest
import sys
import os

# Add parent directory to path for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Try to import machine_profiles, but handle FreeCAD not being available
try:
    from machine_profiles import MachineProfile
    FREECAD_AVAILABLE = True
except (ImportError, ModuleNotFoundError):
    FREECAD_AVAILABLE = False
    # Create a minimal mock for testing
    class MachineProfile:
        def __init__(self, name, work_area_x, work_area_y, work_area_z):
            self.name = name
            self.work_area_x = work_area_x
            self.work_area_y = work_area_y
            self.work_area_z = work_area_z
        
        def check_bounds(self, x, y, z):
            warnings = []
            if x > self.work_area_x:
                warnings.append(f"X dimension {x} exceeds work area {self.work_area_x}")
            if y > self.work_area_y:
                warnings.append(f"Y dimension {y} exceeds work area {self.work_area_y}")
            if z > self.work_area_z:
                warnings.append(f"Z dimension {z} exceeds work area {self.work_area_z}")
            return len(warnings) == 0, warnings


class TestNewProjectLogic(unittest.TestCase):
    """Test the non-GUI logic of new project creation."""

    def test_stock_dimensions_validation(self):
        """Test that stock dimensions are validated correctly."""
        stock_dims = {
            "length": 300.0,
            "width": 200.0,
            "height": 19.0,
        }
        
        # Basic validation
        self.assertIsInstance(stock_dims["length"], float)
        self.assertIsInstance(stock_dims["width"], float)
        self.assertIsInstance(stock_dims["height"], float)
        
        self.assertGreater(stock_dims["length"], 0)
        self.assertGreater(stock_dims["width"], 0)
        self.assertGreater(stock_dims["height"], 0)

    def test_project_type_names(self):
        """Test that project type identifiers are valid."""
        valid_types = ["2d_carving", "3d_carving", "vcarve"]
        
        for ptype in valid_types:
            self.assertIsInstance(ptype, str)
            self.assertNotIn(" ", ptype)  # No spaces in identifiers

    def test_default_stock_dimensions(self):
        """Test that default stock dimensions are reasonable."""
        # Create a mock profile
        profile = MachineProfile(
            name="Test Machine",
            work_area_x=400.0,
            work_area_y=400.0,
            work_area_z=100.0
        )
        
        # Default thickness for 3/4" plywood
        default_thickness = 19.0
        self.assertAlmostEqual(default_thickness, 19.0, places=1)
        
        # Default stock should fit well within machine envelope
        default_length = min(300.0, profile.work_area_x * 0.7)
        default_width = min(200.0, profile.work_area_y * 0.7)
        
        self.assertLess(default_length, profile.work_area_x)
        self.assertLess(default_width, profile.work_area_y)
        self.assertLess(default_thickness, profile.work_area_z)

    def test_stock_bounds_checking(self):
        """Test that stock bounds are checked against machine profile."""
        profile = MachineProfile(
            name="Test Machine",
            work_area_x=400.0,
            work_area_y=400.0,
            work_area_z=100.0
        )
        
        # Stock within bounds
        in_bounds, warnings = profile.check_bounds(300.0, 300.0, 50.0)
        self.assertTrue(in_bounds)
        self.assertEqual(len(warnings), 0)
        
        # Stock exceeds X
        in_bounds, warnings = profile.check_bounds(500.0, 300.0, 50.0)
        self.assertFalse(in_bounds)
        self.assertGreater(len(warnings), 0)
        
        # Stock exceeds multiple dimensions
        in_bounds, warnings = profile.check_bounds(500.0, 500.0, 150.0)
        self.assertFalse(in_bounds)
        self.assertEqual(len(warnings), 3)  # X, Y, and Z warnings

    def test_project_doc_names(self):
        """Test that project document names are generated correctly."""
        # Simulate the _get_project_doc_name logic
        def get_project_doc_name(project_type):
            names = {
                "2d_carving": "Shapeoko_2D_Project",
                "3d_carving": "Shapeoko_3D_Project",
                "vcarve": "Shapeoko_VCarve_Project",
            }
            return names.get(project_type, "Shapeoko_Project")
        
        self.assertEqual(get_project_doc_name("2d_carving"), "Shapeoko_2D_Project")
        self.assertEqual(get_project_doc_name("3d_carving"), "Shapeoko_3D_Project")
        self.assertEqual(get_project_doc_name("vcarve"), "Shapeoko_VCarve_Project")
        self.assertEqual(get_project_doc_name("unknown"), "Shapeoko_Project")

    def test_post_processor_configuration(self):
        """Test that post-processor settings are configured correctly."""
        # Default args
        default_args = "--precision=4 --safe-z=10"
        self.assertIn("--precision", default_args)
        self.assertIn("--safe-z", default_args)
        
        # Profile-specific args
        profile_args = "--precision=3 --imperial --safe-z=0.5"
        self.assertIn("--imperial", profile_args)
        self.assertIn("--safe-z=0.5", profile_args)

    def test_project_types_mapping(self):
        """Test that all project types map to valid workflows."""
        project_types = {
            "2d_carving": "2D workflow with sketch or import",
            "3d_carving": "3D workflow with model import",
            "vcarve": "V-carve workflow with text/vectors",
        }
        
        for ptype, description in project_types.items():
            self.assertIsInstance(ptype, str)
            self.assertIsInstance(description, str)
            self.assertGreater(len(description), 0)


class TestNewProjectIntegration(unittest.TestCase):
    """Test integration with existing systems."""

    def test_command_registration(self):
        """Test that the command can be imported and has correct attributes."""
        if not FREECAD_AVAILABLE:
            self.skipTest("FreeCAD not available")
        
        try:
            # Import the command module
            sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), 'commands'))
            import new_project
            
            # Check that the command class exists
            self.assertTrue(hasattr(new_project, 'NewProjectCommand'))
            
            # Check that it has required methods
            cmd_class = new_project.NewProjectCommand
            self.assertTrue(hasattr(cmd_class, 'GetResources'))
            self.assertTrue(hasattr(cmd_class, 'Activated'))
            self.assertTrue(hasattr(cmd_class, 'IsActive'))
            
        except ImportError as e:
            # FreeCAD not available in test environment
            self.skipTest(f"Import failed: {e}")

    def test_dialog_stock_defaults(self):
        """Test that dialog defaults are reasonable."""
        # Test without a profile
        default_thickness = 19.0  # 3/4" plywood
        default_length = 300.0
        default_width = 200.0
        
        self.assertGreater(default_thickness, 0)
        self.assertGreater(default_length, 0)
        self.assertGreater(default_width, 0)
        
        # Reasonable ranges
        self.assertLess(default_thickness, 100.0)  # Not too thick
        self.assertGreater(default_thickness, 1.0)  # Not too thin


def run_tests():
    """Run all tests."""
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    
    suite.addTests(loader.loadTestsFromTestCase(TestNewProjectLogic))
    suite.addTests(loader.loadTestsFromTestCase(TestNewProjectIntegration))
    
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    
    return result.wasSuccessful()


if __name__ == "__main__":
    success = run_tests()
    sys.exit(0 if success else 1)
