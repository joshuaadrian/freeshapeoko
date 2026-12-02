"""FreeShapeoko > Check for Updates...: update the add-on from inside FreeCAD.

A toolbar / menu button opens a dialog (git fetch in a background thread, current branch + commit, commits
behind, incoming subjects, stash offer for local changes, fast-forward update, restart offer). The add-on also
checks quietly on activation and every few hours (menu toggle "Check for Updates Automatically", on by default);
when something new exists the button's icon gets a red dot and its text / tooltip say
"Update available (N new)". No popups. Logic lives in updater.py.
"""

# SPDX-License-Identifier: LGPL-2.1-or-later

import os
import subprocess
import sys

import FreeCAD as App

try:
    from PySide import QtCore, QtGui
except ImportError:  # pragma: no cover
    from PySide2 import QtCore, QtGui

import freeshapeoko_path
if freeshapeoko_path.mod_path() not in sys.path:
    sys.path.insert(0, freeshapeoko_path.mod_path())

import updater

PREF_PATH = "User parameter:BaseApp/Preferences/Mod/FreeShapeoko"
PREF_AUTO = "AutoCheckUpdates"
CMD_NAME = "FreeShapeoko_CheckUpdates"
CHECK_INTERVAL_MS = 4 * 60 * 60 * 1000       # every 4 hours while FreeCAD is open
ACTIVATION_MIN_GAP_S = 15 * 60               # re-activating the workbench does not re-check within 15 min
ICON_SIZES = (16, 24, 32, 48, 64)


def auto_check_enabled():
    return bool(App.ParamGet(PREF_PATH).GetBool(PREF_AUTO, True))


def set_auto_check(on):
    App.ParamGet(PREF_PATH).SetBool(PREF_AUTO, bool(on))


def icon_path():
    return freeshapeoko_path.resource_path("Resources", "icons", "CheckUpdates.svg")


# --- badge --------------------------------------------------------------------------------------------

def make_icon(badge, path=None):
    """QIcon of the update button; with `badge` a red notification dot sits on the top right corner."""
    base = QtGui.QIcon(path or icon_path())
    if not badge:
        return base
    out = QtGui.QIcon()
    for s in ICON_SIZES:
        pm = base.pixmap(s, s)
        if pm.isNull():
            continue
        p = QtGui.QPainter(pm)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        r = max(3.0, s * 0.2)
        cx, cy = pm.width() - r - 0.5, r + 0.5
        p.setPen(QtGui.QPen(QtGui.QColor("#ffffff"), max(1.0, s / 24.0)))
        p.setBrush(QtGui.QColor("#e5484d"))
        p.drawEllipse(QtCore.QPointF(cx, cy), r, r)
        p.end()
        out.addPixmap(pm)
    return out


def find_action():
    """The QAction FreeCAD made for the command (shared by the toolbar button and the menu entry)."""
    try:
        import FreeCADGui as Gui
        mw = Gui.getMainWindow()
    except Exception:
        return None
    if mw is None:
        return None
    for a in mw.findChildren(QtGui.QAction):
        if a.objectName() == CMD_NAME:
            return a
    return None


applied = {"behind": None, "badge": False}      # what apply_badge last did (read by the GUI check)


def apply_badge(action=None, behind=None):
    """Show / clear the badge according to updater.state (or `behind`). Returns True if an action was updated."""
    behind = updater.state["behind"] if behind is None else behind
    text, tip = updater.badge_texts(behind)
    applied.update(behind=behind, badge=behind > 0, text=text, tip=tip)
    action = action or find_action()
    if action is None:
        return False
    action.setIcon(make_icon(behind > 0))
    action.setText(text)
    action.setToolTip(tip)
    action.setStatusTip(tip)
    return True


# --- background threads -----------------------------------------------------------------------------

_live = set()        # keeps running QThreads referenced even if their dialog closed


class Worker(QtCore.QThread):
    done = QtCore.Signal(object, object)         # (result, error message)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        _live.add(self)
        self.finished.connect(lambda: _live.discard(self))

    def run(self):
        try:
            self.done.emit(self.fn(), None)
        except updater.UpdateError as e:
            self.done.emit(None, str(e))
        except Exception as e:
            import traceback
            self.done.emit(None, "Unexpected error: %s\n%s" % (e, traceback.format_exc()[-600:]))


def spin(predicate, timeout=30.0):
    """Deliver queued cross-thread signals until predicate() is true (used by tests). Only meta-call events are
    sent, not paint events: a full processEvents() can hang in an offscreen run with no OpenGL."""
    import time
    end = time.time() + timeout
    while time.time() < end and not predicate():
        QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.MetaCall)
        time.sleep(0.01)
    return predicate()


class BackgroundChecker(QtCore.QObject):
    """Quiet periodic check. Only the toolbar badge changes."""

    def __init__(self, path=None, interval_ms=CHECK_INTERVAL_MS):
        super().__init__()
        self.path = path
        self.worker = None
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(interval_ms)
        self.timer.timeout.connect(self.check_now)

    def start(self, first_delay_ms=4000):
        self.timer.start()
        QtCore.QTimer.singleShot(first_delay_ms, self.check_now)

    def check_now(self, force=False):
        if self.worker is not None and self.worker.isRunning():
            return False
        if not force and not auto_check_enabled():
            return False
        self.worker = Worker(lambda: updater.quiet_check(self.path))
        self.worker.done.connect(self._finished)
        self.worker.start()
        return True

    def _finished(self, result, error):
        apply_badge()
        if updater.state.get("error"):
            App.Console.PrintLog("FreeShapeoko update check: %s\n" % updater.state["error"])
        elif updater.state["behind"]:
            App.Console.PrintLog("FreeShapeoko: %d new commit(s) available\n" % updater.state["behind"])


_checker = None


def start_background_checks():
    """Called on workbench activation; safe to call repeatedly (activation bounces)."""
    global _checker
    import time
    if not updater.is_git_checkout():
        return None
    if _checker is None:
        _checker = BackgroundChecker()
        _checker.start()
        return _checker
    apply_badge()      # toolbars may have been rebuilt
    last = updater.state.get("checked_at")
    if auto_check_enabled() and (last is None or time.time() - last > ACTIVATION_MIN_GAP_S):
        _checker.check_now()
    return _checker


# --- restart --------------------------------------------------------------------------------------------

def unsaved_documents():
    try:
        return [d.Label for d in App.listDocuments().values() if d.Modified] if hasattr(App, "listDocuments") else []
    except Exception:
        return []


def restart_freecad():
    """Relaunch FreeCAD and close this instance. Returns False if it could not."""
    try:
        import FreeCADGui as Gui
        home = App.getHomePath()
        if sys.platform == "darwin":
            bundle = os.path.abspath(os.path.join(home, "..", ".."))
            if not bundle.endswith(".app"):
                return False
            cmd = "sleep 2; open -n '%s'" % bundle
            subprocess.Popen(["/bin/sh", "-c", cmd], start_new_session=True)
        else:
            exe = os.path.join(home, "bin", "FreeCAD.exe" if os.name == "nt" else "FreeCAD")
            if not os.path.isfile(exe):
                return False
            subprocess.Popen([exe], start_new_session=True)
        QtCore.QTimer.singleShot(300, lambda: Gui.getMainWindow().close())
        return True
    except Exception as e:
        App.Console.PrintWarning("FreeShapeoko: could not restart FreeCAD: %s\n" % e)
        return False


# --- dialog --------------------------------------------------------------------------------------------

class UpdateDialog(QtGui.QDialog):
    def __init__(self, path=None, parent=None, auto_check=True):
        super().__init__(parent)
        self.path = path or updater.install_dir()
        self.info = None
        self.worker = None
        self.restart_launched = False
        self._pending = None
        self.setWindowTitle("Check for Updates")
        self.setMinimumWidth(680)
        lay = QtGui.QVBoxLayout(self)
        self.version_label = QtGui.QLabel()
        self.version_label.setTextFormat(QtCore.Qt.RichText)
        lay.addWidget(self.version_label)
        self.status_label = QtGui.QLabel("")
        self.status_label.setWordWrap(True)
        self.status_label.setTextFormat(QtCore.Qt.PlainText)
        lay.addWidget(self.status_label)
        self.progress = QtGui.QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setMaximumHeight(8)
        self.progress.setTextVisible(False)
        lay.addWidget(self.progress)

        self.branch_row = QtGui.QWidget()
        bl = QtGui.QHBoxLayout(self.branch_row)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.addWidget(QtGui.QLabel("Update from branch:"))
        self.branch_combo = QtGui.QComboBox()
        self.branch_combo.setToolTip("Default follows the branch you are on. Choosing another branch switches to it.")
        bl.addWidget(self.branch_combo, 1)
        lay.addWidget(self.branch_row)

        self.incoming_label = QtGui.QLabel("What's new:")
        lay.addWidget(self.incoming_label)
        self.incoming_list = QtGui.QListWidget()
        self.incoming_list.setMinimumHeight(110)
        lay.addWidget(self.incoming_list)

        self.warn_label = QtGui.QLabel("")
        self.warn_label.setWordWrap(True)
        self.warn_label.setStyleSheet("color:#9a5b00;")
        lay.addWidget(self.warn_label)
        self.stash_check = QtGui.QCheckBox("Stash my local changes first (restore later with 'git stash pop')")
        lay.addWidget(self.stash_check)

        self.result_label = QtGui.QLabel("")
        self.result_label.setWordWrap(True)
        self.result_label.setTextFormat(QtCore.Qt.PlainText)
        lay.addWidget(self.result_label)

        row = QtGui.QHBoxLayout()
        self.btn_about = QtGui.QPushButton("About")
        self.btn_check = QtGui.QPushButton("Check Again")
        self.btn_addon = QtGui.QPushButton("Open Addon Manager")
        self.btn_zip = QtGui.QPushButton("Download from GitHub")
        self.btn_update = QtGui.QPushButton("Update Now")
        self.btn_update.setDefault(True)
        self.btn_restart = QtGui.QPushButton("Restart FreeCAD Now")
        self.btn_close = QtGui.QPushButton("Close")
        for b in (self.btn_about, self.btn_check):
            row.addWidget(b)
        row.addStretch(1)
        for b in (self.btn_addon, self.btn_zip, self.btn_update, self.btn_restart, self.btn_close):
            row.addWidget(b)
        lay.addLayout(row)

        self.btn_about.clicked.connect(self.show_about)
        self.btn_check.clicked.connect(self.refresh)
        self.btn_update.clicked.connect(self.do_update)
        self.btn_zip.clicked.connect(self.do_zip)
        self.btn_addon.clicked.connect(self.open_addon_manager)
        self.btn_restart.clicked.connect(self.do_restart)
        self.btn_close.clicked.connect(self.accept)
        self.stash_check.toggled.connect(self._sync_buttons)
        self.branch_combo.activated.connect(lambda _i: self.refresh(use_choice=True))
        self._show_idle_state()
        self.version_label.setText("<b>FreeShapeoko</b> %s" % _esc(updater.version_string(self.path)))
        if auto_check:
            QtCore.QTimer.singleShot(0, self.refresh)

    # -- state -----------------------------------------------------------------------------------------
    def busy(self):
        return self.worker is not None and self.worker.isRunning()

    def _show_idle_state(self):
        self.branch_row.setVisible(False)
        for w in (self.incoming_label, self.incoming_list, self.stash_check, self.btn_restart, self.btn_addon,
                  self.btn_zip, self.btn_update):
            w.setVisible(False)
        self.warn_label.setText("")
        self.result_label.setText("")
        self.progress.setVisible(False)

    def _run(self, fn, text, done):
        if self.busy():
            return
        self.status_label.setText(text)
        self.progress.setVisible(True)
        for b in (self.btn_update, self.btn_check, self.btn_zip):
            b.setEnabled(False)
        self._pending = done
        self.worker = Worker(fn)
        self.worker.done.connect(self._on_done)      # bound QObject method -> delivered on the GUI thread
        self.worker.start()

    def _on_done(self, result, error):
        self.progress.setVisible(False)
        self.btn_check.setEnabled(True)
        done, self._pending = self._pending, None
        done(result, error)
        self._fit()

    def _fit(self):
        """Resize to the visible rows (labels wrap, so the height changes with every state)."""
        self.layout().activate()
        self.resize(max(self.width(), self.minimumWidth()), self.layout().totalHeightForWidth(max(self.width(), self.minimumWidth())))
        self.adjustSize()

    # -- check -----------------------------------------------------------------------------------------
    def refresh(self, use_choice=False):
        choice = self.branch_combo.currentText() if use_choice and self.branch_combo.count() else None
        self.result_label.setText("")
        self._run(lambda: updater.check(self.path, choice=choice), "Contacting GitHub\u2026", self._checked)

    def _checked(self, info, error):
        self.info = info
        if error:
            self._show_idle_state()
            self.status_label.setText(error)
            return
        self.version_label.setText("<b>FreeShapeoko</b> %s" % _esc(updater.version_string(self.path)))
        if not info["is_git"]:
            self._show_idle_state()
            self.status_label.setText(
                "This copy of FreeShapeoko was not installed with git (zip or Addon Manager copy), so it can't "
                "pull updates directly.\n\nYou can download the latest files from GitHub (the current files are "
                "backed up first), or update it from the Addon Manager.")
            self.btn_zip.setVisible(True)
            self.btn_zip.setEnabled(True)
            self.btn_addon.setVisible(True)
            return
        if not info["switch"]:
            updater.set_state(info["behind"], info["incoming"], target=info["target"])
        apply_badge()
        where = info["branch"] or "(detached HEAD)"
        behind = info["behind"]
        head = "On branch %s at %s - %s" % (where, info["commit"], info["subject"])
        if info["switch"] and info["branch"] != info["target_branch"]:
            head += "\nWill switch to branch %s (%s)." % (info["target_branch"], info["target_commit"])
        if behind == 0 and not info["switch"]:
            head += "\n\nYou're up to date."
        elif behind == 0:
            head += "\n\nNothing new on %s." % info["target_branch"]
        else:
            head += "\n\n%d new commit%s available." % (behind, "" if behind == 1 else "s")
        self.status_label.setText(head)

        self.branch_combo.blockSignals(True)
        self.branch_combo.clear()
        for b in info["branches"]:
            self.branch_combo.addItem(b)
        if info["target_branch"] in info["branches"]:
            self.branch_combo.setCurrentIndex(info["branches"].index(info["target_branch"]))
        self.branch_combo.blockSignals(False)
        self.branch_row.setVisible(len(info["branches"]) > 1)

        self.incoming_list.clear()
        for short, subject in info["incoming"]:
            self.incoming_list.addItem("%s  %s" % (short, subject))
        if behind > len(info["incoming"]):
            self.incoming_list.addItem("\u2026 and %d more" % (behind - len(info["incoming"])))
        self.incoming_label.setVisible(behind > 0)
        self.incoming_list.setVisible(behind > 0)

        warn = []
        if info["dirty"]:
            warn.append("You have uncommitted changes in %d file%s (%s). Stash them to update, or Close and "
                        "commit them first." % (len(info["dirty"]), "" if len(info["dirty"]) == 1 else "s",
                                                ", ".join(l.split(" ", 1)[-1] for l in info["dirty"][:4])))
        if info["ahead"] and behind:
            warn.append("This copy also has %d commit%s that are not on GitHub, so it can't be fast-forwarded. "
                        "Merge or rebase it by hand." % (info["ahead"], "" if info["ahead"] == 1 else "s"))
        elif info["switch"] and info["ahead"]:
            warn.append("Switching branches leaves %d local commit%s that exist only on %s."
                        % (info["ahead"], "" if info["ahead"] == 1 else "s", info["branch"] or "this checkout"))
        if info.get("requirements_changed"):
            warn.append("This update changes requirements.txt; the new packages will be installed (pip --user).")
        self.warn_label.setText("\n".join(warn))
        self.stash_check.setVisible(bool(info["dirty"]))
        self.stash_check.setChecked(False)
        self.btn_update.setVisible(behind > 0 or info["switch"])
        self.btn_update.setText("Switch and Update" if info["switch"] and behind else "Update Now")
        self.btn_restart.setVisible(False)
        self._sync_buttons()

    def _sync_buttons(self, *_):
        info = self.info
        if not info or not info.get("is_git") or self.busy():
            return
        can = bool(info["behind"] or info["switch"]) and not (info["ahead"] and info["behind"])
        if info["dirty"] and not self.stash_check.isChecked():
            can = False
        self.btn_update.setEnabled(can)

    # -- update ---------------------------------------------------------------------------------------
    def do_update(self):
        info = self.info
        if not info:
            return
        choice = self.branch_combo.currentText() if self.branch_combo.count() else None
        stash = self.stash_check.isChecked()
        self._run(lambda: updater.update(self.path, choice=choice, stash=stash), "Updating\u2026", self._updated)

    def _updated(self, res, error):
        self._sync_buttons()
        if error:
            self.result_label.setText("Update failed:\n" + error)
            return
        lines = []
        if res.get("up_to_date"):
            lines.append("Already up to date.")
        else:
            lines.append("Updated %s -> %s on %s." % (res["old"], res["new"], res["branch"] or "this checkout"))
            if res.get("switched"):
                lines.append("Switched to branch %s." % res["branch"])
        if res.get("stashed"):
            lines.append("Your local changes are saved in git stash ('%s'); restore them with 'git stash pop'."
                         % res["stashed"])
        if res.get("requirements"):
            lines.append("Requirements: %s" % res["requirements"])
        updater.set_state(0)
        apply_badge()
        self.version_label.setText("<b>FreeShapeoko</b> %s" % _esc(updater.version_string(self.path)))
        self.btn_update.setVisible(False)
        self.stash_check.setVisible(False)
        self.incoming_label.setVisible(False)
        self.incoming_list.setVisible(False)
        self.branch_row.setVisible(False)
        self.warn_label.setText("")
        if not res.get("up_to_date"):
            unsaved = unsaved_documents()
            if unsaved:
                lines.append("Save your open documents (%s), then restart FreeCAD to use the new version."
                             % ", ".join(unsaved[:3]))
            else:
                lines.append("Restart FreeCAD to use the new version.")
                self.btn_restart.setVisible(True)
        self.result_label.setText("\n".join(lines))
        self.status_label.setText("Done.")

    def do_restart(self):
        if unsaved_documents():
            self.result_label.setText("Save your open documents first, then restart FreeCAD yourself.")
            return
        self.restart_launched = restart_freecad()
        if not self.restart_launched:
            self.result_label.setText("Couldn't restart automatically - please quit and reopen FreeCAD.")
        else:
            self.accept()

    # -- non-git installs -------------------------------------------------------------------------------
    def do_zip(self):
        branch = (self.branch_combo.currentText() if self.branch_combo.count() else "") or updater.DEFAULT_BRANCH
        ok = QtGui.QMessageBox.question(
            self, "Download update",
            "Download the latest '%s' from GitHub and replace the FreeShapeoko files in\n%s\n\nThe current files "
            "are backed up first." % (branch, self.path), QtGui.QMessageBox.Ok | QtGui.QMessageBox.Cancel)
        if ok != QtGui.QMessageBox.Ok:
            return
        self._run(lambda: updater.download_zip_update(branch, self.path), "Downloading\u2026", self._zipped)

    def _zipped(self, res, error):
        self.btn_zip.setEnabled(True)
        if error:
            self.result_label.setText("Update failed:\n" + error)
            return
        self.result_label.setText("Replaced %d files from GitHub (%s). Backup of the old files: %s\n"
                                  "Restart FreeCAD to use the new version." % (res["files"], res["branch"], res["backup"]))
        self.btn_restart.setVisible(not unsaved_documents())

    def open_addon_manager(self):
        try:
            import FreeCADGui as Gui
            Gui.runCommand("Std_AddonMgr")
        except Exception as e:
            self.result_label.setText("Couldn't open the Addon Manager (%s). Use Tools > Addon manager." % e)

    def show_about(self):
        QtGui.QMessageBox.about(self, "About FreeShapeoko", updater.about_text(self.path))


def _esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# --- commands ------------------------------------------------------------------------------------------

class CheckUpdatesCommand:
    def GetResources(self):
        text, tip = updater.badge_texts(updater.state["behind"])
        return {"Pixmap": icon_path(), "MenuText": text, "ToolTip": tip}

    def IsActive(self):
        return True

    def Activated(self):
        try:
            import FreeCADGui as Gui
            dlg = UpdateDialog(parent=Gui.getMainWindow())
            dlg.exec_()
        except Exception as e:
            App.Console.PrintError("FreeShapeoko update dialog failed: %s\n" % e)
            import traceback
            App.Console.PrintError(traceback.format_exc())


class AutoCheckCommand:
    def GetResources(self):
        return {"MenuText": "Check for Updates Automatically",
                "ToolTip": "Look for new FreeShapeoko versions in the background (when the workbench opens and "
                           "every few hours) and show a dot on the Check for Updates button",
                "Checkable": auto_check_enabled()}

    def IsActive(self):
        return True

    def Activated(self, checked=None):
        on = (not auto_check_enabled()) if checked is None else bool(checked)
        set_auto_check(on)
        if on and _checker is not None:
            _checker.check_now()
        App.Console.PrintMessage("FreeShapeoko: automatic update check %s\n" % ("on" if on else "off"))


class AboutCommand:
    def GetResources(self):
        return {"MenuText": "About FreeShapeoko\u2026", "ToolTip": "Show the FreeShapeoko version"}

    def IsActive(self):
        return True

    def Activated(self):
        try:
            import FreeCADGui as Gui
            QtGui.QMessageBox.about(Gui.getMainWindow(), "About FreeShapeoko", updater.about_text())
        except Exception as e:
            App.Console.PrintError("FreeShapeoko about failed: %s\n" % e)


def _register():
    try:
        import FreeCADGui as Gui
        Gui.addCommand(CMD_NAME, CheckUpdatesCommand())
        Gui.addCommand("FreeShapeoko_AutoCheckUpdates", AutoCheckCommand())
        Gui.addCommand("FreeShapeoko_About", AboutCommand())
    except ImportError:
        pass


_register()
