"""Offscreen GUI check: every FreeShapeoko toolbar / menu / Draw / Edit command's icon renders.

  QT_QPA_PLATFORM=offscreen /Applications/FreeCAD.app/Contents/MacOS/FreeCAD tests/gui_icons_check.py

Loads each command's Pixmap with QIcon, renders it at 16/24/32/64 px and checks the pixmap is not
empty and not fully transparent. Also writes a contact sheet to $FS_ICONS_OUT/sheet.png.
Results: $FS_ICONS_OUT/icons.out (FS_ICONS_OUT defaults to /tmp/fs_icons; set it to keep parallel runs apart)
"""
import os
import sys
import traceback
OUT = os.environ.get("FS_ICONS_OUT") or "/tmp/fs_icons"
os.makedirs(OUT, exist_ok=True)
LOG = open(os.path.join(OUT, "icons.out"), "w")


def P(*a):
    LOG.write(" ".join(str(x) for x in a) + "\n"); LOG.flush()


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
# FreeCAD has already loaded the installed workbench; drop every module that came from it (or another
# checkout) so this checkout's own modules are imported, not stale copies (e.g. an older cam_ops)
for _m in [k for k in list(sys.modules) if k.split(".")[0] in ("commands", "machine", "freeshapeoko_path")]:
    del sys.modules[_m]
for _k, _mod in list(sys.modules.items()):
    _f = getattr(_mod, "__file__", None) or ""
    if ("FreeShapeoko" in _f or "freeshapeoko" in _f) and not os.path.abspath(_f).startswith(ROOT + os.sep):
        del sys.modules[_k]
bad = []
try:
    import FreeCAD as App  # noqa: F401
    import FreeCADGui as Gui
    from PySide import QtGui
    app = QtGui.QApplication.instance()
    captured = {}
    orig = Gui.addCommand
    Gui.addCommand = lambda n, o, *a, **k: (captured.__setitem__(n, o), orig(n, o, *a, **k))[1]
    import commands
    Gui.addCommand = orig
    names = []
    for lst in (commands.get_toolbar_commands(), commands.get_menu_commands(),
                commands.get_draw_commands(), commands.get_edit_commands()):
        for n in lst:
            if n != "Separator" and n not in names and n not in ("FreeShapeoko_WizardsInTaskPanel", "FreeShapeoko_AutoCheckUpdates", "FreeShapeoko_About"):
                names.append(n)
    sizes = (16, 24, 32, 64)
    sheet = QtGui.QPixmap(len(sizes) * 80 + 260, len(names) * 72 + 8)
    sheet.fill(QtGui.QColor("#e8e8e8"))
    pa = QtGui.QPainter(sheet)
    for row, n in enumerate(names):
        path = captured[n].GetResources().get("Pixmap")
        icon = QtGui.QIcon(path)
        ok = os.path.isfile(path) and not icon.isNull()
        x = 4
        for s in sizes:
            pm = icon.pixmap(s, s)
            img = pm.toImage().convertToFormat(QtGui.QImage.Format.Format_ARGB32)
            opaque = sum(1 for yy in range(img.height()) for xx in range(img.width())
                         if QtGui.qAlpha(img.pixel(xx, yy)) > 0)
            if pm.isNull() or opaque < s * s * 0.03:
                ok = False
            pa.drawPixmap(x, row * 72 + 4, pm)
            x += 80
        pa.setPen(QtGui.QColor("#222222"))
        pa.drawText(x, row * 72 + 40, "{}  ({})".format(n.replace("FreeShapeoko_", ""), os.path.basename(path)))
        P("ok  " if ok else "FAIL", n, os.path.basename(path))
        if not ok:
            bad.append(n)
    pa.end()
    sheet.save(os.path.join(OUT, "sheet.png"))
    P("commands checked:", len(names), "bad:", bad or "none")
except Exception:
    P(traceback.format_exc()); bad.append("exception")
P("ICONS", "ALL RENDER" if not bad else "FAILED {}".format(bad)); P("DONE"); LOG.close(); os._exit(0)
