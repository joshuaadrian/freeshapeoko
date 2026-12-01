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
        sys.path.insert(0, freeshapeoko_path.mod_path())
        
        try:
            import commands.new_shapeoko_job
            import commands.stub_commands
            import commands.machine_settings
            from commands import get_toolbar_commands, get_menu_commands
            
            self.appendToolbar("FreeShapeoko Tools", get_toolbar_commands())
            self.appendMenu("FreeShapeoko", get_menu_commands())
            
            App.Console.PrintLog("FreeShapeoko workbench initialized\n")
        except Exception as e:
            App.Console.PrintError(f"Error initializing FreeShapeoko: {e}\n")
            import traceback
            App.Console.PrintError(traceback.format_exc())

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
