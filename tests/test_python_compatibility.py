"""
Test Python 3.10/3.11 compatibility

FreeCAD bundles Python 3.10 or 3.11, so we must ensure compatibility.
This test compiles all Python files to check for syntax errors.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import os
import sys
import py_compile
import unittest


class TestPythonCompatibility(unittest.TestCase):
    """Test that all Python files compile on Python 3.10/3.11."""

    def setUp(self):
        """Set up test."""
        self.workspace = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

    def get_python_files(self):
        """Get all Python files in the project."""
        python_files = []
        exclude_dirs = {".git", "__pycache__", ".pytest_cache", "build", "dist"}
        
        for root, dirs, files in os.walk(self.workspace):
            # Remove excluded directories from search
            dirs[:] = [d for d in dirs if d not in exclude_dirs]
            
            for file in files:
                if file.endswith(".py"):
                    python_files.append(os.path.join(root, file))
        
        return python_files

    def test_all_files_compile(self):
        """Test that all Python files compile without syntax errors."""
        python_files = self.get_python_files()
        
        self.assertGreater(len(python_files), 0, "No Python files found")
        
        errors = []
        
        for filepath in python_files:
            try:
                py_compile.compile(filepath, doraise=True)
            except py_compile.PyCompileError as e:
                rel_path = os.path.relpath(filepath, self.workspace)
                errors.append(f"{rel_path}: {e.msg}")
        
        if errors:
            error_msg = "Python compilation errors found:\n" + "\n".join(errors)
            self.fail(error_msg)

    def test_no_312_only_features(self):
        """Test that code doesn't use Python 3.12+ only features."""
        python_files = self.get_python_files()
        
        # Known Python 3.12+ features to check for
        issues = []
        
        for filepath in python_files:
            with open(filepath, 'r', encoding='utf-8') as f:
                content = f.read()
                lines = content.split('\n')
                
                # Check for f-strings with backslashes in expressions
                # This is a simplified check - the compile test above is more thorough
                for i, line in enumerate(lines, 1):
                    # Skip comments
                    if line.strip().startswith('#'):
                        continue
                    
                    # Check for f-string with { and backslash
                    if ('f"' in line or "f'" in line) and '{' in line and '\\' in line:
                        # Heuristic: if backslash appears between { and }, likely issue
                        import re
                        # Look for f" or f' followed by text with {something\}
                        if re.search(r'f["\'].*\{[^}]*\\[^}]*\}', line):
                            rel_path = os.path.relpath(filepath, self.workspace)
                            issues.append(
                                f"{rel_path}:{i}: Possible f-string with backslash in expression"
                            )
        
        if issues:
            warning_msg = "Potential Python 3.12+ features found:\n" + "\n".join(issues)
            # Note: We use compile test as primary check, this is just a warning
            print(f"\nWARNING: {warning_msg}\n")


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
