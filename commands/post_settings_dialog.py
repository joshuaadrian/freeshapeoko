"""Post Settings dialog: sender preset + formatting options, saved to preferences and applied
to the active Job (Post & Save always uses the saved settings)."""
import os
import sys

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui

import freeshapeoko_path
if freeshapeoko_path.mod_path() not in sys.path:
    sys.path.insert(0, freeshapeoko_path.mod_path())

import post_settings
import accessories
from units_manager import get_units_manager


class PostSettingsDialog(QtGui.QDialog):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Post Settings")
        self.um = get_units_manager()
        self._loading = False
        lay = QtGui.QVBoxLayout(self)
        form = QtGui.QFormLayout()
        lay.addLayout(form)

        self.sender = QtGui.QComboBox()
        for sid, sp in post_settings.SENDERS.items():
            self.sender.addItem(sp["label"], sid)
        self.sender.setToolTip("Choosing a sender sets its tool-change handling, file type, and formatting")
        form.addRow("G-code sender:", self.sender)
        self.note = QtGui.QLabel("")
        self.note.setWordWrap(True)
        form.addRow("", self.note)

        self.tool_change = QtGui.QComboBox()
        for k, label in post_settings.TOOL_CHANGE_MODES.items():
            self.tool_change.addItem(label, k)
        form.addRow("Tool changes:", self.tool_change)

        self.ext = QtGui.QComboBox()
        for e in post_settings.EXTENSIONS:
            self.ext.addItem(e, e)
        form.addRow("File type:", self.ext)

        self.precision = QtGui.QSpinBox()
        self.precision.setRange(1, 6)
        form.addRow("Decimal places:", self.precision)

        self.safe_z = QtGui.QDoubleSpinBox()
        self.safe_z.setDecimals(4)
        self.safe_z.setRange(0.0, 1000.0)
        self.safe_z.setSuffix(" " + self.um.get_unit_label().strip())
        self.safe_z.setToolTip("Height for retracts at the start, the end, and tool changes")
        form.addRow("Safe Z:", self.safe_z)

        self.line_numbers = QtGui.QCheckBox("Line numbers (N10, N20, ...)")
        form.addRow(self.line_numbers)
        self.comments = QtGui.QCheckBox("Comments (operation names, router dial, tool change notes)")
        form.addRow(self.comments)
        self.return_home = QtGui.QCheckBox("Return to X0 Y0 at the end")
        form.addRow(self.return_home)
        self.header = QtGui.QLineEdit()
        self.header.setPlaceholderText("e.g. Walnut sign | 1/4\" + 60 deg V-bit")
        self.header.setToolTip("Extra comment lines at the top of the file; use | for a new line")
        form.addRow("Header note:", self.header)

        acc_box = QtGui.QGroupBox("Machine accessories (active machine profile)")
        af = QtGui.QFormLayout(acc_box)
        acc = accessories.load()
        self.bitsetter = QtGui.QCheckBox("BitSetter installed (tool length sensor)")
        self.bitsetter.setChecked(acc["bitsetter"])
        self.bitsetter.setToolTip("Tool changes stay M6 T# so Carbide Motion, gSender or Shapeoko "
                                  "Control measure each new bit and adjust Z")
        af.addRow(self.bitsetter)
        self.bitrunner = QtGui.QCheckBox("BitRunner installed (router switched by the controller)")
        self.bitrunner.setChecked(acc["bitrunner"])
        self.bitrunner.setToolTip("On: M3 starts the router, M5 stops it, with a spin-up dwell. "
                                  "Off: the file pauses (M0) to ask you to switch the router on/off "
                                  "and notes the dial setting.")
        af.addRow(self.bitrunner)
        self.dwell = QtGui.QDoubleSpinBox()
        self.dwell.setRange(0.0, 30.0)
        self.dwell.setDecimals(1)
        self.dwell.setSuffix(" s")
        self.dwell.setToolTip("Pause after M3 so the router reaches speed before cutting (G4 P)")
        af.addRow("Router spin-up dwell:", self.dwell)
        self.acc_warn = QtGui.QLabel("")
        self.acc_warn.setWordWrap(True)
        self.acc_warn.setStyleSheet("color: #c62828;")
        af.addRow(self.acc_warn)
        lay.addWidget(acc_box)
        self.bitsetter.toggled.connect(self._update_acc)
        self.bitrunner.toggled.connect(self._update_acc)
        self.tool_change.currentIndexChanged.connect(self._update_acc)

        self._build_corner(lay)
        self._build_load(lay)
        self._build_custom(lay)

        bb = QtGui.QDialogButtonBox(QtGui.QDialogButtonBox.Save | QtGui.QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

        self.set_settings(settings)
        self.sender.currentIndexChanged.connect(self._sender_changed)
        self._update_acc()

    # -- adaptive corner feed ------------------------------------------------------
    def _build_corner(self, lay):
        self.corner_box = QtGui.QGroupBox("Adaptive corner feed (slow down in sharp corners)")
        self.corner_box.setCheckable(True)
        self.corner_box.setChecked(False)
        self.corner_box.setToolTip("Like Carbide Create Pro: the feed drops near sharp direction changes and around "
                                   "tight arcs, for cleaner corners and less bit load. Simulate's run time "
                                   "and the feeds check follow it.")
        f = QtGui.QFormLayout(self.corner_box)
        self.corner_pct = QtGui.QSpinBox()
        self.corner_pct.setRange(10, 100)
        self.corner_pct.setSuffix(" %")
        self.corner_pct.setToolTip("Feed in a corner, as a percentage of the toolpath's feed")
        f.addRow("Corner feed:", self.corner_pct)
        self.corner_angle = QtGui.QSpinBox()
        self.corner_angle.setRange(10, 170)
        self.corner_angle.setSuffix(" \u00b0")
        self.corner_angle.setToolTip("Slow down where the path turns by at least this much (90 = square corners)")
        f.addRow("Corners sharper than:", self.corner_angle)
        self.corner_dist = QtGui.QDoubleSpinBox()
        self.corner_dist.setRange(0.1, 50.0)
        self.corner_dist.setDecimals(2)
        self.corner_dist.setSuffix(" mm")
        self.corner_dist.setToolTip("How far before and after the corner the slower feed is used")
        f.addRow("Slow-down distance:", self.corner_dist)
        self.corner_radius = QtGui.QDoubleSpinBox()
        self.corner_radius.setRange(0.0, 100.0)
        self.corner_radius.setDecimals(2)
        self.corner_radius.setSuffix(" mm")
        self.corner_radius.setToolTip("Arcs tighter than this radius run at the corner feed all the way (0 = off)")
        f.addRow("Arcs smaller than:", self.corner_radius)
        lay.addWidget(self.corner_box)

    def _corner_settings(self):
        return {"enabled": self.corner_box.isChecked(), "min_pct": self.corner_pct.value(),
                "angle": self.corner_angle.value(), "distance": self.corner_dist.value(),
                "radius": self.corner_radius.value()}

    # -- load-based adaptive feed ----------------------------------------------------
    def _build_load(self, lay):
        self.load_box = QtGui.QGroupBox("Adaptive feed by load (faster in light cuts, slower in full slots)")
        self.load_box.setCheckable(True)
        self.load_box.setChecked(False)
        self.load_box.setToolTip("The job is replayed on Simulate's stock model: where the bit is only lightly "
                                 "engaged (finishing passes, small stepovers, air) the feed goes up; where it is "
                                 "buried (slotting) it goes down. Simulate's run time uses the same feeds.")
        f = QtGui.QFormLayout(self.load_box)
        self.load_min = QtGui.QSpinBox()
        self.load_min.setRange(20, 100)
        self.load_min.setSuffix(" %")
        self.load_min.setToolTip("Lowest feed, as a percentage of the toolpath's feed (full slot)")
        f.addRow("Slowest:", self.load_min)
        self.load_max = QtGui.QSpinBox()
        self.load_max.setRange(100, 300)
        self.load_max.setSuffix(" %")
        self.load_max.setToolTip("Highest feed, as a percentage of the toolpath's feed (light cuts and air)")
        f.addRow("Fastest:", self.load_max)
        self.load_nominal = QtGui.QSpinBox()
        self.load_nominal.setRange(5, 100)
        self.load_nominal.setSuffix(" %")
        self.load_nominal.setToolTip("Engagement your feeds are set for (50 % = a half-diameter side cut). At this "
                                     "engagement the feed is unchanged.")
        f.addRow("Feeds are set for engagement:", self.load_nominal)
        self.load_step = QtGui.QDoubleSpinBox()
        self.load_step.setRange(0.5, 20.0)
        self.load_step.setDecimals(1)
        self.load_step.setSuffix(" mm")
        self.load_step.setToolTip("Cuts are checked (and may change feed) every this many mm")
        f.addRow("Check every:", self.load_step)
        lay.addWidget(self.load_box)

    def _load_settings(self):
        return {"enabled": self.load_box.isChecked(), "min_pct": self.load_min.value(),
                "max_pct": self.load_max.value(), "nominal": self.load_nominal.value(),
                "step": self.load_step.value()}

    # -- custom G-code: startup, footer, per-tool blocks ------------------------------
    def _build_custom(self, lay):
        self.custom_box = QtGui.QGroupBox("Custom G-code (advanced)")
        self.custom_box.setCheckable(True)
        self.custom_box.setChecked(False)
        cl = QtGui.QVBoxLayout(self.custom_box)
        self.custom_body = QtGui.QWidget()
        cl.addWidget(self.custom_body)
        body = QtGui.QVBoxLayout(self.custom_body)
        body.setContentsMargins(0, 0, 0, 0)
        names = ", ".join("{%s}" % k for k in list(post_settings.PLACEHOLDERS))
        tnames = ", ".join("{%s}" % k for k in list(post_settings.TOOL_PLACEHOLDERS))
        help_ = QtGui.QLabel("One G-code line per row. These go into every posted file. Placeholders: %s. "
                             "In tool blocks also: %s. Use ( ) or ; for comments.<br>"
                             "<b>Conditions</b> (like Carbide Create Pro's <i>if</i> in onSection / onOpen): put "
                             "<tt>#if first_tool</tt>, <tt>#elif tool_type == \"vbit\"</tt>, <tt>#else</tt> and "
                             "<tt>#endif</tt> on their own lines; in the tool table separate lines with |. "
                             "Operators: == != &lt; &gt; and or not in, contains(a, b), lower(a)." % (names, tnames))
        help_.setWordWrap(True)
        help_.setTextFormat(QtCore.Qt.RichText)
        help_.setStyleSheet("color: #666; font-size: 10px;")
        body.addWidget(help_)

        self.startup = QtGui.QPlainTextEdit()
        self.startup.setPlaceholderText("e.g. G54")
        self.startup.setMaximumHeight(64)
        self.startup.setToolTip("Added after the setup block (G90, units, plane) and before the first move")
        self.startup_preset = QtGui.QComboBox()
        for label, text in post_settings.STARTUP_PRESETS:
            self.startup_preset.addItem(label, text)
        self.startup_preset.setToolTip("Fill the startup box from a ready-made sequence")
        self.startup_preset.activated.connect(lambda i: self.startup.setPlainText(self.startup_preset.itemData(i)))
        self.footer = QtGui.QPlainTextEdit()
        self.footer.setPlaceholderText("e.g. M9")
        self.footer.setMaximumHeight(64)
        self.footer.setToolTip("Added at the end of the file, after the return move and before M2")
        self.footer_preset = QtGui.QComboBox()
        for label, text in post_settings.FOOTER_PRESETS:
            self.footer_preset.addItem(label, text)
        self.footer_preset.activated.connect(lambda i: self.footer.setPlainText(self.footer_preset.itemData(i)))
        f = QtGui.QFormLayout()
        f.addRow("Startup preset:", self.startup_preset)
        f.addRow("Startup sequence:", self.startup)
        f.addRow("Footer preset:", self.footer_preset)
        f.addRow("Footer:", self.footer)
        body.addLayout(f)

        self.blocks = QtGui.QTableWidget(0, 3)
        self.blocks.setHorizontalHeaderLabels(["Tool (*, 1,2 or name)", "Before tool change", "After bit is running"])
        self.blocks.horizontalHeader().setStretchLastSection(True)
        self.blocks.setColumnWidth(0, 130)
        self.blocks.setColumnWidth(1, 200)
        self.blocks.setMaximumHeight(120)
        self.blocks.setToolTip("Per-tool G-code. Tool: * for every tool, tool numbers like 1,3, or part of a "
                               "tool name. Several lines in a cell: separate them with |")
        body.addWidget(QtGui.QLabel("Per-tool blocks:"))
        body.addWidget(self.blocks)
        row = QtGui.QHBoxLayout()
        add = QtGui.QPushButton("Add tool block")
        rem = QtGui.QPushButton("Remove")
        add.setAutoDefault(False)
        rem.setAutoDefault(False)
        add.clicked.connect(lambda: self._add_block_row("*", "", ""))
        rem.clicked.connect(self._remove_block_row)
        row.addWidget(add)
        row.addWidget(rem)
        row.addStretch(1)
        body.addLayout(row)
        self.custom_warn = QtGui.QLabel("")
        self.custom_warn.setWordWrap(True)
        self.custom_warn.setStyleSheet("color: #c62828;")
        body.addWidget(self.custom_warn)
        lay.addWidget(self.custom_box)
        self.custom_box.toggled.connect(self.custom_body.setVisible)
        self.custom_body.setVisible(False)
        self.startup.textChanged.connect(self._update_custom_warn)
        self.footer.textChanged.connect(self._update_custom_warn)
        self.blocks.itemChanged.connect(lambda *_a: self._update_custom_warn())

    def _add_block_row(self, match, before, after):
        r = self.blocks.rowCount()
        self.blocks.insertRow(r)
        for c, text in enumerate((match, before.replace("\n", " | "), after.replace("\n", " | "))):
            self.blocks.setItem(r, c, QtGui.QTableWidgetItem(text))

    def _remove_block_row(self):
        r = self.blocks.currentRow()
        if r >= 0:
            self.blocks.removeRow(r)
            self._update_custom_warn()

    def _cell(self, r, c):
        it = self.blocks.item(r, c)
        return it.text() if it is not None else ""

    def _tool_blocks(self):
        return [{"match": self._cell(r, 0), "before": self._cell(r, 1), "after": self._cell(r, 2)}
                for r in range(self.blocks.rowCount())]

    def _update_custom_warn(self, *_a):
        if self._loading:
            return
        self.custom_warn.setText("\n".join(post_settings.block_warnings(self.settings())))

    def accessories(self):
        return {"bitsetter": self.bitsetter.isChecked(), "bitrunner": self.bitrunner.isChecked()}

    def _update_acc(self, *a):
        self.dwell.setEnabled(self.bitrunner.isChecked())
        self.acc_warn.setText(post_settings.bitsetter_warning(self.settings(), self.accessories()))

    def _select(self, combo, value):
        i = combo.findData(value)
        if i >= 0:
            combo.setCurrentIndex(i)

    def set_settings(self, s):
        self._loading = True
        self._select(self.sender, s["sender"])
        self._select(self.tool_change, s["tool_change"])
        self._select(self.ext, s["extension"])
        self.precision.setValue(int(s["precision"]))
        self.safe_z.setValue(self.um.mm_to_display(s["safe_z_mm"]))
        self.line_numbers.setChecked(bool(s["line_numbers"]))
        self.comments.setChecked(bool(s["comments"]))
        self.return_home.setChecked(bool(s["return_home"]))
        self.header.setText(s["header"])
        self.dwell.setValue(float(s.get("spindle_dwell_s", 3.0)))
        self.startup.setPlainText(s.get("startup", ""))
        self.footer.setPlainText(s.get("footer", ""))
        self.blocks.setRowCount(0)
        for r in s.get("tool_blocks", []):
            self._add_block_row(r["match"], r["before"], r["after"])
        has = bool(s.get("startup") or s.get("footer") or s.get("tool_blocks"))
        self.custom_box.setChecked(has)
        self.custom_body.setVisible(has)
        cf = s.get("corner_feed") or {}
        self.corner_box.setChecked(bool(cf.get("enabled")))
        self.corner_pct.setValue(int(round(cf.get("min_pct", 50))))
        self.corner_angle.setValue(int(round(cf.get("angle", 60))))
        self.corner_dist.setValue(float(cf.get("distance", 2.0)))
        self.corner_radius.setValue(float(cf.get("radius", 2.0)))
        lf = s.get("load_feed") or {}
        self.load_box.setChecked(bool(lf.get("enabled")))
        self.load_min.setValue(int(round(lf.get("min_pct", 60))))
        self.load_max.setValue(int(round(lf.get("max_pct", 150))))
        self.load_nominal.setValue(int(round(lf.get("nominal", 50))))
        self.load_step.setValue(float(lf.get("step", 2.0)))
        self.note.setText(post_settings.SENDERS.get(s["sender"], {}).get("note", ""))
        self._loading = False

    def _sender_changed(self, _i):
        if not self._loading:
            self.set_settings(post_settings.preset(self.sender.currentData(), self.settings()))

    def settings(self):
        return post_settings.normalized({
            "sender": self.sender.currentData(),
            "tool_change": self.tool_change.currentData(),
            "extension": self.ext.currentData(),
            "precision": self.precision.value(),
            "safe_z_mm": round(self.um.display_to_mm(self.safe_z.value()), 2),
            "line_numbers": self.line_numbers.isChecked(),
            "comments": self.comments.isChecked(),
            "return_home": self.return_home.isChecked(),
            "header": self.header.text(),
            "spindle_dwell_s": self.dwell.value(),
            "startup": self.startup.toPlainText(),
            "footer": self.footer.toPlainText(),
            "tool_blocks": self._tool_blocks(),
            "corner_feed": self._corner_settings(),
            "load_feed": self._load_settings(),
        })


def _active_job():
    doc = App.ActiveDocument
    if doc is None:
        return None
    for o in doc.Objects:
        if hasattr(o, "Operations") and hasattr(o, "Stock") and hasattr(o, "PostProcessorArgs"):
            return o
    return None


class PostSettingsCommand:
    def GetResources(self):
        icon = freeshapeoko_path.resource_path("Resources", "icons", "PostSettings.svg")
        return {"Pixmap": icon, "MenuText": "Post Settings...",
                "ToolTip": "Choose your G-code sender and output formatting for Post & Save"}

    def IsActive(self):
        return True

    def Activated(self):
        d = PostSettingsDialog(post_settings.load(), Gui.getMainWindow())
        if not d.exec_():
            return
        s = d.settings()
        post_settings.save(s)
        accessories.save(**d.accessories())
        job = _active_job()
        if job is not None:
            args = post_settings.apply_to_job(job, s)
            App.Console.PrintMessage(f"FreeShapeoko: post settings applied to {job.Label}: {args}\n")
        else:
            App.Console.PrintMessage("FreeShapeoko: post settings saved\n")


Gui.addCommand("FreeShapeoko_PostSettings", PostSettingsCommand())
