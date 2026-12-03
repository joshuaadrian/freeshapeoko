"""Render the screenshots used by the docs site (docs/assets/screens) with real widgets, offscreen.

  FS_ROOT=<checkout> FS_OUT=/tmp/fsdocs QT_QPA_PLATFORM=offscreen \\
    /Applications/FreeCAD.app/Contents/MacOS/FreeCAD tests/gui_docs_shots.py

Nothing is mocked up: toolbars are real QToolBars filled from the add-on's own command lists and icons,
dialogs and panels are the add-on's own widgets opened on a small demo job. Offscreen GL cannot paint the
3D view, so shots show panels and dialogs, never the 3D scene. Also dumps every registered command's
menu text and tooltip to commands.json (the reference pages are checked against it).
Never touches a serial port or your settings (machine settings go to a temp file).
"""
import json
import os
import sys
import traceback

OUT = os.environ.get("FS_OUT", "/tmp/fsdocs")
os.makedirs(OUT, exist_ok=True)
LOG = open(os.path.join(OUT, "shots.out"), "w")
import faulthandler  # noqa: E402
faulthandler.dump_traceback_later(100, repeat=True, file=LOG)


def P(*a):
    LOG.write(" ".join(str(x) for x in a) + "\n")
    LOG.flush()


ROOT = os.environ.get("FS_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for _m in [k for k in list(sys.modules) if k.split(".")[0] in (
        "commands", "machine", "freeshapeoko_path", "cam_ops", "vcarve", "relief", "feeds_speeds", "fonts",
        "units_manager", "tiling", "post_settings", "machine_profiles", "accessories", "updater")]:
    del sys.modules[_m]

import freeshapeoko_path  # noqa: E402
freeshapeoko_path._mod_path = ROOT        # icons and resources from this checkout, not the installed copy

import FreeCAD as App  # noqa: E402
import FreeCADGui as Gui  # noqa: E402
from PySide import QtCore, QtGui, QtWidgets  # noqa: E402

app = QtWidgets.QApplication.instance()
app.processEvents = lambda *a, **k: None   # offscreen event loops can stall; grab() lays widgets out itself
Gui.getMainWindow().findChild(QtWidgets.QMdiArea).hide()
SHOTS = os.path.join(OUT, "screens")
os.makedirs(SHOTS, exist_ok=True)
TOTAL = {"n": 0}


def save(widget, name, width=None):
    """Grab a widget (laid out at its natural size, or `width`) to screens/<name>.png."""
    widget.ensurePolished()
    if width:
        widget.resize(width, max(widget.sizeHint().height(), 50))
    else:
        widget.adjustSize()
    app.processEvents()
    pm = widget.grab()
    ok = pm.save(os.path.join(SHOTS, name + ".png"))
    TOTAL["n"] += 1
    P("shot", name, ok, pm.width(), pm.height())
    return ok


# ---- light theme, as the workbench applies it ---------------------------------------------------------
try:
    qss = os.path.join(ROOT, "Resources", "stylesheets", "freeshapeoko_light.qss")
    app.setStyleSheet(open(qss, encoding="utf-8").read())
    P("light theme applied; docs at start:", list(App.listDocuments()), "argv", sys.argv)
except Exception:
    P("theme FAIL", traceback.format_exc())

# ---- settings stay out of the user's files ------------------------------------------------------------
try:
    from machine import settings as _ms
    _ms._path = os.path.join(OUT, "settings.json")
    if os.path.exists(_ms._path):
        os.remove(_ms._path)
except Exception:
    P("settings redirect FAIL", traceback.format_exc())

import commands  # noqa: E402
import cam_ops  # noqa: E402
P("docs after imports:", list(App.listDocuments()))

# ---- command dump -------------------------------------------------------------------------------------
info = {}
try:
    for name in sorted(Gui.listCommands()):
        if not name.startswith("FreeShapeoko_"):
            continue
        d = Gui.Command.get(name).getInfo()
        info[name] = {"menu": d.get("menuText", ""), "tip": d.get("toolTip", ""), "pixmap": d.get("pixmap", "")}
    lists = {k: [n for n in getattr(commands, "get_%s_commands" % k)()] for k in ("draw", "edit", "toolbar", "menu")}
    json.dump({"commands": info, "lists": lists}, open(os.path.join(OUT, "commands.json"), "w"), indent=1)
    P("commands", len(info), {k: len(v) for k, v in lists.items()})
except Exception:
    P("dump FAIL", traceback.format_exc())
    lists = {}


# ---- toolbars (real QToolBar, real icons and tooltips) -------------------------------------------------
def toolbar_shot(title, names, fname, icon=32, per_row=19):
    """One image; toolbars longer than per_row buttons wrap onto a second bar underneath."""
    names = [n for n in names]
    rows, cur = [], []
    for n in names:
        cur.append(n)
        if len([x for x in cur if x != "Separator"]) >= per_row:
            rows.append(cur)
            cur = []
    if cur:
        rows.append(cur)
    holder = QtWidgets.QWidget()
    lay = QtWidgets.QVBoxLayout(holder)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(0)
    for r in rows:
        tb = QtWidgets.QToolBar(title)
        tb.setIconSize(QtCore.QSize(icon, icon))
        tb.setToolButtonStyle(QtCore.Qt.ToolButtonIconOnly)
        shown = 0
        for n in r:
            if n == "Separator":
                tb.addSeparator()
                continue
            c = info.get(n)
            if not c:
                P("toolbar: unregistered", n)
                continue
            a = QtGui.QAction(QtGui.QIcon(c["pixmap"]), c["menu"], tb)
            a.setToolTip(c["tip"])
            tb.addAction(a)
            shown += 1
        tb.setMinimumWidth(shown * (icon + 10) + len([x for x in r if x == "Separator"]) * 12 + 60)
        lay.addWidget(tb)
    holder.setMinimumWidth(per_row * (icon + 10) + 120)
    save(holder, fname)


try:
    toolbar_shot("FreeShapeoko Draw", lists["draw"], "toolbar-draw")
    toolbar_shot("FreeShapeoko Edit", lists["edit"], "toolbar-edit")
    toolbar_shot("FreeShapeoko Tools", lists["toolbar"], "toolbar-tools")
except Exception:
    P("toolbar FAIL", traceback.format_exc())


def _rest():
    # ---- demo job ------------------------------------------------------------------------------------------
    import Part  # noqa: E402
    from commands.new_project import NewProjectCommand  # noqa: E402

    _pe = App.Console.PrintError

    def _log_err(msg, *a):
        P("CONSOLE ERROR", msg.rstrip()[:200], traceback.format_exc()[-900:])
        return _pe(msg, *a)

    App.Console.PrintError = _log_err

    doc = App.newDocument("Demo")
    App.setActiveDocument(doc.Name)
    try:
        Gui.setActiveDocument(doc.Name)
    except Exception as _e:
        P("Gui.setActiveDocument", _e)
    P("active doc", App.ActiveDocument.Name if App.ActiveDocument else None, "docs", list(App.listDocuments()))
    job = NewProjectCommand()._create_job_with_stock(doc, {"length": 300, "width": 200, "height": 19})

    def sketch(name, segs=None, circle=None):
        sk = doc.addObject("Sketcher::SketchObject", name)
        for a, b in segs or []:
            sk.addGeometry(Part.LineSegment(App.Vector(*a, 0), App.Vector(*b, 0)))
        if circle:
            sk.addGeometry(Part.Circle(App.Vector(circle[0], circle[1], 0), App.Vector(0, 0, 1), circle[2]))
        return sk

    def rect_segs(x0, y0, x1, y1):
        p = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        return [(p[i], p[(i + 1) % 4]) for i in range(4)]

    board = sketch("Board", rect_segs(20, 20, 140, 100))
    ring = sketch("Ring", circle=(210, 60, 40))
    hole = sketch("Hole", circle=(210, 60, 15))
    tri = sketch("Tri", [((30, 130), (120, 130)), ((120, 130), (75, 190)), ((75, 190), (30, 130))])
    cam_ops.make_text(doc, "HELLO", 30.0, cam_ops.default_font(), 150, 140)
    doc.recompute()
    P("demo objects", [o.Name for o in doc.Objects][:12])

    # ---- capture every dialog a command opens ----------------------------------------------------------------
    CUR = {"name": None, "n": 0}
    LOGMSG = []

    def fake_exec(self, *a, **k):
        CUR["n"] += 1
        nm = CUR["name"] or "dialog"
        if CUR["n"] > 1:
            nm += "-%d" % CUR["n"]
        try:
            self.ensurePolished()
            self.adjustSize()
            for w in (self.sizeHint().width(), ):
                if self.width() < w:
                    self.resize(w, self.height())
            app.processEvents()
            grow = 0                                            # wrapped labels (warnings) must not be clipped
            for lab in self.findChildren(QtWidgets.QLabel):
                if lab.wordWrap() and lab.isVisible() and lab.hasHeightForWidth():
                    grow += max(0, lab.heightForWidth(lab.width()) - lab.height())
            if grow:
                self.resize(self.width(), self.height() + grow)
            app.processEvents()
            pm = self.grab()
            pm.save(os.path.join(SHOTS, nm + ".png"))
            TOTAL["n"] += 1
            P("dialog", nm, repr(self.windowTitle()), pm.width(), pm.height())
        except Exception:
            P("dialog grab FAIL", nm, traceback.format_exc())
        return 0

    for cls in (QtWidgets.QDialog, QtWidgets.QMessageBox, QtWidgets.QInputDialog, QtWidgets.QFileDialog):
        cls.exec_ = fake_exec
        cls.exec = fake_exec
    QtWidgets.QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: ("", ""))
    QtWidgets.QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: ("", ""))
    QtWidgets.QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: "")
    QtWidgets.QInputDialog.getText = staticmethod(lambda *a, **k: ("", False))
    QtWidgets.QMessageBox.question = staticmethod(lambda *a, **k: (LOGMSG.append(("Q", a[1:3])), QtGui.QMessageBox.No)[1])
    QtWidgets.QMessageBox.information = staticmethod(lambda *a, **k: LOGMSG.append(("I", a[1:3])))
    QtWidgets.QMessageBox.warning = staticmethod(lambda *a, **k: LOGMSG.append(("W", a[1:3])))
    QtWidgets.QMessageBox.critical = staticmethod(lambda *a, **k: LOGMSG.append(("C", a[1:3])))

    def select(*objs):
        Gui.Selection.clearSelection()
        for o in objs:
            Gui.Selection.addSelection(o)

    def open_cmd(cmd, shot, objs=()):
        CUR["name"], CUR["n"] = shot, 0
        del LOGMSG[:]
        select(*objs)
        try:
            Gui.runCommand(cmd)
        except Exception:
            P("cmd FAIL", cmd, traceback.format_exc()[-500:])
        P("cmd", cmd, "dialogs:", CUR["n"], "msgs:", LOGMSG[:3])

    import updater  # noqa: E402
    updater.current_branch = lambda path=None: "main"      # the docs show the usual install, not a dev worktree
    P("updater", updater.__file__, sys.modules["commands.update_command"].updater is updater, updater.version_string())

    CASES = [
        ("FreeShapeoko_NewProject", "new-project", ()),
        ("FreeShapeoko_Pocket", "wizard-pocket", (board,)),
        ("FreeShapeoko_Contour", "wizard-contour", (board,)),
        ("FreeShapeoko_VCarveWizard", "wizard-vcarve", (ring, hole)),
        ("FreeShapeoko_FlatVCarve", "wizard-flat-vcarve", (ring, hole)),
        ("FreeShapeoko_VCarveWizard", "wizard-vcarve-stepped", (ring, hole)),
        ("FreeShapeoko_Inlay", "wizard-inlay", (ring, hole)),
        ("FreeShapeoko_Chamfer", "wizard-chamfer", (board,)),
        ("FreeShapeoko_Texture", "wizard-texture", (board,)),
        ("FreeShapeoko_Adaptive", "wizard-adaptive", (board,)),
        ("FreeShapeoko_Drilling", "wizard-drilling", ()),
        ("FreeShapeoko_Relief", "wizard-relief", (ring,)),
        ("FreeShapeoko_ApplyTemplate", "dialog-apply-template", (board, tri)),
        ("FreeShapeoko_Components3D", "dialog-3d-components", ()),
        ("FreeShapeoko_TextOnPath", "wizard-text-on-path", (ring,)),
        ("FreeShapeoko_TraceImage", "wizard-trace-image", ()),
        ("FreeShapeoko_Nest", "dialog-nest", (board, tri)),
        ("FreeShapeoko_RotarySetup", "dialog-rotary", ()),
        ("FreeShapeoko_TwoSided", "dialog-two-sided", (board,)),
        ("FreeShapeoko_PostSettings", "dialog-post-settings", ()),
        ("FreeShapeoko_TiledPost", "dialog-tiled-post", ()),
        ("FreeShapeoko_ManageProfiles", "dialog-machine-profiles", ()),
        ("FreeShapeoko_ShareSettings", "dialog-share", ()),
        ("FreeShapeoko_Layers", "dialog-layers", ()),
        ("FreeShapeoko_StockGrid", "dialog-grid-rulers", ()),
        ("FreeShapeoko_Materials", "dialog-materials", ()),
        ("FreeShapeoko_ToolWear", "dialog-tool-wear", ()),
        ("FreeShapeoko_ImportC2D", "dialog-import-c2d", ()),
        ("FreeShapeoko_ImportArtwork", "dialog-import-artwork", ()),
        ("FreeShapeoko_CheckUpdates", "dialog-updates", ()),
        ("FreeShapeoko_Move", "edit-move", (board,)),
        ("FreeShapeoko_Rotate", "edit-rotate", (board,)),
        ("FreeShapeoko_Mirror", "edit-mirror", (board,)),
        ("FreeShapeoko_Align", "edit-align", (board, tri)),
        ("FreeShapeoko_Offset", "edit-offset", (board,)),
        ("FreeShapeoko_Array", "edit-array", (board,)),
        ("FreeShapeoko_Boolean", "edit-boolean", (board, tri)),
        ("FreeShapeoko_Join", "edit-join", (board,)),
        ("FreeShapeoko_RoundCorners", "edit-round-corners", (board,)),
    ]

    # the Draw tools open a task panel instead of a dialog: grab its form

    def grab_panel(panel):
        try:
            form = panel.form
            form.ensurePolished()
            form.resize(max(form.sizeHint().width(), 320), form.sizeHint().height())
            pm = form.grab()
            pm.save(os.path.join(SHOTS, CUR["name"] + ".png"))
            TOTAL["n"] += 1
            P("panel", CUR["name"], pm.width(), pm.height())
        except Exception:
            P("panel grab FAIL", CUR["name"], traceback.format_exc()[-300:])
        CUR["n"] += 1

    import commands.draw_tools as _dt

    class _Ctl:
        def __getattr__(self, n):
            return getattr(Gui.Control, n)
        showDialog = staticmethod(grab_panel)

    class _GuiProxy:
        Control = _Ctl()

        def __getattr__(self, n):
            return getattr(Gui, n)
    _dt.Gui = _GuiProxy()
    for cmd, shot in [("FreeShapeoko_DrawRect", "draw-rectangle"), ("FreeShapeoko_DrawCircle", "draw-circle"),
                      ("FreeShapeoko_DrawPolygon", "draw-polygon"), ("FreeShapeoko_DrawStar", "draw-star"),
                      ("FreeShapeoko_DrawPolyline", "draw-polyline"), ("FreeShapeoko_DrawArc", "draw-arc"),
                      ("FreeShapeoko_AddText", "draw-add-text")]:
        CASES.append((cmd, shot, ()))
    import threading  # noqa: E402
    skip = set(os.environ.get("FS_SKIP", "").split(","))
    only = set(x for x in os.environ.get("FS_ONLY", "").split(",") if x)
    for cmd, shot, objs in CASES:
        if shot in skip or (only and shot not in only):
            continue
        P("START", cmd)
        if shot == "dialog-layers":
            import layers as _ly
            import guides as _gd
            try:                               # two layers and two guides on the demo, removed afterwards
                _l1 = _ly.create_layer(doc, "Cutout")
                _ly.move_to_layer([board, tri], _l1)
                _l2 = _ly.create_layer(doc, "V-carve")
                _ly.move_to_layer([ring, hole], _l2)
                _ly.set_locked(_l1, True)
                _gd.add_guide(doc, "x", 150.0)
                _gd.add_guide(doc, "y", 100.0)
                CUR["cleanup"] = lambda: ([_ly.delete_layer(x) for x in (_l1, _l2)], _gd.clear_guides(doc))
            except Exception:
                P("layers setup FAIL", traceback.format_exc()[-500:])
        if shot == "dialog-apply-template":
            import templates as _tp
            try:                               # a saved template, without leaving its toolpaths in the demo
                ops = [cam_ops.create_pocket(job, [board], cam_ops.find_tool("201"), 3.0, name="Pocket")[0],
                       cam_ops.create_profile(job, [tri], cam_ops.find_tool("201"), 6.0, name="Cutout")[0]]
                _tp.save(_tp.capture(job, "Coaster: pocket and cutout", "1/4 in end mill"))
                for o in ops:
                    job.Proxy.removeOperation(o) if hasattr(job.Proxy, "removeOperation") else None
                    doc.removeObject(o.Name)
                doc.recompute()
            except Exception:
                P("template setup FAIL", traceback.format_exc()[-500:])
        if shot == "dialog-3d-components":
            import relief as _rl
            try:
                _rl.create_relief(job, [ring], kind="dome", height=8.0, combine="merge")
                _rl.create_relief(job, [hole], kind="revolve", height=4.0, revolve_profile="cove", combine="add")
            except Exception:
                P("relief setup FAIL", traceback.format_exc()[-500:])
        wd = threading.Timer(150, lambda c=cmd: (P("HANG", c), LOG.flush(), os._exit(3)))
        wd.start()
        if shot == "wizard-vcarve-stepped":
            # remembered settings stand in for typing: 0.5 in deep with a #301 (deeper than its cone)
            import vcarve as _vc
            _vc.save_last({"use_max_depth": True, "max_depth": 12.7, "clear_flats": True, "flat_tool": "201",
                           "wall_stepdown": 0.99, "finishing_pass": True})
        open_cmd(cmd, shot, objs)
        if shot == "wizard-vcarve-stepped":
            _vc.clear_last()
        wd.cancel()
        if CUR.get("cleanup"):
            try:
                CUR.pop("cleanup")()
            except Exception:
                P("cleanup FAIL", traceback.format_exc()[-300:])

    P("PHASE2 DONE", TOTAL["n"])
    _dt.Gui = Gui

    # ---- toolpaths on the demo job, then Simulate, Setup Sheet, Export, Workflow Guide ----------------------
    import tempfile  # noqa: E402
    import Path.Preferences as _pp  # noqa: E402
    _macro = tempfile.mkdtemp(prefix="fs_macro_")
    os.symlink(os.path.join(ROOT, "post", "freeshapeoko_grbl_post.py"), os.path.join(_macro, "freeshapeoko_grbl_post.py"))
    _pp.macroFilePath = lambda: _macro + "/"
    ASSETS = os.path.join(OUT, "examples")
    os.makedirs(ASSETS, exist_ok=True)
    try:
        cam_ops.create_pocket(job, [board], cam_ops.find_tool("201"), 3.0, name="Pocket the board")
        cam_ops.create_profile(job, [board], cam_ops.find_tool("102"), 6.0, side="Outside", name="Cut out the board")
        doc.recompute()
        P("ops", [o.Label for o in job.Operations.Group])
    except Exception:
        P("ops FAIL", traceback.format_exc()[-600:])

    try:
        import setup_sheet
        info_s = setup_sheet.collect(job)
        html_text = setup_sheet.render_html(info_s, "in")
        open(os.path.join(ASSETS, "demo-setup-sheet.html"), "w", encoding="utf-8").write(html_text)
        tb = QtWidgets.QTextBrowser()
        tb.setHtml(html_text)
        tb.resize(900, 700)
        tb.document().setTextWidth(880)
        tb.resize(900, int(tb.document().size().height()) + 30)
        save(tb, "setup-sheet", width=900)
    except Exception:
        P("setup sheet FAIL", traceback.format_exc()[-600:])

    try:
        import carbide_motion
        path, info_c = carbide_motion.export(job, os.path.join(ASSETS, "demo-carbide-motion.nc"))
        P("export", path, len(info_c["ops"]))
    except Exception:
        P("export FAIL", traceback.format_exc()[-600:])

    try:
        from commands.workflow_panel import WorkflowPanel
        wp = WorkflowPanel()
        wp.refresh()
        save(wp, "workflow-guide", width=420)
    except Exception:
        P("workflow FAIL", traceback.format_exc()[-600:])

    try:
        import commands.simulate_panel as sp
        panel = sp.open_panel()
        panel._to_end()
        save(panel, "simulate-panel", width=460)
        P("sim header", panel.header.text().replace("\n", " | "), panel.total_label.text())
    except Exception:
        P("simulate FAIL", traceback.format_exc()[-600:])

    P("PHASE3 DONE", TOTAL["n"])


try:
    _rest()
except Exception:
    P("FATAL", traceback.format_exc())
LOG.close()
os._exit(0)
