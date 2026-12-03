"""Offscreen GUI checks for the Carbide Create Pro parity round 2 commands (FS_CASE=cc2 in
gui_offscreen_check.py). Each section opens a command's dialog (exec_ patched to answer it) and checks
what it built. Prints CC2OK at the end."""
import os

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtGui


def _cmd_icon_ok(name, P):
    import commands
    res = Gui.Command.get(name).getInfo()
    P("CC2 cmd", name, os.path.basename(res.get("pixmap") or ""))
    assert res.get("pixmap") and not QtGui.QIcon(res["pixmap"]).isNull(), res
    assert name in commands.get_menu_commands() or name in commands.get_toolbar_commands() \
        or name in commands.get_edit_commands() or name in commands.get_draw_commands(), name


def run(P, LOGPATH):
    import Part
    import cam_ops
    import commands.advanced_wizards as aw
    from commands.new_project import NewProjectCommand
    boxes = []
    for fn in ("information", "critical", "warning"):
        setattr(QtGui.QMessageBox, fn, staticmethod(lambda *a, **k: boxes.append(a[1:3]) or 0))
    doc = App.newDocument("CC2"); App.setActiveDocument("CC2")
    job = NewProjectCommand()._create_job_with_stock(doc, {"length": 150, "width": 100, "height": 20})
    sq = doc.addObject("Part::Feature", "Sq")
    sq.Shape = Part.Face(Part.makePolygon([App.Vector(20, 20, 0), App.Vector(80, 20, 0),
                                           App.Vector(80, 60, 0), App.Vector(20, 60, 0),
                                           App.Vector(20, 20, 0)]))
    doc.recompute()
    orig_exec = aw.WizardDialog.exec_

    # ---- Rest machining
    _cmd_icon_ok("FreeShapeoko_RestMachining", P)
    import commands.rest_machining as rm
    big, _ = cam_ops.create_pocket(job, [sq], cam_ops.find_tool("201"), 3.0, name="BigPocket")
    seen = {}

    def answer_rest(self):
        seen["depth"] = self.um.display_to_mm(self.fields["depth"][1].value())
        seen["big"] = self.tool_boxes["big"][0].currentData().get("part_number")
        return 1
    aw.WizardDialog.exec_ = answer_rest
    rm.RestMachiningCommand().run(job, [big])
    rest = [o for o in job.Operations.Group if o.Name.startswith("RestPocket")]
    P("CC2 rest:", seen, [(o.Name, o.UseRestMachining, len(o.Path.Commands)) for o in rest])
    assert abs(seen["depth"] - 3.0) < 0.02 and seen["big"] == "201", seen
    assert rest and rest[0].UseRestMachining and len(rest[0].Path.Commands) > 5
    assert cam_ops.cut_length(rest[0]) < 0.6 * cam_ops.cut_length(big) * 2.0
    def answer_bit(self):
        c = self.fields["method"][1]; c.setCurrentIndex(c.findData("bit"))
        return 1
    aw.WizardDialog.exec_ = answer_bit
    rm.RestMachiningCommand().run(job, [sq])
    geo = [o for o in job.Operations.Group if o.Name.startswith("RestMachining")]
    assert geo and len(geo[0].Path.Commands) > 5, geo
    from commands.pocket_wizard import PocketWizardDialog
    pw = PocketWizardDialog(job, [sq])
    assert not pw.rest_check.isChecked()
    pw.rest_check.setChecked(True)
    assert pw.get_settings()["rest_machining"] is True
    pw.deleteLater()
    P("CC2 rest machining OK")

    aw.WizardDialog.exec_ = orig_exec
    exceptions = [l for l in open(LOGPATH) if "Traceback" in l]
    assert not exceptions, exceptions
    P("CC2OK")
