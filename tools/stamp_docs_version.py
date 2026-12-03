#!/usr/bin/env python3
"""Write the current version (freeshapeoko_version.py) into the docs and README, and build the changelog page.

    python3 tools/stamp_docs_version.py          # update the files
    python3 tools/stamp_docs_version.py --check  # exit 1 if anything is out of date (tests/test_version.py)

- Docs pages carry the version in two places, between <!--ver--> and <!--/ver--> markers: the header link
  next to the brand, and the footer line.
- The README has a shields.io badge and a <!--ver--> marker in its features section.
- docs/changelog.html is generated from CHANGELOG.md (never edit it by hand).
Run it after bumping the version or editing CHANGELOG.md.
"""

# SPDX-License-Identifier: LGPL-2.1-or-later

import glob
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from freeshapeoko_version import __version__, RELEASE_DATE  # noqa: E402

BADGE_RE = re.compile(r"(img\.shields\.io/badge/version-)[^-]+(-blue)")


def stamp_html(text):
    """Header link, body mentions and the footer line: everything between <!--ver--> markers."""
    body, sep, foot = text.partition("<footer>")
    body = re.sub(r"<!--ver-->.*?<!--/ver-->", "<!--ver-->v%s<!--/ver-->" % __version__, body, flags=re.S)
    foot = re.sub(r"<!--ver-->.*?<!--/ver-->",
                  "<!--ver-->FreeShapeoko %s, released %s.<!--/ver-->" % (__version__, RELEASE_DATE), foot, count=1,
                  flags=re.S)
    return body + sep + foot


def stamp_readme(text):
    out = BADGE_RE.sub(lambda m: "%s%s%s" % (m.group(1), __version__, m.group(2)), text)
    return re.sub(r"<!--ver-->.*?<!--/ver-->", "<!--ver-->%s<!--/ver-->" % __version__, out)


# --- CHANGELOG.md -> docs/changelog.html -------------------------------------------------------------

def _inline(text, refs):
    text = (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)

    def link(m):
        label, target = m.group(1), m.group(2) or refs.get(m.group(1), "")
        return '<a href="%s">%s</a>' % (target, label) if target else m.group(0)
    text = re.sub(r"\[([^\]]+)\](?:\(([^)]+)\)|\[\])?", link, text)
    return text


def changelog_body(md):
    """Small Markdown subset used by CHANGELOG.md: #/##/### headings, bullets (with indented continuation),
    paragraphs, `code`, **bold**, [text](url) and [Ref]: url definitions."""
    refs = dict(re.findall(r"^\[([^\]]+)\]:\s*(\S+)\s*$", md, re.M))
    lines = [ln for ln in md.splitlines() if not re.match(r"^\[[^\]]+\]:\s*\S+\s*$", ln)]
    out, para, items = [], [], []

    def flush():
        if para:
            out.append("<p>%s</p>" % _inline(" ".join(para), refs))
            para.clear()
        if items:
            out.append("<ul>\n%s\n</ul>" % "\n".join("<li>%s</li>" % _inline(" ".join(i), refs) for i in items))
            items.clear()
    for ln in lines:
        m = re.match(r"^(#{1,3})\s+(.*)$", ln)
        if m:
            flush()
            level = len(m.group(1))
            title = m.group(2)
            if level == 1:
                continue                      # the page has its own h1
            hid = re.sub(r"[^a-z0-9.]+", "-", re.sub(r"\[|\]", "", title).lower()).strip("-")
            out.append('<h%d id="%s">%s</h%d>' % (level, hid, _inline(title, refs), level))
        elif ln.startswith("- "):
            if para:
                flush()
            items.append([ln[2:].strip()])
        elif ln.startswith("  ") and items:
            items[-1].append(ln.strip())
        elif not ln.strip():
            flush()
        else:
            if items:
                flush()
            para.append(ln.strip())
    flush()
    return "\n".join(out)


def page_shell(title, description, body, current):
    """docs/contributing.html's header and footer around a new body (so every page shares one template)."""
    with open(os.path.join(ROOT, "docs", "contributing.html"), encoding="utf-8") as f:
        src = f.read()
    head, rest = src.split('<main id="main">', 1)
    tail = rest.split("</main>", 1)[1]
    head = re.sub(r"<title>.*?</title>", "<title>%s - FreeShapeoko</title>" % title, head, flags=re.S)
    head = re.sub(r'(<meta name="description" content=")[^"]*', r"\g<1>" + description, head)
    head = head.replace(' aria-current="page"', "")
    if current:
        head = head.replace('<a href="%s">' % current, '<a href="%s" aria-current="page">' % current, 1)
    return head + '<main id="main">\n' + body + "\n</main>" + tail


def changelog_page():
    with open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf-8") as f:
        md = f.read()
    body = ('<h1>Changelog</h1>\n<p class="lead">What changed in each FreeShapeoko version. Current version: '
            '<strong><!--ver-->v%s<!--/ver--></strong>, released %s.</p>\n'
            '<p>The same list is in <a href="https://github.com/joshuaadrian/freeshapeoko/blob/main/CHANGELOG.md">'
            'CHANGELOG.md</a>. To see your own version, open FreeShapeoko \u2192 About FreeShapeoko. '
            'How releases are made: <a href="release-process.html">release process</a>.</p>\n'
            % (__version__, RELEASE_DATE)) + changelog_body(md)
    return stamp_html(page_shell("Changelog", "FreeShapeoko release notes: what changed in each version.",
                                 body, "changelog.html"))


def targets():
    for path in sorted(glob.glob(os.path.join(ROOT, "docs", "*.html"))):
        if os.path.basename(path) != "changelog.html":
            yield path, stamp_html
    yield os.path.join(ROOT, "README.md"), stamp_readme


def main(argv):
    check = "--check" in argv
    stale = []
    page = os.path.join(ROOT, "docs", "changelog.html")
    new_page = changelog_page()
    old_page = open(page, encoding="utf-8").read() if os.path.exists(page) else ""
    if new_page != old_page:
        stale.append("docs/changelog.html")
        if not check:
            with open(page, "w", encoding="utf-8") as f:
                f.write(new_page)
    for path, fn in targets():
        with open(path, encoding="utf-8") as f:
            old = f.read()
        new = fn(old)
        if new != old:
            stale.append(os.path.relpath(path, ROOT))
            if not check:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(new)
    if stale:
        print(("out of date: " if check else "updated: ") + ", ".join(stale))
    return 1 if (check and stale) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
