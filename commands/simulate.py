"""FreeShapeoko Simulate command: opens the Simulate panel (material-removal preview, per-toolpath
show/hide, run-time estimate - commands/simulate_panel.py); FreeCAD's CAM simulator stays one click away."""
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


def launch_freecad_simulator(job=None):
    """Run FreeCAD's own CAM simulator (CAM_SimulatorGL / CAM_Simulator) on the project job."""
    doc = App.ActiveDocument
    if job is None:
        job = _find_job(doc) if doc else None
        if job is None:
            App.Console.PrintWarning("FreeShapeoko: no CAM job to simulate\n")
            return
    if doc.mustExecute():
        doc.recompute()
    try:
        import sys
        import freeshapeoko_path
        if freeshapeoko_path.mod_path() not in sys.path:
            sys.path.insert(0, freeshapeoko_path.mod_path())
        import cam_ops
        cam_ops.prune_invalid_operations(job)
        if not any(cam_ops.operation_is_usable(op) for op in job.Operations.Group):
            App.Console.PrintWarning("FreeShapeoko: no valid toolpaths to simulate\n")
            return
    except Exception as e:
        App.Console.PrintLog("FreeShapeoko: could not prune operations: {}\n".format(e))
    _load_cam_gui()
    # The CAM simulator's renderer has no stock-color API, so color the Stock object
    # in the normal 3D view from the job's material instead.
    try:
        import sys
        import freeshapeoko_path
        if freeshapeoko_path.mod_path() not in sys.path:
            sys.path.insert(0, freeshapeoko_path.mod_path())
        import feeds_speeds
        if feeds_speeds.apply_stock_color(job):
            App.Console.PrintLog("FreeShapeoko: stock colored for its material\n")
    except Exception as e:
        App.Console.PrintLog(f"FreeShapeoko: could not color stock: {e}\n")
    Gui.Selection.clearSelection()
    Gui.Selection.addSelection(job)
    available = Gui.listCommands()
    for name in ("CAM_SimulatorGL", "CAM_Simulator"):
        if name in available:
            App.Console.PrintMessage(f"FreeShapeoko: starting {name}\n")
            Gui.runCommand(name)
            App.Console.PrintMessage(
                "FreeShapeoko: press Play, then the faster arrow (or F) to speed up: 1x, 5x, 10x, 25x, 50x\n"
            )
            return
    App.Console.PrintError("FreeShapeoko: FreeCAD's CAM simulator isn't available\n")


class SimulateCommand:
    def GetResources(self):
        import os
        import freeshapeoko_path
        icon_path = freeshapeoko_path.resource_path("Resources", "icons", "Simulate.svg")
        if not os.path.exists(icon_path):
            icon_path = freeshapeoko_path.resource_path("Resources", "icons", "FreeShapeoko.svg")
        return {
            "Pixmap": icon_path,
            "MenuText": "Simulate Toolpaths",
            "ToolTip": ("Preview the cut in 3D: wood-like stock, per-toolpath show / hide, step highlighting "
                        "and a run-time estimate"),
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
        try:
            import commands.simulate_panel as sp
            dock = sp.get_dock(False)
            if dock is not None and dock.isVisible():
                dock.hide()
            else:
                sp.open_panel()
        except Exception as e:
            App.Console.PrintWarning("FreeShapeoko: Simulate panel failed (%s); using FreeCAD's simulator\n" % e)
            launch_freecad_simulator(job)


Gui.addCommand("FreeShapeoko_Simulate", SimulateCommand())
