"""Shapeoko Control: dockable machine-control panel (connect, DRO, jog, zero, BitZero probing,
BitSetter tool changes, job running with overrides, console).

The GRBL work happens in machine/grbl.py worker threads; this panel only calls controller
methods and polls controller.status / controller.events from a QTimer on the GUI thread.

SPDX-License-Identifier: LGPL-2.1-or-later
"""
import html
import os
import sys
import time
import threading

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui

import freeshapeoko_path
if freeshapeoko_path.mod_path() not in sys.path:
    sys.path.insert(0, freeshapeoko_path.mod_path())

from machine import grbl, probing, gcode_check
from machine import settings as msettings
from machine import workzero
from machine import view3d
from machine.stream import JobStream

try:
    import accessories
except Exception:  # pragma: no cover
    accessories = None

DOCK_NAME = "FreeShapeokoMachineControl"
STATE_COLORS = {
    "Idle": "#2e7d32", "Run": "#1565c0", "Jog": "#1565c0", "Home": "#1565c0",
    "Hold": "#ef6c00", "Door": "#ef6c00", "Check": "#6a1b9a", "Alarm": "#c62828",
    "Sleep": "#616161", "Unknown": "#616161", "Disconnected": "#616161",
}

PROBE_TYPES = [
    ("corner", "BitZero V2 - lower-left corner (X, Y, Z)"),
    ("z", "BitZero V2 - Z only (flat on the stock)"),
    ("xy", "BitZero V2 - X/Y only (pin in the bore)"),
    ("hole", "Center of a hole (X/Y)"),
    ("plate", "Touch plate - Z only (custom thickness)"),
]

PROBE_HELP = {
    "corner": "Put the BitZero on the lower-left corner of the stock with its edges pressed against "
              "the left and front sides. Fit the probe pin, clip the magnet to the collet nut, and jog "
              "so the pin tip is inside the round bore, a few mm below the top. X/Y zero is the bore "
              "centre (the stock corner); Z zero is the stock top.",
    "z": "Lay the BitZero flat on top of the stock (not over an edge), clip the magnet to the collet "
         "nut and jog the bit to within 20 mm above the plate.",
    "xy": "Same setup as the corner probe (pin tip inside the bore); sets only X and Y.",
    "hole": "Jog the pin tip into the hole, below its top edge. The hole centre becomes X0 Y0. "
            "Max search distance is the bore travel setting.",
    "plate": "Lay the touch plate flat on the stock, clip the ground to the bit and jog within 20 mm "
             "above the plate.",
}


def _icon():
    p = freeshapeoko_path.resource_path("Resources", "icons", "MachineControl.svg")
    if not os.path.exists(p):
        p = freeshapeoko_path.resource_path("Resources", "icons", "FreeShapeoko.svg")
    return p


class MachinePanel(QtGui.QWidget):
    def __init__(self, controller=None, parent=None):
        super().__init__(parent)
        self.ctl = controller or grbl.GrblController()
        self.cfg = msettings.load()
        self.acc = accessories.load() if accessories else {"bitsetter": False, "bitrunner": False}
        try:
            from units_manager import get_units_manager
            self.inch = get_units_manager().get_units() == "imperial"
        except Exception:
            self.inch = False
        self.job_lines = None
        self.job_path = None
        self.job_info = None
        self.job_warnings = []
        self.bitsetter_ref = None
        self.bitsetter_ref_time = None
        self.zero_set_session = False
        self._back_xy = None
        self._pause = None
        self._after_macro = None
        self._connecting = False
        self._checking = False
        self._cont_jog = None
        self._build()
        self._refresh_ports()
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(100)
        self._update_enabled()

    # ---- units ---------------------------------------------------------------------------
    @property
    def ulabel(self):
        return "in" if self.inch else "mm"

    def to_disp(self, mm):
        return mm / 25.4 if self.inch else mm

    def to_mm(self, v):
        return v * 25.4 if self.inch else v

    def fmt_pos(self, mm):
        return "{:.4f}".format(mm / 25.4) if self.inch else "{:.3f}".format(mm)

    # ---- UI ------------------------------------------------------------------------------
    def _btn(self, text, slot, tip=None):
        b = QtGui.QPushButton(text)
        b.clicked.connect(slot)
        if tip:
            b.setToolTip(tip)
        return b

    def _build(self):
        outer = QtGui.QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)

        # connection row
        row = QtGui.QHBoxLayout()
        self.port = QtGui.QComboBox()
        self.port.setEditable(True)
        self.port.setMinimumWidth(160)
        self.port.setToolTip("Shapeoko USB port (/dev/cu.usbmodem...). You can type a path.")
        row.addWidget(self.port, 1)
        row.addWidget(self._btn("Refresh", self._refresh_ports, "Look for USB ports again"))
        self.connect_btn = self._btn("Connect", self._toggle_connect)
        row.addWidget(self.connect_btn)
        outer.addLayout(row)

        row = QtGui.QHBoxLayout()
        self.badge = QtGui.QLabel("Disconnected")
        self.badge.setAlignment(QtCore.Qt.AlignCenter)
        self.badge.setMinimumWidth(110)
        f = self.badge.font()
        f.setBold(True)
        f.setPointSizeF(f.pointSizeF() * 1.2)
        self.badge.setFont(f)
        row.addWidget(self.badge)
        self.home_btn = self._btn("Home", self._home, "Run the homing cycle ($H)")
        self.unlock_btn = self._btn("Unlock", self._unlock, "Clear an alarm without homing ($X)")
        self.reset_btn = self._btn("Reset", self._reset, "Soft reset GRBL (Ctrl-X)")
        for b in (self.home_btn, self.unlock_btn, self.reset_btn):
            row.addWidget(b)
        outer.addLayout(row)
        self.alarm_label = QtGui.QLabel("")
        self.alarm_label.setWordWrap(True)
        self.alarm_label.setStyleSheet("color: #c62828;")
        self.alarm_label.hide()
        outer.addWidget(self.alarm_label)

        # DRO
        dro = QtGui.QGroupBox("Position ({})".format(self.ulabel))
        g = QtGui.QGridLayout(dro)
        g.addWidget(QtGui.QLabel("Work"), 0, 1)
        g.addWidget(QtGui.QLabel("Machine"), 0, 2)
        mono = QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.FixedFont)
        big = QtGui.QFont(mono)
        big.setPointSizeF(max(big.pointSizeF(), 10.0) * 1.6)
        big.setBold(True)
        self.dro_w, self.dro_m, self.zero_btns = [], [], []
        for i, ax in enumerate("XYZ"):
            lab = QtGui.QLabel(ax)
            lab.setFont(big)
            g.addWidget(lab, i + 1, 0)
            w = QtGui.QLabel("--")
            w.setFont(big)
            w.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
            m = QtGui.QLabel("--")
            m.setFont(mono)
            m.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
            zb = self._btn("Zero " + ax, lambda checked=False, a=ax: self._zero(a),
                           "Make the current position {}0 (G10 L20)".format(ax))
            g.addWidget(w, i + 1, 1)
            g.addWidget(m, i + 1, 2)
            g.addWidget(zb, i + 1, 3)
            self.dro_w.append(w)
            self.dro_m.append(m)
            self.zero_btns.append(zb)
        row = QtGui.QHBoxLayout()
        self.zero_all_btn = self._btn("Zero XYZ", lambda: self._zero("XYZ"))
        self.goto_btn = self._btn("Go to X0 Y0", self._goto_zero,
                                  "Raise Z first, then move to X0 Y0 (Z stays up)")
        self.wcs = QtGui.QComboBox()
        for n in range(54, 60):
            self.wcs.addItem("G%d" % n)
        self.wcs.setToolTip("Work coordinate system")
        self.wcs.activated.connect(self._set_wcs)
        row.addWidget(self.zero_all_btn)
        row.addWidget(self.goto_btn)
        row.addWidget(self.wcs)
        g.addLayout(row, 4, 0, 1, 4)
        row = QtGui.QHBoxLayout()
        row.addWidget(QtGui.QLabel("Saved zeros:"))
        self.zero_list = QtGui.QComboBox()
        self.zero_list.setMinimumWidth(120)
        self.zero_list.setToolTip("Work zeros saved by name (machine coordinates; need a homed machine)")
        row.addWidget(self.zero_list, 1)
        self.zero_save_btn = self._btn("Save...", self._save_zero,
                                       "Save the current work zero of the active G54-G59 under a name")
        self.zero_restore_btn = self._btn("Restore", self._restore_zero,
                                          "Write the selected saved zero back into its G54-G59 (G10 L2)")
        self.zero_delete_btn = self._btn("Delete", self._delete_zero)
        self.zero_with_z = QtGui.QCheckBox("incl. Z")
        self.zero_with_z.setToolTip("Also restore Z zero. Only if the same bit is in the collet at the "
                                    "same length; otherwise probe Z again.")
        for w in (self.zero_save_btn, self.zero_restore_btn, self.zero_delete_btn, self.zero_with_z):
            row.addWidget(w)
        g.addLayout(row, 5, 0, 1, 4)
        self.show3d = QtGui.QCheckBox("Show bit, machine travel and job in the 3D view")
        self.show3d.setToolTip("Pink cone = bit at the current work position; orange box = the machine's "
                               "travel at the current zero (red when the loaded job does not fit); blue box = "
                               "the loaded job's extents. Work coordinates match the model when you zero on "
                               "the job origin and the stock top.")
        self.show3d.setChecked(bool(self.cfg.get("show_3d", False)))
        self.show3d.toggled.connect(self._toggle_3d)
        self.overlay = view3d.MachineOverlay()
        g.addWidget(self.show3d, 8, 0, 1, 4)
        self.info_label = QtGui.QLabel("")
        self.info_label.setWordWrap(True)
        g.addWidget(self.info_label, 6, 0, 1, 4)
        self.modal_label = QtGui.QLabel("")
        self.modal_label.setWordWrap(True)
        self.modal_label.setToolTip("GRBL parser state ($G): work coordinate system, units, distance mode, ...")
        self.modal_label.setStyleSheet("color: #616161;")
        g.addWidget(self.modal_label, 7, 0, 1, 4)
        self._fill_zero_list()
        outer.addWidget(dro)

        self.tabs = QtGui.QTabWidget()
        self.tabs.addTab(self._build_jog(), "Jog")
        self.tabs.addTab(self._build_probe(), "Probe")
        self.tabs.addTab(self._build_job(), "Job")
        self.tabs.addTab(self._build_console(), "Console")
        outer.addWidget(self.tabs, 1)

        note = QtGui.QLabel("Stop is a software stop. Keep the machine's power switch within reach.")
        note.setWordWrap(True)
        note.setStyleSheet("color: #616161;")
        outer.addWidget(note)

        for key, d in ((QtCore.Qt.Key_Left, (-1, 0, 0)), (QtCore.Qt.Key_Right, (1, 0, 0)),
                       (QtCore.Qt.Key_Up, (0, 1, 0)), (QtCore.Qt.Key_Down, (0, -1, 0)),
                       (QtCore.Qt.Key_PageUp, (0, 0, 1)), (QtCore.Qt.Key_PageDown, (0, 0, -1))):
            sc = QtGui.QShortcut(QtGui.QKeySequence(key), self)
            sc.setContext(QtCore.Qt.WidgetWithChildrenShortcut)
            sc.activated.connect(lambda d=d: self._jog_step(*d))

    def _build_jog(self):
        w = QtGui.QWidget()
        lay = QtGui.QVBoxLayout(w)
        row = QtGui.QHBoxLayout()
        row.addWidget(QtGui.QLabel("Step:"))
        self.step_group = QtGui.QButtonGroup(w)
        steps = msettings.JOG_STEPS_IN if self.inch else msettings.JOG_STEPS_MM
        for i, s in enumerate(steps):
            b = QtGui.QRadioButton("{:g} {}".format(s, self.ulabel))
            self.step_group.addButton(b, i)
            row.addWidget(b)
        idx = min(int(self.cfg.get("jog_step_index", 1)), len(steps) - 1)
        self.step_group.button(idx).setChecked(True)
        row.addStretch(1)
        lay.addLayout(row)
        row = QtGui.QHBoxLayout()
        row.addWidget(QtGui.QLabel("Speed:"))
        self.jog_speed = QtGui.QComboBox()
        for k in ("slow", "normal", "fast"):
            self.jog_speed.addItem("{} ({:.0f} {}/min)".format(
                k.capitalize(), self.to_disp(msettings.JOG_FEEDS[k]), self.ulabel), k)
        i = self.jog_speed.findData(self.cfg.get("jog_speed", "normal"))
        self.jog_speed.setCurrentIndex(max(0, i))
        row.addWidget(self.jog_speed)
        self.cont_jog = QtGui.QCheckBox("Continuous (hold button)")
        self.cont_jog.setChecked(bool(self.cfg.get("continuous_jog")))
        self.cont_jog.setToolTip("Moves while the button is held, stopping short of the soft "
                                 "limits. Needs a homed machine.")
        row.addWidget(self.cont_jog)
        row.addStretch(1)
        lay.addLayout(row)

        pad = QtGui.QGridLayout()
        self.jog_btns = []

        def jb(text, d, r, c):
            b = QtGui.QPushButton(text)
            b.setMinimumSize(56, 40)
            b.setAutoRepeat(False)
            b.pressed.connect(lambda d=d: self._jog_pressed(d))
            b.released.connect(lambda d=d: self._jog_released(d))
            pad.addWidget(b, r, c)
            self.jog_btns.append(b)
        jb("Y+", (0, 1, 0), 0, 1)
        jb("X-", (-1, 0, 0), 1, 0)
        jb("X+", (1, 0, 0), 1, 2)
        jb("Y-", (0, -1, 0), 2, 1)
        jb("Z+", (0, 0, 1), 0, 4)
        jb("Z-", (0, 0, -1), 2, 4)
        pad.setColumnMinimumWidth(3, 16)
        lay.addLayout(pad)
        hint = QtGui.QLabel("Keys (click the panel first): arrows = X/Y, Page Up/Down = Z.")
        hint.setStyleSheet("color: #616161;")
        lay.addWidget(hint)
        lay.addStretch(1)
        return w

    def _build_probe(self):
        w = QtGui.QWidget()
        lay = QtGui.QVBoxLayout(w)
        form = QtGui.QFormLayout()
        self.probe_type = QtGui.QComboBox()
        for k, label in PROBE_TYPES:
            self.probe_type.addItem(label, k)
        i = self.probe_type.findData(self.cfg.get("probe_type", "corner"))
        self.probe_type.setCurrentIndex(max(0, i))
        self.probe_type.currentIndexChanged.connect(self._probe_type_changed)
        form.addRow("Probe:", self.probe_type)
        self.thickness = QtGui.QDoubleSpinBox()
        self.thickness.setDecimals(4 if self.inch else 3)
        self.thickness.setRange(0.0, self.to_disp(100.0))
        self.thickness.setSuffix(" " + self.ulabel)
        self.thickness.setToolTip("Height of the probe surface the bit touches above the stock top. "
                                  "BitZero V2: 13.0 mm for the corner probe (body), 15.5 mm when it "
                                  "sits flat (with the lip).")
        form.addRow("Plate thickness:", self.thickness)
        self.bore_travel = QtGui.QDoubleSpinBox()
        self.bore_travel.setRange(self.to_disp(1.0), self.to_disp(100.0))
        self.bore_travel.setDecimals(3)
        self.bore_travel.setSuffix(" " + self.ulabel)
        self.bore_travel.setValue(self.to_disp(float(self.cfg.get("bore_travel", 15.0))))
        form.addRow("Bore/hole search:", self.bore_travel)
        self.probe_feed = QtGui.QDoubleSpinBox()
        self.probe_feed.setRange(self.to_disp(10.0), self.to_disp(500.0))
        self.probe_feed.setSuffix(" {}/min".format(self.ulabel))
        self.probe_feed.setValue(self.to_disp(float(self.cfg.get("probe_fast_feed", 100.0))))
        form.addRow("Probe feed:", self.probe_feed)
        lay.addLayout(form)
        self.probe_help = QtGui.QLabel("")
        self.probe_help.setWordWrap(True)
        lay.addWidget(self.probe_help)
        row = QtGui.QHBoxLayout()
        self.probe_pin = QtGui.QLabel("Probe: --")
        row.addWidget(self.probe_pin)
        row.addStretch(1)
        self.probe_btn = self._btn("Probe", self._run_probe)
        row.addWidget(self.probe_btn)
        lay.addLayout(row)
        self._probe_type_changed()

        bs = QtGui.QGroupBox("BitSetter (tool length sensor)")
        bl = QtGui.QFormLayout(bs)
        self.bs_enable = QtGui.QCheckBox("BitSetter installed")
        self.bs_enable.setChecked(bool(self.acc.get("bitsetter")))
        self.bs_enable.setToolTip("Saved in the active machine profile (also in Post Settings)")
        self.bs_enable.toggled.connect(self._accessories_changed)
        bl.addRow(self.bs_enable)
        self.bs_loc = QtGui.QLabel("")
        bl.addRow("Location (machine):", self.bs_loc)
        row = QtGui.QHBoxLayout()
        self.bs_default_btn = self._btn("Move near default", self._bitsetter_default,
                                        "Raise Z and rapid to the front-right corner where the "
                                        "BitSetter usually sits, as a starting point for jogging")
        row.addWidget(self.bs_default_btn)
        self.bs_set_btn = self._btn("Use current position", self._bitsetter_set_here,
                                    "Jog the bit right above the BitSetter button, then click")
        self.bs_measure_btn = self._btn("Measure current bit", self._bitsetter_measure,
                                        "Probe the BitSetter with the bit in the router now. "
                                        "Needed once before a job with tool changes.")
        row.addWidget(self.bs_set_btn)
        row.addWidget(self.bs_measure_btn)
        bl.addRow(row)
        self.bs_ref = QtGui.QLabel("Reference: not measured")
        bl.addRow(self.bs_ref)
        frow = QtGui.QHBoxLayout()
        self.bs_fast = QtGui.QDoubleSpinBox()
        self.bs_slow = QtGui.QDoubleSpinBox()
        for sp, key, lo, hi in ((self.bs_fast, "bitsetter_fast_feed", 50.0, 1500.0),
                                (self.bs_slow, "bitsetter_slow_feed", 5.0, 200.0)):
            sp.setRange(self.to_disp(lo), self.to_disp(hi))
            sp.setDecimals(1)
            sp.setSuffix(" {}/min".format(self.ulabel))
            sp.setValue(self.to_disp(float(self.cfg.get(key))))
            sp.editingFinished.connect(self._save_cfg)
        frow.addWidget(QtGui.QLabel("Probe fast"))
        frow.addWidget(self.bs_fast)
        frow.addWidget(QtGui.QLabel("slow"))
        frow.addWidget(self.bs_slow)
        bl.addRow(frow)
        self.tc_pos = QtGui.QComboBox()
        self.tc_pos.addItem("Front right, at the BitSetter (Carbide Motion style)", "bitsetter")
        self.tc_pos.addItem("Front centre", "front")
        self.tc_pos.addItem("Stay put (raise Z only)", "stay")
        i = self.tc_pos.findData(self.cfg.get("toolchange_position", "bitsetter"))
        self.tc_pos.setCurrentIndex(max(0, i))
        self.tc_pos.setToolTip("Where the router parks for a bit change (needs a homed machine)")
        self.tc_pos.currentIndexChanged.connect(self._save_cfg)
        bl.addRow("Tool change at:", self.tc_pos)
        lay.addWidget(bs)
        self._update_bs_labels()
        lay.addStretch(1)
        return w

    def _build_job(self):
        w = QtGui.QWidget()
        lay = QtGui.QVBoxLayout(w)
        row = QtGui.QHBoxLayout()
        self.file_label = QtGui.QLabel("No file loaded")
        self.file_label.setWordWrap(True)
        row.addWidget(self.file_label, 1)
        row.addWidget(self._btn("Last posted", self._load_last, "Load the last file from Post & Save"))
        row.addWidget(self._btn("Open...", self._browse))
        lay.addLayout(row)
        self.job_text = QtGui.QLabel("")
        self.job_text.setWordWrap(True)
        self.job_text.setTextFormat(QtCore.Qt.RichText)
        lay.addWidget(self.job_text)

        # tool change / pause banner
        self.banner = QtGui.QFrame()
        self.banner.setStyleSheet("QFrame { background: #fff3e0; border: 1px solid #ef6c00; }")
        bl = QtGui.QVBoxLayout(self.banner)
        self.banner_text = QtGui.QLabel("")
        self.banner_text.setWordWrap(True)
        bl.addWidget(self.banner_text)
        brow = QtGui.QHBoxLayout()
        self.banner_continue = self._btn("Continue", self._pause_continue)
        self.banner_stop = self._btn("Stop job", self._stop)
        brow.addWidget(self.banner_continue)
        brow.addWidget(self.banner_stop)
        bl.addLayout(brow)
        self.banner.hide()
        lay.addWidget(self.banner)

        row = QtGui.QHBoxLayout()
        self.run_btn = self._btn("Run", self._run_job)
        self.check_btn = self._btn("Check", self._check_job,
                                   "Dry run in GRBL check mode ($C): every line is parsed, "
                                   "nothing moves")
        self.hold_btn = self._btn("Pause", self._hold, "Feed hold (!)")
        self.resume_btn = self._btn("Resume", self._resume, "Cycle start (~)")
        self.stop_btn = self._btn("Stop", self._stop,
                                  "Feed hold, reset, spindle off, raise Z")
        self.stop_btn.setStyleSheet("QPushButton { color: white; background: #c62828; font-weight: bold; }")
        for b in (self.run_btn, self.check_btn, self.hold_btn, self.resume_btn, self.stop_btn):
            row.addWidget(b)
        lay.addLayout(row)
        self.progress = QtGui.QProgressBar()
        self.progress.setRange(0, 1000)
        lay.addWidget(self.progress)
        self.progress_text = QtGui.QLabel("")
        lay.addWidget(self.progress_text)

        rrow = QtGui.QHBoxLayout()
        self.br_enable = QtGui.QCheckBox("BitRunner installed")
        self.br_enable.setChecked(bool(self.acc.get("bitrunner")))
        self.br_enable.setToolTip("Router switched by M3/M5. Saved in the active machine profile "
                                  "(also in Post Settings); re-post files after changing it.")
        self.br_enable.toggled.connect(self._accessories_changed)
        rrow.addWidget(self.br_enable)
        self.router_label = QtGui.QLabel("Router: --")
        rrow.addWidget(self.router_label, 1)
        self.router_off_btn = self._btn("Router off (M5)", self._router_off,
                                        "Spindle/router output off now (spindle-stop override "
                                        "while paused)")
        rrow.addWidget(self.router_off_btn)
        lay.addLayout(rrow)

        ov = QtGui.QGridLayout()
        self.ov_label = QtGui.QLabel("Overrides: feed 100%  rapid 100%  spindle 100%")
        ov.addWidget(self.ov_label, 0, 0, 1, 4)
        ov.addWidget(QtGui.QLabel("Feed"), 1, 0)
        ov.addWidget(self._btn("-10%", lambda: self._rt(grbl.OV_FEED_MINUS_10)), 1, 1)
        ov.addWidget(self._btn("100%", lambda: self._rt(grbl.OV_FEED_100)), 1, 2)
        ov.addWidget(self._btn("+10%", lambda: self._rt(grbl.OV_FEED_PLUS_10)), 1, 3)
        ov.addWidget(QtGui.QLabel("Spindle"), 2, 0)
        ov.addWidget(self._btn("-10%", lambda: self._rt(grbl.OV_SPINDLE_MINUS_10)), 2, 1)
        ov.addWidget(self._btn("100%", lambda: self._rt(grbl.OV_SPINDLE_100)), 2, 2)
        ov.addWidget(self._btn("+10%", lambda: self._rt(grbl.OV_SPINDLE_PLUS_10)), 2, 3)
        ov.addWidget(QtGui.QLabel("Rapid"), 3, 0)
        ov.addWidget(self._btn("25%", lambda: self._rt(grbl.OV_RAPID_25)), 3, 1)
        ov.addWidget(self._btn("50%", lambda: self._rt(grbl.OV_RAPID_50)), 3, 2)
        ov.addWidget(self._btn("100%", lambda: self._rt(grbl.OV_RAPID_100)), 3, 3)
        lay.addLayout(ov)
        sp = QtGui.QLabel("Spindle override only changes speed on a controlled spindle (VFD / "
                          "BitRunner / PWM). A manual router keeps its dial speed.")
        sp.setWordWrap(True)
        sp.setStyleSheet("color: #616161;")
        lay.addWidget(sp)
        lay.addStretch(1)
        return w

    def _build_console(self):
        w = QtGui.QWidget()
        lay = QtGui.QVBoxLayout(w)
        self.console = QtGui.QPlainTextEdit()
        self.console.setReadOnly(True)
        self.console.setMaximumBlockCount(3000)
        self.console.setFont(QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.FixedFont))
        lay.addWidget(self.console, 1)
        row = QtGui.QHBoxLayout()
        self.cmd = QtGui.QLineEdit()
        self.cmd.setPlaceholderText("G-code or $ command, Enter to send")
        self.cmd.returnPressed.connect(self._send_cmd)
        row.addWidget(self.cmd, 1)
        self.send_btn = self._btn("Send", self._send_cmd)
        row.addWidget(self.send_btn)
        lay.addLayout(row)
        row = QtGui.QHBoxLayout()
        for c in ("$$", "$G", "$#", "$I"):
            row.addWidget(self._btn(c, lambda checked=False, c=c: self._send_text(c)))
        self.show_job_lines = QtGui.QCheckBox("Log job lines")
        self.show_job_lines.setChecked(bool(self.cfg.get("show_job_lines")))
        self.show_job_lines.toggled.connect(self._save_cfg)
        row.addWidget(self.show_job_lines)
        row.addStretch(1)
        lay.addLayout(row)
        return w

    # ---- logging -------------------------------------------------------------------------
    def log(self, text, color=None):
        ts = time.strftime("%H:%M:%S")
        t = html.escape(str(text))
        if color:
            t = '<span style="color:{}">{}</span>'.format(color, t)
        self.console.appendHtml("<span style='color:#9e9e9e'>{}</span> {}".format(ts, t))

    def warn_box(self, title, text):
        QtGui.QMessageBox.warning(self, title, text)

    # ---- settings ------------------------------------------------------------------------
    def _save_cfg(self, *a):
        c = self.cfg
        c["port"] = self.port.currentText().strip()
        c["jog_step_index"] = max(0, self.step_group.checkedId())
        c["jog_speed"] = self.jog_speed.currentData()
        c["continuous_jog"] = self.cont_jog.isChecked()
        c["probe_type"] = self.probe_type.currentData()
        c["bore_travel"] = self.to_mm(self.bore_travel.value())
        c["probe_fast_feed"] = self.to_mm(self.probe_feed.value())
        c["bitsetter_enabled"] = self.bs_enable.isChecked()
        c["toolchange_position"] = self.tc_pos.currentData()
        c["bitsetter_fast_feed"] = self.to_mm(self.bs_fast.value())
        c["bitsetter_slow_feed"] = self.to_mm(self.bs_slow.value())
        c["show_job_lines"] = self.show_job_lines.isChecked()
        self.ctl.log_job_lines = c["show_job_lines"]
        msettings.save(c)

    # ---- connection ----------------------------------------------------------------------
    def _refresh_ports(self):
        cur = self.port.currentText().strip() or self.cfg.get("port", "")
        self.port.clear()
        ports = grbl.list_ports()
        for p, desc in ports:
            self.port.addItem(p if not desc else "{}".format(p), p)
        if cur and self.port.findText(cur) < 0:
            self.port.addItem(cur)
        if cur:
            self.port.setCurrentText(cur)
        elif ports:
            self.port.setCurrentIndex(0)

    def _toggle_connect(self):
        if self.ctl.connected:
            if self.ctl.job_active:
                if QtGui.QMessageBox.question(
                        self, "Disconnect", "A job is running. Disconnecting stops sending it "
                        "(the machine finishes what is already buffered). Disconnect?") != QtGui.QMessageBox.Yes:
                    return
            self.ctl.disconnect()
            return
        port = self.port.currentText().strip()
        if not port:
            self.warn_box("Connect", "No port selected. Plug in the Shapeoko's USB cable, turn it on "
                          "and click Refresh.")
            return
        self._save_cfg()
        self._connecting = True
        self.connect_btn.setEnabled(False)
        self.badge_set("Connecting")
        self.log("Connecting to {} ...".format(port))

        def work():
            try:
                self.ctl.connect(port)
            except Exception as e:
                try:
                    self.ctl.disconnect()
                except Exception:
                    pass
                self.ctl.events.put(("connect_failed", str(e)))
        threading.Thread(target=work, daemon=True).start()

    def badge_set(self, state):
        col = STATE_COLORS.get(state.split(":")[0], "#616161")
        self.badge.setText(state)
        self.badge.setStyleSheet("QLabel {{ color: white; background: {}; border-radius: 4px; "
                                 "padding: 3px; }}".format(col))

    # ---- periodic update -----------------------------------------------------------------
    def _tick(self):
        try:
            for _ in range(200):
                kind, data = self.ctl.events.get_nowait()
                self._on_event(kind, data)
        except Exception:
            pass
        self._update_dro()
        self._update_enabled()

    def _on_event(self, kind, data):
        if kind == "rx":
            self.log(data, "#c62828" if str(data).startswith("error") else None)
        elif kind == "tx":
            self.log("> " + data, "#1565c0")
        elif kind == "connected":
            self._connecting = False
            self.log("Connected: Grbl {} on {}".format(data.get("version"), data.get("port")), "#2e7d32")
            if self.ctl.settings.get(13) == 1:
                self.log("GRBL reports in inches ($13=1). Positions and probing here assume mm: "
                         "set $13=0.", "#c62828")
            if self.ctl.state == "Alarm":
                self.log("The machine is in ALARM (normal after power-up): click Home.", "#ef6c00")
            if self.job_lines is not None:
                self._analyze_job()
        elif kind == "connect_failed":
            self._connecting = False
            self.log("Connect failed: " + data, "#c62828")
            self.warn_box("Connect failed", data)
        elif kind == "disconnected":
            self.log("Disconnected", "#ef6c00")
            self.bitsetter_ref = None
            self._hide_banner()
            self._update_bs_labels()
        elif kind == "alarm":
            self.log(data, "#c62828")
            self.alarm_label.setText(data)
            self.alarm_label.show()
        elif kind == "error":
            self.log(data, "#c62828")
        elif kind == "msg":
            self.log("[MSG] " + data, "#6a1b9a")
        elif kind == "health":
            self.log(data, "#ef6c00")
        elif kind == "job_started":
            self.log("Job started: {} lines".format(data.get("total")), "#2e7d32")
        elif kind == "job_progress":
            self._show_progress(data)
        elif kind == "job_done":
            self._show_progress(data)
            if self._checking:
                self._checking = False
                errs = data.get("errors", 0)
                self.log("Check finished: {} error(s). Leaving check mode.".format(errs),
                         "#2e7d32" if not errs else "#c62828")
                try:
                    self.ctl.send("$C")
                except Exception:
                    pass
            else:
                QtCore.QTimer.singleShot(1500, lambda: self._guard(self.ctl.refresh_modal))
                self.log("All lines sent; the machine finishes the last moves.", "#2e7d32")
                QtGui.QMessageBox.information(self, "Job finished",
                                              "All lines were sent. Turn the router off once the "
                                              "machine stops if it is a manual router.")
        elif kind == "job_error":
            self.log("Job: " + data, "#c62828")
            if self._checking:
                return
            self._hide_banner()
            if self.ctl.job_active:
                self.banner_text.setText("<b>Job held:</b> {}<br>Resume skips the bad line and "
                                         "continues; Stop ends the job.".format(html.escape(data)))
                self.banner_continue.setText("Resume")
                self._pause = {"kind": "error"}
                self.banner.show()
                self.tabs.setCurrentIndex(2)
        elif kind == "pause_request":
            self._on_pause(data)
        elif kind == "macro_done":
            name, result = data
            self._macro_done(name, result)
        elif kind == "macro_failed":
            name, err = data
            self.log("{} failed: {}".format(name, err), "#c62828")
            self._after_macro = None
            self._force_m5()
            if name not in ("Stop",):
                self.warn_box(name, "{} failed:\n{}".format(name, err))

    def _update_dro(self):
        c = self.ctl
        if not c.connected:
            self.badge_set("Connecting" if self._connecting else "Disconnected")
            for w in self.dro_w + self.dro_m:
                w.setText("--")
            self.probe_pin.setText("Probe: --")
            return
        st = c.status
        state = st.state if st.substate is None else "{}:{}".format(st.state, st.substate)
        self.badge_set(state)
        if st.state != "Alarm":
            self.alarm_label.hide()
        if st.wpos:
            for i in range(3):
                self.dro_w[i].setText(self.fmt_pos(st.wpos[i]))
                self.dro_m[i].setText(self.fmt_pos(st.mpos[i]))
        bits = []
        if st.feed or st.spindle:
            bits.append("Feed {:.0f} {}/min  Spindle {:.0f}".format(self.to_disp(st.feed),
                                                                    self.ulabel, st.spindle))
        bits.append("Homed" if c.homed else "Not homed")
        if self.zero_set_session:
            bits.append("zero set")
        if st.pins:
            bits.append("Pins: " + st.pins)
        if st.buffer:
            bits.append("Buffer: {} blocks / {} bytes free".format(*st.buffer))
        self.info_label.setText("  |  ".join(bits))
        if self.show3d.isChecked():
            self._update_3d()
        modal = c.modal or ""
        if modal != getattr(self, "_shown_modal", None):
            self._shown_modal = modal
            text = workzero.describe_modal(modal)
            warn = workzero.modal_warnings(modal)
            self.modal_label.setText(("Modal: " + text if text else "") +
                                     ("\n\u26a0 " + " ".join(warn) if warn else ""))
            active = c.active_wcs()
            if self.wcs.currentText() != active and not self.wcs.view().isVisible():
                self.wcs.setCurrentIndex(max(0, self.wcs.findText(active)))
        self.probe_pin.setText("Probe: TOUCHING" if "P" in (st.pins or "") else "Probe: open")
        if self.br_enable.isChecked():
            self.router_label.setText("Router: {}".format(
                "ON ({:.0f} RPM)".format(st.spindle) if st.spindle_on else "off"))
        else:
            self.router_label.setText("Router: manual switch (G-code asks for {})".format(
                "ON" if st.spindle_on else "off"))
        if st.ov:
            self.ov_label.setText("Overrides: feed {}%  rapid {}%  spindle {}%".format(*st.ov))
        if c.job_active and c.stream:
            self._show_progress(c.stream.progress())

    def _update_enabled(self):
        c = self.ctl
        conn = c.connected
        st = c.state if conn else "Disconnected"
        busy = c.busy
        waiting = conn and c.job_active and c.stream.waiting_for_user
        idle = conn and st == "Idle"
        can_jog = conn and c.can_jog()
        self.connect_btn.setText("Disconnect" if conn else "Connect")
        self.connect_btn.setEnabled(not self._connecting)
        self.port.setEnabled(not conn and not self._connecting)
        self.home_btn.setEnabled(conn and not busy and st in ("Idle", "Alarm"))
        self.unlock_btn.setEnabled(conn and st == "Alarm")
        self.reset_btn.setEnabled(conn)
        for b in self.jog_btns:
            b.setEnabled(can_jog or (self._cont_jog is not None))
        self.cont_jog.setEnabled(conn and c.homed)
        zero_ok = conn and idle and (not busy or (waiting and not c.macro_running))
        for b in self.zero_btns + [self.zero_all_btn]:
            b.setEnabled(zero_ok)
        self.goto_btn.setEnabled(conn and idle and not busy)
        self.wcs.setEnabled(conn and idle and not busy)
        has_zero = self.zero_list.count() > 0
        self.zero_save_btn.setEnabled(conn and idle and not busy and c.homed)
        self.zero_restore_btn.setEnabled(conn and idle and not busy and c.homed and has_zero)
        self.zero_delete_btn.setEnabled(has_zero)
        probe_ok = conn and idle and (not busy or (waiting and not c.macro_running))
        self.probe_btn.setEnabled(probe_ok)
        self.bs_set_btn.setEnabled(conn and idle and c.homed and not c.job_active)
        self.bs_default_btn.setEnabled(conn and idle and c.homed and not busy)
        self.router_off_btn.setEnabled(conn and c.status.spindle_on and
                                       (not c.job_active or waiting or st == "Hold"))
        self.bs_measure_btn.setEnabled(probe_ok and c.homed and self.bs_enable.isChecked()
                                       and self.cfg.get("bitsetter_x") is not None)
        has_job = self.job_lines is not None
        self.run_btn.setEnabled(conn and idle and not busy and has_job)
        self.check_btn.setEnabled(conn and idle and not busy and has_job)
        self.hold_btn.setEnabled(conn and st in ("Run", "Jog"))
        self.resume_btn.setEnabled(conn and st == "Hold" and not waiting)
        self.stop_btn.setEnabled(conn and (c.job_active or st in ("Run", "Hold", "Jog")
                                           or c.status.spindle_on))
        self.banner_continue.setEnabled(conn and not c.macro_running)
        self.send_btn.setEnabled(conn and not c.job_active)
        self.cmd.setEnabled(conn and not c.job_active)

    # ---- simple actions ------------------------------------------------------------------
    def _guard(self, fn, *a):
        try:
            return fn(*a)
        except Exception as e:
            self.log(str(e), "#c62828")
            return None

    def _rt(self, b):
        if self.ctl.connected:
            self._guard(self.ctl.realtime, b)

    def _home(self):
        if QtGui.QMessageBox.question(
                self, "Home", "Home the machine now? It will move to the back-right corner. "
                "Make sure nothing is in the way.") != QtGui.QMessageBox.Yes:
            return
        self._guard(self.ctl.home)

    def _unlock(self):
        if QtGui.QMessageBox.question(
                self, "Unlock", "Unlock without homing? Machine coordinates may be wrong, so soft "
                "limits, Go to zero, BitSetter and continuous jog stay disabled until you home.") != QtGui.QMessageBox.Yes:
            return
        self._guard(self.ctl.unlock)

    def _reset(self):
        self._guard(self.ctl.soft_reset)

    def _zero(self, axes):
        self._guard(self.ctl.zero, axes)
        self.zero_set_session = True
        if "Z" in axes and self.bitsetter_ref is not None:
            self.log("Z zero changed; the BitSetter reference still applies to this bit.", "#616161")
        if self.job_lines is not None:
            QtCore.QTimer.singleShot(500, self._analyze_job)

    def _set_wcs(self, *a):
        self._guard(self.ctl.set_wcs, self.wcs.currentText())

    # ---- 3D view overlay ------------------------------------------------------------------
    def _toggle_3d(self, on):
        self.cfg["show_3d"] = bool(on)
        msettings.save(self.cfg)
        if on:
            self._update_3d()
        else:
            self.overlay.detach()

    def _update_3d(self):
        c = self.ctl
        st = c.status if c.connected else None
        pos = tuple(st.wpos) if st is not None and st.wpos else None
        env = None
        if c.connected and c.homed and st is not None and st.wco is not None:
            env = view3d.envelope_work_box(c.travel(), st.wco)
        job = view3d.job_box(getattr(self, "job_info", None)) if self.job_lines is not None else None
        try:
            self.overlay.update(pos, env, job)
        except Exception as e:
            self.show3d.setChecked(False)
            self.log("3D view overlay failed: {}".format(e), "#c62828")

    # ---- saved zeros ---------------------------------------------------------------------
    def _fill_zero_list(self, select=None):
        self.zero_list.clear()
        for name, entry in sorted((self.cfg.get("saved_zeros") or {}).items()):
            self.zero_list.addItem(name, name)
            self.zero_list.setItemData(self.zero_list.count() - 1,
                                       workzero.describe_zero(name, entry, self.to_disp, " " + self.ulabel),
                                       QtCore.Qt.ToolTipRole)
        if select:
            self.zero_list.setCurrentIndex(max(0, self.zero_list.findData(select)))

    def _save_zero(self):
        c = self.ctl
        if not c.homed:
            self.warn_box("Save zero", "Home the machine first: a saved zero is stored in machine "
                          "coordinates, which only repeat after homing.")
            return
        wcs = c.active_wcs()
        name, ok = QtGui.QInputDialog.getText(self, "Save zero", "Name for the {} work zero "
                                              "(e.g. 'Spoilboard corner' or 'Jig A'):".format(wcs))
        if not ok or not name.strip():
            return
        name = name.strip()
        if name in (self.cfg.get("saved_zeros") or {}) and QtGui.QMessageBox.question(
                self, "Save zero", "Replace the saved zero '{}'?".format(name)) != QtGui.QMessageBox.Yes:
            return
        entry = workzero.zero_entry(c.current_offset(wcs), wcs)
        workzero.save_zero(self.cfg, name, entry)
        msettings.save(self.cfg)
        self._fill_zero_list(name)
        self.log("Saved zero " + workzero.describe_zero(name, entry, self.to_disp, " " + self.ulabel), "#2e7d32")

    def _restore_zero(self):
        name = self.zero_list.currentData()
        entry = (self.cfg.get("saved_zeros") or {}).get(name)
        if not entry:
            return
        axes = "XYZ" if self.zero_with_z.isChecked() else "XY"
        if QtGui.QMessageBox.question(
                self, "Restore zero", "Set {} {} zero to the saved '{}'?{}".format(
                    entry.get("wcs", "G54"), axes, name,
                    "" if "Z" in axes else "\nZ zero stays as it is (probe Z for this bit).")) != QtGui.QMessageBox.Yes:
            return
        line = self._guard(self.ctl.restore_zero, entry, axes)
        if line:
            self.zero_set_session = True
            self.log("Restored '{}': {}".format(name, line), "#2e7d32")
            if self.job_lines is not None:
                QtCore.QTimer.singleShot(500, self._analyze_job)

    def _delete_zero(self):
        name = self.zero_list.currentData()
        if not name or QtGui.QMessageBox.question(
                self, "Delete zero", "Delete the saved zero '{}'?".format(name)) != QtGui.QMessageBox.Yes:
            return
        workzero.delete_zero(self.cfg, name)
        msettings.save(self.cfg)
        self._fill_zero_list()

    def _goto_zero(self):
        self._macro(probing.go_to_zero(self.ctl.status, self.ctl.homed), "Go to zero")

    def _send_cmd(self):
        t = self.cmd.text().strip()
        if t:
            self._send_text(t)
            self.cmd.clear()

    def _send_text(self, t):
        if not self.ctl.connected:
            return
        up = t.upper().replace(" ", "")
        if up.startswith(("M3", "M4", "M0", "M6")):
            if QtGui.QMessageBox.question(self, "Send", "Send '{}'? This can start the spindle or "
                                          "pause GRBL.".format(t)) != QtGui.QMessageBox.Yes:
                return
        self._guard(self.ctl.send, t)

    def _macro(self, gen, name, after=None):
        try:
            self.ctl.run_macro(gen, name=name)
            self._after_macro = (name, after)
            self.log("{} ...".format(name))
        except Exception as e:
            self.warn_box(name, str(e))

    def _macro_done(self, name, result):
        self.log("{}: done{}".format(name, "" if result is None else " - {}".format(result)), "#2e7d32")
        after = self._after_macro
        self._after_macro = None
        if after and after[0] == name and after[1]:
            after[1](result)

    # ---- jogging -------------------------------------------------------------------------
    def _jog_feed(self, d):
        f = msettings.JOG_FEEDS.get(self.jog_speed.currentData(), 2000.0)
        if d[2]:
            f = min(f, float(self.ctl.settings.get(112, 1000.0) or 1000.0))
        return f

    def _step_mm(self):
        steps = msettings.JOG_STEPS_IN if self.inch else msettings.JOG_STEPS_MM
        i = max(0, self.step_group.checkedId())
        return self.to_mm(steps[i])

    def _jog_step(self, dx, dy, dz):
        if not self.ctl.can_jog():
            return
        s = self._step_mm()
        d = (dx * s, dy * s, dz * s)
        self._save_cfg()
        self._guard(self.ctl.jog, d[0], d[1], d[2], self._jog_feed(d))

    def _jog_pressed(self, d):
        if not self.cont_jog.isChecked() or not self.ctl.homed:
            return
        axis = [i for i in range(3) if d[i]][0]
        travel = self.ctl.travel()
        st = self.ctl.status
        dist = grbl.continuous_jog_distance(d[axis], axis, st.mpos,
                                            travel[axis] if travel else None, homed=self.ctl.homed)
        if not dist:
            return
        delta = [0.0, 0.0, 0.0]
        delta[axis] = dist
        self._cont_jog = d
        self._guard(self.ctl.jog, delta[0], delta[1], delta[2], self._jog_feed(d))

    def _jog_released(self, d):
        if self._cont_jog is not None:
            self._cont_jog = None
            self._guard(self.ctl.jog_cancel)
            return
        self._jog_step(*d)

    # ---- probing -------------------------------------------------------------------------
    def _probe_type_changed(self, *a):
        k = self.probe_type.currentData()
        th = self.cfg.get("thickness", {})
        self.thickness.setEnabled(k in ("corner", "z", "plate"))
        if k in th:
            self.thickness.setValue(self.to_disp(float(th[k])))
        self.bore_travel.setEnabled(k in ("corner", "xy", "hole"))
        self.probe_help.setText(PROBE_HELP.get(k, ""))

    def _run_probe(self):
        k = self.probe_type.currentData()
        c = self.ctl
        if c.settings.get(13) == 1:
            self.warn_box("Probe", "GRBL reports in inches ($13=1). Set $13=0 first.")
            return
        th_mm = self.to_mm(self.thickness.value())
        if k in ("corner", "z", "plate"):
            self.cfg.setdefault("thickness", {})[k] = th_mm
        self._save_cfg()
        params = {"thickness": th_mm, "bore_travel": self.to_mm(self.bore_travel.value()),
                  "fast_feed": self.to_mm(self.probe_feed.value())}
        msg = ("{}\n\nBefore you start:\n- Router OFF.\n- Probe pin (or bit) in the collet, magnet "
               "clipped on.\n- Touch the probe to the bit: the probe light / 'Probe: TOUCHING' "
               "must react.\n\nStart probing?".format(PROBE_HELP.get(k, "")))
        if QtGui.QMessageBox.question(self, "Probe", msg) != QtGui.QMessageBox.Yes:
            return
        st = c.status
        if k == "corner":
            gen = probing.probe_corner_xyz(params, st)
        elif k in ("z", "plate"):
            gen = probing.probe_z(params, st)
        elif k == "xy":
            gen = probing.probe_bore_center(params, st, "XY")
        else:
            gen = probing.probe_bore_center(params, st, "XY")

        def after(result):
            self.zero_set_session = True
            if self.job_lines is not None:
                QtCore.QTimer.singleShot(500, self._analyze_job)
        self._macro(gen, "Probe", after)

    # ---- BitSetter -----------------------------------------------------------------------
    def _update_bs_labels(self):
        x, y = self.cfg.get("bitsetter_x"), self.cfg.get("bitsetter_y")
        self.bs_loc.setText("not set" if x is None else "X {} Y {} {}".format(
            self.fmt_pos(x), self.fmt_pos(y), self.ulabel))
        if self.bitsetter_ref is None:
            self.bs_ref.setText("Reference: not measured this session")
        else:
            self.bs_ref.setText("Reference: machine Z {} {} (measured {})".format(
                self.fmt_pos(self.bitsetter_ref), self.ulabel,
                time.strftime("%H:%M", time.localtime(self.bitsetter_ref_time))))

    def _accessories_changed(self, *a):
        self.acc = {"bitsetter": self.bs_enable.isChecked(), "bitrunner": self.br_enable.isChecked()}
        if accessories:
            accessories.save(**self.acc)
        self._save_cfg()
        self.log("Accessories: {} (re-post G-code to apply)".format(
            accessories.describe(self.acc) if accessories else self.acc))

    def _router_off(self):
        self._guard(self.ctl.spindle_off)

    def _force_m5(self):
        """After an abort: make sure the spindle output is off (no-op if a job still streams)."""
        c = self.ctl
        try:
            if c.connected and not (c.job_active and not c.stream.waiting_for_user):
                if c.state == "Hold":
                    c.spindle_off()
                elif c.state in ("Idle", "Check"):
                    c.send("M5")
        except Exception as e:
            self.log("Could not send M5: {}".format(e), "#c62828")

    def _bitsetter_default(self):
        travel = self.ctl.travel()
        if not travel:
            wa, _ = self._work_area()
            travel = wa
        if not travel:
            self.warn_box("BitSetter", "Machine travel unknown ($130/$131).")
            return
        x, y = probing.default_bitsetter_xy(travel[0], travel[1])
        if QtGui.QMessageBox.question(
                self, "BitSetter", "Raise Z and rapid to machine X {} Y {} {} (front-right)? Then jog "
                "so the bit is centred over the BitSetter button and click 'Use current "
                "position'.".format(self.fmt_pos(x), self.fmt_pos(y), self.ulabel)) != QtGui.QMessageBox.Yes:
            return

        def gen():
            mz = self.ctl.status.mpos[2] if self.ctl.status.mpos else None
            for line in probing.raise_z_lines(True, -5.0, mz):
                yield grbl.Cmd(line)
            yield grbl.Cmd("G53G0X{}Y{}".format(grbl.fmt(x, 3), grbl.fmt(y, 3)))
            yield grbl.Sync()
            return "near the BitSetter - jog over the button"
        self._macro(gen(), "Move to BitSetter")

    def _bitsetter_set_here(self):
        st = self.ctl.status
        if not st.mpos:
            return
        if QtGui.QMessageBox.question(
                self, "BitSetter", "Save machine X {} Y {} as the BitSetter location? The bit "
                "must be centred over the BitSetter button.".format(
                    self.fmt_pos(st.mpos[0]), self.fmt_pos(st.mpos[1]))) != QtGui.QMessageBox.Yes:
            return
        self.cfg["bitsetter_x"], self.cfg["bitsetter_y"] = st.mpos[0], st.mpos[1]
        self._save_cfg()
        self._update_bs_labels()

    def _bitsetter_measure(self, then=None):
        if QtGui.QMessageBox.question(
                self, "BitSetter", "Measure the bit that is in the router now? The machine raises Z, "
                "moves to the BitSetter and probes down. Router OFF.") != QtGui.QMessageBox.Yes:
            return False
        gen = probing.bitsetter_measure(msettings.bitsetter_params(self.cfg), self.ctl.status,
                                        self.ctl.homed)

        def after(z):
            self.bitsetter_ref = z
            self.bitsetter_ref_time = time.time()
            self._update_bs_labels()
            if then:
                then()
        self._macro(gen, "BitSetter", after)
        return True

    # ---- job -----------------------------------------------------------------------------
    def load_file(self, fname):
        try:
            with open(fname, "r", errors="replace") as f:
                lines = f.read().splitlines()
        except Exception as e:
            self.warn_box("Open G-code", str(e))
            return False
        self.job_lines = lines
        self.job_path = fname
        self.file_label.setText(os.path.basename(fname))
        self.file_label.setToolTip(fname)
        self._analyze_job()
        self.tabs.setCurrentIndex(2)
        self.log("Loaded {} ({} lines)".format(fname, len(lines)))
        return True

    def _load_last(self):
        f = msettings.load().get("last_file", "")
        if not f or not os.path.exists(f):
            self.warn_box("Last posted", "No posted file found. Use Post & Save first, or Open...")
            return
        self.load_file(f)

    def _browse(self):
        start = os.path.dirname(self.job_path or msettings.load().get("last_file", "") or os.path.expanduser("~"))
        f, _ = QtGui.QFileDialog.getOpenFileName(self, "Open G-code", start,
                                                 "G-code (*.nc *.gcode *.ngc *.tap *.txt);;All files (*)")
        if f:
            self.load_file(f)

    def _work_area(self):
        try:
            from machine_profiles import get_profile_manager
            p = get_profile_manager().get_active_profile()
            if p:
                return (p.work_area_x, p.work_area_y, p.work_area_z), p.name
        except Exception:
            pass
        return None, None

    def _analyze_job(self):
        if self.job_lines is None:
            return
        c = self.ctl
        rates = None
        if all(c.settings.get(k) for k in (110, 111, 112)):
            rates = (c.settings[110], c.settings[111], c.settings[112])
        info = gcode_check.analyze(self.job_lines, rates)
        wa, pname = self._work_area()
        wco = c.status.wco if c.connected else None
        warns = gcode_check.check_bounds(info, wa, wco, c.travel() if c.connected else None,
                                         c.homed if c.connected else False)
        self.job_info, self.job_warnings = info, warns
        size = info.size()
        rows = ["<b>{}</b> lines, est. time {}".format(info.lines,
                                                       gcode_check.format_duration(info.est_seconds))]
        if info.has_motion:
            rows.append("Extents X {} .. {}, Y {} .. {}, Z {} .. {} {}".format(
                self.fmt_pos(info.min[0]), self.fmt_pos(info.max[0]), self.fmt_pos(info.min[1]),
                self.fmt_pos(info.max[1]), self.fmt_pos(info.min[2]), self.fmt_pos(info.max[2]),
                self.ulabel))
        if info.tools:
            rows.append("Tools: {} ({} tool change{})".format(
                ", ".join("T%d" % t for t in info.tools), info.tool_changes,
                "" if info.tool_changes == 1 else "s"))
        if pname:
            rows.append("Checked against profile: {}".format(html.escape(pname)))
        for w in warns:
            rows.append('<span style="color:#c62828">&#9888; {}</span>'.format(html.escape(w)))
        self.job_text.setText("<br>".join(rows))

    def _run_job(self):
        c = self.ctl
        if c.state == "Alarm":
            self.warn_box("Run", "The machine is in ALARM. Home (or unlock) first.")
            return
        if c.state != "Idle":
            self.warn_box("Run", "The machine must be Idle to start (it is {}).".format(c.state))
            return
        self._analyze_job()
        info = self.job_info
        need_ref = (self.bs_enable.isChecked() and info.tool_changes > 0
                    and self.bitsetter_ref is None)
        txt = ["<b>File:</b> {}".format(html.escape(self.job_path or "")),
               "<b>Lines:</b> {}  <b>Est. time:</b> {}".format(
                   info.lines, gcode_check.format_duration(info.est_seconds)),
               "<b>Tools:</b> {}".format(", ".join("T%d" % t for t in info.tools) or "one tool"),
               "<b>Homed:</b> {}  <b>Zero set this session:</b> {}".format(
                   "yes" if c.homed else "NO", "yes" if self.zero_set_session else "NO"),
               "<b>Work zero (machine):</b> X {} Y {} Z {}".format(
                   *(self.fmt_pos(v) for v in (c.status.wco or (0, 0, 0))))]
        if info.tool_changes and not self.bs_enable.isChecked():
            txt.append("Tool changes pause the job; re-zero Z with the probe after each one "
                       "(no BitSetter).")
        if need_ref:
            txt.append("<b>The current bit will be measured on the BitSetter first.</b>")
        for w in self.job_warnings:
            txt.append('<span style="color:#c62828">&#9888; {}</span>'.format(html.escape(w)))
        txt.append("<br>Bit clamped and the right tool in? Stock held down? Dust collection on? "
                   "Turn the router on now if it is manual.")
        box = QtGui.QMessageBox(self)
        box.setWindowTitle("Run job")
        box.setTextFormat(QtCore.Qt.RichText)
        box.setText("<br>".join(txt))
        run = box.addButton("Run", QtGui.QMessageBox.AcceptRole)
        box.addButton(QtGui.QMessageBox.Cancel)
        box.setDefaultButton(QtGui.QMessageBox.Cancel)
        box.exec_()
        if box.clickedButton() is not run:
            return
        if self.job_warnings and QtGui.QMessageBox.warning(
                self, "Run job", "There are warnings about this job. Run it anyway?",
                QtGui.QMessageBox.Yes | QtGui.QMessageBox.No,
                QtGui.QMessageBox.No) != QtGui.QMessageBox.Yes:
            return
        if need_ref:
            gen = probing.bitsetter_measure(msettings.bitsetter_params(self.cfg), c.status, c.homed)

            def after(z):
                self.bitsetter_ref = z
                self.bitsetter_ref_time = time.time()
                self._update_bs_labels()
                QtCore.QTimer.singleShot(300, self._start_stream)
            self._macro(gen, "BitSetter", after)
            return
        self._start_stream()

    def _start_stream(self):
        info = self.job_info
        job = JobStream(self.job_lines, os.path.basename(self.job_path or "job"), self.job_path,
                        info.line_times if info else None)
        self.ctl.log_job_lines = self.show_job_lines.isChecked()
        try:
            self.ctl.start_job(job)
        except Exception as e:
            self.warn_box("Run", str(e))

    def _check_job(self):
        c = self.ctl
        lines = [l for l in self.job_lines]
        job = JobStream(lines, "check", self.job_path)
        job.items = [it for it in job.items if it[0] == "line"]      # no pauses in check mode
        job.total = len(job.items)
        try:
            r = c.send("$C", wait=True, timeout=5)
            if r != "ok":
                raise RuntimeError("could not enter check mode: {}".format(r))
            self._checking = True
            st = c.wait_status(1.0)
            if st is None or st.state != "Check":
                c.wait_status(1.0)
            c.start_job(job, check=True)
            self.log("Checking {} lines in check mode ($C)...".format(job.total))
        except Exception as e:
            self._checking = False
            self.warn_box("Check", str(e))

    def _show_progress(self, p):
        if not p:
            return
        self.progress.setValue(int(1000 * p.get("fraction", 0)))
        self.progress_text.setText("Line {} / {}   elapsed {}   remaining ~{}{}".format(
            p.get("acked"), p.get("total"), gcode_check.format_duration(p.get("elapsed")),
            gcode_check.format_duration(p.get("eta")),
            "   errors: {}".format(p["errors"]) if p.get("errors") else ""))

    def _hold(self):
        self._rt(grbl.RT_HOLD)

    def _resume(self):
        self._guard(self.ctl.resume_job) if self.ctl.job_active else self._rt(grbl.RT_RESUME)

    def _stop(self):
        self._hide_banner()
        self._checking = False
        if not self.ctl.job_active and self.ctl.state == "Idle":
            self._force_m5()          # nothing moving: just make sure the router output is off
            return
        self._guard(self.ctl.stop_job)
        self.log("Stopping: feed hold, reset, spindle off, raise Z", "#c62828")

    # ---- tool change / pauses ------------------------------------------------------------
    def _on_pause(self, info):
        self._pause = info
        self.tabs.setCurrentIndex(2)
        if info.get("kind") == "tool_change":
            tool = info.get("tool")
            travel = self.ctl.travel()
            if not travel:
                wa, _ = self._work_area()
                travel = wa
            change_xy = probing.tool_change_xy(
                self.tc_pos.currentData(),
                (self.cfg.get("bitsetter_x"), self.cfg.get("bitsetter_y")), travel)

            def after(back):
                self._back_xy = back
                self._show_banner(info)
            self._macro(probing.tool_change_go(msettings.bitsetter_params(self.cfg), self.ctl.homed,
                                               change_xy), "Tool change", after)
        else:
            self._back_xy = None
            self._show_banner(info)
        try:
            QtGui.QApplication.beep()
        except Exception:
            pass

    def _show_banner(self, info):
        if info.get("kind") == "tool_change":
            t = info.get("tool")
            txt = "<b>Tool change: put in T{}</b>".format(t if t is not None else "?")
            if info.get("comment"):
                txt += "<br>{}".format(html.escape(info["comment"]))
            txt += ("<br>The router output is off (M5)." if self.br_enable.isChecked()
                    else "<br>Switch the router OFF before touching the bit.")
            if self.bs_enable.isChecked() and self.bitsetter_ref is not None:
                txt += ("<br>Router off, swap the bit, then Continue: the new bit is measured on "
                        "the BitSetter and Z is adjusted.")
                self.banner_continue.setText("Measure && continue")
            else:
                txt += ("<br>Router off, swap the bit, then re-zero Z (Probe tab, Z only, or jog "
                        "+ Zero Z). Jogging is allowed now. Continue when done.")
                self.banner_continue.setText("Continue")
        else:
            txt = "<b>Program pause (M0)</b>"
            if info.get("comment"):
                txt += "<br>{}".format(html.escape(info["comment"]))
            self.banner_continue.setText("Continue")
        self.banner_text.setText(txt)
        self.banner.show()

    def _hide_banner(self):
        self.banner.hide()
        self._pause = None

    def _pause_continue(self):
        info = self._pause or {}
        kind = info.get("kind")
        if kind == "error":
            self._hide_banner()
            self._guard(self.ctl.resume_job)
            return
        if kind == "tool_change":
            use_bs = self.bs_enable.isChecked() and self.bitsetter_ref is not None
            if not use_bs and not QtGui.QMessageBox.question(
                    self, "Continue", "Is the new bit in and Z re-zeroed for it?") == QtGui.QMessageBox.Yes:
                return
            gen = probing.tool_change_finish(
                msettings.bitsetter_params(self.cfg), self.ctl.status, self.ctl.homed,
                self.bitsetter_ref if use_bs else None, self._back_xy, info.get("restore"), use_bs)

            def after(new_ref):
                if use_bs and new_ref is not None:
                    self.bitsetter_ref = new_ref
                    self.bitsetter_ref_time = time.time()
                    self._update_bs_labels()
                self._hide_banner()
                self._guard(self.ctl.resume_job)
                self.log("Tool change done, job continues. Turn the router back on if manual.",
                         "#2e7d32")
            self._macro(gen, "Tool change finish", after)
            return
        self._hide_banner()
        if info.get("restore"):
            self._guard(self.ctl.send, info["restore"])
        self._guard(self.ctl.resume_job)

    def shutdown(self):
        try:
            self.timer.stop()
            if self.ctl.connected:
                self.ctl.disconnect()
        except Exception:
            pass


# ---- dock management ----------------------------------------------------------------------
_panel = None


def get_dock(create=True):
    global _panel
    mw = Gui.getMainWindow()
    dock = mw.findChild(QtGui.QDockWidget, DOCK_NAME)
    if dock is None and create:
        dock = QtGui.QDockWidget("Shapeoko Control", mw)
        dock.setObjectName(DOCK_NAME)
        scroll = QtGui.QScrollArea()
        scroll.setWidgetResizable(True)
        _panel = MachinePanel()
        scroll.setWidget(_panel)
        dock.setWidget(scroll)
        mw.addDockWidget(QtCore.Qt.RightDockWidgetArea, dock)
        try:
            QtGui.QApplication.instance().aboutToQuit.connect(_panel.shutdown)
        except Exception:
            pass
    return dock


def get_panel():
    get_dock(True)
    return _panel


def open_panel(load_file=None):
    dock = get_dock(True)
    dock.show()
    dock.raise_()
    if load_file:
        _panel.load_file(load_file)
    return _panel


class MachineControlCommand:
    def GetResources(self):
        return {"Pixmap": _icon(), "MenuText": "Shapeoko Control",
                "ToolTip": "Connect to the Shapeoko: jog, zero, BitZero probing, BitSetter tool "
                           "changes and running G-code"}

    def Activated(self):
        dock = get_dock(False)
        if dock is not None and dock.isVisible():
            dock.hide()
        else:
            open_panel()

    def IsActive(self):
        return True


Gui.addCommand("FreeShapeoko_MachineControl", MachineControlCommand())
