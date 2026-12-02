"""GUI-mode smoke check (run by hand, not part of run_tests).

  FS_CASE=new|old|vcarve|wizards|relief QT_QPA_PLATFORM=offscreen \\
    /Applications/FreeCAD.app/Contents/MacOS/FreeCAD tests/gui_offscreen_check.py

Results go to /tmp/fsgui5.out (offscreen GL cannot paint, so repaint/updateGui are stubbed).

vcarve: old-style Job (no view provider) -> save/reopen (Proxy becomes int) -> repair once
-> Flat-bottom V-carve -> no updateData exceptions, no second Job repair, toolController
works on every remaining op, prune drops a dangling op.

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
sys.path.insert(0, os.path.expanduser("~/Sites/freeshapeoko"))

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
        exceptions = [l for l in open("/tmp/fsgui5.out") if "Traceback" in l or "Error" in l]
        P("WIZ exceptions:", exceptions or "none")
        P("WOK")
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
