"""
FreeShapeoko GUI initialization

This module sets up the FreeShapeoko workbench GUI components.
"""

# SPDX-License-Identifier: LGPL-2.1-or-later

import os
import sys
import FreeCAD as App
import FreeCADGui as Gui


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
        App.Console.PrintMessage("FreeShapeoko workbench activated\n")
        
        # Show simplified workflow panel if enabled
        try:
            import shapeoko_mode
            if shapeoko_mode.is_simplified_mode():
                # Note: In a full implementation, this would dock the panel
                # For now, we just log that it would be shown
                App.Console.PrintMessage("Simplified mode is enabled\n")
        except Exception as e:
            App.Console.PrintError(f"Error activating Shapeoko mode: {e}\n")

    def Deactivated(self):
        """
        Called when the workbench is deactivated (switched away from).
        """
        pass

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


# Register the workbench
Gui.addWorkbench(FreeShapeokoWorkbench())
