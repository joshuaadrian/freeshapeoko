"""Optionally show FreeShapeoko wizard dialogs docked in FreeCAD's Tasks panel.

Off by default (Preferences key ``WizardsInTaskPanel``, toggled from the FreeShapeoko menu). When on,
``exec_dialog(d)`` puts the dialog's widget in the Tasks panel with FreeCAD's own OK / Cancel buttons and
waits in a local event loop, so callers keep the same "``if d.exec_():``" flow as a modal dialog. The 3D view
and tree stay usable while the panel is open (e.g. to look at the selection). If a task dialog is already
open, or anything goes wrong, it falls back to the normal modal dialog.
"""

# SPDX-License-Identifier: LGPL-2.1-or-later

import FreeCAD as App

try:
    from PySide import QtCore, QtGui
except ImportError:  # pragma: no cover
    from PySide2 import QtCore, QtGui

PREF_PATH = "User parameter:BaseApp/Preferences/Mod/FreeShapeoko"
PREF_KEY = "WizardsInTaskPanel"


def enabled():
    return bool(App.ParamGet(PREF_PATH).GetBool(PREF_KEY, False))


def set_enabled(on):
    App.ParamGet(PREF_PATH).SetBool(PREF_KEY, bool(on))


def _gui():
    try:
        import FreeCADGui as Gui
        if not App.GuiUp:
            return None
        return Gui
    except Exception:
        return None


def _ok_cancel_buttons(dialog):
    """The dialog's own OK / Cancel buttons (hidden while docked; the Tasks panel has its own)."""
    out = []
    for bb in dialog.findChildren(QtGui.QDialogButtonBox):
        for which in (QtGui.QDialogButtonBox.Ok, QtGui.QDialogButtonBox.Cancel):
            b = bb.button(which)
            if b is not None:
                out.append(b)
    return out


class DockedDialog:
    """Task panel wrapper around a QDialog. accept()/reject() are called by FreeCAD's OK / Cancel."""

    def __init__(self, dialog):
        self.dialog = dialog
        dialog.setWindowFlags(QtCore.Qt.Widget)      # embed, not a separate top-level window
        self.form = dialog
        self.result = None
        self.loop = QtCore.QEventLoop()
        self._hidden = [b for b in _ok_cancel_buttons(dialog) if not b.isHidden()]
        for b in self._hidden:
            b.hide()
        dialog.finished.connect(self._finished)

    def getStandardButtons(self):
        return int(QtGui.QDialogButtonBox.Ok | QtGui.QDialogButtonBox.Cancel)

    def _finished(self, code):
        if self.result is None:
            self.result = int(code)
            self._close()

    def _close(self):
        # FreeCAD deletes the panel's widgets on close; take the dialog back first so callers can still
        # read its values after exec_ returns.
        try:
            self.dialog.hide()
            self.dialog.setParent(None)
            self.dialog.setWindowFlags(QtCore.Qt.Dialog)
            for b in self._hidden:
                b.setVisible(True)
        except RuntimeError:
            pass
        Gui = _gui()
        try:
            if Gui is not None:
                Gui.Control.closeDialog()
        except Exception:
            pass
        if self.loop.isRunning():
            self.loop.quit()

    def accept(self):
        # The dialog's own accept() may validate and refuse (stay open); finished() fires only on success.
        self.dialog.accept()
        return self.result is not None

    def reject(self):
        self.dialog.reject()
        if self.result is None:
            self.result = 0
            self._close()
        return True

    def run(self, block=True):
        """Show in the Tasks panel and (by default) wait with events running until OK / Cancel.

        Returns the result code (1 accepted, 0 cancelled); with block=False returns None right away and
        the caller reads ``self.result`` later (used by the offscreen GUI check)."""
        Gui = _gui()
        Gui.Control.showDialog(self)
        self.dialog.show()
        if not block:
            return None
        if self.result is None:
            self.loop.exec_()
        return self.result or 0


def can_dock():
    Gui = _gui()
    if Gui is None:
        return False
    try:
        return not Gui.Control.activeDialog()
    except Exception:
        return False


def exec_dialog(dialog, modal_exec=None, force=None):
    """Run *dialog* docked when the preference is on (or *force*), else modally. Returns the exec result."""
    modal_exec = modal_exec or dialog.exec_
    want = enabled() if force is None else force
    if not want or not can_dock():
        return modal_exec()
    try:
        return DockedDialog(dialog).run()
    except Exception as e:
        App.Console.PrintWarning("FreeShapeoko: could not dock the wizard in the Tasks panel ({}); "
                                 "showing it as a dialog\n".format(e))
        try:
            _gui().Control.closeDialog()
        except Exception:
            pass
        return modal_exec()


class ToggleTaskPanelCommand:
    def GetResources(self):
        return {
            "MenuText": "Wizards in Tasks Panel",
            "ToolTip": "Open FreeShapeoko wizards docked in the Tasks panel instead of as pop-up dialogs "
                       "(the 3D view stays usable while a wizard is open)",
            "Checkable": enabled(),
        }

    def IsActive(self):
        return True

    def Activated(self, checked=None):
        on = (not enabled()) if checked is None else bool(checked)
        set_enabled(on)
        App.Console.PrintMessage("FreeShapeoko: wizards open {}\n".format(
            "in the Tasks panel" if on else "as dialogs"))


def _register():
    Gui = _gui()
    if Gui is not None:
        Gui.addCommand("FreeShapeoko_WizardsInTaskPanel", ToggleTaskPanelCommand())


_register()
