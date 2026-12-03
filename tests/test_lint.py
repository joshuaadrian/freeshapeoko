"""Lint guard: CI lint is strict, and the code passes flake8 with the repo's .flake8 settings.

The flake8 run is skipped when flake8 isn't installed for this Python (e.g. inside FreeCAD).
"""
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORKFLOW = os.path.join(ROOT, ".github", "workflows", "test.yml")


def _lint_step():
    with open(WORKFLOW, encoding="utf-8") as fh:
        text = fh.read()
    start = text.index("- name: Lint with flake8")
    rest = text[start + 1:]
    nxt = rest.find("\n    - name:")
    return text[start:start + 1 + nxt] if nxt >= 0 else text[start:]


def _have_flake8():
    try:
        import flake8  # noqa: F401
        return True
    except ImportError:
        return False


class TestLintSettings(unittest.TestCase):
    def test_config_exists(self):
        path = os.path.join(ROOT, ".flake8")
        self.assertTrue(os.path.isfile(path))
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("[flake8]", text)
        self.assertIn("max-line-length = 120", text)

    def test_ci_lint_is_strict(self):
        step = _lint_step()
        self.assertNotIn("--exit-zero", step)
        self.assertNotIn("continue-on-error", step)
        self.assertIn("flake8 . --count --select=E9,F63,F7,F82", step)
        self.assertIn("flake8 . --count --show-source --statistics", step)


@unittest.skipUnless(_have_flake8(), "flake8 not installed for this Python")
class TestFlake8Clean(unittest.TestCase):
    def _run(self, *args):
        res = subprocess.run([sys.executable, "-m", "flake8", "."] + list(args), cwd=ROOT,
                             capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_errors(self):
        self._run("--count", "--select=E9,F63,F7,F82", "--show-source", "--statistics")

    def test_everything(self):
        self._run("--count", "--show-source", "--statistics")


if __name__ == "__main__":
    unittest.main(verbosity=2)
