#!/usr/bin/env python3
"""Check the docs' command tables against the commands FreeCAD really registered.

    FS_ROOT=$PWD FS_OUT=/tmp/fsdocs QT_QPA_PLATFORM=offscreen \\
        /Applications/FreeCAD.app/Contents/MacOS/FreeCAD tests/gui_docs_shots.py     # writes commands.json
    python3 tools/audit_docs_commands.py /tmp/fsdocs/commands.json

Prints every command in a menu or toolbar that has no row in any docs table, every row whose tooltip differs
from the command's, and every row that matches no command. Exit status 1 if anything is reported.
"""

# SPDX-License-Identifier: LGPL-2.1-or-later

import glob
import html
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALIASES = {"FreeShapeoko_NewJob"}      # kept registered for old toolbars and macros; in no menu on purpose


def doc_rows():
    rows = {}
    for page in sorted(glob.glob(os.path.join(ROOT, "docs", "*.html"))):
        text = open(page, encoding="utf-8").read()
        for m in re.finditer(r"<tr>(.*?)</tr>", text, re.S):
            th = re.search(r'<th scope="row">(.*?)</th>', m.group(1), re.S)
            if not th:
                continue
            tds = re.findall(r"<td[^>]*>(.*?)</td>", m.group(1), re.S)
            name = html.unescape(re.sub(r"<[^>]+>", "", th.group(1))).strip()
            tip = html.unescape(re.sub(r"<[^>]+>", "", tds[-1])).strip() if tds else ""
            rows.setdefault(name, []).append((os.path.basename(page), tip))
    return rows


def main(path):
    data = json.load(open(path))
    cmds, lists = data["commands"], data["lists"]
    # Qt writes a literal ampersand in a menu text as "&&"; the docs show it as "&"
    by_menu = {v["menu"].replace("&&", "&"): k for k, v in cmds.items()}
    rows = doc_rows()
    problems = 0
    listed = {n for names in lists.values() for n in names if n != "Separator"}
    for name in sorted(listed):
        if name not in cmds:
            print("registered nowhere:", name)
            problems += 1
            continue
        menu = cmds[name]["menu"].replace("&&", "&")
        if menu not in rows:
            print("no docs row:", name, "|", menu)
            problems += 1
            continue
        for page, tip in rows[menu]:
            if tip != cmds[name]["tip"]:
                print("tooltip differs:", page, menu, "\n  docs:", tip, "\n  code:", cmds[name]["tip"])
                problems += 1
    for name in rows:
        if name not in by_menu:
            print("docs row with no command:", name)
            problems += 1
    for name in sorted(set(cmds) - listed - ALIASES):
        print("registered but in no menu or toolbar:", name, "|", cmds[name]["menu"])
        problems += 1
    print("docs command audit:", "OK" if not problems else "%d problem(s)" % problems)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "/tmp/fsdocs/commands.json"))
