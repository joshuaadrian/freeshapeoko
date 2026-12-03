"""
Unit tests for machine profile management

Tests profile creation, storage, bounds checking, and preset loading.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import os
import sys
import unittest
import tempfile
from unittest.mock import MagicMock

# Add parent directory to path for imports
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))


class TestMachineProfile(unittest.TestCase):
    """Test MachineProfile class."""

    def setUp(self):
        """Set up test fixtures."""
        # Mock FreeCAD modules
        sys.modules["FreeCAD"] = MagicMock()

        # Import after mocking
        from machine_profiles import MachineProfile, MACHINE_PRESETS

        self.MachineProfile = MachineProfile
        self.MACHINE_PRESETS = MACHINE_PRESETS

    def test_create_custom_profile(self):
        """Test creating a custom profile."""
        profile = self.MachineProfile(
            name="My Custom Shapeoko",
            work_area_x=500,
            work_area_y=500,
            work_area_z=100,
        )

        self.assertEqual(profile.name, "My Custom Shapeoko")
        self.assertEqual(profile.work_area_x, 500.0)
        self.assertEqual(profile.work_area_y, 500.0)
        self.assertEqual(profile.work_area_z, 100.0)
        self.assertIsNone(profile.preset_id)

    def test_create_from_preset(self):
        """Test creating a profile from a preset."""
        profile = self.MachineProfile.from_preset("shapeoko4_standard")

        self.assertEqual(profile.name, "Shapeoko 4 Standard")
        self.assertEqual(profile.work_area_x, 432.0)
        self.assertEqual(profile.work_area_y, 432.0)
        self.assertEqual(profile.work_area_z, 101.0)
        self.assertEqual(profile.preset_id, "shapeoko4_standard")
        self.assertIsNotNone(profile.preset_data)

    def test_check_bounds_within(self):
        """Test bounds checking with dimensions within limits."""
        profile = self.MachineProfile(
            name="Test", work_area_x=400, work_area_y=400, work_area_z=100
        )

        in_bounds, warnings = profile.check_bounds(300, 300, 50)

        self.assertTrue(in_bounds)
        self.assertEqual(len(warnings), 0)

    def test_check_bounds_exceeds_x(self):
        """Test bounds checking when X exceeds limit."""
        profile = self.MachineProfile(
            name="Test", work_area_x=400, work_area_y=400, work_area_z=100
        )

        in_bounds, warnings = profile.check_bounds(500, 300, 50)

        self.assertFalse(in_bounds)
        self.assertEqual(len(warnings), 1)
        self.assertIn("X dimension", warnings[0])

    def test_check_bounds_exceeds_multiple(self):
        """Test bounds checking when multiple dimensions exceed limits."""
        profile = self.MachineProfile(
            name="Test", work_area_x=400, work_area_y=400, work_area_z=100
        )

        in_bounds, warnings = profile.check_bounds(500, 500, 150)

        self.assertFalse(in_bounds)
        self.assertEqual(len(warnings), 3)

    def test_serialization(self):
        """Test profile serialization and deserialization."""
        original = self.MachineProfile(
            name="Test Profile",
            work_area_x=432,
            work_area_y=432,
            work_area_z=101,
            preset_id="shapeoko4_standard",
            post_processor_args="--precision=4",
            notes="Test notes",
        )

        # Serialize
        data = original.to_dict()

        # Deserialize
        restored = self.MachineProfile.from_dict(data)

        self.assertEqual(restored.name, original.name)
        self.assertEqual(restored.work_area_x, original.work_area_x)
        self.assertEqual(restored.work_area_y, original.work_area_y)
        self.assertEqual(restored.work_area_z, original.work_area_z)
        self.assertEqual(restored.preset_id, original.preset_id)
        self.assertEqual(restored.post_processor_args, original.post_processor_args)
        self.assertEqual(restored.notes, original.notes)


class TestMachinePresets(unittest.TestCase):
    """Test machine preset database."""

    def setUp(self):
        """Set up test fixtures."""
        sys.modules["FreeCAD"] = MagicMock()
        from machine_profiles import MACHINE_PRESETS
        self.MACHINE_PRESETS = MACHINE_PRESETS

    def test_all_presets_have_required_fields(self):
        """Test that all presets have required fields."""
        required_fields = ["name", "manufacturer", "work_area", "description"]

        for preset_id, preset in self.MACHINE_PRESETS.items():
            for field in required_fields:
                self.assertIn(
                    field,
                    preset,
                    f"Preset {preset_id} missing required field: {field}",
                )

    def test_work_area_format(self):
        """Test that all work areas have correct format."""
        for preset_id, preset in self.MACHINE_PRESETS.items():
            work_area = preset["work_area"]

            self.assertIn("x", work_area, f"Preset {preset_id} missing work_area.x")
            self.assertIn("y", work_area, f"Preset {preset_id} missing work_area.y")
            self.assertIn("z", work_area, f"Preset {preset_id} missing work_area.z")
            self.assertIn("units", work_area, f"Preset {preset_id} missing work_area.units")

            # Check that dimensions are positive numbers
            self.assertGreater(work_area["x"], 0)
            self.assertGreater(work_area["y"], 0)
            self.assertGreater(work_area["z"], 0)

    def test_shapeoko5_variants(self):
        """Test that all Shapeoko 5 Pro variants are present."""
        expected_variants = [
            "shapeoko5_pro_2x2",
            "shapeoko5_pro_4x2",
            "shapeoko5_pro_4x4",
        ]

        for variant in expected_variants:
            self.assertIn(
                variant,
                self.MACHINE_PRESETS,
                f"Missing Shapeoko 5 Pro variant: {variant}",
            )

    def test_shapeoko4_variants(self):
        """Test that all Shapeoko 4 variants are present."""
        expected_variants = [
            "shapeoko4_standard",
            "shapeoko4_xl",
            "shapeoko4_xxl",
        ]

        for variant in expected_variants:
            self.assertIn(
                variant,
                self.MACHINE_PRESETS,
                f"Missing Shapeoko 4 variant: {variant}",
            )

    def test_verified_flag(self):
        """Test that verified flag is present and boolean."""
        for preset_id, preset in self.MACHINE_PRESETS.items():
            self.assertIn("verified", preset, f"Preset {preset_id} missing verified flag")
            self.assertIsInstance(
                preset["verified"],
                bool,
                f"Preset {preset_id} verified flag is not boolean",
            )

    def test_shapeoko5_pro_dimensions(self):
        """Test Shapeoko 5 Pro dimensions are correct."""
        # 2x2 variant (25" x 25" = 635mm x 635mm)
        preset_2x2 = self.MACHINE_PRESETS["shapeoko5_pro_2x2"]
        self.assertEqual(preset_2x2["work_area"]["x"], 635)
        self.assertEqual(preset_2x2["work_area"]["y"], 635)

        # 4x2 variant (50" x 25" = 1270mm x 635mm)
        preset_4x2 = self.MACHINE_PRESETS["shapeoko5_pro_4x2"]
        self.assertEqual(preset_4x2["work_area"]["x"], 1270)
        self.assertEqual(preset_4x2["work_area"]["y"], 635)

        # 4x4 variant (50" x 50" = 1270mm x 1270mm)
        preset_4x4 = self.MACHINE_PRESETS["shapeoko5_pro_4x4"]
        self.assertEqual(preset_4x4["work_area"]["x"], 1270)
        self.assertEqual(preset_4x4["work_area"]["y"], 1270)


class TestMachineProfileManager(unittest.TestCase):
    """Test MachineProfileManager class."""

    def setUp(self):
        """Set up test fixtures."""
        # Mock FreeCAD
        mock_app = MagicMock()

        # Create temp directory for config
        self.temp_dir = tempfile.mkdtemp()
        mock_app.getUserConfigDir.return_value = self.temp_dir

        sys.modules["FreeCAD"] = mock_app

        # Import after mocking
        import machine_profiles
        from machine_profiles import MachineProfileManager, MachineProfile

        # machine_profiles may already be imported (bound to an earlier MagicMock whose
        # getUserConfigDir() is itself a MagicMock, which os.path turns into a "MagicMock/..."
        # folder in the working directory), so point the module's App at this mock explicitly
        self._mp = machine_profiles
        self._old_app = machine_profiles.App
        machine_profiles.App = mock_app

        self.MachineProfileManager = MachineProfileManager
        self.MachineProfile = MachineProfile

    def tearDown(self):
        """Clean up temp files."""
        import shutil
        self._mp.App = self._old_app
        if os.path.exists(self.temp_dir):
            shutil.rmtree(self.temp_dir)

    def test_create_default_profile(self):
        """Test that a default profile is created if none exist."""
        manager = self.MachineProfileManager()

        self.assertGreater(len(manager.profiles), 0)
        self.assertIsNotNone(manager.active_profile_name)

    def test_add_profile(self):
        """Test adding a new profile."""
        manager = self.MachineProfileManager()

        profile = self.MachineProfile(
            name="Test Machine",
            work_area_x=500,
            work_area_y=500,
            work_area_z=100,
        )

        manager.add_profile(profile)

        self.assertIn("Test Machine", manager.profiles)
        retrieved = manager.get_profile("Test Machine")
        self.assertEqual(retrieved.name, "Test Machine")

    def test_set_active_profile(self):
        """Test setting the active profile."""
        manager = self.MachineProfileManager()

        profile1 = self.MachineProfile(
            name="Machine 1", work_area_x=400, work_area_y=400, work_area_z=100
        )
        profile2 = self.MachineProfile(
            name="Machine 2", work_area_x=800, work_area_y=800, work_area_z=100
        )

        manager.add_profile(profile1)
        manager.add_profile(profile2)

        manager.set_active_profile("Machine 2")

        self.assertEqual(manager.active_profile_name, "Machine 2")
        active = manager.get_active_profile()
        self.assertEqual(active.name, "Machine 2")

    def test_persistence(self):
        """Test that profiles are saved and loaded correctly."""
        # Create manager and add profile
        manager1 = self.MachineProfileManager()

        profile = self.MachineProfile(
            name="Persistent Machine",
            work_area_x=432,
            work_area_y=432,
            work_area_z=101,
            preset_id="shapeoko4_standard",
        )

        manager1.add_profile(profile, make_active=True)

        # Create new manager instance (should load from file)
        manager2 = self.MachineProfileManager()

        self.assertIn("Persistent Machine", manager2.profiles)
        self.assertEqual(manager2.active_profile_name, "Persistent Machine")

        loaded_profile = manager2.get_profile("Persistent Machine")
        self.assertEqual(loaded_profile.work_area_x, 432.0)
        self.assertEqual(loaded_profile.preset_id, "shapeoko4_standard")

    def test_remove_profile(self):
        """Test removing a profile."""
        manager = self.MachineProfileManager()

        profile = self.MachineProfile(
            name="To Remove", work_area_x=400, work_area_y=400, work_area_z=100
        )

        manager.add_profile(profile)
        self.assertIn("To Remove", manager.profiles)

        manager.remove_profile("To Remove")
        self.assertNotIn("To Remove", manager.profiles)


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
