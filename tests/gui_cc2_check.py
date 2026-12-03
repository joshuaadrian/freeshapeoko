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

    # ---- Two-sided
    _cmd_icon_ok("FreeShapeoko_TwoSided", P)
    _cmd_icon_ok("FreeShapeoko_FlipSide", P)
    import commands.two_sided_tools as tst
    import two_sided

    def answer_two(self):
        assert self.fields["mirror"][1].isEnabled() and self.fields["mark"][1].isEnabled()
        self.fields["offset"][1].setValue(self.um.mm_to_display(8.0))
        return 1
    aw.WizardDialog.exec_ = answer_two
    out = tst.TwoSidedCommand().run(job, [sq, big])
    P("CC2 two-sided:", out["pins"].Label, out["pins"].Comment, [o.Label for o in out["side2"]], [o.Label for o in out["marked"]])
    assert out["pins"] is not None and len(out["side2"]) == 1 and out["marked"] == [big]
    sb = out["side2"][0].Shape.BoundBox
    assert abs(sb.XMin - 70.0) < 1e-6 and abs(sb.XMax - 130.0) < 1e-6, (sb.XMin, sb.XMax)    # stock 0..150 mirrored
    assert not big.Active and out["pins"].Active
    assert tst.FlipSideCommand().Activated() == 2 and big.Active and out["pins"].Active
    assert tst.FlipSideCommand().Activated() == 1 and not big.Active
    two_sided.set_active_side(job, 2)
    for o in job.Operations.Group:          # leave everything on for the next checks
        o.Active = True
    doc.recompute()
    P("CC2 two-sided OK")

    # ---- Dogbone corners
    _cmd_icon_ok("FreeShapeoko_Dogbone", P)
    import commands.dogbone_tool as dbt
    import dogbone
    dop, _r = cam_ops.create_pocket(job, [sq], cam_ops.find_tool("201"), 2.0, name="DogPocket")
    doc.recompute()

    def answer_dog(self):
        self.fields["style"][1].setCurrentIndex(1)       # T-bone horizontal
        return 1
    aw.WizardDialog.exec_ = answer_dog
    outd = dbt.DogboneCommand().run(job, [dop, sq])
    P("CC2 dogbone:", [(o.Label, o.Style, dogbone.bone_count(o)) for o in outd])
    assert len(outd) == 1 and outd[0].Style == "T-bone horizontal" and dogbone.bone_count(outd[0]) >= 4
    assert outd[0] in job.Operations.Group and dop not in job.Operations.Group
    doc.undo()
    doc.recompute()
    assert dop in job.Operations.Group, "undo restores the plain pocket"
    P("CC2 dogbone OK")

    # ---- Setup sheet
    _cmd_icon_ok("FreeShapeoko_SetupSheet", P)
    import tempfile
    import commands.setup_sheet_tool as sst
    tmpd = tempfile.mkdtemp(prefix="fs_sheet_")
    res = sst.SetupSheetCommand().run(job, os.path.join(tmpd, "sheet"), open_after=False)
    assert res is not None and res[0].endswith(".html"), res
    htm = open(res[0], encoding="utf-8").read()
    assert "Setup sheet: " in htm and "BigPocket" in htm and "Bit changes" in htm
    resp = sst.SetupSheetCommand().run(job, os.path.join(tmpd, "sheet.pdf"), open_after=False)
    assert resp is not None and os.path.getsize(resp[0]) > 1000, resp
    assert open(resp[0], "rb").read(5) == b"%PDF-"
    P("CC2 setup sheet:", len(res[1]["ops"]), "ops", len(res[1]["changes"]), "bits", os.path.getsize(resp[0]), "pdf bytes")
    P("CC2 setup sheet OK")

    # ---- Nesting
    _cmd_icon_ok("FreeShapeoko_Nest", P)
    import commands.nest_tool as nt
    import nesting
    nparts = []
    for i in range(3):
        o = doc.addObject("Part::Feature", "NestPart%d" % i)
        o.Shape = Part.Face(Part.makePolygon([App.Vector(0, 0, 0), App.Vector(30, 0, 0), App.Vector(30, 20, 0),
                                              App.Vector(0, 20, 0), App.Vector(0, 0, 0)]))
        nparts.append(o)
    doc.recompute()

    def answer_nest(self):
        assert self.v("mode") == "shape", self.v("mode")              # true-shape nesting is the default
        self.fields["spacing"][1].setValue(self.um.mm_to_display(5.0))
        self.fields["margin"][1].setValue(self.um.mm_to_display(5.0))
        return 1
    aw.WizardDialog.exec_ = answer_nest
    outn = nt.NestCommand().run(job, nparts)
    P("CC2 nest:", len(outn["placed"]), "placed", len(outn["unplaced"]), "unplaced")
    assert len(outn["placed"]) == 3 and not outn["unplaced"]
    assert nesting.overlaps(nparts, spacing=4.95) == [], "nested parts keep the gap"
    for o in nparts:
        doc.removeObject(o.Name)
    doc.recompute()
    P("CC2 nest OK")

    # ---- Export to Carbide Motion (real post, fake opener: nothing is launched)
    _cmd_icon_ok("FreeShapeoko_ExportCarbideMotion", P)
    import commands.export_carbide_motion as ecm
    import carbide_motion
    cmp = App.ParamGet(carbide_motion.PARAM_PATH)
    saved_folder = cmp.GetString("LastFolder", "")
    calls, asked = [], []

    class _R:
        returncode, stdout, stderr = 0, "", ""

    def fake_run(args, **kw):
        calls.append(list(args))
        return _R()

    def fake_question(*a, **k):
        asked.append(a[2] if len(a) > 2 else "")
        return QtGui.QMessageBox.Yes
    orig_q = QtGui.QMessageBox.question
    QtGui.QMessageBox.question = staticmethod(fake_question)
    try:
        cmd = ecm.ExportCarbideMotionCommand()
        import commands as _cmds
        assert "FreeShapeoko_ExportCarbideMotion" in _cmds.get_toolbar_commands()
        tmpd2 = tempfile.mkdtemp(prefix="fs_cm_gui_")
        res = cmd.run(job, os.path.join(tmpd2, "usb", "for_cm"), runner=fake_run, platform="darwin",
                      exists=lambda p: True)
        P("CC2 carbide motion:", res and res["message"], calls)
        assert res and res["path"].endswith(".nc") and res["opened"], res
        assert calls == [["open", "-a", "Carbide Motion", res["path"]]], calls
        assert any("Open it in Carbide Motion" in q for q in asked), asked
        txt = open(res["path"], encoding="utf-8").read()
        assert txt.startswith("(FreeShapeoko export for Carbide Motion)") and "(Toolpath: BigPocket)" in txt
        assert "M6 T" in txt and "(TOOL/MILL," in txt and "(stockMin:" in txt
        assert carbide_motion.last_folder() == os.path.join(tmpd2, "usb")
        calls.clear()
        asked.clear()
        res2 = cmd.run(job, os.path.join(tmpd2, "plain.nc"), runner=fake_run, platform="darwin",
                       exists=lambda p: False)
        assert res2 and not res2["opened"] and calls == [] and not any("Open it" in q for q in asked), (res2, asked)
        assert "isn't on this computer" in res2["message"]
    finally:
        QtGui.QMessageBox.question = orig_q
        if saved_folder:
            cmp.SetString("LastFolder", saved_folder)
        else:
            cmp.RemString("LastFolder")
    P("CC2 carbide motion OK")

    # ---- Rotate: toolpaths turn with the shape
    import commands.draw_tools as dtl
    rs = doc.addObject("Part::Feature", "RotSq")
    rs.Shape = Part.Face(Part.makePolygon([App.Vector(100, 60, 0), App.Vector(140, 60, 0), App.Vector(140, 70, 0),
                                           App.Vector(100, 70, 0), App.Vector(100, 60, 0)]))
    doc.recompute()
    rp, _r = cam_ops.create_pocket(job, [rs], cam_ops.find_tool("201"), 1.0, name="RotPocket")
    doc.recompute()

    class _D:
        def v(self, k):
            return {"angle": 90.0, "own": True}[k]
    doc.openTransaction("Rotate")
    dtl.RotateCommand().apply(doc, [rs], _D())
    doc.commitTransaction()
    doc.recompute()
    ys = [c.Parameters["Y"] for c in rp.Path.Commands if c.Name in ("G1", "G01") and "Y" in c.Parameters]
    P("CC2 rotate follow: pocket Y", round(min(ys), 2), round(max(ys), 2))
    assert max(ys) - min(ys) > 25.0, "the pocket turned with its shape (40 mm long side now along Y)"
    for o in [rp]:
        job.Operations.Group = [x for x in job.Operations.Group if x is not o]
    doc.recompute()
    P("CC2 rotate follow OK")

    aw.WizardDialog.exec_ = orig_exec
    exceptions = [l for l in open(LOGPATH) if "Traceback" in l]
    assert not exceptions, exceptions
    P("CC2OK")
