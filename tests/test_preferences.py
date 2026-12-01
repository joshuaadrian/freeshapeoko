"""
Tests for the preferences manager

Tests workbench persistence and preference handling logic.
"""

import unittest
import sys
import os
import tempfile

# Add parent directory to path for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from preferences_manager import PreferencesManager


class TestPreferencesManager(unittest.TestCase):
    """Test the PreferencesManager class."""

    def setUp(self):
        """Create a fresh PreferencesManager for each test."""
        self.manager = PreferencesManager()
        # Use a temporary file for preferences
        self.temp_pref = tempfile.NamedTemporaryFile(mode='w', delete=False, suffix='.json')
        self.temp_pref.close()
        self.manager._preference_file = self.temp_pref.name
        self.manager._loaded = False

    def tearDown(self):
        """Clean up temporary files."""
        if os.path.exists(self.temp_pref.name):
            os.unlink(self.temp_pref.name)

    def test_default_preferences(self):
        """Test that default preferences are correct."""
        self.manager.load()
        
        self.assertTrue(self.manager.get_autoload_enabled())
        self.assertIsNone(self.manager.get_previous_autoload_module())
        self.assertTrue(self.manager.get_simplified_mode())

    def test_set_autoload_enabled(self):
        """Test setting autoload enabled state."""
        self.manager.set_autoload_enabled(False)
        self.assertFalse(self.manager.get_autoload_enabled())
        
        self.manager.set_autoload_enabled(True)
        self.assertTrue(self.manager.get_autoload_enabled())

    def test_set_previous_autoload_module(self):
        """Test storing previous AutoloadModule value."""
        self.manager.set_previous_autoload_module("PartDesignWorkbench")
        self.assertEqual(self.manager.get_previous_autoload_module(), "PartDesignWorkbench")
        
        self.manager.set_previous_autoload_module("")
        self.assertEqual(self.manager.get_previous_autoload_module(), "")

    def test_set_simplified_mode(self):
        """Test setting simplified mode."""
        self.manager.set_simplified_mode(False)
        self.assertFalse(self.manager.get_simplified_mode())
        
        self.manager.set_simplified_mode(True)
        self.assertTrue(self.manager.get_simplified_mode())

    def test_preference_persistence(self):
        """Test that preferences are saved and loaded correctly."""
        # Set preferences
        self.manager.set_autoload_enabled(False)
        self.manager.set_previous_autoload_module("PartDesignWorkbench")
        self.manager.set_simplified_mode(False)
        
        # Create a new manager instance with the same preference file
        manager2 = PreferencesManager()
        manager2._preference_file = self.temp_pref.name
        manager2.load()
        
        # Should load the saved preferences
        self.assertFalse(manager2.get_autoload_enabled())
        self.assertEqual(manager2.get_previous_autoload_module(), "PartDesignWorkbench")
        self.assertFalse(manager2.get_simplified_mode())

    def test_preference_file_creation(self):
        """Test that preference file is created on save."""
        self.manager.set_autoload_enabled(False)
        self.manager.save()
        
        self.assertTrue(os.path.exists(self.temp_pref.name))

    def test_load_missing_file(self):
        """Test that loading missing file uses defaults."""
        # Remove the temp file
        if os.path.exists(self.temp_pref.name):
            os.unlink(self.temp_pref.name)
        
        self.manager.load()
        
        # Should use defaults
        self.assertTrue(self.manager.get_autoload_enabled())
        self.assertIsNone(self.manager.get_previous_autoload_module())

    def test_multiple_loads(self):
        """Test that multiple loads don't re-read the file."""
        self.manager.load()
        first_value = self.manager.get_autoload_enabled()
        
        # Modify the file externally
        with open(self.temp_pref.name, 'w') as f:
            f.write('{"autoload_enabled": false}')
        
        # Second load should not re-read (already loaded)
        self.manager.load()
        self.assertEqual(self.manager.get_autoload_enabled(), first_value)

    def test_autoload_workflow(self):
        """Test the full autoload enable/disable workflow."""
        # Start with default (enabled)
        self.assertTrue(self.manager.get_autoload_enabled())
        self.assertIsNone(self.manager.get_previous_autoload_module())
        
        # Simulate storing previous value when setting up autoload
        self.manager.set_previous_autoload_module("PartDesignWorkbench")
        self.assertEqual(self.manager.get_previous_autoload_module(), "PartDesignWorkbench")
        
        # Disable autoload
        self.manager.set_autoload_enabled(False)
        self.assertFalse(self.manager.get_autoload_enabled())
        
        # Previous value should still be stored
        self.assertEqual(self.manager.get_previous_autoload_module(), "PartDesignWorkbench")
        
        # Re-enable
        self.manager.set_autoload_enabled(True)
        self.assertTrue(self.manager.get_autoload_enabled())


class TestPreferencesIntegration(unittest.TestCase):
    """Test preferences integration scenarios."""

    def test_first_activation_workflow(self):
        """Test the workflow when FreeShapeoko is activated for the first time."""
        manager = PreferencesManager()
        temp_pref = tempfile.NamedTemporaryFile(mode='w', delete=False, suffix='.json')
        temp_pref.close()
        manager._preference_file = temp_pref.name
        
        try:
            # First activation: autoload should be enabled by default
            self.assertTrue(manager.get_autoload_enabled())
            
            # Previous module should be None (not set yet)
            self.assertIsNone(manager.get_previous_autoload_module())
            
            # Simulate storing the current AutoloadModule value
            manager.set_previous_autoload_module("StartWorkbench")
            
            # Now previous module should be stored
            self.assertEqual(manager.get_previous_autoload_module(), "StartWorkbench")
            
        finally:
            if os.path.exists(temp_pref.name):
                os.unlink(temp_pref.name)

    def test_disable_then_enable_workflow(self):
        """Test disabling then re-enabling autoload."""
        manager = PreferencesManager()
        temp_pref = tempfile.NamedTemporaryFile(mode='w', delete=False, suffix='.json')
        temp_pref.close()
        manager._preference_file = temp_pref.name
        
        try:
            # Set up initial state
            manager.set_previous_autoload_module("PartDesignWorkbench")
            self.assertTrue(manager.get_autoload_enabled())
            
            # User disables autoload
            manager.set_autoload_enabled(False)
            
            # Previous value should be preserved for potential restore
            self.assertEqual(manager.get_previous_autoload_module(), "PartDesignWorkbench")
            
            # User re-enables autoload
            manager.set_autoload_enabled(True)
            
            # Previous value still preserved
            self.assertEqual(manager.get_previous_autoload_module(), "PartDesignWorkbench")
            
        finally:
            if os.path.exists(temp_pref.name):
                os.unlink(temp_pref.name)


def run_tests():
    """Run all tests."""
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    
    suite.addTests(loader.loadTestsFromTestCase(TestPreferencesManager))
    suite.addTests(loader.loadTestsFromTestCase(TestPreferencesIntegration))
    
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    
    return result.wasSuccessful()


if __name__ == "__main__":
    success = run_tests()
    sys.exit(0 if success else 1)
