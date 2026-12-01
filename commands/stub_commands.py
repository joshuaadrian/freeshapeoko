"""
Stub commands for future FreeShapeoko features

These commands are placeholders for features planned in the roadmap.
They currently show informational messages about upcoming functionality.
"""

# SPDX-License-Identifier: LGPL-2.1-or-later

import os
import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtGui


class StubCommand:
    """
    Base class for stub commands that are not yet implemented.
    """

    def __init__(self, name, description, future_description, icon_name=None):
        self.name = name
        self.description = description
        self.future_description = future_description
        self.icon_name = icon_name

    def GetResources(self):
        """
        Return command resources.
        """
        import freeshapeoko_path
        if self.icon_name:
            icon_path = freeshapeoko_path.resource_path("Resources", "icons", self.icon_name)
            # Fallback to main icon if specific icon doesn't exist
            if not os.path.exists(icon_path):
                icon_path = freeshapeoko_path.resource_path("Resources", "icons", "FreeShapeoko.svg")
        else:
            icon_path = freeshapeoko_path.resource_path("Resources", "icons", "FreeShapeoko.svg")
        return {
            "Pixmap": icon_path,
            "MenuText": f"{self.name} (Coming Soon)",
            "ToolTip": f"{self.description}\n\n⚠️ This feature is not yet implemented.",
        }

    def Activated(self):
        """
        Show informational message about the future feature.
        """
        QtGui.QMessageBox.information(
            None,
            f"{self.name} - Coming Soon",
            f"<h3>{self.name}</h3>"
            f"<p><b>Status:</b> Not yet implemented</p>"
            f"<p><b>Description:</b> {self.description}</p>"
            f"<p><b>Planned functionality:</b></p>"
            f"<p>{self.future_description}</p>"
            f"<p>This feature is part of the FreeShapeoko roadmap and will be "
            f"implemented in a future release.</p>",
        )

    def IsActive(self):
        """
        Stub commands are always active to show the informational message.
        """
        return True


class VCarveWizardCommand(StubCommand):
    """
    Stub command for V-Carve wizard.
    """

    def __init__(self):
        super().__init__(
            "V-Carve Wizard",
            "Simplified V-carving workflow inspired by Carbide Create Pro",
            "• Select text or vector paths for V-carving<br>"
            "• Automatically configure V-bit tool and depth<br>"
            "• Generate optimized single-line or area V-carve paths<br>"
            "• Support for Carbide 3D V-bits (#301, #302, etc.)<br>"
            "• Preview carving depth and appearance",
            "VCarve.svg",
        )


class PocketWizardCommand(StubCommand):
    """
    Stub command for Pocket wizard.
    """

    def __init__(self):
        super().__init__(
            "Pocket Wizard",
            "Simplified pocketing workflow using FreeCAD Path operations",
            "• Select faces or sketches to pocket<br>"
            "• Choose between clearing and contouring strategies<br>"
            "• Auto-select appropriate tool from library<br>"
            "• Configure depth, stepdown, and finishing passes<br>"
            "• Generate optimized toolpaths with minimal user input",
            "Pocket.svg",
        )


class ThreeDRoughWizardCommand(StubCommand):
    """
    Stub command for 3D Rough wizard.
    """

    def __init__(self):
        super().__init__(
            "3D Rough Wizard",
            "Simplified 3D roughing workflow using FreeCAD 3D Surface operations",
            "• Select 3D model or surface for roughing<br>"
            "• Auto-configure adaptive clearing or raster strategy<br>"
            "• Calculate optimal stepover and stepdown<br>"
            "• Support for climb vs. conventional milling<br>"
            "• Leave stock for finishing pass",
            "3DRough.svg",
        )


class ThreeDFinishWizardCommand(StubCommand):
    """
    Stub command for 3D Finish wizard.
    """

    def __init__(self):
        super().__init__(
            "3D Finish Wizard",
            "Simplified 3D finishing workflow using FreeCAD 3D Surface operations",
            "• Select 3D model or surface for finishing<br>"
            "• Choose between waterline, spiral, and other strategies<br>"
            "• Auto-select ball end mill from tool library<br>"
            "• Configure surface finish quality<br>"
            "• Optimize for Shapeoko's capabilities",
            "3DFinish.svg",
        )


class MachineControlCommand(StubCommand):
    """
    Stub command for Machine Control interface.
    """

    def __init__(self):
        super().__init__(
            "Machine Control",
            "Direct Shapeoko machine control and probing (future)",
            "<b>Planned features:</b><br>"
            "• Direct connection to Shapeoko via GRBL serial/USB<br>"
            "• Manual jogging controls (X, Y, Z axes)<br>"
            "• BitZero and touch probe workflows<br>"
            "• Tool change management<br>"
            "• Real-time position display<br>"
            "• Send G-code directly to machine<br><br>"
            "<b>Note:</b> This will integrate ideas from open-source senders "
            "like gSender and CNCjs, respecting their licenses.",
            "MachineControl.svg",
        )


# Register all stub commands
Gui.addCommand("FreeShapeoko_VCarveWizard", VCarveWizardCommand())
Gui.addCommand("FreeShapeoko_PocketWizard", PocketWizardCommand())
Gui.addCommand("FreeShapeoko_3DRoughWizard", ThreeDRoughWizardCommand())
Gui.addCommand("FreeShapeoko_3DFinishWizard", ThreeDFinishWizardCommand())
Gui.addCommand("FreeShapeoko_MachineControl", MachineControlCommand())
