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
        icon_path = freeshapeoko_path.resource_path("Resources", "icons", "FreeShapeoko.svg")
        return {
            "Pixmap": icon_path,
            "MenuText": "Toggle Toolbar Mode",
            "ToolTip": "Toggle between simplified FreeShapeoko toolbars and full CAM toolbars",
        }

    def Activated(self):
        """Called when the command is executed."""
        try:
            import FreeCAD as App
            import FreeCADGui as Gui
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

            App.Console.PrintMessage(
                f"Toolbar visibility updated: {'Simplified' if simplified_mode else 'Full CAM'} mode\n"
            )

        except Exception as e:
            import FreeCAD as App
            App.Console.PrintWarning(f"Could not update toolbar visibility: {e}\n")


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
        except:
            pass


# Register the command
try:
    import FreeCADGui as Gui
    Gui.addCommand("FreeShapeoko_ToggleToolbars", ToolbarVisibilityCommand())
except ImportError:
    pass  # FreeCAD not available (testing environment)
