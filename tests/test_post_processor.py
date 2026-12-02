"""
Unit tests for FreeShapeoko GRBL post-processor

These tests verify G-code generation without requiring a full FreeCAD GUI.
Run with: python -m pytest tests/test_post_processor.py

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import os
import sys
import unittest
from unittest.mock import Mock, MagicMock

# Add parent directory to path for imports
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))


class MockCommand:
    """Mock FreeCAD Path Command for testing."""

    def __init__(self, name, **params):
        self.Name = name
        self.Parameters = params


class MockPath:
    """Mock FreeCAD Path object."""

    def __init__(self, commands):
        self.Commands = commands


class TestPostProcessorFormatting(unittest.TestCase):
    """Test post-processor formatting functions."""

    def setUp(self):
        """Set up test fixtures."""
        # Mock FreeCAD modules
        sys.modules["FreeCAD"] = MagicMock()
        sys.modules["Path"] = MagicMock()
        sys.modules["PathScripts"] = MagicMock()
        sys.modules["PathScripts.PostUtils"] = MagicMock()

        # Import after mocking
        from post import freeshapeoko_grbl_post

        self.post = freeshapeoko_grbl_post
        self.post.PRECISION = 4
        self.post.UNITS = "G21"

    def test_format_coord_precision(self):
        """Test coordinate formatting with correct precision."""
        result = self.post.format_coord(10.123456)
        self.assertEqual(result, "10.1235")

    def test_format_coord_trailing_zeros(self):
        """Test that trailing zeros are removed."""
        result = self.post.format_coord(10.0)
        self.assertEqual(result, "10")

        result = self.post.format_coord(10.5000)
        self.assertEqual(result, "10.5")

    def test_format_move_linear(self):
        """Test linear move formatting (G0/G1)."""
        result = self.post.format_move("G1", {"X": 10.5, "Y": 20.3, "Z": -5.0, "F": 1000})
        self.assertIn("G1", result)
        self.assertIn("X10.5", result)
        self.assertIn("Y20.3", result)
        self.assertIn("Z-5", result)
        self.assertIn("F1000", result)

    def test_format_move_arc(self):
        """Test arc move formatting (G2/G3) with I, J parameters."""
        result = self.post.format_move("G2", {"X": 10.0, "Y": 10.0, "I": 5.0, "J": 0.0, "F": 800})
        self.assertIn("G2", result)
        self.assertIn("X10", result)
        self.assertIn("Y10", result)
        self.assertIn("I5", result)
        self.assertIn("J0", result)

    def test_format_spindle_on(self):
        """Test spindle on command with speed and dwell."""
        self.post.SPINDLE_WAIT = 1.5
        result = self.post.format_spindle_on("M3", {"S": 18000})
        self.assertIn("M3 S18000", result)
        self.assertIn("G4 P1.5", result)

    def test_format_tool_change(self):
        """Test tool change formatting for Carbide Motion."""
        result = self.post.format_tool_change({"T": 1})
        self.assertIn("M5", result)  # Stop spindle
        self.assertIn("G0 Z", result)  # Retract
        self.assertIn("M6 T1", result)  # Tool change


class TestPostProcessorCommands(unittest.TestCase):
    """Test post-processor command processing."""

    def setUp(self):
        """Set up test fixtures."""
        sys.modules["FreeCAD"] = MagicMock()
        sys.modules["Path"] = MagicMock()
        sys.modules["PathScripts"] = MagicMock()
        sys.modules["PathScripts.PostUtils"] = MagicMock()

        from post import freeshapeoko_grbl_post

        self.post = freeshapeoko_grbl_post
        self.post.PRECISION = 4
        self.post.UNITS = "G21"
        self.post.USE_COMMENTS = True

    def test_process_linear_move(self):
        """Test processing of linear move commands."""
        cmd = MockCommand("G1", X=10.0, Y=20.0, Z=-5.0, F=1000)
        result = self.post.process_command(cmd, None, False)
        self.assertIsNotNone(result)
        self.assertIn("G1", result)

    def test_process_rapid_move(self):
        """Test processing of rapid move commands."""
        cmd = MockCommand("G0", X=0.0, Y=0.0, Z=10.0)
        result = self.post.process_command(cmd, None, False)
        self.assertIsNotNone(result)
        self.assertIn("G0", result)

    def test_process_spindle_commands(self):
        """Test processing of spindle control commands."""
        cmd_on = MockCommand("M3", S=18000)
        result = self.post.process_command(cmd_on, None, False)
        self.assertIsNotNone(result)
        self.assertIn("M3", result)

        cmd_off = MockCommand("M5")
        result = self.post.process_command(cmd_off, None, True)
        self.assertEqual(result, "M5")

    def test_unsupported_commands_skipped(self):
        """Test that unsupported GRBL commands are handled properly."""
        # G43 - Tool length compensation (not supported by GRBL)
        cmd = MockCommand("G43")
        result = self.post.process_command(cmd, None, False)
        # Should return a comment or None
        self.assertTrue(result is None or "Skipping" in result)

    def test_canned_cycle_warning(self):
        """Test that canned cycles generate warnings."""
        cmd = MockCommand("G81", X=10.0, Y=10.0, Z=-5.0, R=2.0)
        result = self.post.process_command(cmd, None, False)
        # Should warn about canned cycle
        self.assertTrue(result is None or "Warning" in result or "canned cycle" in result.lower())


class TestPostProcessorArguments(unittest.TestCase):
    """Test post-processor argument parsing."""

    def setUp(self):
        """Set up test fixtures."""
        sys.modules["FreeCAD"] = MagicMock()
        sys.modules["Path"] = MagicMock()
        sys.modules["PathScripts"] = MagicMock()
        sys.modules["PathScripts.PostUtils"] = MagicMock()

        from post import freeshapeoko_grbl_post

        self.post = freeshapeoko_grbl_post

    def test_metric_units(self):
        """Test metric unit selection."""
        self.post.parse_arguments("--metric")
        self.assertEqual(self.post.UNITS, "G21")
        self.assertEqual(self.post.UNIT_FORMAT, "mm")

    def test_imperial_units(self):
        """Test imperial unit selection."""
        self.post.parse_arguments("--imperial")
        self.assertEqual(self.post.UNITS, "G20")
        self.assertEqual(self.post.UNIT_FORMAT, "in")
        # Safe Z is stored in millimetres; G20 output converts it (10 mm -> ~0.3937 in).
        self.assertAlmostEqual(self.post.SAFE_Z, 10.0)
        self.assertAlmostEqual(float(self.post.format_coord(self.post.SAFE_Z)), 10.0 / 25.4, places=4)

    def test_precision_setting(self):
        """Test precision argument."""
        self.post.parse_arguments("--precision=3")
        self.assertEqual(self.post.PRECISION, 3)

    def test_safe_z_setting(self):
        """Test safe Z height setting."""
        self.post.parse_arguments("--safe-z=15.0 --metric")
        self.assertAlmostEqual(self.post.SAFE_Z, 15.0)

    def test_spindle_wait_setting(self):
        """Test spindle wait time setting."""
        self.post.parse_arguments("--spindle-wait=2.5")
        self.assertAlmostEqual(self.post.SPINDLE_WAIT, 2.5)


class TestGCodeOutput(unittest.TestCase):
    """Test complete G-code output."""

    def setUp(self):
        """Set up test fixtures."""
        # Mock FreeCAD
        mock_app = MagicMock()
        mock_app.Version.return_value = ["0", "21", "0"]
        sys.modules["FreeCAD"] = mock_app
        sys.modules["Path"] = MagicMock()
        sys.modules["PathScripts"] = MagicMock()
        sys.modules["PathScripts.PostUtils"] = MagicMock()

    def test_basic_gcode_structure(self):
        """Test that generated G-code has proper structure."""
        from post import freeshapeoko_grbl_post

        # Create mock path object
        mock_obj = Mock()
        mock_obj.Label = "Test Operation"
        mock_obj.Path = MockPath(
            [
                MockCommand("G0", Z=10.0),
                MockCommand("G0", X=0.0, Y=0.0),
                MockCommand("M3", S=18000),
                MockCommand("G1", Z=-5.0, F=500),
                MockCommand("G1", X=10.0, Y=10.0, F=1000),
                MockCommand("M5"),
            ]
        )

        # Generate G-code
        output_path = "tests/output/test_basic.nc"
        os.makedirs(os.path.dirname(output_path), exist_ok=True)

        result = freeshapeoko_grbl_post.export([mock_obj], output_path, "--metric")

        # export() returns the G-code string; a real path is still written for older callers
        self.assertIsInstance(result, str)
        self.assertTrue(os.path.exists(output_path))

        with open(output_path, "r") as f:
            gcode = f.read()
        self.assertEqual(gcode, result)

        # Check for essential elements
        self.assertIn("G21", gcode)  # Metric units
        self.assertIn("G90", gcode)  # Absolute positioning
        self.assertIn("M3 S18000", gcode)  # Spindle on
        self.assertIn("M5", gcode)  # Spindle off
        self.assertIn("M2", gcode)  # Program end

        # Check for safety moves
        self.assertTrue("G0 Z" in gcode)  # Safe Z moves


    def test_dressup_base_is_not_posted_twice(self):
        """A dressup in the job list shadows its base so the cut is posted once."""
        from post import freeshapeoko_grbl_post

        class Obj:
            def __init__(self, name, label, commands, base=None):
                self.Name = name
                self.Label = label
                self.Path = MockPath(commands)
                self.Base = base

        cmds = [MockCommand("G0", Z=10.0), MockCommand("G1", X=5.0, Y=5.0, F=1000), MockCommand("M5")]
        base = Obj("Profile", "Profile", cmds)
        dressup = Obj("Tags", "Tags", cmds, base=base)
        gcode = freeshapeoko_grbl_post.export([dressup, base], "-", "--metric")
        self.assertEqual(gcode.count("; Operation: Tags"), 1)
        self.assertEqual(gcode.count("; Operation: Profile"), 0)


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
