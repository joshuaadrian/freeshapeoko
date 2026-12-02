"""
Tests for the units manager

Tests unit conversion logic and preference handling.
"""

import unittest
import sys
import os
import tempfile

# Add parent directory to path for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from units_manager import UnitsManager, mm_to_inches, inches_to_mm, MM_PER_INCH, INCH_PER_MM


class TestUnitsConversion(unittest.TestCase):
    """Test unit conversion functions."""

    def test_mm_per_inch_constant(self):
        """Test that MM_PER_INCH constant is correct."""
        self.assertAlmostEqual(MM_PER_INCH, 25.4, places=6)
        self.assertAlmostEqual(INCH_PER_MM, 1.0 / 25.4, places=6)

    def test_inches_to_mm(self):
        """Test inches to millimeters conversion."""
        # 1 inch = 25.4 mm
        self.assertAlmostEqual(inches_to_mm(1.0), 25.4, places=6)
        
        # 3/4 inch (common plywood thickness)
        self.assertAlmostEqual(inches_to_mm(0.75), 19.05, places=2)
        
        # 12 inches = 304.8 mm
        self.assertAlmostEqual(inches_to_mm(12.0), 304.8, places=6)
        
        # Zero
        self.assertEqual(inches_to_mm(0.0), 0.0)

    def test_mm_to_inches(self):
        """Test millimeters to inches conversion."""
        # 25.4 mm = 1 inch
        self.assertAlmostEqual(mm_to_inches(25.4), 1.0, places=6)
        
        # 19.05 mm ≈ 3/4 inch
        self.assertAlmostEqual(mm_to_inches(19.05), 0.75, places=2)
        
        # 304.8 mm = 12 inches
        self.assertAlmostEqual(mm_to_inches(304.8), 12.0, places=6)
        
        # Zero
        self.assertEqual(mm_to_inches(0.0), 0.0)

    def test_round_trip_conversion(self):
        """Test that converting back and forth preserves values."""
        test_values_mm = [1.0, 10.0, 100.0, 19.05, 25.4, 304.8]
        
        for mm_value in test_values_mm:
            inches = mm_to_inches(mm_value)
            back_to_mm = inches_to_mm(inches)
            self.assertAlmostEqual(mm_value, back_to_mm, places=6)


class TestUnitsManager(unittest.TestCase):
    """Test the UnitsManager class."""

    def setUp(self):
        """Create a fresh UnitsManager for each test."""
        self.manager = UnitsManager()
        # Use a temporary file for preferences
        self.temp_pref = tempfile.NamedTemporaryFile(mode='w', delete=False, suffix='.json')
        self.temp_pref.close()
        self.manager._preference_file = self.temp_pref.name

    def tearDown(self):
        """Clean up temporary files."""
        if os.path.exists(self.temp_pref.name):
            os.unlink(self.temp_pref.name)

    def test_default_units(self):
        """Test that default units are imperial."""
        self.assertEqual(self.manager.get_units(), "imperial")

    def test_set_units(self):
        """Test setting units."""
        self.manager.set_units("metric")
        self.assertEqual(self.manager.get_units(), "metric")
        
        self.manager.set_units("imperial")
        self.assertEqual(self.manager.get_units(), "imperial")

    def test_invalid_units(self):
        """Test that invalid units raise an error."""
        with self.assertRaises(ValueError):
            self.manager.set_units("invalid")

    def test_mm_to_display_imperial(self):
        """Test mm to display conversion in imperial mode."""
        self.manager.set_units("imperial")
        
        # 25.4 mm = 1 inch
        self.assertAlmostEqual(self.manager.mm_to_display(25.4), 1.0, places=6)
        
        # 304.8 mm = 12 inches
        self.assertAlmostEqual(self.manager.mm_to_display(304.8), 12.0, places=6)

    def test_mm_to_display_metric(self):
        """Test mm to display conversion in metric mode."""
        self.manager.set_units("metric")
        
        # In metric mode, display = internal (mm)
        self.assertEqual(self.manager.mm_to_display(25.4), 25.4)
        self.assertEqual(self.manager.mm_to_display(304.8), 304.8)

    def test_display_to_mm_imperial(self):
        """Test display to mm conversion in imperial mode."""
        self.manager.set_units("imperial")
        
        # 1 inch = 25.4 mm
        self.assertAlmostEqual(self.manager.display_to_mm(1.0), 25.4, places=6)
        
        # 12 inches = 304.8 mm
        self.assertAlmostEqual(self.manager.display_to_mm(12.0), 304.8, places=6)

    def test_display_to_mm_metric(self):
        """Test display to mm conversion in metric mode."""
        self.manager.set_units("metric")
        
        # In metric mode, internal = display (mm)
        self.assertEqual(self.manager.display_to_mm(25.4), 25.4)
        self.assertEqual(self.manager.display_to_mm(304.8), 304.8)

    def test_get_unit_label(self):
        """Test unit label retrieval."""
        self.manager.set_units("imperial")
        self.assertEqual(self.manager.get_unit_label(), " in")
        
        self.manager.set_units("metric")
        self.assertEqual(self.manager.get_unit_label(), " mm")

    def test_get_post_processor_arg(self):
        """Test post-processor argument generation."""
        self.manager.set_units("imperial")
        self.assertEqual(self.manager.get_post_processor_arg(), "--imperial")
        
        self.manager.set_units("metric")
        self.assertEqual(self.manager.get_post_processor_arg(), "--metric")

    def test_get_decimal_places(self):
        """Test decimal places for each unit system."""
        self.manager.set_units("imperial")
        self.assertEqual(self.manager.get_decimal_places(), 3)
        
        self.manager.set_units("metric")
        self.assertEqual(self.manager.get_decimal_places(), 1)

    def test_preference_persistence(self):
        """Test that preferences are saved and loaded."""
        # Set to metric and save
        self.manager.set_units("metric")
        
        # Create a new manager instance with the same preference file
        manager2 = UnitsManager()
        manager2._preference_file = self.temp_pref.name
        manager2.load_preference()
        
        # Should load the saved metric preference
        self.assertEqual(manager2.get_units(), "metric")

    def test_default_stock_dimensions_imperial(self):
        """Test default stock dimensions in imperial mode."""
        self.manager.set_units("imperial")
        dims = self.manager.get_default_stock_dimensions()
        
        # Should return mm values
        self.assertIsInstance(dims["length"], float)
        self.assertIsInstance(dims["width"], float)
        self.assertIsInstance(dims["height"], float)
        
        # 12" x 8" x 0.75" in mm
        self.assertAlmostEqual(dims["length"], 12.0 * 25.4, places=1)
        self.assertAlmostEqual(dims["width"], 8.0 * 25.4, places=1)
        self.assertAlmostEqual(dims["height"], 0.75 * 25.4, places=1)

    def test_default_stock_dimensions_metric(self):
        """Test default stock dimensions in metric mode."""
        self.manager.set_units("metric")
        dims = self.manager.get_default_stock_dimensions()
        
        # Should return mm values
        self.assertEqual(dims["length"], 300.0)
        self.assertEqual(dims["width"], 200.0)
        self.assertEqual(dims["height"], 19.0)


def run_tests():
    """Run all tests."""
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    
    suite.addTests(loader.loadTestsFromTestCase(TestUnitsConversion))
    suite.addTests(loader.loadTestsFromTestCase(TestUnitsManager))
    
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    
    return result.wasSuccessful()


if __name__ == "__main__":
    success = run_tests()
    sys.exit(0 if success else 1)
