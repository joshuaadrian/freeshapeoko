"""GUI smoke check for the Shapeoko Control panel against the fake GRBL (run by hand):

  QT_QPA_PLATFORM=offscreen /Applications/FreeCAD.app/Contents/MacOS/FreeCAD tests/gui_machine_check.py

Results go to /tmp/fsgui_machine.out. Uses tests/fake_grbl.py only - never a serial port.
Dialogs are auto-answered (question -> Yes, information/warning -> logged).
"""
import os, sys, time, traceback
LOG = open("/tmp/fsgui_machine.out", "w")
def P(*a):
    LOG.write(" ".join(str(x) for x in a) + "\n"); LOG.flush()
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for _m in [k for k in list(sys.modules) if k.split(".")[0] in ("commands", "machine", "freeshapeoko_path")]:
    del sys.modules[_m]          # use this checkout even if the installed workbench loaded already
try:
    import FreeCAD as App, FreeCADGui as Gui
    from PySide import QtGui, QtCore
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
    import commands  # registers all commands incl. machine_panel
    P("command registered:", "FreeShapeoko_MachineControl" in Gui.listCommands())
    import commands.machine_panel as mp
    from machine import grbl
    from tests.fake_grbl import FakeGrbl, FakeTransport
    fake = FakeGrbl(homing=True)
    fake.motion_time = 0.002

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
    panel.ctl = grbl.GrblController(transport_factory=lambda port: FakeTransport(fake), poll_interval=0.05)
    panel.port.setCurrentText("fake")
    panel._toggle_connect()
    P("connected:", spin(5, lambda: panel.ctl.connected and panel.ctl.state != "Unknown"), panel.badge.text())
    spin(0.5)
    P("alarm state badge:", panel.badge.text(), "run enabled:", panel.run_btn.isEnabled(),
      "home enabled:", panel.home_btn.isEnabled(), "jog enabled:", panel.jog_btns[0].isEnabled())
    panel._home()
    P("homed:", spin(3, lambda: panel.ctl.homed and panel.ctl.state == "Idle"), panel.badge.text())
    spin(0.3)
    P("jog enabled after home:", panel.jog_btns[0].isEnabled())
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
    P("modal label:", panel.modal_label.text())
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
    P("modal label G55:", panel.modal_label.text(), "| combo:", panel.wcs.currentText())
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
except Exception:
    P(traceback.format_exc())
P("DONE"); LOG.close(); os._exit(0)
