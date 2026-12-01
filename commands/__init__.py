"""
FreeShapeoko commands module

This module provides all the commands available in the FreeShapeoko workbench.
"""

# SPDX-License-Identifier: LGPL-2.1-or-later

# Use absolute imports (relative imports fail with FreeCAD's exec loading)
import commands.new_shapeoko_job
import commands.stub_commands
import commands.machine_settings


def get_toolbar_commands():
    """
    Return list of command names for the toolbar.
    """
    return [
        "FreeShapeoko_NewJob",
        "Separator",
        "FreeShapeoko_VCarveWizard",
        "FreeShapeoko_PocketWizard",
        "FreeShapeoko_3DRoughWizard",
        "FreeShapeoko_3DFinishWizard",
        "Separator",
        "FreeShapeoko_MachineControl",
    ]


def get_menu_commands():
    """
    Return list of command names for the menu.
    """
    return [
        "FreeShapeoko_NewJob",
        "FreeShapeoko_ManageProfiles",
        "Separator",
        ["V-Carve Wizard (Coming Soon)", "FreeShapeoko_VCarveWizard"],
        ["Pocket Wizard (Coming Soon)", "FreeShapeoko_PocketWizard"],
        ["3D Rough Wizard (Coming Soon)", "FreeShapeoko_3DRoughWizard"],
        ["3D Finish Wizard (Coming Soon)", "FreeShapeoko_3DFinishWizard"],
        "Separator",
        ["Machine Control (Coming Soon)", "FreeShapeoko_MachineControl"],
    ]
