#!/usr/bin/env python3
"""
Runner script for integration tests under FreeCADCmd.

Usage: freecadcmd run_integration_tests.py
"""

import sys
import os

# Set up paths
test_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, test_dir)

# Import and run the test module
os.chdir(test_dir)
from tests import test_integration_freecad

# Run the tests
exit_code = test_integration_freecad.run_tests()
from tests import test_machine
exit_code = test_machine.run_tests() or exit_code
from tests import test_accessories
exit_code = test_accessories.run_tests() or exit_code
sys.exit(exit_code)
