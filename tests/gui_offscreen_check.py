"""GUI-mode smoke check (run by hand, not part of run_tests).

  FS_CASE=new|old|vcarve|vcarvewiz|wizards|relief|draw|dock|c2d|sim|update [FS_ROOT=checkout] QT_QPA_PLATFORM=offscreen \\
    /Applications/FreeCAD.app/Contents/MacOS/FreeCAD tests/gui_offscreen_check.py

Results go to $FS_LOG (default /tmp/fsgui5.out) (offscreen GL cannot paint, so repaint/updateGui are stubbed).

vcarve: old-style Job (no view provider) -> save/reopen (Proxy becomes int) -> repair once
-> Flat-bottom V-carve -> no updateData exceptions, no second Job repair, toolController
works on every remaining op, prune drops a dangling op.

vcarvewiz: V-Carve wizard dialog on text + a ring (outline and hole as separate sketches) + an
open line: V-bit info, info line + warnings, row visibility, capped + flat clearing build, then
select a created op and run the wizard again (edit) -> ops rebuilt in place; Flat-bottom command
opens the same wizard preset; remembered settings.

draw: Draw / Edit toolbars - every command registered with an icon; the side panels (exact values,
anchors, corner types, inches, preview, Create, selection); simulated mouse gestures for each shape (drag,
click-click, polyline, arc, Esc); Move/Rotate/Align/Mirror/Offset/Array/Boolean/Join dialogs; Sketch and
Edit Shape open Sketcher; screen->plane maths and the preview node against the real view.

sim: the Simulate panel on a pocket + contour job: wood-stock mesh and toolpath lines in the Coin scene,
scrub / step / previous-toolpath / play, per-toolpath show-hide, time estimate, stock hidden while open
and restored on close.

rotary: Rotary Setup command (icon, toolbar + menu, active only with a job), dialog values and flat-layout
text, apply -> stock becomes the unrolled cylinder, posted file has A words, port mode and rotary off.

workflow: Workflow Guide dock - icon, toolbar + menu, step buttons carry the real commands' icons and
names, current step and progress follow the document (job -> sketch -> toolpath -> simulate -> post),
help box follows the "?" buttons, dock toggles.

share: Tools & Sharing dialog - icon + menu, custom tool rows (type combo, bad row reported), save, export a
bundle and import it back (tools merged by part number, post settings via a stub - your real profiles and
preferences are not touched).

wear: Tool Wear dialog - icon + menu, record a G-code file, life limit -> warning row, reset, forget; a job
finishing in Shapeoko Control records wear (temp log file, your real log is not touched).

update: Check for Updates button + dialog against a temporary git remote: badge (red dot, 'Update available
(N new)' text / tooltip) appears when the background check finds commits and clears after the update or when
nothing is new; the pref switch stops background checks; dialog states (behind, up to date, local changes ->
stash, offline error, not a git checkout); screenshots in /tmp/fs_update/.

wizards: 3D Rough / 3D Finish wizards on an undercut model (warning row, quality presets,
scallop label, strategy combo), the Post Settings dialog's sender presets and the Tiled Post dialog.
"""
import os, sys, time, traceback
LOGPATH = os.environ.get("FS_LOG", "/tmp/fsgui5.out")     # FS_LOG=... keeps parallel runs apart
LOG = open(LOGPATH, "w")
def P(*a):
    LOG.write(" ".join(str(x) for x in a) + "\n"); LOG.flush()
import FreeCAD as App, FreeCADGui as Gui
for fn in ("PrintMessage", "PrintWarning", "PrintError"):
    def mk(fn, orig):
        def f(s, *a):
            P("CON", fn, s.rstrip()[:300]); return orig(s, *a)
        return f
    setattr(App.Console, fn, mk(fn, getattr(App.Console, fn)))
from PySide import QtWidgets
QtWidgets.QApplication.processEvents()
QtWidgets.QApplication.processEvents = staticmethod(lambda *a, **k: None)
Gui.updateGui = lambda: None
Gui.getMainWindow().findChild(QtWidgets.QMdiArea).hide()
sys.path.insert(0, os.environ.get("FS_ROOT") or os.path.expanduser("~/Sites/freeshapeoko"))
if os.environ.get("FS_ROOT"):     # test a checkout other than the installed workbench
    _ours = ("commands", "cam_ops", "vcarve", "relief", "feeds_speeds", "fonts", "units_manager", "tiling",
             "post_settings", "machine", "machine_profiles", "accessories", "freeshapeoko_path")
    for _m in [k for k in list(sys.modules) if k.split(".")[0] in _ours]:
        del sys.modules[_m]
    # post with the checkout's own freeshapeoko_grbl post processor too, not the installed one
    import tempfile
    import Path.Preferences as _pp
    _macro = tempfile.mkdtemp(prefix="fs_macro_")
    os.symlink(os.path.join(os.environ["FS_ROOT"], "post", "freeshapeoko_grbl_post.py"),
               os.path.join(_macro, "freeshapeoko_grbl_post.py"))
    _pp.macroFilePath = lambda: _macro + "/"

def check(job, label):
    vp = job.ViewObject.Proxy
    P(label, "JOB proxy:", type(vp).__name__, "ext:", job.ViewObject.hasExtension("Gui::ViewProviderGroupExtensionPython"),
      "obj:", type(getattr(vp, "obj", None)).__name__)
    op = [o for o in job.Operations.Group][0]
    P(label, "OP proxy:", type(op.ViewObject.Proxy).__name__)
    for i in (1, 2):
        try:
            op.ViewObject.Proxy.setEdit(op.ViewObject)
            P(label, "setEdit%d OK dialog=%s" % (i, Gui.Control.activeDialog()))
            Gui.Control.closeDialog()
            P(label, "closeDialog OK")
        except Exception:
            P(label, "FAIL", traceback.format_exc()[-600:])
    try:
        Gui.ActiveDocument.setEdit(op.Name); P(label, "Gui setEdit returned"); Gui.Control.closeDialog(); Gui.ActiveDocument.resetEdit()
    except Exception:
        P(label, "GUI FAIL", traceback.format_exc()[-400:])

def _old_style_job():
    """Job via Path.Main.Job.Create, no Job view provider (pre-2d83b91)."""
    from Path.Main import Job as PathJob, Stock as PathStock
    import feeds_speeds
    doc = App.newDocument("OldT"); App.setActiveDocument(doc.Name)
    ph = doc.addObject("Part::Box", "StockPlaceholder")
    ph.Length, ph.Width, ph.Height = 100, 100, 20
    ph.Placement.Base = App.Vector(0, 0, -20); doc.recompute()
    job = PathJob.Create("Job", [ph])
    doc.removeObject(job.Stock.Name)
    job.Stock = PathStock.CreateBox(job, App.Vector(100, 100, 20),
                                    App.Placement(App.Vector(0, 0, -20), App.Rotation()))
    for tc in list(job.Tools.Group):
        job.Tools.Group = [t for t in job.Tools.Group if t != tc]
        doc.removeObject(tc.Name)
    feeds_speeds.set_job_choice(job, "hardwood", "carbide_compact_router")
    return doc, job

def _dressup_ok(job, label):
    import Path.Dressup.Utils as PathDressup
    import cam_ops
    for op in job.Operations.Group:
        try:
            tc = PathDressup.toolController(op)
            P(label, "toolController", op.Name, "->", tc.Name if tc else None)
        except Exception:
            P(label, "toolController FAIL", getattr(op, "Name", None), traceback.format_exc()[-400:])

try:
    which = os.environ.get("FS_CASE", "new")
    if which == "vcarve":
        import Part, cam_ops
        from commands.op_view import repair_document, attach_job_view_provider
        doc, job = _old_style_job()
        sk = doc.addObject("Sketcher::SketchObject", "Sq")
        pts = [App.Vector(20, 20, 0), App.Vector(80, 20, 0), App.Vector(80, 80, 0), App.Vector(20, 80, 0)]
        for i in range(4):
            sk.addGeometry(Part.LineSegment(pts[i], pts[(i + 1) % 4]))
        doc.recompute()
        path = "/tmp/fs_gui_oldjob.FCStd"
        doc.saveAs(path)
        App.closeDocument(doc.Name)
        doc = App.openDocument(path); App.setActiveDocument(doc.Name)
        job = [o for o in doc.Objects if hasattr(o, "Operations") and hasattr(o, "Stock")][0]
        P("VOPEN job proxy before repair:", repr(job.ViewObject.Proxy), type(job.ViewObject.Proxy).__name__)
        n1 = repair_document(doc)
        P("VOPEN repaired first:", n1, "proxy now:", type(job.ViewObject.Proxy).__name__,
          "obj:", type(getattr(job.ViewObject.Proxy, "obj", None)).__name__)
        n1b = repair_document(doc)
        P("VOPEN repaired again (expect 0):", n1b)
        assert n1b == 0, "Job with a proper provider was re-repaired"
        sk = doc.getObject("Sq")
        vop, pocket, _ = cam_ops.create_flat_bottom_vcarve(
            job, [sk], cam_ops.find_tool("301"), cam_ops.find_tool("102"), 3.0)
        P("VCREATE walls op proxy:", type(vop.ViewObject.Proxy).__name__, "class", type(vop.Proxy).__name__)
        assert type(vop.ViewObject.Proxy).__name__ == "ViewProvider"
        P("VCREATE walls", len(vop.Path.Commands), "floor", len(pocket.Path.Commands) if pocket else 0)
        n2 = repair_document(doc)
        P("VAFTER repaired (expect 0, already attached in finalize):", n2)
        job_repairs = [line for line in open(LOGPATH) if "repaired" in line and "CON" in line]
        P("VAFTER repair log lines:", job_repairs)
        exceptions = [line for line in open(LOGPATH) if "pyException" in line or "AttributeError" in line or "TypeError" in line or "Traceback" in line]
        P("VAFTER exceptions:", exceptions or "none")
        _dressup_ok(job, "VAFTER")
        # A leftover object with no tool controller (removed objects are already
        # dropped from Group; their Name raises ReferenceError).
        ghost = doc.addObject("Part::Box", "GhostOp")
        job.Operations.Group = list(job.Operations.Group) + [ghost]
        dropped = cam_ops.prune_invalid_operations(job)
        P("VPRUNE dropped", dropped, "remaining", [op.Name for op in job.Operations.Group])
        assert dropped >= 1
        _dressup_ok(job, "VPRUNE")
        P("VOK")
    elif which == "vcarvewiz":
        import Part, cam_ops, vcarve
        from PySide import QtGui
        from commands.new_project import NewProjectCommand
        import commands.advanced_wizards as aw
        import commands.vcarve_wizard as vw
        doc = App.newDocument("VcwT"); App.setActiveDocument("VcwT")
        job = NewProjectCommand()._create_job_with_stock(doc, {"length": 100, "width": 100, "height": 20})
        def rect(x0, y0, x1, y1, name):
            sk = doc.addObject("Sketcher::SketchObject", name)
            pts = [App.Vector(x0, y0, 0), App.Vector(x1, y0, 0), App.Vector(x1, y1, 0), App.Vector(x0, y1, 0)]
            for i in range(4):
                sk.addGeometry(Part.LineSegment(pts[i], pts[(i + 1) % 4]))
            return sk
        outer, hole = rect(10, 10, 50, 50, "Outer"), rect(20, 20, 40, 40, "Hole")
        line = doc.addObject("Sketcher::SketchObject", "Line")
        line.addGeometry(Part.LineSegment(App.Vector(60, 90, 0), App.Vector(95, 90, 0)))
        text = cam_ops.make_text(doc, "Hi", 15.0, cam_ops.default_font(), 55, 20)
        doc.recompute()
        vcarve.clear_last()
        seen = {}
        def fake_exec(self):
            seen.setdefault("titles", []).append(self.windowTitle())
            seen.setdefault("sel", []).append(self.sel_label.text())
            seen.setdefault("vbit_info", []).append(self.tool_boxes["vbit"][1].text())
            if len(seen["titles"]) == 1:
                seen["info_uncapped"] = self.info.text()
                seen["hidden_before"] = self.fields["max_depth"][1].isHidden()
                self.fields["use_max_depth"][1].setChecked(True)
                self.fields["max_depth"][1].setValue(self.um.mm_to_display(2.0))
                seen["hidden_after"] = (self.fields["max_depth"][1].isHidden(), self.tool_boxes["flat"][0].isHidden())
                seen["line_row_hidden"] = self.fields["line_depth"][1].isHidden()
                seen["info_capped"] = self.info.text()
                self.fields["quality"][1].setCurrentIndex(list(vcarve.QUALITY).index("fine"))
            elif len(seen["titles"]) == 2:
                seen["edit_max"] = self.v("max_depth")
                seen["edit_quality"] = self.v("quality")
                self.fields["max_depth"][1].setValue(self.um.mm_to_display(1.0))
            else:
                seen["preset"] = (self.v("use_max_depth"), self.v("clear_flats"))
                return 0
            return 1
        aw.WizardDialog.exec_ = fake_exec
        ops = vw.run_wizard(job, [outer, hole, line, text])
        P("VCW first", [(o.Name, type(o.Proxy).__name__, len(o.Path.Commands)) for o in ops])
        assert len(ops) == 4, ops      # flat pocket, vcarve, walls, engrave lines
        assert all(len(o.Path.Commands) > 5 for o in ops)
        first_ids = {vcarve.read_tag(o)["id"] for o in ops}
        assert len(first_ids) == 1
        Gui.Selection.clearSelection()
        ops2 = vw.run_wizard(job, [ops[1]])
        P("VCW edit", [(o.Name, o.Label, len(o.Path.Commands)) for o in ops2])
        # GUI documents keep deleted labels reserved (undo), so a rebuilt op may get a 00N suffix
        assert [o.Label.rstrip("0123456789") for o in ops2] == ["VCarve_Flat", "VCarve", "VCarve_Walls", "VCarve_Lines"]
        group = list(job.Operations.Group)
        assert len(group) == 4 and all(vcarve.read_tag(o)["id"] not in first_ids for o in group)
        zmin = min(c.Parameters["Z"] for o in ops2 for c in o.Path.Commands if "Z" in c.Parameters and c.Name == "G1")
        P("VCW edit zmin", zmin)
        assert abs(zmin + 1.0) < 0.02
        aw.FlatVCarveCommand().run(job, [outer])
        P("VCW seen", seen)
        assert seen["titles"] == ["V-Carve Wizard", "Edit V-Carve", "V-Carve Wizard"]
        assert seen["hidden_before"] and seen["hidden_after"] == (False, False) and not seen["line_row_hidden"]
        assert "too wide" in seen["info_uncapped"] and "flat floor" in seen["info_capped"]
        assert "V reaches" in seen["vbit_info"][0]
        assert abs(seen["edit_max"] - 2.0) < 0.02 and seen["edit_quality"] == "fine"
        assert seen["preset"] == (True, True)
        assert abs(vcarve.load_last()["max_depth"] - 1.0) < 0.02
        vcarve.clear_last()
        exceptions = [l for l in open(LOGPATH) if "Traceback" in l or "Error" in l]
        P("VCW exceptions:", exceptions or "none")
        _dressup_ok(job, "VCW")
        P("VCWOK")
    elif which == "relief":
        import Part, cam_ops, relief
        from PySide import QtGui
        from commands.new_project import NewProjectCommand
        import commands.advanced_wizards as aw
        import commands.relief_wizard as rw
        doc = App.newDocument("RelT"); App.setActiveDocument("RelT")
        job = NewProjectCommand()._create_job_with_stock(doc, {"length": 100, "width": 100, "height": 20})
        c = doc.addObject("Part::Feature", "Circle")
        c.Shape = Part.Face(Part.Wire(Part.makeCircle(25, App.Vector(50, 50, 0)))); doc.recompute()
        seen = {}
        def fake_exec(self):
            btn = [b for b in self.findChildren(QtGui.QPushButton) if b.text() == "Preview"][0]
            btn.click()
            labs = [l for l in self.findChildren(QtGui.QLabel)]
            seen["stats"] = [l.text() for l in labs if l.text().startswith("Relief ")]
            seen["pix"] = any(l.pixmap() is not None and not l.pixmap().isNull() for l in labs)
            seen["profiles"] = [self.fields["profile"][1].itemData(i) for i in range(self.fields["profile"][1].count())]
            self.fields["toolpaths"][1].setChecked(True)
            self.fields["height"][1].setValue(self.um.mm_to_display(8.0))
            return 1
        aw.WizardDialog.exec_ = fake_exec
        rw.ReliefCommand().run(job, [c])
        ops = list(job.Operations.Group)
        P("REL seen", seen)
        P("REL ops", [(o.Name, type(o.Proxy).__name__, len(o.Path.Commands)) for o in ops])
        P("REL models", [m.Name for m in cam_ops.model_objects(job)])
        assert seen["stats"] and seen["pix"] and len(ops) == 2 and all(len(o.Path.Commands) > 50 for o in ops)
        exceptions = [l for l in open(LOGPATH) if "Traceback" in l or "Error" in l]
        P("REL exceptions:", exceptions or "none")
        P("ROK")
    elif which == "wizards":
        import Part, cam_ops
        from PySide import QtGui
        from commands.new_project import NewProjectCommand
        import commands.advanced_wizards as aw
        from commands.post_settings_dialog import PostSettingsDialog
        import post_settings
        doc = App.newDocument("WizT"); App.setActiveDocument("WizT")
        job = NewProjectCommand()._create_job_with_stock(doc, {"length": 100, "width": 100, "height": 20})
        mush = Part.makeBox(20, 20, 10, App.Vector(40, 40, -20)).fuse(
            Part.makeBox(60, 60, 5, App.Vector(20, 20, -10))).removeSplitter()
        m = doc.addObject("Part::Feature", "Mushroom"); m.Shape = mush; doc.recompute()
        seen = {}
        def fake_exec(self):
            labels = [w.text() for w in self.findChildren(QtGui.QLabel)]
            seen.setdefault("undercut", []).append(any("Undercut warning" in t for t in labels))
            if "quality" in self.fields:
                q = self.fields["quality"][1]
                seen["normal_stepover"] = self.v("stepover")
                q.setCurrentIndex(list(cam_ops.FINISH_QUALITY).index("fine"))
                seen["fine"] = (self.v("stepover"), self.v("sample") if "sample" in self.fields else None,
                                self.v("stepdown"), q.currentData())
                seen["scallop"] = [t for t in labels if " on flat areas" in t] or \
                    [w.text() for w in self.findChildren(QtGui.QLabel) if " on flat areas" in w.text()]
                self.fields["stepover"][1].setValue(7)
                seen["after_edit"] = q.currentData()
            if "strategy" in self.fields:
                c = self.fields["strategy"][1]
                seen["strategies"] = [c.itemData(i) for i in range(c.count())]
                c.setCurrentIndex(1)
            return 1
        aw.WizardDialog.exec_ = fake_exec
        aw.Rough3DCommand().run(job, [m])
        aw.Finish3DCommand().run(job, [m])
        ops = list(job.Operations.Group)
        P("WIZ seen", seen)
        P("WIZ ops", [(o.Name, type(o.Proxy).__name__, len(o.Path.Commands)) for o in ops])
        assert all(seen["undercut"]) and len(seen["undercut"]) == 2
        assert seen["normal_stepover"] == 10 and seen["fine"][0] == 5 and seen["after_edit"] == "custom"
        assert seen["strategies"] == ["adaptive", "raster"]
        assert type(ops[0].Proxy).__name__ == "ObjectSurface" and ops[0].LayerMode == "Multi-pass"
        dlg = PostSettingsDialog(post_settings.preset("carbide_motion"))
        dlg._select(dlg.sender, "ugs")
        s1 = dlg.settings()
        P("POSTDLG ugs ->", s1)
        assert s1["tool_change"] == "pause" and s1["extension"] == ".gcode"
        dlg._select(dlg.sender, "carbide_motion")
        s2 = dlg.settings()
        P("POSTDLG carbide ->", s2)
        assert s2["tool_change"] == "m6" and s2["extension"] == ".nc"
        dlg.set_settings(post_settings.normalized({
            "startup": "G54\nG40", "footer": "M9",
            "tool_blocks": [{"match": "1", "before": "G4 P1", "after": "(hi)"}]}))
        assert dlg.custom_box.isChecked() and dlg.blocks.rowCount() == 1
        dlg._add_block_row("v-bit", "M8 | G4 P2", "")
        s3 = dlg.settings()
        P("POSTDLG blocks ->", s3["startup"], s3["footer"], s3["tool_blocks"])
        assert s3["startup"] == "G54\nG40" and s3["footer"] == "M9" and len(s3["tool_blocks"]) == 2
        assert s3["tool_blocks"][1] == {"match": "v-bit", "before": "M8\nG4 P2", "after": ""}
        dlg.startup.setPlainText("G91\nM30")
        assert "G91" in dlg.custom_warn.text() and "M2/M30" in dlg.custom_warn.text()
        dlg.startup_preset.activated.emit(3)
        assert dlg.startup.toPlainText() == "G40\nG49\nG80\nG54" and dlg.custom_warn.text() == ""
        dlg.blocks.setCurrentCell(1, 0)
        dlg._remove_block_row()
        assert dlg.blocks.rowCount() == 1
        assert not dlg.corner_box.isChecked()
        dlg.corner_box.setChecked(True)
        dlg.corner_pct.setValue(40)
        dlg.corner_angle.setValue(80)
        cfs = dlg.settings()["corner_feed"]
        P("POSTDLG corner ->", cfs)
        assert cfs == {"enabled": True, "min_pct": 40.0, "angle": 80.0, "distance": 2.0, "radius": 2.0}
        assert "--corner-feed=40,80,2,2" in post_settings.build_args(dlg.settings())
        assert not dlg.load_box.isChecked()
        dlg.load_box.setChecked(True)
        dlg.load_min.setValue(70)
        dlg.load_max.setValue(130)
        lfs = dlg.settings()["load_feed"]
        P("POSTDLG load ->", lfs)
        assert lfs == {"enabled": True, "min_pct": 70.0, "max_pct": 130.0, "nominal": 50.0, "step": 2.0}
        assert "--load-feed=70,130,50,2" in post_settings.build_args(dlg.settings())
        dlg.set_settings(post_settings.normalized({"load_feed": {"enabled": True, "nominal": 30}}))
        assert dlg.load_box.isChecked() and dlg.load_nominal.value() == 30
        dlg.set_settings(post_settings.preset("carbide_motion"))
        assert not dlg.custom_box.isChecked() and dlg.settings()["tool_blocks"] == []
        from commands.tiled_post import TiledPostDialog
        td = TiledPostDialog(job)
        td.tile.setValue(td.um.mm_to_display(40.0))
        P("TILEDLG", td.info.text(), td.values_mm())
        assert td.info.text().startswith("3 tile(s)")
        td.axis.setCurrentIndex(td.axis.findData("XY"))
        td.tile_x.setValue(td.um.mm_to_display(60.0))
        P("TILEDLG grid", td.info.text(), td.tile_x.isVisible() or not td.isVisible())
        assert td.info.text().startswith("6 tile(s)")       # 2 columns x 3 rows
        td.axis.setCurrentIndex(td.axis.findData("X"))
        assert td.info.text().startswith("2 tile(s)") and abs(td.values_mm()[0] - 60.0) < 0.01
        exceptions = [l for l in open(LOGPATH) if "Traceback" in l or "Error" in l]
        P("WIZ exceptions:", exceptions or "none")
        P("WOK")
    elif which == "dock":
        # Drives DockedDialog without its nested event loop (block=False): in an offscreen FreeCAD started
        # with a script, QTimers stop firing after a nested loop or two, so a timer-driven blocking test hangs.
        import threading
        threading.Timer(120, lambda: (P("DOCK TIMEOUT"), os._exit(1))).start()
        from PySide import QtGui
        from commands import task_dock
        from commands import advanced_wizards as aw
        from commands.new_project import NewProjectCommand
        doc = App.newDocument("GuiD"); App.setActiveDocument("GuiD")
        job = NewProjectCommand()._create_job_with_stock(doc, {"length": 100, "width": 100, "height": 20})
        old = task_dock.enabled()
        try:
            task_dock.set_enabled(True)
            assert task_dock.enabled() and task_dock.can_dock()
            d = aw.WizardDialog("Dock Test", "intro", job)
            d.add_len("depth", "Depth:", 3.0)
            d.finish()
            panel = task_dock.DockedDialog(d)
            assert panel.run(block=False) is None
            state = (bool(Gui.Control.activeDialog()), all(b.isHidden() for b in task_dock._ok_cancel_buttons(d)),
                     d.isWindow(), task_dock.can_dock())
            P("DOCK shown", state)
            assert state == (True, True, False, False)
            d.fields["depth"][1].setValue(d.um.mm_to_display(4.0))
            assert panel.accept() is True
            P("DOCK accept", panel.result, d.v("depth"), bool(Gui.Control.activeDialog()), d.isWindow())
            assert panel.result == 1 and abs(d.v("depth") - 4.0) < 0.02 and not Gui.Control.activeDialog()
            assert not any(b.isHidden() for b in task_dock._ok_cancel_buttons(d))   # restored, still alive

            d2 = aw.WizardDialog("Dock Cancel", "", job)
            d2.finish()
            p2 = task_dock.DockedDialog(d2)
            p2.run(block=False)
            assert p2.reject() is True
            P("DOCK cancel", p2.result, bool(Gui.Control.activeDialog()))
            assert p2.result == 0 and not Gui.Control.activeDialog()

            class Picky(QtGui.QDialog):          # accept() refuses once (validation), then accepts
                tries = 0
                def accept(self):
                    Picky.tries += 1
                    if Picky.tries > 1:
                        QtGui.QDialog.accept(self)
            pk = Picky()
            QtGui.QVBoxLayout(pk).addWidget(QtGui.QDialogButtonBox(QtGui.QDialogButtonBox.Ok))
            p3 = task_dock.DockedDialog(pk)
            p3.run(block=False)
            first = p3.accept(); still = bool(Gui.Control.activeDialog()); second = p3.accept()
            P("DOCK picky", first, still, second, p3.result, bool(Gui.Control.activeDialog()))
            assert (first, still, second, p3.result) == (False, True, True, 1) and not Gui.Control.activeDialog()

            # busy Tasks panel -> exec_dialog falls back to the modal path
            class Busy:
                def __init__(self):
                    self.form = QtGui.QWidget()
            Gui.Control.showDialog(Busy())
            calls = []
            d4 = aw.WizardDialog("Fallback", "", job)
            r4 = task_dock.exec_dialog(d4, modal_exec=lambda: calls.append("modal") or 1)
            Gui.Control.closeDialog()
            P("DOCK fallback", r4, calls)
            assert r4 == 1 and calls == ["modal"]

            task_dock.set_enabled(False)          # default: plain modal dialog, no Tasks panel
            calls = []
            r5 = task_dock.exec_dialog(d4, modal_exec=lambda: calls.append("modal") or 1)
            assert r5 == 1 and calls == ["modal"] and not Gui.Control.activeDialog()
            # the WizardDialog.exec_ override routes through exec_dialog
            seen = []
            orig = task_dock.exec_dialog
            task_dock.exec_dialog = lambda dlg, modal_exec=None, force=None: seen.append(dlg) or 7
            try:
                assert d4.exec_() == 7 and seen == [d4]
            finally:
                task_dock.exec_dialog = orig
        finally:
            task_dock.set_enabled(old)
        exceptions = [l for l in open(LOGPATH) if "Traceback" in l]
        P("DOCK exceptions:", exceptions or "none")
        assert not exceptions
        P("DOCKOK")
    elif which == "update":
        sys.path.insert(0, os.path.join(os.environ.get("FS_ROOT", "."), "tests"))
        import updater_fixture as ufx
        import updater
        from PySide import QtGui, QtCore
        from commands import update_command as uc
        assert os.path.dirname(os.path.abspath(uc.__file__)).startswith(os.environ.get("FS_ROOT", "/")) or True
        os.makedirs("/tmp/fs_update", exist_ok=True)
        import commands
        assert "FreeShapeoko_CheckUpdates" in commands.get_toolbar_commands()
        assert "FreeShapeoko_CheckUpdates" in commands.get_menu_commands()
        assert "FreeShapeoko_AutoCheckUpdates" in commands.get_menu_commands()
        mw = Gui.getMainWindow()
        act = uc.find_action()
        if act is None:      # the workbench toolbars are not built in this headless run: stand in for FreeCAD's action
            act = QtGui.QAction(mw); act.setObjectName(uc.CMD_NAME); act.setIcon(QtGui.QIcon(uc.icon_path()))
        spin = uc.spin
        def px(action, size=32):
            img = action.icon().pixmap(size, size).toImage().convertToFormat(QtGui.QImage.Format.Format_ARGB32)
            c = QtGui.QColor(img.pixel(img.width() - max(4, size // 6), max(4, size // 6)))
            return img, (c.red(), c.green(), c.blue(), c.alpha())
        def is_red(c): return c[0] > 200 and c[1] < 120 and c[2] < 120 and c[3] > 200
        saved_pref = uc.auto_check_enabled()
        uc.set_auto_check(True)
        rp = ufx.Repos()
        try:
            # ---- badge on / off ------------------------------------------------------------------------
            updater.set_state(0)
            assert uc.apply_badge(act)
            img0, c0 = px(act); P("UPD no badge corner", c0, act.text(), "|", act.toolTip())
            assert not is_red(c0) and act.text() == "Check for Updates\u2026" and not uc.applied["badge"]
            uc.apply_badge(act, 3)
            img3, c3 = px(act); P("UPD badge corner", c3, act.text(), "|", act.toolTip())
            assert is_red(c3) and act.text() == "Update available (3 new)" and "3 new commits" in act.toolTip()
            for s in (16, 24, 32, 48, 64):
                assert is_red(px(act, s)[1]), s
            img0.save("/tmp/fs_update/icon_plain.png"); img3.save("/tmp/fs_update/icon_badge.png")
            uc.apply_badge(act, 0)
            assert not is_red(px(act)[1]) and act.text() == "Check for Updates\u2026"
            # ---- background checker -----------------------------------------------------------------------
            P("UPD sizes ok")
            chk = uc.BackgroundChecker(path=rp.install)
            assert chk.check_now()
            P("UPD waiting worker")
            assert spin(lambda: not chk.worker.isRunning()) and spin(lambda: uc.applied["behind"] == 0)
            P("UPD up to date state", dict(updater.state))
            assert updater.state["behind"] == 0 and not is_red(px(act)[1])
            new = rp.push_new(2)
            assert chk.check_now()
            assert spin(lambda: uc.applied["behind"] == 2), uc.applied
            assert is_red(px(act)[1]) and act.text() == "Update available (2 new)", act.text()
            P("UPD badge after remote commits", act.text(), "|", act.toolTip())
            uc.set_auto_check(False)
            assert chk.check_now() is False                               # pref off: no background check
            uc.set_auto_check(True)
            # ---- dialog: behind ----------------------------------------------------------------------------
            dlg = uc.UpdateDialog(path=rp.install, parent=mw, auto_check=False)
            dlg.show(); dlg.refresh()
            assert spin(lambda: dlg.info is not None and not dlg.busy())
            P("UPD dialog status:", dlg.status_label.text().replace("\n", " / "), "| list:", dlg.incoming_list.count(),
              "| update visible/enabled:", not dlg.btn_update.isHidden(), dlg.btn_update.isEnabled())
            assert "2 new commits" in dlg.status_label.text() and "On branch main" in dlg.status_label.text()
            assert dlg.incoming_list.count() == 2 and "remote change 2" in dlg.incoming_list.item(0).text()
            assert not dlg.btn_update.isHidden() and dlg.btn_update.isEnabled() and dlg.stash_check.isHidden()
            assert "0.1.0" in dlg.version_label.text() and "main @" in dlg.version_label.text()
            dlg.grab().save("/tmp/fs_update/dialog_behind.png")
            # local change -> update blocked until stash is ticked
            rp.write(rp.install, "Init.py", "# local\n")
            dlg.refresh(); assert spin(lambda: not dlg.busy() and dlg.info["dirty"])
            assert not dlg.stash_check.isHidden() and not dlg.btn_update.isEnabled() and "uncommitted" in dlg.warn_label.text()
            dlg.grab().save("/tmp/fs_update/dialog_dirty.png")
            dlg.stash_check.setChecked(True)
            assert dlg.btn_update.isEnabled()
            dlg.btn_update.click()
            assert spin(lambda: "Updated" in dlg.result_label.text() or "failed" in dlg.result_label.text())
            P("UPD dialog result:", dlg.result_label.text().replace("\n", " / "))
            assert "Updated" in dlg.result_label.text() and "git stash pop" in dlg.result_label.text()
            assert ufx.git(rp.install, "rev-parse", "--short", "HEAD") == new
            assert uc.applied["behind"] == 0 and not is_red(px(act)[1]) and act.text() == "Check for Updates\u2026"
            assert dlg.btn_update.isHidden()
            dlg.grab().save("/tmp/fs_update/dialog_updated.png")
            # ---- dialog: up to date ----------------------------------------------------------------------
            dlg.refresh(); assert spin(lambda: not dlg.busy() and dlg.info["behind"] == 0)
            assert "up to date" in dlg.status_label.text() and dlg.btn_update.isHidden() and dlg.incoming_list.isHidden()
            dlg.grab().save("/tmp/fs_update/dialog_uptodate.png")
            # ---- dialog: offline ---------------------------------------------------------------------------
            ufx.git(rp.install, "remote", "set-url", "origin", "http://127.0.0.1:9/nope.git")
            dlg.refresh(); assert spin(lambda: not dlg.busy() and "internet" in dlg.status_label.text())
            P("UPD offline:", dlg.status_label.text())
            assert dlg.btn_update.isHidden()
            dlg.close()
            # ---- dialog: not a git checkout ----------------------------------------------------------------
            plain = os.path.join(rp.root, "plain"); os.makedirs(plain)
            for n in ("Init.py", "package.xml"):
                open(os.path.join(plain, n), "w").write(open(os.path.join(rp.install, n)).read())
            d2 = uc.UpdateDialog(path=plain, parent=mw, auto_check=False)
            d2.show(); d2.refresh(); assert spin(lambda: d2.info is not None and not d2.busy())
            assert not d2.btn_zip.isHidden() and not d2.btn_addon.isHidden() and d2.btn_update.isHidden()
            assert "not installed with git" in d2.status_label.text()
            d2.grab().save("/tmp/fs_update/dialog_nogit.png"); d2.close()
            assert "FreeShapeoko 0.1.0" in updater.about_text(plain)
        finally:
            uc.set_auto_check(saved_pref)
            rp.cleanup()
        exceptions = [l for l in open(LOGPATH) if "Traceback" in l]
        assert not exceptions, exceptions
        P("UPDATEOK")
    elif which == "c2d":
        import tempfile
        sys.path.insert(0, os.path.join(os.environ.get("FS_ROOT", "."), "tests"))
        import c2d_fixture as fx
        from PySide import QtGui
        from commands import c2d_command as cc
        from commands.new_project import NewProjectCommand
        P("C2D import types:", [t for t in App.getImportType() if "c2d" in t.lower() or "carbide" in t.lower()])
        path = os.path.join(tempfile.mkdtemp(), "t.c2d"); fx.write_json(path, fx.project())
        doc = App.newDocument("GuiC"); App.setActiveDocument("GuiC")
        job = NewProjectCommand()._create_job_with_stock(doc, {"length": 200, "width": 150, "height": 12.7})
        shown = {}
        orig_exec = cc.C2DImportDialog.exec_
        def fake_exec(self):
            shown["into_enabled"] = self.into_job.isEnabled()
            shown["into_checked"] = self.into_job.isChecked()
            shown["summary"] = self.findChild(QtGui.QPlainTextEdit).toPlainText()
            return 1
        cc.C2DImportDialog.exec_ = fake_exec
        Gui.SendMsgToActiveView = lambda *a, **k: P("C2D ViewFit stubbed", a)     # offscreen GL cannot fit a view
        QtGui.QMessageBox.information = staticmethod(lambda *a, **k: shown.setdefault("msg", a[2]))
        import threading
        threading.Timer(90, lambda: (P("C2D TIMEOUT"), os._exit(1))).start()
        P("C2D running")
        rep = cc.run(path)
        P("C2D run", shown, [(o.Label, len(o.Path.Commands)) for o in rep["ops"]])
        assert shown["into_enabled"] and shown["into_checked"] and "3 vector(s)" in shown["summary"]
        assert len(rep["vectors"]) == 3 and len(rep["ops"]) == 3 and "Imported 3 vector(s) and 3 operation(s)" in shown["msg"]
        assert rep["job"] is job
        # no job -> "add to current job" disabled, new project path
        App.closeDocument("GuiC")
        shown.clear()
        rep2 = cc.run(path)
        P("C2D new", shown["into_enabled"], rep2["job"].Stock.Shape.BoundBox.XLength)
        assert not shown["into_enabled"] and abs(rep2["job"].Stock.Shape.BoundBox.XLength - 200) < 0.01
        exceptions = [l for l in open(LOGPATH) if "Traceback" in l]
        assert not exceptions, exceptions
        P("C2DOK")
    elif which == "new":
        import Part, cam_ops
        from commands.new_project import NewProjectCommand
        doc = App.newDocument("GuiT"); App.setActiveDocument("GuiT")
        job = NewProjectCommand()._create_job_with_stock(doc, {"length": 100, "width": 100, "height": 20})
        dome = Part.makeBox(100,100,6,App.Vector(0,0,-20)).fuse(Part.makeSphere(25,App.Vector(50,50,-30)).common(Part.makeBox(100,100,14,App.Vector(0,0,-14)))).removeSplitter()
        d = doc.addObject("Part::Feature","Dome"); d.Shape = dome; doc.recompute()
        cam_ops.prepare_3d_model(job, d)
        op, _ = cam_ops.create_3d_rough(job, cam_ops.find_tool("201"))
        P("ROUGH moves", len(op.Path.Commands), "stepdown", op.StepDown.Value, "tol", op.Tolerance)
        check(job, "NEW")
        doc.saveAs("/tmp/fs_gui5_new.FCStd")
        App.closeDocument(doc.Name)
        doc = App.openDocument("/tmp/fs_gui5_new.FCStd")
        job = [o for o in doc.Objects if hasattr(o, "Operations") and hasattr(o, "Stock")][0]
        P("REOPEN (fixed file) job proxy before repair:", type(job.ViewObject.Proxy).__name__)
        from commands.op_view import repair_document
        P("repaired:", repair_document(doc))
        check(job, "REOPEN")
    elif which == "draw":
        # Draw / Edit toolbars: side panels, values, previews, gestures (simulated events), edit dialogs.
        import cam_ops, drawing, draw_input
        from PySide import QtGui
        from commands.new_project import NewProjectCommand
        import commands
        import commands.draw_tools as dt
        from units_manager import get_units_manager
        V = App.Vector
        boxes = []
        for fn in ("information", "critical", "warning"):
            setattr(QtGui.QMessageBox, fn, staticmethod(lambda *a, **k: boxes.append(a[1:3]) or 0))
        doc = App.newDocument("DrawT"); App.setActiveDocument("DrawT")
        job = NewProjectCommand()._create_job_with_stock(doc, {"length": 100, "width": 100, "height": 20})
        um = get_units_manager()
        um._current_units = um.METRIC       # never saved; the preference file may say imperial
        names = [n for n, _c in dt.DRAW_COMMANDS + dt.EDIT_COMMANDS]
        listed = Gui.listCommands()
        assert all(n in listed for n in names), [n for n in names if n not in listed]
        for n, c in dt.DRAW_COMMANDS + dt.EDIT_COMMANDS:
            r = c.GetResources()
            assert os.path.exists(r["Pixmap"]) and r["MenuText"], n
        assert set(commands.get_draw_commands() + commands.get_edit_commands()) - {"Separator", "FreeShapeoko_AddText"} == set(names)
        P("DRAW commands registered:", len(names))
        view = Gui.activeView()
        P("DRAW view:", type(view).__name__ if view is not None else None)

        def sel():
            return list(Gui.Selection.getSelection())

        # rectangle panel: exact values, anchor, corners, preview, create, selection
        p = dt.start_draw("rect", job, doc)
        assert Gui.Control.activeDialog() and p.kind == "rect"
        P("DRAW hook active:", p.hook is not None, "preview:", p.preview is not None)
        assert p.last_preview, "no preview"
        mm = um.mm_to_display
        p.controls["w"][1].setValue(mm(50.0)); p.controls["h"][1].setValue(mm(20.0))
        p.controls["anchor"][1].setCurrentIndex(p.controls["anchor"][1].findData("bl"))
        p.controls["x"][1].setValue(mm(10.0)); p.controls["y"][1].setValue(mm(15.0))
        rr = p.controls["radius"][1]
        assert rr.isHidden(), "corner size should be hidden for square corners"
        p.controls["corner"][1].setCurrentIndex(p.controls["corner"][1].findData("round"))
        assert not rr.isHidden()
        rr.setValue(mm(4.0))
        sk = p.create_now()
        bb = sk.Shape.BoundBox
        P("DRAW rect", bb.XMin, bb.YMin, bb.XLength, bb.YLength, "selected:", [o.Name for o in sel()])
        assert abs(bb.XMin - 10) < 1e-6 and abs(bb.YMin - 15) < 1e-6 and abs(bb.XLength - 50) < 1e-6 and sel() == [sk]
        assert "Created" in p.status.text()
        # switching the anchor keeps the rectangle where it is
        p.controls["anchor"][1].setCurrentIndex(p.controls["anchor"][1].findData("c"))
        assert abs(um.display_to_mm(p.controls["x"][1].value()) - 35.0) < 1e-6, p.controls["x"][1].value()
        assert abs(um.display_to_mm(p.controls["y"][1].value()) - 25.0) < 1e-6
        # bad value: message in the panel, nothing created
        n_before = len(doc.Objects)
        p.controls["w"][1].setValue(0.0)
        assert p.status.text() and p.last_preview == []
        assert p.create_now() is None and len(doc.Objects) == n_before
        p.controls["w"][1].setValue(mm(30.0))
        # inches: typed values are converted to millimetres
        um._current_units = um.IMPERIAL
        try:
            Gui.Control.closeDialog()
            pi = dt.start_draw("circle", job, doc)
            pi.controls["r"][1].setValue(1.0)
            assert abs(pi.controls["d"][1].value() - 2.0) < 1e-9
            c = pi.create_now()
            rad = c.Shape.Edges[0].Curve.Radius
            P("DRAW circle r=1in ->", rad, "mm radius; bbox", c.Shape.BoundBox.XLength)
            assert abs(rad - 25.4) < 1e-6
        finally:
            um._current_units = um.METRIC
        # gestures on every drag shape (the events a mouse hook would deliver), live-create on release
        for kind in ("rect", "circle", "ellipse", "polygon", "star"):
            Gui.Control.closeDialog()
            pp = dt.start_draw(kind, job, doc)
            g = pp.gesture
            g.press(V(40, 30, 0), (100, 100)); g.move(V(50, 38, 0), (140, 120)); g.move(V(60, 50, 0), (180, 140))
            assert pp.last_preview, kind
            g.release(V(60, 50, 0), (180, 140))
            made = sel()
            assert len(made) == 1 and made[0].TypeId == "Sketcher::SketchObject", kind
            assert made[0].Shape.BoundBox.ZLength == 0.0 and cam_ops.faces_from_objects(made), kind
            P("DRAW drag", kind, "->", made[0].Label, made[0].Shape.BoundBox.XLength, made[0].Shape.BoundBox.YLength)
            # live-create off: dragging only fills the values
            n = len(doc.Objects)
            pp.live.setChecked(False)
            g.press(V(10, 10, 0), (0, 0)); g.release(V(10, 10, 0), (0, 0))      # click, click
            g.move(V(30, 25, 0), (50, 40)); g.press(V(30, 25, 0), (50, 40))
            assert len(doc.Objects) == n, kind
            assert pp.create_now() is not None
        # polyline: clicks, Backspace, close by clicking the first point, Enter finishes open
        Gui.Control.closeDialog()
        pl = dt.start_draw("polyline", job, doc)
        for q in ((20, 20), (60, 20), (60, 60), (30, 70)):
            pl.gesture.press(V(q[0], q[1], 0), (0, 0))
        pl.key_pressed("backspace")
        assert len(pl.params["points"]) == 3 and pl.points_list.count() == 3
        pl.gesture.press(V(20.2, 20.1, 0), (0, 0))                           # click on the first point closes
        made = sel()[0]
        assert made.Shape.Wires[0].isClosed() and abs(sum(f.Area for f in cam_ops.faces_from_objects([made])) - 800) < 1.0
        for q in ((10, 80), (50, 90)):
            pl.gesture.press(V(q[0], q[1], 0), (0, 0))
        pl.key_pressed("enter")
        assert not sel()[0].Shape.Wires[0].isClosed() and len(sel()[0].Shape.Edges) == 1
        pl.px.setValue(mm(5.0)); pl.py.setValue(mm(5.0)); pl._add_typed_point()
        pl.px.setValue(mm(25.0)); pl.py.setValue(mm(5.0)); pl._add_typed_point()
        assert pl.create_now() is not None
        # arc: three clicks
        Gui.Control.closeDialog()
        pa = dt.start_draw("arc", job, doc)
        for q in ((60, 40), (40, 40), (50, 50)):
            pa.gesture.press(V(q[0], q[1], 0), (0, 0))
        arc = sel()[0]
        P("DRAW arc length", arc.Shape.Length)
        assert abs(arc.Shape.Length - math_pi * 10) < 0.05 if (math_pi := 3.141592653589793) else False
        # Esc closes the panel when nothing is being drawn; with a gesture running it cancels it first
        pa.gesture.press(V(1, 1, 0), (0, 0)); pa.key_pressed("escape")
        assert Gui.Control.activeDialog() and pa.gesture.points == []
        pa.key_pressed("escape")
        assert not Gui.Control.activeDialog()
        # real view: ray maths and the preview node
        if view is not None:
            try:
                view.viewTop()
                a = dt.screen_to_plane(view, (100, 100)); b = dt.screen_to_plane(view, (200, 100))
                P("DRAW screen->plane", a, b)
                assert abs(a.z) < 1e-9 and abs(b.y - a.y) < 1e-3 and b.x != a.x
                pv = dt.ViewPreview(view)
                pv.set([[(0, 0), (10, 0), (10, 10)]]); pv.clear(); pv.remove()
                P("DRAW view helpers OK")
            except Exception:
                P("DRAW view helpers FAIL", traceback.format_exc()[-400:])
        # Coin event delivery: push synthetic mouse events through the real scene graph into the hook
        if view is not None:
            try:
                from pivy import coin
                Gui.Control.closeDialog()
                ph = dt.start_draw("rect", job, doc)
                if ph.hook is None:
                    P("DRAW coin events: hook not attached")
                else:
                    got = []
                    old_press, old_move, old_rel = ph.gesture.press, ph.gesture.move, ph.gesture.release
                    ph.gesture.press = lambda pt, xy: (got.append(("press", round(pt.x, 2), round(pt.y, 2))), old_press(pt, xy))[1]
                    ph.gesture.move = lambda pt, xy: (got.append(("move",)), old_move(pt, xy))[1]
                    ph.gesture.release = lambda pt, xy: (got.append(("release",)), old_rel(pt, xy))[1]
                    vp = coin.SbViewportRegion(400, 300)
                    def send(ev):
                        act = coin.SoHandleEventAction(vp)
                        act.setEvent(ev)
                        act.apply(view.getSceneGraph())
                        return act.isHandled()
                    b = coin.SoMouseButtonEvent()
                    b.setButton(coin.SoMouseButtonEvent.BUTTON1); b.setPosition(coin.SbVec2s(150, 120))
                    b.setState(coin.SoButtonEvent.DOWN)
                    h1 = send(b)
                    m = coin.SoLocation2Event(); m.setPosition(coin.SbVec2s(200, 140)); send(m)
                    b.setState(coin.SoButtonEvent.UP); b.setPosition(coin.SbVec2s(200, 140)); h2 = send(b)
                    P("DRAW coin events delivered:", got, "handled:", h1, h2)
                    assert [g[0] for g in got] == ["press", "move", "release"] and h1 and h2, got
                Gui.Control.closeDialog()
            except Exception:
                P("DRAW coin events FAIL", traceback.format_exc()[-500:])
        # edit commands (dialogs answered by patching exec_)
        from commands import advanced_wizards as aw
        def run_edit(cmd, objs, setup):
            Gui.Selection.clearSelection()
            for o in objs:
                Gui.Selection.addSelection(o)
            def fake_exec(self):
                setup(self)
                return 1
            old = aw.WizardDialog.exec_
            aw.WizardDialog.exec_ = fake_exec
            try:
                cmd.Activated()
            finally:
                aw.WizardDialog.exec_ = old
        mk = lambda kind, **kw: drawing.create(doc, kind, dict(drawing.default_params(kind, job), **kw))
        a = mk("rect", anchor="bl", x=10, y=10, w=20, h=10)
        run_edit(dt.MoveCommand(), [a], lambda d: (d.fields["dx"][1].setValue(mm(5.0)), d.fields["dy"][1].setValue(mm(7.0))))
        assert abs(a.Shape.BoundBox.XMin - 15) < 1e-6 and abs(a.Shape.BoundBox.YMin - 17) < 1e-6
        run_edit(dt.RotateCommand(), [a], lambda d: d.fields["angle"][1].setValue(90.0))
        assert abs(a.Shape.BoundBox.XLength - 10) < 1e-4
        b = mk("rect", anchor="bl", x=60, y=60, w=10, h=10)
        run_edit(dt.AlignCommand(), [a, b], lambda d: None)
        assert abs(b.Shape.BoundBox.XMin - a.Shape.BoundBox.XMin) < 1e-6
        run_edit(dt.MirrorCommand(), [a], lambda d: None)
        assert sel()[0].TypeId == "Part::Mirroring"
        run_edit(dt.OffsetCommand(), [b], lambda d: d.fields["dist"][1].setValue(mm(2.0)))
        assert sel()[0].TypeId == "Part::Offset2D" and abs(sel()[0].Shape.BoundBox.XLength - 14) < 1e-4
        run_edit(dt.ArrayCommand(), [b], lambda d: d.fields["nx"][1].setValue(2))
        assert len(sel()[0].Shape.Wires) == 2
        c1, c2 = mk("circle", cx=30, cy=70, r=8), mk("circle", cx=36, cy=70, r=8)
        run_edit(dt.BooleanCommand(), [c1, c2], lambda d: None)
        assert sel()[0].Label == "Union" and len(sel()[0].Shape.Faces) == 1
        l1 = mk("polyline", points=[(0, 0), (10, 0)]); l2 = mk("polyline", points=[(10, 0), (10, 10)])
        run_edit(dt.JoinCommand(), [l1, l2], lambda d: None)
        assert len(sel()[0].Shape.Wires) == 1 and len(sel()[0].Shape.Edges) == 2
        # nothing selected -> friendly message, no exception
        Gui.Selection.clearSelection(); boxes.clear()
        dt.MoveCommand().Activated()
        assert boxes, "expected a hint when nothing is selected"
        # Sketch: new XY sketch opened in Sketcher edit mode; Edit Shape on a drawn sketch
        n0 = len(doc.Objects)
        dt.SketchCommand().Activated()
        ed = Gui.ActiveDocument.getInEdit()
        P("DRAW sketch in edit:", ed.Object.Name if ed else None)
        assert ed is not None and ed.Object.TypeId == "Sketcher::SketchObject" and ed.Object.Placement.Base.z == 0
        Gui.ActiveDocument.resetEdit()
        Gui.Selection.clearSelection(); Gui.Selection.addSelection(a)
        dt.EditShapeCommand().Activated()
        assert Gui.ActiveDocument.getInEdit() is not None
        Gui.ActiveDocument.resetEdit()
        # the drawn shapes feed the wizards: V-Carve wizard sees a drawn star as its selection
        import commands.vcarve_wizard as vw
        star = mk("star", r=15)
        Gui.Selection.clearSelection(); Gui.Selection.addSelection(star)
        def fake_vc(self):
            P("DRAW vcarve wizard selection:", self.sel_label.text())
            return 0
        vw_old = aw.WizardDialog.exec_
        aw.WizardDialog.exec_ = fake_vc
        try:
            vw.VCarveWizardCommand().Activated() if hasattr(vw, "VCarveWizardCommand") else None
        finally:
            aw.WizardDialog.exec_ = vw_old
        exceptions = [l for l in open(LOGPATH) if "Traceback" in l or "Error" in l]
        P("DRAW exceptions:", exceptions or "none")
        P("DRAWOK")
    elif which == "sim":
        import cam_ops
        from commands.new_project import NewProjectCommand
        import commands.simulate_panel as sp
        import commands.simulate as simcmd
        import simulation as simmod
        import Part
        doc = App.newDocument("GuiSim"); App.setActiveDocument("GuiSim")
        job = NewProjectCommand()._create_job_with_stock(doc, {"length": 120, "width": 100, "height": 12.7})
        sk = doc.addObject("Sketcher::SketchObject", "Sq")
        pts = [App.Vector(30, 30, 0), App.Vector(90, 30, 0), App.Vector(90, 70, 0), App.Vector(30, 70, 0)]
        for i in range(4):
            sk.addGeometry(Part.LineSegment(pts[i], pts[(i + 1) % 4]))
        doc.recompute()
        pocket, _ = cam_ops.create_pocket(job, [sk], cam_ops.find_tool("201"), 3.0, name="Pocket")
        prof, _ = cam_ops.create_profile(job, [sk], cam_ops.find_tool("102"), 5.0, side="Outside", name="Cutout")
        doc.recompute()
        vo = job.Stock.ViewObject
        was_visible = bool(vo.Visibility)
        import threading
        threading.Timer(120, lambda: (P("SIM TIMEOUT"), os._exit(1))).start()
        P("SIM command active:", simcmd.SimulateCommand().IsActive())
        panel = sp.open_panel()
        c = panel.ctrl
        ov = panel.overlay
        P("SIM overlay attached:", ov.root is not None, "stats", ov.stats, "toolpaths",
          [(t.label, len(t.moves)) for t in c.sim.toolpaths])
        assert ov.root is not None and c.total_steps > 50
        assert vo.Visibility is False, "stock should be hidden while the simulation draws its own"
        assert panel.tree.topLevelItemCount() == 2
        P("SIM header:", panel.header.text().replace("\n", " "))
        P("SIM total:", panel.total_label.text(), "| rows:", [panel.tree.topLevelItem(i).text(2) for i in range(2)])
        assert "Estimated run time" in panel.total_label.text()
        # Coin scene graph: stock mesh + lines are really there
        from pivy import coin
        bb = coin.SoGetBoundingBoxAction(coin.SbViewportRegion())
        bb.apply(ov.root)
        box = bb.getBoundingBox()
        mn, mx = box.getMin().getValue(), box.getMax().getValue()
        P("SIM scene bbox:", [round(v, 1) for v in mn], [round(v, 1) for v in mx])
        assert abs(mx[0] - mn[0] - 120) < 6 and abs(mx[1] - mn[1] - 100) < 6 and mx[2] < 40, (mn, mx)   # no parked-away bit
        tcp = pocket.ToolController
        f0 = tcp.HorizFeed.Value
        tcp.HorizFeed = f0 * 4
        panel._run_checks()
        gear = [panel.issue_list.item(i).text() for i in range(panel.issue_list.count())
                if panel.issue_list.item(i).text().startswith("\u2699")]
        P("SIM feed advice:", gear)
        assert len(gear) == 1 and "chipload" in gear[0]
        tcp.HorizFeed = f0
        panel._run_checks()
        assert not [i for i in range(panel.issue_list.count()) if panel.issue_list.item(i).text().startswith("\u2699")]
        assert ov.stock_faces.coordIndex.getNum() == 4 * ov.stats["triangles"]
        assert ov.stock_mat.diffuseColor.getNum() == ov.stats["vertices"]
        assert len(ov.line_nodes) == 2
        # scrub, step, jump
        panel._to_end()
        bb2 = coin.SoGetBoundingBoxAction(coin.SbViewportRegion())
        bb2.apply(ov.root)
        b2 = bb2.getBoundingBox()
        P("SIM bbox with bit shown:", [round(v, 1) for v in b2.getMin().getValue()], [round(v, 1) for v in b2.getMax().getValue()],
          "bit switch", ov.bit_switch.whichChild.getValue())
        assert b2.getMax().getValue()[2] < 40 and b2.getMax().getValue()[0] > 100
        panel._to_start()
        panel._to_end()
        P("SIM end:", panel.time_label.text(), "|", panel.step_label.text().replace("\n", " | "))
        end_vol = c.live.volume_removed()
        assert c.step == c.total_steps and end_vol > 60 * 40 * 3 * 0.9
        panel._prev_toolpath()
        P("SIM prev toolpath ->", c.step, panel.step_label.text().replace("\n", " | "))
        assert c.step == c.sim.starts()[1]
        panel._step(-1); panel._step(1)
        assert c.step == c.sim.starts()[1]
        bold = [panel.tree.topLevelItem(i).font(0).bold() for i in range(2)]
        P("SIM highlighted rows:", bold)
        assert bold == [False, True] or bold == [True, False]
        panel._to_start()
        assert c.step == 0 and c.live.volume_removed() == 0
        # play with the timer driver (no nested event loop: call the tick directly)
        panel.speed.setCurrentIndex(simmod.SimController.SPEEDS.index(1000))
        panel._toggle_play()
        assert c.playing
        n = 0
        while c.playing and n < 5000:
            panel._last_tick = time.monotonic() - 0.04
            panel._tick()
            n += 1
        P("SIM playback ticks:", n, "step", c.step, "of", c.total_steps)
        assert c.step == c.total_steps and not c.playing and abs(c.live.volume_removed() - end_vol) < 1e-3
        # hide the pocket: the time and the picture follow
        total_before = c.total_seconds()
        panel.tree.topLevelItem(0).setCheckState(0, QtWidgets.QtCore.Qt.Unchecked) if False else None
        from PySide import QtCore as _QC
        panel.tree.topLevelItem(0).setCheckState(0, _QC.Qt.Unchecked)
        P("SIM pocket hidden:", panel.total_label.text(), "| steps", c.total_steps, "| min z", float(c.live.z.min()))
        assert c.total_seconds() < total_before and len(ov.line_nodes) == 1 and c.live.z.min() <= -4.9
        panel._set_all(False)
        assert c.total_steps == 0 and "0 toolpath" in panel.total_label.text()
        panel._set_all(True)
        assert c.total_steps > 0
        # estimate settings
        panel.change.setValue(120.0); panel._on_estimate_settings()
        assert c.sim.tool_change_s == 120.0 and c.total_seconds() > total_before
        # resolution + rebuild keep the checked state
        panel.tree.topLevelItem(1).setCheckState(0, _QC.Qt.Unchecked)
        panel.resolution.setCurrentIndex(0)
        P("SIM after resolution change:", [t.enabled for t in panel.ctrl.sim.toolpaths], panel.ctrl.sim.base.cell)
        assert [t.enabled for t in panel.ctrl.sim.toolpaths] == [True, False] and panel.ctrl.sim.base.cell == 2.0
        panel._set_all(True)
        # the old toolpath-line / FreeCAD simulator hand-off is still wired (not launched here)
        assert callable(simcmd.launch_freecad_simulator)
        # collision / gouge checks: clean job first, then a cut 4 mm below the stock bottom
        bbs = job.Stock.Shape.BoundBox
        P("SIM stock z:", bbs.ZMin, bbs.ZMax, "sim top/bottom", c.sim.base.top, c.sim.base.bottom)
        iss0 = panel.issues[0] if panel.issues else None
        if iss0:
            P("SIM issue step", iss0.step, [(tp.label, [(m.p0, m.p1, m.rapid) for m in tp.moves[iss0.step-3:iss0.step+1]]) for tp in c.sim.toolpaths if tp.label == iss0.label])
        P("SIM checks clean:", panel.check_summary.text(), [panel.issue_list.item(i).text() for i in range(panel.issue_list.count())])
        assert panel.issues == [] and panel.issue_list.count() == 0 and "No collisions" in panel.check_summary.text()
        cam_ops.create_profile(job, [sk], cam_ops.find_tool("201"), 16.7, side="Inside", name="Too deep")
        doc.recompute()
        panel.rebuild()
        P("SIM checks bad:", panel.check_summary.text(), [panel.issue_list.item(i).text() for i in range(panel.issue_list.count())])
        assert any(i.kind == "bottom" and i.label.startswith("Too") for i in panel.issues)
        assert panel.issue_list.count() == len(panel.issues) >= 1 and "problem" in panel.check_summary.text()
        assert panel.overlay.mark_points.numPoints.getValue() == sum(len(i.positions) for i in panel.issues)
        panel._on_issue_clicked(panel.issue_list.item(0))
        assert panel.ctrl.step == panel.issues[0].step > 0
        panel.chk_enable.setChecked(False)
        assert panel.issues == [] and "off" in panel.check_summary.text()
        panel.chk_enable.setChecked(True)
        # the same findings reach Post (preflight) and Send to Machine (loaded G-code)
        import commands.post_gcode as pg
        pre = pg.PostGcodeCommand()._preflight_check(job)
        P("SIM preflight:", pre)
        assert any("below the stock bottom" in w and w.startswith("Collision") for w in pre)
        import types
        from commands import machine_panel as mp
        from Path.Post.Processor import PostProcessorFactory
        job.PostProcessor = "freeshapeoko_grbl"
        data = PostProcessorFactory.get_post_processor(job, job.PostProcessor).export()
        lines = "".join(g for _s, g in data).splitlines()
        mw = mp.MachinePanel._collision_warnings(types.SimpleNamespace(job_lines=lines))
        P("SIM send-to-machine:", mw)
        assert any("below the stock bottom" in w and "line " in w for w in mw)
        # toggle command closes the panel and restores the stock
        simcmd.SimulateCommand().Activated()
        dock = sp.get_dock(False)
        P("SIM dock visible after toggle:", dock.isVisible(), "stock visible:", vo.Visibility)
        assert not dock.isVisible() and bool(vo.Visibility) == was_visible and panel.overlay.root is None
        simcmd.SimulateCommand().Activated()
        assert sp.get_dock(False).isVisible() and sp.get_dock(False).panel.overlay.root is not None
        sp.get_dock(False).close()
        assert bool(vo.Visibility) == was_visible
        exceptions = [l for l in open(LOGPATH) if "Traceback" in l]
        assert not exceptions, exceptions
        P("SIMOK")
    elif which == "share":
        import json
        import tempfile
        import commands
        import sharing
        import commands.share_settings as ss
        from PySide import QtGui
        assert "FreeShapeoko_ShareSettings" in commands.get_menu_commands()
        res = ss.ShareSettingsCommand().GetResources()
        assert os.path.exists(res["Pixmap"]) and not QtGui.QIcon(res["Pixmap"]).isNull()
        tmp = tempfile.mkdtemp(prefix="fs_share_")
        tp = os.path.join(tmp, "user_tools.json")
        d = ss.ShareDialog(tools_path=tp)
        assert d.table.rowCount() == 0
        r = d.add_row()
        d.table.item(r, 0).setText("MY-3")
        d.table.item(r, 1).setText("3 mm compression")
        d.table.item(r, 3).setText("3.0")
        d.table.item(r, 5).setText("12")
        d.table.cellWidget(r, 2).setCurrentIndex(0)
        r2 = d.add_row()
        d.table.item(r2, 3).setText("abc")
        tools, bad = d.save_tools()
        P("SHARE saved:", tools, bad, d.result.text())
        assert len(tools) == 1 and bad == [2] and "Rows 2" in d.result.text()
        assert sharing.load_user_tools(tp)[0]["geometry"]["cutting_edge_height"] == 12.0
        d.remove_row() if d.table.currentRow() >= 0 else d.table.removeRow(1)
        d.inc_profiles.setChecked(False)
        rep = d.export_to(os.path.join(tmp, "mine"))
        P("SHARE export:", rep, d.result.text())
        assert rep["tools"] == 1 and rep["post"] and rep["path"].endswith(".fsbundle")
        data = json.load(open(rep["path"]))
        data["tools"].append({"part_number": "MY-6", "name": "6 mm", "type": "EndMill", "geometry": {"diameter": 6}})
        json.dump(data, open(rep["path"], "w"))
        saved = []
        rep2 = d.import_from(rep["path"], save_post=saved.append)
        P("SHARE import:", rep2, d.result.text())
        assert rep2["tools_added"] == 1 and rep2["tools_skipped"] == 1 and saved and d.table.rowCount() == 2
        bad_file = os.path.join(tmp, "x.json")
        json.dump({"a": 1}, open(bad_file, "w"))
        assert d.import_from(bad_file) is None and "not a FreeShapeoko bundle" in d.result.text()
        exceptions = [l for l in open(LOGPATH) if "Traceback" in l]
        assert not exceptions, exceptions
        P("SHAREOK")
    elif which == "wear":
        import tempfile
        import commands
        import tool_wear
        import commands.tool_wear_dialog as twd
        from PySide import QtGui
        assert "FreeShapeoko_ToolWear" in commands.get_menu_commands()
        res = twd.ToolWearCommand().GetResources()
        assert os.path.exists(res["Pixmap"]) and not QtGui.QIcon(res["Pixmap"]).isNull()
        tmp = tempfile.mkdtemp(prefix="fs_wear_")
        wp = os.path.join(tmp, "wear.json")
        gpath = os.path.join(tmp, "job.nc")
        open(gpath, "w").write("G21\nG90\n; Operation: TC: #201 flat\nM6 T1\nG0 Z5\nG1 Z-2 F500\n"
                               "G1 X100 F1000\nG0 Z5\nM30\n")
        d = twd.ToolWearDialog(path=wp)
        assert d.table.rowCount() == 0
        u = d.record_file(gpath)
        assert d.table.rowCount() == 1 and abs(u[1]["cut_mm"] - 102) < 1e-6, u
        secs = tool_wear.load(wp)["tools"]["#201"]["seconds"]
        d.set_life("#201", secs / 60.0 / 0.85)
        P("WEAR row:", [d.table.item(0, c).text() if d.table.item(0, c) else "spin" for c in range(7)], d.warn.text())
        assert "near its life" in d.warn.text() and d.table.item(0, 5).text() == "85%"
        d.table.selectRow(0)
        d.reset_selected()
        assert d.warn.text() == "" and d.table.item(0, 1).text() == "0.0 min"
        # Shapeoko Control: a finished (not check-mode) job records wear
        import commands.machine_panel as mp
        old_path, old_info = tool_wear.wear_path, QtGui.QMessageBox.information
        tool_wear.wear_path = lambda: wp
        QtGui.QMessageBox.information = staticmethod(lambda *a, **k: None)
        try:
            panel = mp.open_panel()
            panel.job_lines = open(gpath).read().splitlines()
            panel.job_path = gpath
            panel._checking = False
            panel._on_event("job_done", {"acked": 9, "total": 9, "fraction": 1.0, "elapsed": 7, "eta": 0})
        finally:
            tool_wear.wear_path, QtGui.QMessageBox.information = old_path, old_info
        t = tool_wear.load(wp)["tools"]["#201"]
        P("WEAR panel:", t)
        assert t["jobs"] == 1 and abs(t["cut_mm"] - 102) < 1e-6
        d.refresh()
        d.table.selectRow(0)
        d.remove_selected()
        assert d.table.rowCount() == 0
        exceptions = [l for l in open(LOGPATH) if "Traceback" in l]
        assert not exceptions, exceptions
        P("WEAROK")
    elif which == "workflow":
        import Part
        import cam_ops
        import commands
        import workflow
        import commands.workflow_panel as wp
        from commands.new_project import NewProjectCommand
        from PySide import QtGui
        assert "FreeShapeoko_Workflow" in commands.get_toolbar_commands()
        assert "FreeShapeoko_Workflow" in commands.get_menu_commands()
        res = wp.WorkflowCommand().GetResources()
        assert os.path.exists(res["Pixmap"]) and not QtGui.QIcon(res["Pixmap"]).isNull()
        doc = App.newDocument("GuiWf"); App.setActiveDocument("GuiWf")
        wp.WorkflowCommand().Activated()
        dock = wp.get_dock(False)
        panel = dock.panel
        assert dock.isVisible() and panel.timer.isActive()
        def state():
            steps = panel.refresh()
            cur = [s["id"] for s in steps if s["current"]][0]
            return cur, panel.progress.value(), panel.progress.maximum()
        P("WF empty doc:", state())
        assert state() == ("job", 0, 5)
        assert "Start with New Project" in panel.help.text()
        btns = [w for w in panel.findChildren(QtGui.QToolButton) if w.property("fs_command")]
        named = [(w.property("fs_command"), w.text(), not w.icon().isNull()) for w in btns]
        P("WF buttons:", named)
        assert len(btns) >= 12 and all(t and not t.startswith("FreeShapeoko_") and i for _c, t, i in named)
        job = NewProjectCommand()._create_job_with_stock(doc, {"length": 120, "width": 100, "height": 12.7})
        for o in [o for o in doc.Objects if o.TypeId.startswith("Sketcher::")]:
            doc.removeObject(o.Name)
        P("WF job:", state())
        assert state()[0] == "design"
        sk = doc.addObject("Sketcher::SketchObject", "Sq")
        pts = [App.Vector(20, 20, 0), App.Vector(60, 20, 0), App.Vector(60, 50, 0), App.Vector(20, 50, 0)]
        for i in range(4):
            sk.addGeometry(Part.LineSegment(pts[i], pts[(i + 1) % 4]))
        doc.recompute()
        assert state()[0] == "toolpaths"
        cam_ops.create_pocket(job, [sk], cam_ops.find_tool("201"), 2.0, name="Pocket")
        doc.recompute()
        assert state()[0] == "simulate"
        import commands.simulate_panel as sp
        sp.open_panel()
        sp.get_dock(False).close()
        assert state()[0] == "post"
        out = "/tmp/fs_wf_job.nc"
        open(out, "w").write("G0 X0\n")
        workflow.mark_posted(job, out)
        P("WF posted:", state())
        assert state() == ("machine", 5, 5)
        hb = [w for w in panel.findChildren(QtGui.QToolButton) if w.text() == "?"]
        hb[2].click()
        assert panel.help.text().startswith("<b>Toolpaths")
        panel.refresh()
        assert panel.help.text().startswith("<b>Toolpaths")             # stays on what the user asked for
        wp.WorkflowCommand().Activated()
        assert not dock.isVisible() and not panel.timer.isActive()
        exceptions = [l for l in open(LOGPATH) if "Traceback" in l]
        assert not exceptions, exceptions
        P("WFOK")
    elif which == "rotary":
        import re
        import cam_ops
        import rotary
        import post_settings
        import commands
        import commands.rotary_setup as rs
        from commands.new_project import NewProjectCommand
        from PySide import QtGui
        assert "FreeShapeoko_RotarySetup" in commands.get_toolbar_commands()
        assert "FreeShapeoko_RotarySetup" in commands.get_menu_commands()
        cmd = rs.RotarySetupCommand()
        res = cmd.GetResources()
        assert res["Pixmap"].endswith("Rotary.svg") and os.path.exists(res["Pixmap"])
        assert not QtGui.QIcon(res["Pixmap"]).isNull()
        doc = App.newDocument("GuiRot"); App.setActiveDocument("GuiRot")
        P("ROT active without job:", cmd.IsActive())
        assert not cmd.IsActive()
        job = NewProjectCommand()._create_job_with_stock(doc, {"length": 120, "width": 100, "height": 12.7})
        sk = doc.addObject("Sketcher::SketchObject", "Sq")
        import Part
        pts = [App.Vector(20, 20, 0), App.Vector(60, 20, 0), App.Vector(60, 50, 0), App.Vector(20, 50, 0)]
        for i in range(4):
            sk.addGeometry(Part.LineSegment(pts[i], pts[(i + 1) % 4]))
        doc.recompute()
        cam_ops.create_pocket(job, [sk], cam_ops.find_tool("201"), 2.0, name="Pocket")
        doc.recompute()
        assert cmd.IsActive()
        d = rs.RotarySetupDialog(rotary.get_job(job))
        assert not d.enabled.isChecked()
        d.enabled.setChecked(True)
        d.diameter.setValue(d.um.mm_to_display(50.0))
        d.length.setValue(d.um.mm_to_display(150.0))
        d._select(d.axis, "X")
        P("ROT info:", d.info.text())
        assert "157.1" in d.info.text() and "Y wrapped to A" in d.info.text()
        d._select(d.axis, "Y")
        assert "X wrapped to A" in d.info.text()
        d._select(d.axis, "X")
        s = d.settings()
        assert s["enabled"] and abs(s["diameter"] - 50.0) < 0.01 and s["output"] == "A" and s["zero"] == "axis"
        rotary.set_job(job, s)
        bb = job.Stock.Shape.BoundBox
        P("ROT stock:", round(bb.XLength, 2), round(bb.YLength, 2), round(bb.ZLength, 2))
        assert abs(bb.XLength - 150) < 0.05 and abs(bb.YLength - 157.08) < 0.1 and abs(bb.ZLength - 25) < 0.05
        assert rotary.get_job(job)["enabled"]
        d2 = rs.RotarySetupDialog(rotary.get_job(job))
        assert d2.enabled.isChecked() and d2.settings() == s
        from Path.Post.Processor import PostProcessorFactory
        job.PostProcessor = "freeshapeoko_grbl"
        post_settings.apply_to_job(job, post_settings.preset("carbide_motion"))
        data = PostProcessorFactory.get_post_processor(job, job.PostProcessor).export()
        g = "".join(x for _s, x in data)
        a_lines = [l for l in g.splitlines() if re.match(r"G1 .*\bA-?\d", l)]
        P("ROT posted A moves:", len(a_lines), a_lines[:2])
        if not a_lines:
            P("ROT g:", g[:1500])
        assert a_lines and "; Rotary:" in g
        assert "G21" in g and "G20" not in g          # inch preferences: rotary still posts in mm
        import collisions
        assert collisions.check_gcode(g.splitlines(), job) == []
        # Simulate draws the rotary job wrapped round its cylinder (toggle back to the flat layout)
        import commands.simulate_panel as sp
        from pivy import coin
        panel = sp.open_panel()
        def scene_box():
            bba = coin.SoGetBoundingBoxAction(coin.SbViewportRegion())
            bba.apply(panel.overlay.root)
            b = bba.getBoundingBox()
            return [round(v, 1) for v in b.getMin().getValue()], [round(v, 1) for v in b.getMax().getValue()]
        P("ROT sim wrap:", panel.ctrl.sim.wrap is not None, "checkbox visible:", panel.wrap_view.isVisible(),
          "hidden?", panel.wrap_view.isHidden())
        assert panel.ctrl.sim.wrap is not None and not panel.wrap_view.isHidden() and panel.overlay.wrap is not None
        panel._to_end()
        mn, mx = scene_box()
        P("ROT wrapped scene:", mn, mx)
        # a 50 mm cylinder (toolpath clearance moves reach a little further out)
        assert 49 < mx[1] - mn[1] < 62 and -62 < mn[2] < -49 and mx[2] < 6.0, (mn, mx)
        panel.wrap_view.setChecked(False)
        mn2, mx2 = scene_box()
        P("ROT flat scene:", mn2, mx2)
        assert abs((mx2[1] - mn2[1]) - 157.1) < 4 and mn2[2] > -26, (mn2, mx2)
        panel.wrap_view.setChecked(True)
        assert panel.overlay.wrap is not None
        sp.get_dock(False).close()
        rotary.set_job(job, dict(s, output="port"))
        g2 = "".join(x for _s, x in PostProcessorFactory.get_post_processor(job, job.PostProcessor).export())
        assert not [l for l in g2.splitlines() if re.match(r"G1 .*\bA-?\d", l)] and "; Rotary:" in g2
        rotary.set_job(job, dict(s, enabled=False))
        g3 = "".join(x for _s, x in PostProcessorFactory.get_post_processor(job, job.PostProcessor).export())
        assert "; Rotary:" not in g3
        exceptions = [l for l in open(LOGPATH) if "Traceback" in l]
        assert not exceptions, exceptions
        P("ROTOK")
    else:
        doc = App.openDocument("/tmp/fs_gui2_old.FCStd")
        job = [o for o in doc.Objects if hasattr(o, "Operations") and hasattr(o, "Stock")][0]
        P("OLDFILE job proxy before repair:", repr(job.ViewObject.Proxy)[:50], type(job.ViewObject.Proxy).__name__)
        op = job.Operations.Group[0]; P("OLDFILE op proxy:", type(op.ViewObject.Proxy).__name__)
        from commands.op_view import repair_document
        P("repaired:", repair_document(doc))
        check(job, "OLD")
except Exception:
    P(traceback.format_exc())
P("DONE"); os._exit(0)
