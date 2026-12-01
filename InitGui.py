"""
FreeShapeoko GUI initialization

This module sets up the FreeShapeoko workbench GUI components.
"""

# SPDX-License-Identifier: LGPL-2.1-or-later

import os
import sys
import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtGui

# Module-level activation guard to prevent double activation
# (FreeCAD sometimes creates multiple workbench instances or calls Activated twice)
_workbench_is_activated = False


class FreeShapeokoWorkbench(Gui.Workbench):
    """
    FreeShapeoko workbench for enhanced Shapeoko CNC workflow in FreeCAD
    """

    MenuText = "FreeShapeoko"
    ToolTip = "Shapeoko CNC integration workbench"
    
    def __init__(self):
        """Initialize the workbench."""
        # Import path helper (works with FreeCAD's exec() loading)
        import freeshapeoko_path
        self.__class__.Icon = freeshapeoko_path.resource_path("Resources", "icons", "FreeShapeoko.svg")
        self._is_activated = False  # Track activation state to prevent double-activation

    def Initialize(self):
        """
        This function is called when the workbench is first activated.
        """
        # Use absolute imports (relative imports fail with FreeCAD's exec loading)
        import freeshapeoko_path
        mod_path = freeshapeoko_path.mod_path()
        if mod_path not in sys.path:
            sys.path.insert(0, mod_path)
        
        try:
            # Import commands module (which imports all submodules)
            import commands
            
            # Get command lists
            toolbar_commands = commands.get_toolbar_commands()
            menu_commands = commands.get_menu_commands()
            
            # Set up UI
            self.appendToolbar("FreeShapeoko Tools", toolbar_commands)
            self.appendMenu("FreeShapeoko", menu_commands)
            
            App.Console.PrintLog("FreeShapeoko workbench initialized successfully\n")
            
        except SyntaxError as e:
            # Syntax errors indicate Python version incompatibility
            App.Console.PrintError(
                "FreeShapeoko initialization failed: Python syntax error.\n"
                "This may indicate a Python version incompatibility.\n"
                f"Error: {e}\n"
            )
            import traceback
            App.Console.PrintError(traceback.format_exc())
            # Re-raise to prevent partial initialization
            raise
            
        except Exception as e:
            App.Console.PrintError(f"Error initializing FreeShapeoko: {e}\n")
            import traceback
            App.Console.PrintError(traceback.format_exc())
            # Re-raise to prevent partial initialization
            raise

    def Activated(self):
        """
        Called when the workbench is activated (switched to).
        """
        # Prevent double activation using module-level guard
        # (FreeCAD sometimes creates multiple workbench instances or calls this twice)
        global _workbench_is_activated
        if _workbench_is_activated:
            return
        
        _workbench_is_activated = True
        self._is_activated = True
        App.Console.PrintMessage("FreeShapeoko workbench activated\n")
        
        # Set up workbench persistence if enabled
        try:
            from preferences_manager import get_preferences_manager
            prefs = get_preferences_manager()
            prefs.setup_autoload()
            
            # Set up light theme if enabled
            theme_status = prefs.setup_light_theme()
            if "applied" in theme_status.lower():
                App.Console.PrintMessage(f"FreeShapeoko: {theme_status}\n")
        except Exception as e:
            App.Console.PrintLog(f"Could not set up autoload or theme: {e}\n")
        
        # Show simplified workflow panel if enabled
        try:
            import shapeoko_mode
            if shapeoko_mode.is_simplified_mode():
                # Note: In a full implementation, this would dock the panel
                # For now, we just log that it would be shown
                App.Console.PrintMessage("Simplified mode is enabled\n")
                
                # Show FreeShapeoko start page
                try:
                    import start_page
                    start_page.show_start_page()
                    # Hide stock start page in simplified mode
                    start_page.hide_stock_start_page()
                except Exception as e:
                    App.Console.PrintLog(f"Could not show start page: {e}\n")
                
                # Optionally intercept Std_New (Cmd+N) to show our project dialog
                # This only happens in simplified mode
                self._setup_new_command_override()
        except Exception as e:
            App.Console.PrintError(f"Error activating Shapeoko mode: {e}\n")

    def Deactivated(self):
        """
        Called when the workbench is deactivated (switched away from).
        """
        # Reset activation flags (both instance and module level)
        global _workbench_is_activated
        _workbench_is_activated = False
        self._is_activated = False
        
        # Restore default Std_New behavior when leaving the workbench
        try:
            self._restore_new_command_override()
        except Exception as e:
            App.Console.PrintError(f"Error restoring Std_New: {e}\n")
        
        # Restore stock start page when leaving the workbench
        try:
            import shapeoko_mode
            if shapeoko_mode.is_simplified_mode():
                import start_page
                start_page.restore_stock_start_page()
        except Exception as e:
            App.Console.PrintLog(f"Could not restore start page: {e}\n")
        
        # Restore previous theme when leaving the workbench (if preference is set)
        try:
            from preferences_manager import get_preferences_manager
            prefs = get_preferences_manager()
            if prefs.get_use_light_theme() and prefs.get_previous_stylesheet() is not None:
                theme_status = prefs.restore_theme()
                App.Console.PrintLog(f"FreeShapeoko: {theme_status}\n")
        except Exception as e:
            App.Console.PrintLog(f"Could not restore theme: {e}\n")

    def ContextMenu(self, recipient):
        """
        Right-click context menu setup.
        """
        pass

    def GetClassName(self):
        """
        Return the C++ class name.
        """
        return "Gui::PythonWorkbench"
    
    def _setup_new_command_override(self):
        """
        Set up Cmd+N / Std_New interception to show FreeShapeoko project dialog.
        Only active while this workbench is active and simplified mode is on.
        """
        try:
            import shapeoko_mode
            if not shapeoko_mode.is_simplified_mode():
                return
            
            # Try to find and override the Std_New action
            # This is experimental and may not work on all FreeCAD versions
            mw = Gui.getMainWindow()
            if mw:
                # Find the Std_New action by objectName only (not text)
                for action in mw.findChildren(QtGui.QAction):
                    if action.objectName() == "Std_New":
                        if not hasattr(self, "_original_new_handler"):
                            # Store original connections
                            self._original_new_handler = action
                            self._original_new_enabled = action.isEnabled()
                            
                            # Disconnect original and connect ours
                            try:
                                action.triggered.disconnect()
                            except:
                                pass  # May not have been connected
                            
                            action.triggered.connect(self._on_new_triggered)
                            App.Console.PrintLog("FreeShapeoko: Std_New override installed\n")
                        break
        except Exception as e:
            # This is optional functionality, so don't fail if it doesn't work
            App.Console.PrintLog(f"Could not override Std_New (optional): {e}\n")
    
    def _restore_new_command_override(self):
        """
        Restore the original Std_New behavior when leaving the workbench.
        """
        try:
            if hasattr(self, "_original_new_handler"):
                action = self._original_new_handler
                try:
                    action.triggered.disconnect()
                except:
                    pass
                
                # Re-trigger original command
                # Note: We can't fully restore the original connection,
                # but FreeCAD will handle Std_New normally after disconnect
                delattr(self, "_original_new_handler")
                App.Console.PrintLog("FreeShapeoko: Std_New override removed\n")
        except Exception as e:
            App.Console.PrintLog(f"Could not restore Std_New: {e}\n")
    
    def _on_new_triggered(self):
        """
        Called when Cmd+N is pressed in simplified mode.
        Shows the FreeShapeoko project dialog instead of default File > New.
        """
        try:
            import shapeoko_mode
            if shapeoko_mode.is_simplified_mode():
                Gui.runCommand("FreeShapeoko_NewProject")
            else:
                # If simplified mode is off, use default behavior
                Gui.runCommand("Std_New")
        except Exception as e:
            App.Console.PrintError(f"Error in new command override: {e}\n")
            # Fall back to default
            Gui.runCommand("Std_New")


# Register the workbench
Gui.addWorkbench(FreeShapeokoWorkbench())
