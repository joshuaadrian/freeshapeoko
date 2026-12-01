"""
FreeShapeoko GUI initialization

This module sets up the FreeShapeoko workbench GUI components.
"""

# SPDX-License-Identifier: LGPL-2.1-or-later

import os
import FreeCAD as App
import FreeCADGui as Gui


class FreeShapeokoWorkbench(Gui.Workbench):
    """
    FreeShapeoko workbench for enhanced Shapeoko CNC workflow in FreeCAD
    """

    MenuText = "FreeShapeoko"
    ToolTip = "Shapeoko CNC integration workbench"
    Icon = os.path.join(os.path.dirname(__file__), "Resources", "icons", "FreeShapeoko.svg")

    def Initialize(self):
        """
        This function is called when the workbench is first activated.
        """
        from . import commands

        self.appendToolbar("FreeShapeoko Tools", commands.get_toolbar_commands())
        self.appendMenu("FreeShapeoko", commands.get_menu_commands())

        App.Console.PrintLog("FreeShapeoko workbench initialized\n")

    def Activated(self):
        """
        Called when the workbench is activated (switched to).
        """
        App.Console.PrintMessage("FreeShapeoko workbench activated\n")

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
