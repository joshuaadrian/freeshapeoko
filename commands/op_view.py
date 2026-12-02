"""Attach FreeCAD CAM's GUI view providers to operations created from Python.

Path.Op.<X>.Create() (non-GUI) leaves ViewObject.Proxy = None, so the path is
never drawn (DisplayMode stays -1) and double-click editing doesn't work.
FreeCAD's own toolbar commands attach Path.Op.Gui.Base.ViewProvider; we do the same.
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
}


def _is_op_view_provider(proxy):
    return proxy is not None and hasattr(proxy, "setEdit") and hasattr(proxy, "clearTaskPanel")


def _is_job_view_provider(proxy):
    return proxy is not None and hasattr(proxy, "setupEditVisibility") and hasattr(proxy, "resetEditVisibility")


def attach_job_view_provider(job):
    """Give a Job the CAM Job view provider (Path.Main.Gui.Job.ViewProvider).

    Path.Main.Job.Create() from Python leaves ViewObject.Proxy as None (or 0 after a save), and
    editing any operation then fails with "'int' object has no attribute setupEditVisibility".
    FreeCAD's own Job command does exactly this assignment plus the group extension (children
    Model/Stock/SetupSheet/Operations/Tools nest under the Job in the tree). Returns True if attached."""
    try:
        if not App.GuiUp or job.ViewObject is None or _is_job_view_provider(job.ViewObject.Proxy):
            return False
        from Path.Main.Gui.Job import ViewProvider as JobViewProvider
        vobj = job.ViewObject
        vobj.Proxy = JobViewProvider(vobj)
        if getattr(vobj.Proxy, "obj", None) is None:   # replacing a restored (int) proxy skips attach()
            vobj.Proxy.attach(vobj)
        try:
            if not vobj.hasExtension("Gui::ViewProviderGroupExtensionPython"):
                vobj.addExtension("Gui::ViewProviderGroupExtensionPython")
        except Exception as e:
            App.Console.PrintLog(f"FreeShapeoko: job group extension: {e}\n")
        return True
    except Exception as e:
        App.Console.PrintLog(f"FreeShapeoko: could not attach job view provider to {getattr(job, 'Label', job)}: {e}\n")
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
        vobj.Proxy = ViewProvider(vobj, gui_mod.Command.res)
        if getattr(vobj.Proxy, "Object", None) is None:  # replacing a restored (int) proxy skips attach()
            vobj.Proxy.attach(vobj)
        modes = vobj.listDisplayModes()
        if modes and vobj.DisplayMode not in modes:
            vobj.DisplayMode = modes[0]
        vobj.Visibility = True
        return True
    except Exception as e:
        App.Console.PrintLog(f"FreeShapeoko: could not attach view provider to {getattr(op, 'Label', op)}: {e}\n")
        return False


def repair_document(doc=None):
    """Attach view providers to every CAM operation in the document that lacks one."""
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
        App.Console.PrintMessage(f"FreeShapeoko: repaired {fixed} CAM view provider(s) (job/toolpaths)\n")
    return fixed


class _RepairObserver:
    """Repairs toolpath display for documents opened from disk."""

    def slotFinishRestoreDocument(self, doc):
        try:
            from PySide import QtCore
            name = doc.Name
            QtCore.QTimer.singleShot(0, lambda: repair_document(App.getDocument(name)))
        except Exception as e:
            App.Console.PrintLog(f"FreeShapeoko: repair observer error: {e}\n")


_observer = None


def install_observer():
    """Register the document observer once per session."""
    global _observer
    if _observer is None and App.GuiUp:
        _observer = _RepairObserver()
        App.addDocumentObserver(_observer)
