"""Workflow panel: Carbide Create-style step guide (Job -> Design -> Toolpaths -> Simulate -> Save G-code ->
Machine) docked beside the 3D view, with the current step highlighted, progress, one-click tools and help."""

# SPDX-License-Identifier: LGPL-2.1-or-later

import sys

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui

import freeshapeoko_path
if freeshapeoko_path.mod_path() not in sys.path:
    sys.path.insert(0, freeshapeoko_path.mod_path())

import workflow

DOCK_NAME = "FreeShapeokoWorkflow"
DONE, CURRENT, TODO = "\u2714", "\u25b6", "\u25cb"


class WorkflowPanel(QtGui.QWidget):
    def __init__(self):
        super().__init__()
        lay = QtGui.QVBoxLayout(self)
        self.progress = QtGui.QProgressBar()
        self.progress.setFormat("%v of %m steps done")
        lay.addWidget(self.progress)
        self.rows = {}
        for sid, title, summary, _help, cmds in workflow.STEPS:
            box = QtGui.QGroupBox()
            bl = QtGui.QVBoxLayout(box)
            head = QtGui.QLabel()
            head.setTextFormat(QtCore.Qt.RichText)
            bl.addWidget(head)
            detail = QtGui.QLabel()
            detail.setWordWrap(True)
            bl.addWidget(detail)
            btns = QtGui.QHBoxLayout()
            for c in cmds:
                b = QtGui.QToolButton()
                b.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
                b.setProperty("fs_command", c)
                b.clicked.connect(lambda _=False, name=c: self._run(name))
                btns.addWidget(b)
            hb = QtGui.QToolButton()
            hb.setText("?")
            hb.setToolTip("What to do in this step")
            hb.clicked.connect(lambda _=False, s=sid: self.show_help(s))
            btns.addStretch(1)
            btns.addWidget(hb)
            bl.addLayout(btns)
            lay.addWidget(box)
            self.rows[sid] = (box, head, detail, btns)
        self.help = QtGui.QLabel()
        self.help.setWordWrap(True)
        self.help.setFrameShape(QtGui.QFrame.StyledPanel)
        self.help.setMargin(6)
        lay.addWidget(self.help)
        lay.addStretch(1)
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(1500)
        self.timer.timeout.connect(self.refresh)
        self._help_for = None
        self._label_buttons()
        self.refresh()

    def _label_buttons(self):
        for sid, (_box, _h, _d, btns) in self.rows.items():
            for i in range(btns.count()):
                w = btns.itemAt(i).widget()
                if w is None or not w.property("fs_command"):
                    continue
                name = w.property("fs_command")
                try:
                    act = Gui.Command.get(name).getAction()
                    a = act[0] if act else None
                    if a is not None:
                        w.setIcon(a.icon())
                        w.setText(a.text().replace("&", "").rstrip("."))
                        w.setToolTip(a.toolTip())
                        continue
                except Exception:
                    pass
                w.setText(name.replace("FreeShapeoko_", ""))

    def _run(self, name):
        try:
            Gui.runCommand(name)
        except Exception as e:
            App.Console.PrintWarning("FreeShapeoko: {} failed: {}\n".format(name, e))
        self.refresh()

    def steps(self):
        return workflow.status(App.ActiveDocument)

    def refresh(self):
        try:
            steps = self.steps()
        except Exception as e:
            App.Console.PrintLog("FreeShapeoko: workflow refresh failed: {}\n".format(e))
            return
        done, total = workflow.progress(steps)
        self.progress.setMaximum(total)
        self.progress.setValue(done)
        cur = None
        for s in steps:
            box, head, detail, _b = self.rows[s["id"]]
            mark = DONE if s["done"] else (CURRENT if s["current"] else TODO)
            color = "#2e7d32" if s["done"] else ("#1565c0" if s["current"] else "#777777")
            head.setText("<span style='color:{}'>{}</span> <b>{}</b> - {}".format(
                color, mark, s["title"], s["summary"]))
            detail.setText(s["detail"])
            box.setStyleSheet("QGroupBox { border: 2px solid #1565c0; border-radius: 4px; }" if s["current"] else "")
            if s["current"]:
                cur = s["id"]
        if self._help_for is None:
            self.show_help(cur, remember=False)
        return steps

    def show_help(self, sid, remember=True):
        if remember:
            self._help_for = sid
        for s_id, title, _summary, help_text, _c in workflow.STEPS:
            if s_id == sid:
                self.help.setText("<b>{}</b><br>{}".format(title, help_text))
                self.current_help = sid


class WorkflowDock(QtGui.QDockWidget):
    def __init__(self, parent):
        super().__init__("Workflow", parent)
        self.setObjectName(DOCK_NAME)
        scroll = QtGui.QScrollArea()
        scroll.setWidgetResizable(True)
        self.panel = WorkflowPanel()
        scroll.setWidget(self.panel)
        self.setWidget(scroll)

    def showEvent(self, ev):
        self.panel.refresh()
        self.panel.timer.start()
        super().showEvent(ev)

    def hideEvent(self, ev):
        self.panel.timer.stop()
        super().hideEvent(ev)


def get_dock(create=True):
    mw = Gui.getMainWindow()
    dock = mw.findChild(QtGui.QDockWidget, DOCK_NAME)
    if dock is None and create:
        dock = WorkflowDock(mw)
        mw.addDockWidget(QtCore.Qt.LeftDockWidgetArea, dock)
    return dock


class WorkflowCommand:
    def GetResources(self):
        return {"Pixmap": freeshapeoko_path.resource_path("Resources", "icons", "Workflow.svg"),
                "MenuText": "Workflow Guide",
                "ToolTip": "Step-by-step guide like Carbide Create: job, design, toolpaths, simulate, save "
                           "G-code, run - shows where you are and what to do next"}

    def IsActive(self):
        return True

    def Activated(self):
        dock = get_dock(True)
        if dock.isVisible():
            dock.hide()
        else:
            dock.show()
            dock.raise_()


Gui.addCommand("FreeShapeoko_Workflow", WorkflowCommand())
