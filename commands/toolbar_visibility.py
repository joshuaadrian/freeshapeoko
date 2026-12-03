"""
Toolbar Visibility Control

Toggles between simplified FreeShapeoko toolbars and full CAM toolbars.
"""

# SPDX-License-Identifier: LGPL-2.1-or-later

import sys
import freeshapeoko_path
sys.path.insert(0, freeshapeoko_path.mod_path())

from preferences_manager import get_preferences_manager


class ToolbarVisibilityCommand:
    """
    Command to toggle between simplified and full toolbar modes.
    """

    def GetResources(self):
        """Return command resources."""
        import freeshapeoko_path
        icon_path = freeshapeoko_path.resource_path("Resources", "icons", "ToggleToolbars.svg")
        return {
            "Pixmap": icon_path,
            "MenuText": "Toggle Toolbar Mode",
            "ToolTip": "Toggle between simplified FreeShapeoko toolbars and full CAM toolbars",
        }

    def Activated(self):
        """Called when the command is executed."""
        try:
            import FreeCAD as App
            import FreeCADGui as Gui  # noqa: F401
            from PySide import QtGui

            prefs = get_preferences_manager()
            current_mode = prefs.get_simplified_toolbars()
            new_mode = not current_mode
            prefs.set_simplified_toolbars(new_mode)

            # Apply the toolbar visibility changes immediately
            self.apply_toolbar_visibility(new_mode)

            # Show notification
            mode_name = "Simplified" if new_mode else "Full CAM"
            QtGui.QMessageBox.information(
                None,
                "Toolbar Mode Changed",
                f"Switched to {mode_name} toolbar mode.\n\n"
                f"{'Only FreeShapeoko toolbars are visible.' if new_mode else 'All CAM toolbars are now visible.'}"
            )

        except Exception as e:
            import FreeCAD as App
            App.Console.PrintError(f"Error toggling toolbar visibility: {str(e)}\n")
            import traceback
            App.Console.PrintError(traceback.format_exc())

    def IsActive(self):
        """Return True if there's an active document."""
        import FreeCAD as App
        return App.ActiveDocument is not None

    def apply_toolbar_visibility(self, simplified_mode):
        """
        Apply toolbar visibility settings.

        Args:
            simplified_mode: True to show only FreeShapeoko toolbars, False for all toolbars
        """
        try:
            import FreeCAD as App
            import FreeCADGui as Gui
            from PySide import QtGui

            mw = Gui.getMainWindow()
            if not mw:
                App.Console.PrintWarning("Could not access main window\n")
                return

            # Get all toolbars
            toolbars = mw.findChildren(QtGui.QToolBar)

            # List of CAM-related toolbar names to hide in simplified mode
            # These are the standard Path/CAM toolbars that come with FreeCAD
            cam_toolbar_names = [
                "Path",
                "Path Dressup",
                "Path Modification",
                "Solid",
                "Surface",
                "3D Surface",
                "Path Dressups",
                "Path Operations",
                "Path Job",
            ]

            for toolbar in toolbars:
                toolbar_name = toolbar.windowTitle()

                if simplified_mode:
                    # In simplified mode, hide CAM toolbars, show FreeShapeoko
                    if toolbar_name in cam_toolbar_names:
                        toolbar.setVisible(False)
                    elif "FreeShapeoko" in toolbar_name:
                        toolbar.setVisible(True)
                else:
                    # In full mode, show all relevant toolbars
                    if toolbar_name in cam_toolbar_names or "FreeShapeoko" in toolbar_name:
                        toolbar.setVisible(True)

            App.Console.PrintLog(
                f"Toolbar visibility updated: {'Simplified' if simplified_mode else 'Full CAM'} mode\n"
            )

        except Exception as e:
            import FreeCAD as App
            App.Console.PrintWarning(f"Could not update toolbar visibility: {e}\n")


DRAW_TOOLBAR = "FreeShapeoko Draw"
EDIT_TOOLBAR = "FreeShapeoko Edit"
TOOLS_TOOLBAR = "FreeShapeoko Tools"
_LAYOUT_BREAK = "Break"


def plan_top_toolbar_layout(top_items):
    """Return a Tux-style Top toolbar list with Draw+Edit and Tools on their own rows.

    FreeCAD's Tux Persistent Toolbars addon restores workbench toolbars onto the
    top area. Without an explicit "Break" they share a row with File/View/Help
    or with the long Tools toolbar, and the Draw icons overflow off the window
    (or behind the toolbar chevron) even though the toolbar is ticked visible.

    `top_items` is a list of toolbar object names with optional "Break" tokens,
    as stored in User parameter:Tux/PersistentToolbars/User/<wb>/Top.
    Toolbars the user moved to Left/Right/Bottom are not in this list and are
    left alone. Unknown top toolbars stay in front (the standard FreeCAD set).
    """
    names = [n for n in top_items if n and n != _LAYOUT_BREAK]
    special = (DRAW_TOOLBAR, EDIT_TOOLBAR, TOOLS_TOOLBAR)
    others = [n for n in names if n not in special]
    out = list(others)
    if DRAW_TOOLBAR in names or EDIT_TOOLBAR in names:
        if out:
            out.append(_LAYOUT_BREAK)
        if DRAW_TOOLBAR in names:
            out.append(DRAW_TOOLBAR)
        if EDIT_TOOLBAR in names:
            out.append(EDIT_TOOLBAR)
    if TOOLS_TOOLBAR in names:
        if out and out[-1] != _LAYOUT_BREAK:
            out.append(_LAYOUT_BREAK)
        out.append(TOOLS_TOOLBAR)
    return out


def _top_toolbar_area():
    from PySide import QtCore
    try:
        return QtCore.Qt.ToolBarArea.TopToolBarArea
    except AttributeError:
        return QtCore.Qt.TopToolBarArea


def _find_toolbar(mw, name, QtGui):
    for tb in mw.findChildren(QtGui.QToolBar):
        if tb.objectName() == name or tb.windowTitle() == name:
            return tb
    return None


def _toolbar_key(tb):
    return tb.objectName() or tb.windowTitle()


def _current_top_layout(mw, QtGui):
    """Tux-style Top list (names + 'Break') from the live main window."""
    top = _top_toolbar_area()
    rows = []
    for tb in mw.findChildren(QtGui.QToolBar):
        try:
            if tb.isFloating() or mw.toolBarArea(tb) != top:
                continue
        except Exception:
            continue
        name = _toolbar_key(tb)
        if not name:
            continue
        try:
            geo = tb.geometry()
            x, y = int(geo.x()), int(geo.y())
        except Exception:
            x, y = 0, 0
        try:
            brk = bool(mw.toolBarBreak(tb))
        except Exception:
            brk = False
        rows.append((y, x, brk, name))
    rows.sort(key=lambda r: (r[0], r[1]))
    items = []
    for y, x, brk, name in rows:
        if brk:
            items.append(_LAYOUT_BREAK)
        items.append(name)
    return items


def _log_toolbar_health(mw, QtGui):
    """Warn if Draw/Edit commands did not register or the toolbar has no buttons."""
    import FreeCAD as App
    try:
        import commands
        wanted = [n for n in commands.get_draw_commands() + commands.get_edit_commands()
                  if n != "Separator"]
    except Exception as e:
        App.Console.PrintWarning("FreeShapeoko: could not list Draw/Edit commands: %s\n" % e)
        wanted = []
    registered = set()
    try:
        import FreeCADGui as Gui
        registered = set(Gui.listCommands())
    except Exception:
        registered = None
    if registered is not None:
        missing = [n for n in wanted if n not in registered]
        if missing:
            App.Console.PrintError(
                "FreeShapeoko: Draw/Edit commands not registered, so their toolbars "
                "will be empty: %s\n" % ", ".join(missing)
            )
    for title in (DRAW_TOOLBAR, EDIT_TOOLBAR):
        tb = _find_toolbar(mw, title, QtGui)
        if tb is None:
            App.Console.PrintWarning("FreeShapeoko: %s toolbar was not created\n" % title)
            continue
        n = 0
        try:
            n = sum(1 for a in tb.actions() if not a.isSeparator())
        except Exception:
            n = 0
        if n == 0:
            App.Console.PrintError(
                "FreeShapeoko: %s is visible but has no buttons (commands failed to "
                "register, or a toolbar customisation is empty). Use "
                "FreeShapeoko ▸ Draw / Edit in the menu, or reset the toolbars "
                "(Tools ▸ Customize, or delete the Tux/PersistentToolbars setting).\n"
                % title
            )
        try:
            w = int(tb.geometry().width())
        except Exception:
            w = -1
        if tb.isVisible() and 0 <= w < 8 and n:
            App.Console.PrintWarning(
                "FreeShapeoko: %s is only %d px wide and its %d buttons are likely "
                "hidden; it will be moved onto its own row.\n" % (title, w, n)
            )


def apply_draw_edit_toolbar_layout(mw=None):
    """Put the Draw and Edit toolbars on their own top row, and Tools on the next.

    Safe to call more than once. If the user dragged a FreeShapeoko toolbar off
    the top area, that toolbar is not moved back.
    Returns the planned Top list (for tests), or None if the main window is missing.
    """
    import FreeCAD as App
    import FreeCADGui as Gui
    from PySide import QtGui

    if mw is None:
        try:
            mw = Gui.getMainWindow()
        except Exception:
            mw = None
    if mw is None:
        return None

    _log_toolbar_health(mw, QtGui)

    current = _current_top_layout(mw, QtGui)
    planned = plan_top_toolbar_layout(current)
    if planned == current or not planned:
        return planned

    top = _top_toolbar_area()
    found = {}
    for tb in mw.findChildren(QtGui.QToolBar):
        name = _toolbar_key(tb)
        if name:
            found[name] = tb
    try:
        for item in planned:
            if item == _LAYOUT_BREAK:
                mw.addToolBarBreak(top)
            elif item in found:
                mw.addToolBar(top, found[item])
        App.Console.PrintLog(
            "FreeShapeoko: toolbar layout %s\n" % ",".join(planned)
        )
    except Exception as e:
        App.Console.PrintWarning("FreeShapeoko: could not rearrange toolbars: %s\n" % e)
    return planned


def schedule_draw_edit_toolbar_layout():
    """Apply the layout now and again after Tux Persistent Toolbars restores it.

    Tux runs on a 500 ms startup timer and also on workbenchActivated, which can
    overwrite our arrangement if we only run during Workbench.Activated().
    """
    apply_draw_edit_toolbar_layout()
    try:
        from PySide import QtCore
        QtCore.QTimer.singleShot(0, apply_draw_edit_toolbar_layout)
        QtCore.QTimer.singleShot(700, apply_draw_edit_toolbar_layout)
    except Exception:
        pass


def apply_toolbar_visibility_on_activation():
    """
    Apply toolbar visibility settings when workbench is activated.
    Called from InitGui.py.
    """
    try:
        prefs = get_preferences_manager()
        simplified_mode = prefs.get_simplified_toolbars()

        cmd = ToolbarVisibilityCommand()
        cmd.apply_toolbar_visibility(simplified_mode)
    except Exception as e:
        try:
            import FreeCAD as App
            App.Console.PrintLog(f"Could not apply toolbar visibility on activation: {e}\n")
        except Exception:
            pass
    try:
        schedule_draw_edit_toolbar_layout()
    except Exception as e:
        try:
            import FreeCAD as App
            App.Console.PrintLog("Could not arrange Draw/Edit toolbars: %s\n" % e)
        except Exception:
            pass


# Register the command
try:
    import FreeCADGui as Gui
    Gui.addCommand("FreeShapeoko_ToggleToolbars", ToolbarVisibilityCommand())
except ImportError:
    pass  # FreeCAD not available (testing environment)
