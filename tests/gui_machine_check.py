"""GUI smoke check for the Shapeoko Control panel against the fake GRBL (run by hand):

  QT_QPA_PLATFORM=offscreen /Applications/FreeCAD.app/Contents/MacOS/FreeCAD tests/gui_machine_check.py

Results go to /tmp/fsgui_machine.out. Uses tests/fake_grbl.py only - never a serial port.
Dialogs are auto-answered (question -> Yes, information/warning -> logged).
"""
import os
import sys
import time
import traceback
LOG = open("/tmp/fsgui_machine.out", "w")


def P(*a):
    LOG.write(" ".join(str(x) for x in a) + "\n"); LOG.flush()


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for _m in [k for k in list(sys.modules) if k.split(".")[0] in ("commands", "machine", "freeshapeoko_path")]:
    del sys.modules[_m]          # use this checkout even if the installed workbench loaded already
try:
    import FreeCAD as App
    import FreeCADGui as Gui
    from PySide import QtGui
    app = QtGui.QApplication.instance()
    from PySide import QtWidgets
    Gui.getMainWindow().findChild(QtWidgets.QMdiArea).hide()   # offscreen GL cannot paint
    Gui.updateGui = lambda: None
    QtGui.QMessageBox.question = staticmethod(lambda *a, **k: QtGui.QMessageBox.Yes)
    QtGui.QMessageBox.information = staticmethod(lambda *a, **k: P("INFO", a[1:3]))
    QtGui.QMessageBox.warning = staticmethod(lambda *a, **k: (P("WARN", a[1:3]), QtGui.QMessageBox.Yes)[1])
    from machine import settings as _ms
    _ms._path = "/tmp/fs_machine_check_settings.json"     # never touch the user's saved settings
    if os.path.exists(_ms._path):
        os.remove(_ms._path)
    import commands  # registers all commands incl. machine_panel  # noqa: F401
    P("command registered:", "FreeShapeoko_MachineControl" in Gui.listCommands())
    import commands.machine_panel as mp
    from machine import grbl
    from tests.fake_grbl import FakeGrbl, FakeTransport
    fake = FakeGrbl(homing=True)
    fake.motion_time = 0.002

    FAILS = []

    def CHECK(name, cond):
        P("CHECK", "ok  " if cond else "FAIL", name)
        if not cond:
            FAILS.append(name)

    def shown(w):          # the widget's own show/hide state (independent of the dock being on screen)
        return not w.isHidden()

    def spin(sec, pred=None):
        end = time.time() + sec
        while time.time() < end:
            panel._tick()          # the panel's QTimer slot, called directly (no event loop here)
            if pred and pred():
                return True
            time.sleep(0.01)
        return False

    # real command path creates the dock (with a real controller); swap in a fake controller
    mp.open_panel()       # what the command does (the module-level command may be the installed copy)
    dock = mp.get_dock(False)
    P("dock:", dock is not None, dock.isVisible(), dock.windowTitle())
    panel = mp._panel
    # panel-local light stylesheet: on the panel only, no font families, never app-wide
    qss_text = panel.styleSheet()
    CHECK("stylesheet set on the panel", "#MachinePanel" in qss_text)
    CHECK("stylesheet not app-wide", "MachinePanel" not in app.styleSheet())
    CHECK("stylesheet has no font-family", "font-family" not in qss_text)
    CHECK("panel object name", panel.objectName() == "MachinePanel")
    # disconnected state
    panel._tick()
    CHECK("disc: pill reads Disconnected", panel.badge.property("state") == "Disconnected")
    CHECK("disc: Unlock hidden", not shown(panel.unlock_btn))
    CHECK("disc: override strip hidden", not shown(panel.ov_bar))
    CHECK("disc: status line hidden (empty)", not shown(panel.status_line) and panel.status_line.text() == "")
    CHECK("disc: homed chip hidden", not shown(panel.homed_chip))
    CHECK("disc: alarm banner hidden", not shown(panel.alarm_banner))
    CHECK("disc: Home + Reset visible but disabled", shown(panel.home_btn) and shown(panel.reset_btn)
          and not panel.home_btn.isEnabled() and not panel.reset_btn.isEnabled())
    CHECK("disc: zeroing, jog, WCS, Save disabled", not any(b.isEnabled() for b in panel.zero_btns + panel.jog_btns
          + [panel.zero_all_btn, panel.goto_btn, panel.wcs, panel.zero_save_btn, panel.zero_restore_btn]))
    CHECK("disc: DRO shows --", [w.text() for w in panel.dro_w] == ["--"] * 3)
    CHECK("disc: Connect is the primary (blue) button", panel.connect_btn.property("connected") == "false")
    CHECK("disc: keys hint says connect", "Connect" in panel.keys_hint.text())
    panel.ctl = grbl.GrblController(transport_factory=lambda port: FakeTransport(fake), poll_interval=0.05)
    panel.port.setCurrentText("fake")
    panel._toggle_connect()
    P("connected:", spin(5, lambda: panel.ctl.connected and panel.ctl.state != "Unknown"), panel.badge.text())
    spin(0.5)
    CHECK("alarm: pill reads Alarm", panel.badge.property("state") == "Alarm")
    CHECK("alarm: Unlock visible + enabled", shown(panel.unlock_btn) and panel.unlock_btn.isEnabled())
    CHECK("alarm: banner says homing required", shown(panel.alarm_banner) and "Homing" in panel.alarm_title.text())
    CHECK("alarm: Home is primary", panel.home_btn.property("primary") == "true")
    CHECK("alarm: chip says Not homed", shown(panel.homed_chip) and panel.homed_chip.text() == "Not homed")
    CHECK("alarm: override strip shown but disabled", shown(panel.ov_bar) and not panel.ov_bar.isEnabled())
    CHECK("alarm: status line says position untrusted", "untrusted" in panel.status_line.text())
    CHECK("alarm: DRO muted", panel.dro_w[0].property("empty") == "true")
    CHECK("alarm: jog + zero disabled", not any(b.isEnabled() for b in panel.jog_btns + panel.zero_btns))
    CHECK("alarm: Connect button reads Disconnect and is no longer primary",
          panel.connect_btn.text() == "Disconnect" and panel.connect_btn.property("connected") == "true")
    P("alarm state badge:", panel.badge.text(), "run enabled:", panel.run_btn.isEnabled(),
      "home enabled:", panel.home_btn.isEnabled(), "jog enabled:", panel.jog_btns[0].isEnabled())
    panel._home()
    P("homed:", spin(3, lambda: panel.ctl.homed and panel.ctl.state == "Idle"), panel.badge.text())
    spin(0.3)
    P("jog enabled after home:", panel.jog_btns[0].isEnabled())
    CHECK("idle: pill reads Idle", panel.badge.property("state") == "Idle")
    CHECK("idle: Unlock hidden again", not shown(panel.unlock_btn))
    CHECK("idle: banner hidden", not shown(panel.alarm_banner))
    CHECK("idle: Home no longer primary", panel.home_btn.property("primary") == "false")
    CHECK("idle: chip says Homed", panel.homed_chip.text() == "Homed")
    CHECK("idle: override strip shown + enabled", shown(panel.ov_bar) and panel.ov_bar.isEnabled())
    CHECK("idle: status line shows feed + spindle", shown(panel.status_line)
          and "Feed" in panel.status_line.text() and "Spindle" in panel.status_line.text())
    CHECK("idle: DRO not muted", panel.dro_w[0].property("empty") == "false")
    CHECK("idle: jog, zero, WCS, Save enabled", all(b.isEnabled() for b in panel.jog_btns + panel.zero_btns
          + [panel.zero_all_btn, panel.goto_btn, panel.wcs, panel.zero_save_btn]))
    CHECK("idle: Reset enabled", panel.reset_btn.isEnabled())
    CHECK("idle: keys hint (panel not focused)", "Click the panel" in panel.keys_hint.text()
          and panel.keys_hint.property("active") == "false")
    _ka = panel._keys_active
    panel._keys_active = lambda: True
    panel._update_enabled()
    CHECK("idle: keys hint when panel focused", "Keys active" in panel.keys_hint.text()
          and panel.keys_hint.property("active") == "true")
    panel._keys_active = _ka
    # override strip drives the controller and mirrors the reported percentages
    panel._rt(grbl.OV_FEED_PLUS_10)
    CHECK("idle: feed override + shows 110%", spin(2, lambda: panel.ov_pct["feed"].text() == "110%"))
    panel.ov_pct["feed"].click()
    CHECK("idle: feed % button resets to 100%", spin(2, lambda: panel.ov_pct["feed"].text() == "100%"))
    panel._rapid_step(-1)
    CHECK("idle: rapid - goes to 50%", spin(2, lambda: panel.ov_pct["rapid"].text() == "50%"))
    panel._rapid_step(-1)
    CHECK("idle: rapid - goes to 25%", spin(2, lambda: panel.ov_pct["rapid"].text() == "25%"))
    panel._rapid_step(1)
    spin(2, lambda: panel.ov_pct["rapid"].text() == "50%")
    panel._rapid_step(1)
    CHECK("idle: rapid + back to 100%", spin(2, lambda: panel.ov_pct["rapid"].text() == "100%"))
    panel.step_group.button(2).setChecked(True)
    m0 = list(fake.mpos)
    panel._jog_step(1, 0, 0)
    spin(1)
    P("jog X+ at the home corner is refused by soft limits:", fake.mpos[0] == m0[0], "last:", fake.lines_received[-1])
    panel.ctl.send(grbl.jog_to_command(x=-400, y=-400, feed=5000, machine=True))
    spin(1, lambda: fake.mpos[0] == -400)
    m0 = list(fake.mpos)
    panel._jog_step(-1, 0, 0)
    spin(1, lambda: fake.mpos[0] != m0[0])
    P("jog X- step moved (mm):", round(fake.mpos[0] - m0[0], 4), "last:", fake.lines_received[-1])
    panel._jog_step(0, 0, -1)
    spin(1)
    P("jog Z- step:", fake.lines_received[-1])
    panel._zero("XYZ")
    spin(1, lambda: panel.ctl.status.wpos and abs(panel.ctl.status.wpos[0]) < 1e-6)
    P("DRO after zero:", [w.text() for w in panel.dro_w], [m.text() for m in panel.dro_m])
    # probe Z with the fake plate
    fake.probe_z = fake.mpos[2] - 10.0
    panel.probe_type.setCurrentIndex(panel.probe_type.findData("z"))
    panel._run_probe()
    spin(5, lambda: not panel.ctl.macro_running and "Probe" not in str(panel._after_macro))
    spin(0.5)
    P("probe z: wco z", round(fake.wco[2], 3), "expected", round(fake.probe_z - panel.to_mm(panel.thickness.value()), 3))
    # job with a tool change
    gfile = "/tmp/fs_machine_job.nc"
    with open(gfile, "w") as f:
        f.write("G90 G21\nG0 Z5\nG0 X0 Y0\nM3 S10000\nG1 Z-1 F300\nG1 X20 F1000\nG1 Y20\nG0 Z5\n"
                "M5\nG0 Z10\nM6 T2\nM3 S12000\nG1 Z-1 F300\nG1 X0 F800\nG0 Z5\nM30\n")
    panel.load_file(gfile)
    P("job text:", panel.job_text.text()[:300].replace("<br>", " | "))
    panel._start_stream()
    P("pause banner:", spin(5, lambda: panel.banner.isVisible()), panel.banner_text.text()[:120])
    P("jog allowed during tool change:", panel.ctl.can_jog(), "M6 sent?", any("M6" in l for l in fake.lines_received))
    panel._pause_continue()
    P("job finished:", spin(8, lambda: not panel.ctl.job_active), panel.progress_text.text())
    P("restore sent:", [l for l in fake.lines_received if l.startswith("G54")][-1:])
    # check mode dry run
    panel._check_job()
    P("check done:", spin(8, lambda: not panel.ctl.job_active and not panel._checking))
    P("left check mode:", spin(3, lambda: panel.ctl.state == "Idle" and not fake.check_mode))
    # stop during a run
    panel._start_stream()
    spin(0.2)
    panel._stop()
    spin(5, lambda: not panel.ctl.macro_running and not panel.ctl.job_active)
    spin(1.5)
    P("after stop: state", panel.ctl.state, "fake spindle", fake.spindle_on)
    # router (spindle output) state + Router off button; accessory boxes reflect the profile
    P("accessories: bitsetter", panel.bs_enable.isChecked(), "bitrunner", panel.br_enable.isChecked(),
      "tool change at:", panel.tc_pos.currentData())
    panel.ctl.send("M3S12000", wait=True)
    spin(1, lambda: panel.ctl.status.spindle_on)
    panel._tick()
    P("router label (on):", panel.router_label.text(), "| off button enabled:", panel.router_off_btn.isEnabled())
    panel._router_off()
    spin(1, lambda: not panel.ctl.status.spindle_on)
    panel._tick()
    P("router label (off):", panel.router_label.text(), "| last line:", fake.lines_received[-1])
    P("overflow:", fake.overflow, "max rx used:", fake.max_rx_used)
    P("console tail:", panel.console.toPlainText().splitlines()[-6:])
    # modal line, G55, saved zeros
    spin(1, lambda: panel.ctl.modal)
    panel._tick()
    P("modal (status line tooltip):", panel.status_line.toolTip(), "| warning label:", panel.modal_label.text())
    CHECK("modal: description lives on the status line tooltip", panel.status_line.toolTip().startswith("Modal:"))
    CHECK("modal: no warning label while metric + absolute", not shown(panel.modal_label))
    panel.ctl.send("G20", wait=True)
    panel.ctl.refresh_modal()
    spin(1.5, lambda: "G20" in (panel.ctl.modal or ""))
    panel._tick()
    CHECK("modal: inch warning shown", shown(panel.modal_label) and "\u26a0" in panel.modal_label.text())
    panel.ctl.send("G21", wait=True)
    panel.ctl.refresh_modal()
    spin(1.5, lambda: "G21" in (panel.ctl.modal or ""))
    panel._tick()
    CHECK("modal: warning clears again", not shown(panel.modal_label))
    panel.wcs.setCurrentIndex(1)
    panel._set_wcs()
    spin(2, lambda: panel.ctl.active_wcs() == "G55")
    panel._zero("XYZ")
    spin(2, lambda: panel.ctl.offsets.get("G55") == tuple(fake.mpos))
    QtGui.QInputDialog.getText = staticmethod(lambda *a, **k: ("Jig A", True))
    panel._update_enabled()
    P("save zero enabled:", panel.zero_save_btn.isEnabled())
    panel._save_zero()
    saved = dict(panel.cfg["saved_zeros"]["Jig A"])
    P("saved:", saved["wcs"], saved["x"], saved["y"], saved["z"], "list:", panel.zero_list.currentText())
    panel.ctl.send(grbl.jog_command(-25, -25, 0, 3000))
    spin(2, lambda: fake.mpos[0] < saved["x"])
    panel._zero("XYZ")
    spin(2, lambda: fake.coords[55][0] != saved["x"])
    panel.zero_with_z.setChecked(False)
    panel._restore_zero()
    spin(2, lambda: fake.coords[55][0] == saved["x"])
    P("restored XY:", fake.coords[55], "Z kept:", fake.coords[55][2] != saved["z"] or saved["z"] == fake.mpos[2])
    spin(1)
    panel._tick()
    P("modal G55:", panel.status_line.toolTip(), "| combo:", panel.wcs.currentText())
    P("settings file has zero:", "Jig A" in open(_ms._path).read())
    panel._delete_zero()
    P("after delete:", panel.zero_list.count(), panel.cfg["saved_zeros"])
    # 3D view overlay: bit at the work position, travel envelope, job extents
    doc3d = App.newDocument("MachineView"); App.setActiveDocument(doc3d.Name)
    panel.show3d.setChecked(True)
    spin(0.5)
    ov = panel.overlay
    sg = Gui.ActiveDocument.ActiveView.getSceneGraph()
    found = any(sg.getChild(i).getName() == "FreeShapeokoMachine" for i in range(sg.getNumChildren()))
    P("3D overlay attached:", found, "bit at", tuple(round(v, 3) for v in ov.bit_xf.translation.getValue()),
      "wpos", tuple(round(v, 3) for v in panel.ctl.status.wpos))
    P("3D envelope:", ov.envelope, "job:", ov.job, "fits:", __import__("machine.view3d", fromlist=["x"]).box_fits(ov.job, ov.envelope))
    panel.show3d.setChecked(False)
    found = any(sg.getChild(i).getName() == "FreeShapeokoMachine" for i in range(sg.getNumChildren()))
    P("3D overlay removed:", not found)
    panel.ctl.disconnect()
    spin(0.5)
    P("badge after disconnect:", panel.badge.text())
    CHECK("after disconnect: pill Disconnected", panel.badge.property("state") == "Disconnected")
    CHECK("after disconnect: override strip hidden", not shown(panel.ov_bar))
    CHECK("after disconnect: status line hidden", not shown(panel.status_line))
    CHECK("after disconnect: Unlock hidden, banner hidden", not shown(panel.unlock_btn) and not shown(panel.alarm_banner))
    P("UX CHECKS:", "ALL PASSED" if not FAILS else "FAILED: {}".format(FAILS))
except Exception:
    P(traceback.format_exc())
P("DONE"); LOG.close(); os._exit(0)
