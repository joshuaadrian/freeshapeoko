"""Attach FreeCAD CAM's GUI view providers to operations and Jobs created from Python.

Path.Op.<X>.Create() and Path.Main.Job.Create() (non-GUI) leave ViewObject.Proxy empty, so
toolpaths are not drawn and editing an operation crashes in setupEditVisibility. We attach
the same providers FreeCAD's own toolbar commands use.
"""
import FreeCAD as App

# Operation proxy class name -> Path.Op.Gui module that holds its Command
_GUI_MODULES = {
    "ObjectProfile": "Path.Op.Gui.Profile",
    "ObjectPocket": "Path.Op.Gui.PocketShape",
    "ObjectDrilling": "Path.Op.Gui.Drilling",
    "ObjectVcarve": "Path.Op.Gui.Vcarve",
    "ObjectEngrave": "Path.Op.Gui.Engrave",
    "PathAdaptive": "Path.Op.Gui.Adaptive",
    "ObjectSurface": "Path.Op.Gui.Surface",
    "ObjectWaterline": "Path.Op.Gui.Waterline",
    "ObjectCustom": "Path.Op.Gui.Custom",
}


def _is_op_view_provider(proxy):
    return (proxy is not None and not isinstance(proxy, (int, float))
            and hasattr(proxy, "setEdit") and hasattr(proxy, "clearTaskPanel"))


def _is_job_view_provider(proxy):
    """True if *proxy* is a live Job view provider (duck-typed; do not use isinstance —
    a module reload would make the class identity differ from Path.Main.Gui.Job.ViewProvider).
    An int (0/1) is what FreeCAD restores when dumps() returned None."""
    return (
        proxy is not None
        and not isinstance(proxy, (int, float))
        and hasattr(proxy, "setupEditVisibility")
        and hasattr(proxy, "resetEditVisibility")
    )


def attach_job_view_provider(job):
    """Give a Job the CAM Job view provider (Path.Main.Gui.Job.ViewProvider).

    Path.Main.Job.Create() from Python leaves ViewObject.Proxy as None (or 0/1 after a save), and
    editing any operation then fails with "'int' object has no attribute setupEditVisibility".
    FreeCAD's own Job command does this assignment plus the group extension (children
    Model/Stock/SetupSheet/Operations/Tools nest under the Job in the tree).

    Returns True only when a *new* provider was attached. A Job that already has a proper
    provider is a no-op (even if the class was reloaded). self.obj is set *before* Proxy is
    assigned: assignment can fire updateData immediately, and Job.updateData reads self.obj.Model
    / self.obj.Stock."""
    try:
        if not App.GuiUp or job.ViewObject is None:
            return False
        vobj = job.ViewObject
        proxy = vobj.Proxy
        if _is_job_view_provider(proxy):
            # Already the right provider. If restore skipped attach(), just finish wiring it —
            # never replace it (replacement is what raised updateData on a fresh self.obj=None).
            if getattr(proxy, "obj", None) is None:
                proxy.vobj = vobj
                proxy.obj = job
                if getattr(proxy, "switch", None) is None:
                    proxy.attach(vobj)
            return False
        from Path.Main.Gui.Job import ViewProvider as JobViewProvider
        vp = JobViewProvider(vobj)
        vp.vobj = vobj
        vp.obj = job  # before assignment: updateData may fire the instant Proxy is set
        vobj.Proxy = vp
        live = vobj.Proxy
        if live is not None and not isinstance(live, (int, float)) and getattr(live, "switch", None) is None:
            live.attach(vobj)
        try:
            if not vobj.hasExtension("Gui::ViewProviderGroupExtensionPython"):
                vobj.addExtension("Gui::ViewProviderGroupExtensionPython")
        except Exception as e:
            App.Console.PrintLog("FreeShapeoko: job group extension: {}\n".format(e))
        return True
    except Exception as e:
        App.Console.PrintLog("FreeShapeoko: could not attach job view provider to {}: {}\n".format(
            getattr(job, "Label", job), e))
        return False


def attach_view_provider(op):
    """Give one operation a proper CAM view provider. Returns True if attached."""
    try:
        if not App.GuiUp or op.ViewObject is None or _is_op_view_provider(op.ViewObject.Proxy):
            return False
        proxy = getattr(op, "Proxy", None)
        mod_name = _GUI_MODULES.get(type(proxy).__name__) if proxy else None
        if not mod_name:
            return False
        import importlib
        from Path.Op.Gui.Base import ViewProvider
        gui_mod = importlib.import_module(mod_name)
        vobj = op.ViewObject
        vp = ViewProvider(vobj, gui_mod.Command.res)
        if getattr(vp, "Object", None) is None:
            try:
                vp.Object = op
            except Exception:
                pass
        vobj.Proxy = vp
        if getattr(vobj.Proxy, "Object", None) is None:
            vobj.Proxy.attach(vobj)
        modes = vobj.listDisplayModes()
        if modes and vobj.DisplayMode not in modes:
            vobj.DisplayMode = modes[0]
        vobj.Visibility = True
        return True
    except Exception as e:
        App.Console.PrintLog("FreeShapeoko: could not attach view provider to {}: {}\n".format(
            getattr(op, "Label", op), e))
        return False


def repair_document(doc=None):
    """Attach view providers to every Job and CAM operation in the document that lacks one."""
    doc = doc or App.ActiveDocument
    if doc is None:
        return 0
    fixed = 0
    for obj in doc.Objects:       # jobs first: editing an op needs its job's provider
        if hasattr(obj, "Operations") and hasattr(obj, "Stock") and hasattr(obj, "Model"):
            if attach_job_view_provider(obj):
                fixed += 1
    for obj in doc.Objects:
        if hasattr(obj, "Path") and hasattr(obj, "ToolController"):
            if attach_view_provider(obj):
                fixed += 1
    if fixed:
        App.Console.PrintMessage("FreeShapeoko: repaired {} CAM view provider(s) (job/toolpaths)\n".format(fixed))
    return fixed


class _RepairObserver:
    """Repairs toolpath / Job display for documents opened from disk.

    ViewObject can still be missing on the first tick after restore, so we retry a few times
    if a Job still has no real view provider."""

    def slotFinishRestoreDocument(self, doc):
        try:
            from PySide import QtCore
            name = doc.Name

            def _run(tries=0):
                try:
                    d = App.getDocument(name)
                except Exception:
                    return
                if d is None:
                    return
                repair_document(d)
                pending = False
                for obj in d.Objects:
                    if hasattr(obj, "Operations") and hasattr(obj, "Stock") and hasattr(obj, "Model"):
                        vo = getattr(obj, "ViewObject", None)
                        if vo is None or not _is_job_view_provider(getattr(vo, "Proxy", None)):
                            pending = True
                            break
                if pending and tries < 5:
                    QtCore.QTimer.singleShot(50, lambda: _run(tries + 1))

            QtCore.QTimer.singleShot(0, lambda: _run(0))
        except Exception as e:
            App.Console.PrintLog("FreeShapeoko: repair observer error: {}\n".format(e))


_observer = None


def install_observer():
    """Register the document observer once per session."""
    global _observer
    if _observer is None and App.GuiUp:
        _observer = _RepairObserver()
        App.addDocumentObserver(_observer)
