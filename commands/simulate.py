"""FreeShapeoko Simulate command: runs FreeCAD's CAM simulator on the project job."""
import FreeCAD as App
import FreeCADGui as Gui


def _load_cam_gui():
    """Make sure FreeCAD's CAM GUI commands and icons are registered."""
    try:
        import Path.GuiInit  # noqa: F401  registers CAM commands and resources
        Path.GuiInit.Startup()
    except Exception:
        pass
    for mod in ("Path.Main.Gui.SimulatorGL", "Path.Main.Gui.Simulator"):
        try:
            __import__(mod)
        except Exception as e:
            App.Console.PrintLog(f"FreeShapeoko: could not load {mod}: {e}\n")


def _find_job(doc):
    for o in doc.Objects:
        if o.Name.startswith("Job") and hasattr(o, "Operations"):
            return o
    return None


class SimulateCommand:
    def GetResources(self):
        return {
            "Pixmap": "CAM_SimulatorGL",
            "MenuText": "Simulate Toolpaths",
            "ToolTip": "Preview the cut in 3D with FreeCAD's CAM simulator",
        }

    def IsActive(self):
        doc = App.ActiveDocument
        return doc is not None and _find_job(doc) is not None

    def Activated(self):
        doc = App.ActiveDocument
        job = _find_job(doc) if doc else None
        if job is None:
            App.Console.PrintWarning("FreeShapeoko: no CAM job to simulate\n")
            return
        if doc.mustExecute():
            doc.recompute()
        _load_cam_gui()
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(job)
        available = Gui.listCommands()
        for name in ("CAM_SimulatorGL", "CAM_Simulator"):
            if name in available:
                App.Console.PrintMessage(f"FreeShapeoko: starting {name}\n")
                Gui.runCommand(name)
                return
        App.Console.PrintError("FreeShapeoko: FreeCAD's CAM simulator isn't available\n")


Gui.addCommand("FreeShapeoko_Simulate", SimulateCommand())
