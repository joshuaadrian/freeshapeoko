"""GUI-mode smoke check (run by hand, not part of run_tests).

  FS_CASE=new|old|vcarve|vcarvewiz|wizards|relief|dock [FS_ROOT=checkout] QT_QPA_PLATFORM=offscreen \\
    /Applications/FreeCAD.app/Contents/MacOS/FreeCAD tests/gui_offscreen_check.py

Results go to /tmp/fsgui5.out (offscreen GL cannot paint, so repaint/updateGui are stubbed).

vcarve: old-style Job (no view provider) -> save/reopen (Proxy becomes int) -> repair once
-> Flat-bottom V-carve -> no updateData exceptions, no second Job repair, toolController
works on every remaining op, prune drops a dangling op.

vcarvewiz: V-Carve wizard dialog on text + a ring (outline and hole as separate sketches) + an
open line: V-bit info, info line + warnings, row visibility, capped + flat clearing build, then
select a created op and run the wizard again (edit) -> ops rebuilt in place; Flat-bottom command
opens the same wizard preset; remembered settings.

wizards: 3D Rough / 3D Finish wizards on an undercut model (warning row, quality presets,
scallop label, strategy combo), the Post Settings dialog's sender presets and the Tiled Post dialog.
"""
import os, sys, traceback
LOG = open("/tmp/fsgui5.out", "w")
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
        job_repairs = [line for line in open("/tmp/fsgui5.out") if "repaired" in line and "CON" in line]
        P("VAFTER repair log lines:", job_repairs)
        exceptions = [line for line in open("/tmp/fsgui5.out") if "pyException" in line or "AttributeError" in line or "TypeError" in line or "Traceback" in line]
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
        exceptions = [l for l in open("/tmp/fsgui5.out") if "Traceback" in l or "Error" in l]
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
        exceptions = [l for l in open("/tmp/fsgui5.out") if "Traceback" in l or "Error" in l]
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
        exceptions = [l for l in open("/tmp/fsgui5.out") if "Traceback" in l or "Error" in l]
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
        exceptions = [l for l in open("/tmp/fsgui5.out") if "Traceback" in l]
        P("DOCK exceptions:", exceptions or "none")
        assert not exceptions
        P("DOCKOK")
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
