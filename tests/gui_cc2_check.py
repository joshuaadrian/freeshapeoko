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

    # ---- V-carve inlay
    _cmd_icon_ok("FreeShapeoko_Inlay", P)
    import commands.inlay_wizard as iw
    L = doc.addObject("Part::Feature", "InlayL")
    L.Shape = Part.Face(Part.makePolygon([App.Vector(10, 65, 0), App.Vector(35, 65, 0), App.Vector(35, 72, 0),
                                          App.Vector(17, 72, 0), App.Vector(17, 90, 0), App.Vector(10, 90, 0),
                                          App.Vector(10, 65, 0)]))
    doc.recompute()
    got = {}

    def answer_inlay(self):
        um = self.um
        self.fields["flat_depth"][1].setValue(um.mm_to_display(3.0))
        self.fields["glue_gap"][1].setValue(um.mm_to_display(0.5))
        got["start"] = um.display_to_mm(self.fields["start_depth"][1].value())
        self.fields["male_depth"][1].setValue(um.mm_to_display(3.5))
        got["info"] = self.inlay_info.text()
        return 1
    aw.WizardDialog.exec_ = answer_inlay
    n0 = len(job.Operations.Group)
    iw.InlayCommand().run(job, [L])
    new = job.Operations.Group[n0:]
    P("CC2 inlay:", got, [(o.Label, len(o.Path.Commands)) for o in new])
    assert abs(got["start"] - 2.5) < 0.02 and "glue gap" in got["info"], got
    assert any("female" in o.Comment for o in new) and any("male (plug" in o.Comment for o in new)
    assert all(len(o.Path.Commands) > 3 for o in new if not o.Name.endswith("_Flat")), new  # a narrow design may need no flat floor
    assert any(o.Name.startswith("InlayMale") and len(o.Path.Commands) > 3 for o in new)
    P("CC2 inlay OK")

    aw.WizardDialog.exec_ = orig_exec
    exceptions = [l for l in open(LOGPATH) if "Traceback" in l]
    assert not exceptions, exceptions
    P("CC2OK")
