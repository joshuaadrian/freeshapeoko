"""GUI-mode smoke check (run by hand, not part of run_tests).

  FS_CASE=new|old|vcarve QT_QPA_PLATFORM=offscreen \\
    /Applications/FreeCAD.app/Contents/MacOS/FreeCAD tests/gui_offscreen_check.py

Results go to /tmp/fsgui5.out (offscreen GL cannot paint, so repaint/updateGui are stubbed).

vcarve: old-style Job (no view provider) -> save/reopen (Proxy becomes int) -> repair once
-> Flat-bottom V-carve -> no updateData exceptions, no second Job repair, toolController
works on every remaining op, prune drops a dangling op.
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
