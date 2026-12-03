"""FreeShapeoko version: the one place the version number is written in code.

SemVer (https://semver.org). While the major version is 0 the add-on is in initial development: a minor
bump adds features (and may change behaviour), a patch bump is fixes only. 1.0.0 is reserved for the first
release that has been verified on a real Shapeoko.

Keep these in sync when releasing (tests/test_version.py checks it): ``package.xml`` <version> and <date>,
the top entry of CHANGELOG.md, and the docs stamp (``python3 tools/stamp_docs_version.py``).
See docs/release-process.html.
"""

# SPDX-License-Identifier: LGPL-2.1-or-later

__version__ = "0.5.0"
RELEASE_DATE = "2026-12-03"
VERSION_TAG = "v" + __version__
REPO_URL = "https://github.com/joshuaadrian/freeshapeoko"


def version_tuple(text):
    """'0.5.0' -> (0, 5, 0). Pre-release / build suffixes are ignored. Returns None if it is not x.y.z."""
    import re
    m = re.match(r"^\s*v?(\d+)\.(\d+)\.(\d+)", str(text or ""))
    return tuple(int(g) for g in m.groups()) if m else None
