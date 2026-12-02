"""GUI-mode smoke check (run by hand, not part of run_tests): creates a project job + 3D Rough,
edits the op (setEdit/cancel), saves/reopens. FS_CASE=old repairs /tmp/fs_gui2_old.FCStd.
  FS_CASE=new QT_QPA_PLATFORM=offscreen /Applications/FreeCAD.app/Contents/MacOS/FreeCAD tests/gui_offscreen_check.py
Results go to /tmp/fsgui5.out (offscreen GL cannot paint, so repaint/updateGui are stubbed).
"""
import os, sys, traceback
LOG = open("/tmp/fsgui5.out", "w")
def P(*a):
    LOG.write(" ".join(str(x) for x in a) + "\n"); LOG.flush()
import FreeCAD as App, FreeCADGui as Gui
for fn in ("PrintMessage", "PrintWarning", "PrintError"):
    def mk(fn, orig):
        def f(s, *a):
            P("CON", fn, s.rstrip()[:200]); return orig(s, *a)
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
    P(label, "JOB proxy:", type(vp).__name__, "ext:", job.ViewObject.hasExtension("Gui::ViewProviderGroupExtensionPython"))
    op = [o for o in job.Operations.Group][0]
    P(label, "OP proxy:", type(op.ViewObject.Proxy).__name__)
    for i in (1, 2):
        try:
            op.ViewObject.Proxy.setEdit(op.ViewObject)           # raises here if the job provider is wrong
            P(label, "setEdit%d OK dialog=%s" % (i, Gui.Control.activeDialog()))
            panel = Gui.Control.activeDialog()
            Gui.Control.closeDialog()                            # == Cancel path
            P(label, "closeDialog OK")
            # the real cancel path: TaskPanel.reject -> preCleanup
        except Exception:
            P(label, "FAIL", traceback.format_exc()[-600:])
    # go through the GUI entry point too (swallows exceptions into the console, so watch CON lines)
    try:
        Gui.ActiveDocument.setEdit(op.Name); P(label, "Gui setEdit returned"); Gui.Control.closeDialog(); Gui.ActiveDocument.resetEdit()
    except Exception:
        P(label, "GUI FAIL", traceback.format_exc()[-400:])

try:
    which = os.environ.get("FS_CASE", "new")
    if which == "new":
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
