"""Render offscreen screenshots of the Shapeoko Control panel in three states (fake GRBL only):

  QT_QPA_PLATFORM=offscreen /Applications/FreeCAD.app/Contents/MacOS/FreeCAD tests/gui_machine_shots.py

Writes /tmp/fs_shots/{disconnected,connected-idle,alarm}.png (452 px wide, like the UX mockups)
and a log to /tmp/fs_shots/shots.out. Never touches a serial port or the user's settings.
"""
import os
import sys
import time
import traceback
OUT = "/tmp/fs_shots"
os.makedirs(OUT, exist_ok=True)
LOG = open(os.path.join(OUT, "shots.out"), "w")


def P(*a):
    LOG.write(" ".join(str(x) for x in a) + "\n"); LOG.flush()


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for _m in [k for k in list(sys.modules) if k.split(".")[0] in ("commands", "machine", "freeshapeoko_path")]:
    del sys.modules[_m]
try:
    import FreeCAD as App  # noqa: F401
    import FreeCADGui as Gui
    from PySide import QtGui, QtWidgets
    app = QtGui.QApplication.instance()
    Gui.getMainWindow().findChild(QtWidgets.QMdiArea).hide()
    QtGui.QMessageBox.question = staticmethod(lambda *a, **k: QtGui.QMessageBox.Yes)
    QtGui.QMessageBox.information = staticmethod(lambda *a, **k: P('INFO', a[1:3]))
    QtGui.QMessageBox.warning = staticmethod(lambda *a, **k: P('WARN', a[1:3]))
    from machine import settings as _ms
    _ms._path = "/tmp/fs_shots/settings.json"
    if os.path.exists(_ms._path):
        os.remove(_ms._path)
    import units_manager
    um = units_manager.get_units_manager()
    um.get_units = lambda: "imperial"          # the mockups are in inches
    _ms.save({**_ms.load(), "saved_zeros": {"Stock origin": {"wcs": "G54", "x": -100.0, "y": -100.0, "z": -50.0}}})
    import commands.machine_panel as mp
    from machine import grbl
    from tests.fake_grbl import FakeGrbl, FakeTransport

    fake = FakeGrbl(homing=True)
    fake.motion_time = 0.002
    ctl = grbl.GrblController(transport_factory=lambda port: FakeTransport(fake), poll_interval=0.05)
    panel = mp.MachinePanel(controller=ctl)
    panel.timer.stop()
    panel.resize(452, 620)

    def spin(sec, pred=None):
        end = time.time() + sec
        while time.time() < end:
            panel._tick()
            app.processEvents()
            if pred and pred():
                return True
            time.sleep(0.01)
        return False

    def shot(name, w=452):
        panel._tick(); app.processEvents()
        panel.adjustSize()
        panel.resize(w, panel.sizeHint().height())
        app.processEvents()
        ok = panel.grab().save(os.path.join(OUT, name + ".png"))
        P("saved", name, ok, panel.size().width(), panel.size().height(), "minhint", panel.minimumSizeHint().width())
        if os.environ.get("FS_DIAG"):
            for ch in panel.findChildren(QtGui.QFrame, 'droCard')[0].findChildren(QtGui.QWidget):
                if ch.isVisible() and ch.minimumSizeHint().width() > 20:
                    P("   dro:", ch.metaObject().className(), ch.objectName(), ch.minimumSizeHint().width(), ch.text() if hasattr(ch, 'text') and callable(ch.text) else '')
            for i in range(panel.tabs.count()):
                pg = panel.tabs.widget(i)
                P("  tab", i, pg.minimumSizeHint().width())
                for ch in pg.findChildren(QtGui.QWidget):
                    if ch.minimumSizeHint().width() > 120:
                        P("     ", ch.metaObject().className(), ch.objectName(), ch.minimumSizeHint().width(), getattr(ch, 'text', lambda: '')()[:40] if hasattr(ch, 'text') else '', ch.parentWidget().metaObject().className())
            for w in panel.findChildren(QtGui.QWidget):
                if w.isVisible() and w.minimumSizeHint().width() > 300:
                    P("  wide:", w.metaObject().className(), w.objectName(), w.minimumSizeHint().width())

    panel.show()
    app.processEvents()
    panel._refresh_ports()
    panel.port.setCurrentText("")
    spin(0.3)
    shot("disconnected")
    panel.port.setCurrentText("fake")
    panel._toggle_connect()
    spin(5, lambda: panel.ctl.connected and panel.ctl.state != "Unknown")
    spin(0.6)
    panel.port.setCurrentText("/dev/cu.usbmodem14101")
    shot("alarm")
    panel._home()
    spin(5, lambda: panel.ctl.homed and panel.ctl.state == "Idle")
    spin(0.5)
    panel._keys_active = lambda: True
    shot("connected-idle")
    P("dro font:", panel.dro_w[0].font().family(), panel.dro_w[0].fontInfo().family(), panel.dro_w[0].fontInfo().fixedPitch())
    for i, nm in ((1, "tab-probe"), (2, "tab-job"), (3, "tab-console")):
        panel.tabs.setCurrentIndex(i)
        shot(nm)
except Exception:
    P(traceback.format_exc())
P("DONE"); LOG.close(); os._exit(0)
