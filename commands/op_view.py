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


def attach_view_provider(op):
    """Give one operation a proper CAM view provider. Returns True if attached."""
    try:
        if not App.GuiUp or op.ViewObject is None or op.ViewObject.Proxy is not None:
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
    for obj in doc.Objects:
        if hasattr(obj, "Path") and hasattr(obj, "ToolController"):
            if attach_view_provider(obj):
                fixed += 1
    if fixed:
        App.Console.PrintMessage(f"FreeShapeoko: made {fixed} toolpath(s) visible\n")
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
