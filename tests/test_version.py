"""The version is written once (freeshapeoko_version.py) and everything else must agree with it.

Plain Python, no FreeCAD:  python3 tests/test_version.py
After bumping the version run  python3 tools/stamp_docs_version.py  to update the docs and the README badge.
"""
import glob
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import freeshapeoko_version as fv  # noqa: E402
import stamp_docs_version as stamp  # noqa: E402

SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


class VersionTests(unittest.TestCase):
    def test_constant_is_semver(self):
        self.assertRegex(fv.__version__, SEMVER)
        self.assertRegex(fv.RELEASE_DATE, r"^\d{4}-\d{2}-\d{2}$")
        self.assertEqual(fv.VERSION_TAG, "v" + fv.__version__)
        self.assertEqual(fv.version_tuple("v1.2.3"), (1, 2, 3))

    def test_package_xml_matches(self):
        xml = read("package.xml")
        self.assertEqual(re.search(r"<version>\s*([^<\s]+)\s*</version>", xml).group(1), fv.__version__)
        self.assertEqual(re.search(r"<date>\s*([^<\s]+)\s*</date>", xml).group(1), fv.RELEASE_DATE)

    def test_changelog_matches(self):
        md = read("CHANGELOG.md")
        self.assertIn("## [Unreleased]", md)
        heads = re.findall(r"^## \[(\d[^\]]*)\] - (\d{4}-\d{2}-\d{2})$", md, re.M)
        self.assertTrue(heads, "no released version in CHANGELOG.md")
        self.assertEqual(heads[0], (fv.__version__, fv.RELEASE_DATE), "newest changelog entry != current version")
        versions = [h[0] for h in heads]
        for v in versions:
            self.assertRegex(v, SEMVER)
            self.assertIn("[%s]: https://github.com/joshuaadrian/freeshapeoko/" % v, md)
        tuples = [fv.version_tuple(v) for v in versions]
        self.assertEqual(tuples, sorted(tuples, reverse=True), "changelog entries must be newest first")
        self.assertIn("[Unreleased]: https://github.com/joshuaadrian/freeshapeoko/compare/v%s...HEAD" % fv.__version__, md)
        for section in ("### Added", "### Changed", "### Fixed"):
            self.assertIn(section, md)

    def test_init_reads_the_constant(self):
        init = read("Init.py")
        self.assertIn("from freeshapeoko_version import __version__", init)
        self.assertNotRegex(init, r'__version__\s*=\s*"\d')

    def test_activation_line_shows_version(self):
        self.assertIn("freeshapeoko_version", read("InitGui.py"))
        self.assertIn("workbench activated", read("InitGui.py"))

    def test_docs_and_readme_stamped(self):
        pages = glob.glob(os.path.join(ROOT, "docs", "*.html"))
        self.assertTrue(pages)
        for page in pages:
            text = open(page, encoding="utf-8").read()
            self.assertIn('<a class="ver" href="changelog.html"><!--ver-->v%s<!--/ver--></a>' % fv.__version__, text,
                          os.path.basename(page))
            self.assertIn("FreeShapeoko %s, released %s." % (fv.__version__, fv.RELEASE_DATE), text,
                          os.path.basename(page))
        self.assertIn("badge/version-%s-blue" % fv.__version__, read("README.md"))
        self.assertTrue(os.path.exists(os.path.join(ROOT, "docs", "release-process.html")))

    def test_generated_files_are_current(self):
        """docs/changelog.html, the stamps and the README badge are what tools/stamp_docs_version.py writes."""
        self.assertEqual(stamp.main(["--check"]), 0, "run: python3 tools/stamp_docs_version.py")


if __name__ == "__main__":
    unittest.main(verbosity=2)
