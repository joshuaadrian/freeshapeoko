"""
FreeShapeoko commands module

This module provides all the commands available in the FreeShapeoko workbench.
"""

# SPDX-License-Identifier: LGPL-2.1-or-later

# Import all command modules to register them with FreeCAD
# These imports must succeed for the workbench to function
try:
    import commands.task_dock
    import commands.new_project
    import commands.new_shapeoko_job
    import commands.stub_commands
    import commands.machine_panel
    import commands.machine_settings
    import commands.import_artwork
    import commands.contour_wizard
    import commands.pocket_wizard
    import commands.drilling_wizard
    import commands.vcarve_wizard
    import commands.advanced_wizards
    import commands.relief_wizard
    import commands.post_settings_dialog
    import commands.tiled_post
    import commands.post_gcode
    import commands.simulate
    import commands.toolbar_visibility
except Exception as e:
    import FreeCAD as App
    App.Console.PrintError(f"Failed to import FreeShapeoko commands: {e}\n")
    raise


def get_toolbar_commands():
    """
    Return list of command names for the toolbar.
    """
    return [
        "FreeShapeoko_NewProject",
        "FreeShapeoko_NewJob",
        "Separator",
        "FreeShapeoko_ImportArtwork",
        "FreeShapeoko_Contour",
        "FreeShapeoko_Pocket",
        "FreeShapeoko_Adaptive",
        "FreeShapeoko_Drilling",
        "FreeShapeoko_VCarveWizard",
        "FreeShapeoko_FlatVCarve",
        "FreeShapeoko_AddText",
        "Separator",
        "FreeShapeoko_Relief",
        "FreeShapeoko_3DRoughWizard",
        "FreeShapeoko_3DFinishWizard",
        "Separator",
        "FreeShapeoko_Simulate",
        "FreeShapeoko_PostGcode",
        "FreeShapeoko_PostSettings",
        "Separator",
        "FreeShapeoko_MachineControl",
    ]


def get_menu_commands():
    """
    Return list of command names for the menu.
    """
    return [
        "FreeShapeoko_NewProject",
        "FreeShapeoko_NewJob",
        "FreeShapeoko_ManageProfiles",
        "Separator",
        "FreeShapeoko_ImportArtwork",
        "FreeShapeoko_Contour",
        "FreeShapeoko_Pocket",
        "FreeShapeoko_Adaptive",
        "FreeShapeoko_Drilling",
        "FreeShapeoko_VCarveWizard",
        "FreeShapeoko_FlatVCarve",
        "FreeShapeoko_AddText",
        "Separator",
        "FreeShapeoko_Relief",
        "FreeShapeoko_3DRoughWizard",
        "FreeShapeoko_3DFinishWizard",
        "Separator",
        "FreeShapeoko_Simulate",
        "FreeShapeoko_PostGcode",
        "FreeShapeoko_PostSettings",
        "FreeShapeoko_TiledPost",
        "Separator",
        "FreeShapeoko_ToggleToolbars",
        "FreeShapeoko_WizardsInTaskPanel",
        "Separator",
        "FreeShapeoko_MachineControl",
    ]
