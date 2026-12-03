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
    import commands.repair_jobs
    import commands.stub_commands
    import commands.machine_panel
    import commands.machine_settings
    import commands.import_artwork
    import commands.c2d_command
    import commands.contour_wizard
    import commands.pocket_wizard
    import commands.drilling_wizard
    import commands.vcarve_wizard
    import commands.advanced_wizards
    import commands.rest_machining
    import commands.inlay_wizard
    import commands.relief_wizard
    import commands.relief_components
    import commands.draw_tools
    import commands.select_tool
    import commands.arrange_tools
    import commands.post_settings_dialog
    import commands.tiled_post
    import commands.post_gcode
    import commands.simulate
    import commands.rotary_setup
    import commands.two_sided_tools
    import commands.dogbone_tool
    import commands.setup_sheet_tool
    import commands.nest_tool
    import commands.export_carbide_motion
    import commands.workflow_panel
    import commands.share_settings
    import commands.materials_editor
    import commands.template_commands
    import commands.layers_panel
    import commands.stock_grid_panel
    import commands.tool_wear_dialog
    import commands.toolbar_visibility
    import commands.update_command  # noqa: F401
except Exception as e:
    import FreeCAD as App
    App.Console.PrintError(f"Failed to import FreeShapeoko commands: {e}\n")
    raise


def get_draw_commands():
    """Draw toolbar / submenu (Carbide Create 'Create Vectors' tools)."""
    return [
        "FreeShapeoko_Select",
        "FreeShapeoko_SnapObjects",
        "FreeShapeoko_SnapGrid",
        "FreeShapeoko_SnapGridSize",
        "Separator",
        "FreeShapeoko_DrawRect",
        "FreeShapeoko_DrawCircle",
        "FreeShapeoko_DrawEllipse",
        "FreeShapeoko_DrawPolygon",
        "FreeShapeoko_DrawStar",
        "FreeShapeoko_DrawPolyline",
        "FreeShapeoko_DrawArc",
        "FreeShapeoko_AddText",
        "FreeShapeoko_TextOnPath",
        "Separator",
        "FreeShapeoko_DrawSketch",
        "FreeShapeoko_EditShape",
    ]


def get_edit_commands():
    """Edit toolbar / submenu (Carbide Create 'Edit / Transform' tools)."""
    return [
        "FreeShapeoko_Move",
        "FreeShapeoko_Rotate",
        "FreeShapeoko_Mirror",
        "FreeShapeoko_Align",
        "FreeShapeoko_Offset",
        "FreeShapeoko_Array",
        "Separator",
        "FreeShapeoko_Join",
        "FreeShapeoko_Boolean",
        "FreeShapeoko_Weld",
        "FreeShapeoko_RoundCorners",
        "FreeShapeoko_EditNodes",
        "Separator",
        "FreeShapeoko_AlignLeft",
        "FreeShapeoko_AlignHCenter",
        "FreeShapeoko_AlignRight",
        "FreeShapeoko_AlignTop",
        "FreeShapeoko_AlignVCenter",
        "FreeShapeoko_AlignBottom",
        "FreeShapeoko_DistributeH",
        "FreeShapeoko_DistributeV",
        "FreeShapeoko_CenterInStock",
        "FreeShapeoko_Nest",
    ]


def get_toolbar_commands():
    """
    Return list of command names for the toolbar.
    """
    return [
        "FreeShapeoko_Workflow",
        "FreeShapeoko_NewProject",
        "FreeShapeoko_StockGrid",
        "FreeShapeoko_Layers",
        "Separator",
        "FreeShapeoko_ImportArtwork",
        "FreeShapeoko_ImportC2D",
        "FreeShapeoko_TraceImage",
        "FreeShapeoko_Contour",
        "FreeShapeoko_Pocket",
        "FreeShapeoko_Adaptive",
        "FreeShapeoko_RestMachining",
        "FreeShapeoko_Dogbone",
        "FreeShapeoko_Drilling",
        "FreeShapeoko_VCarveWizard",
        "FreeShapeoko_FlatVCarve",
        "FreeShapeoko_Inlay",
        "FreeShapeoko_Chamfer",
        "FreeShapeoko_Texture",
        "FreeShapeoko_AddText",
        "FreeShapeoko_TextOnPath",
        "Separator",
        "FreeShapeoko_Relief",
        "FreeShapeoko_Components3D",
        "FreeShapeoko_3DRoughWizard",
        "FreeShapeoko_3DFinishWizard",
        "Separator",
        "FreeShapeoko_RotarySetup",
        "FreeShapeoko_TwoSided",
        "FreeShapeoko_FlipSide",
        "FreeShapeoko_Simulate",
        "FreeShapeoko_PostGcode",
        "FreeShapeoko_ExportCarbideMotion",
        "FreeShapeoko_SetupSheet",
        "FreeShapeoko_PostSettings",
        "Separator",
        "FreeShapeoko_MachineControl",
        "Separator",
        "FreeShapeoko_CheckUpdates",
    ]


def get_menu_commands():
    """
    Return list of command names for the menu.
    """
    return [
        "FreeShapeoko_Workflow",
        "FreeShapeoko_NewProject",
        "FreeShapeoko_RepairJobs",
        "FreeShapeoko_ManageProfiles",
        "FreeShapeoko_ShareSettings",
        "FreeShapeoko_Materials",
        "FreeShapeoko_ToolWear",
        "FreeShapeoko_SaveTemplate",
        "FreeShapeoko_ApplyTemplate",
        "FreeShapeoko_Layers",
        "FreeShapeoko_StockGrid",
        "Separator",
        "FreeShapeoko_ImportArtwork",
        "FreeShapeoko_ImportC2D",
        "FreeShapeoko_TraceImage",
        "FreeShapeoko_Contour",
        "FreeShapeoko_Pocket",
        "FreeShapeoko_Adaptive",
        "FreeShapeoko_RestMachining",
        "FreeShapeoko_Dogbone",
        "FreeShapeoko_Drilling",
        "FreeShapeoko_VCarveWizard",
        "FreeShapeoko_FlatVCarve",
        "FreeShapeoko_Inlay",
        "FreeShapeoko_Chamfer",
        "FreeShapeoko_Texture",
        "FreeShapeoko_AddText",
        "FreeShapeoko_TextOnPath",
        "Separator",
        "FreeShapeoko_Relief",
        "FreeShapeoko_Components3D",
        "FreeShapeoko_3DRoughWizard",
        "FreeShapeoko_3DFinishWizard",
        "Separator",
        "FreeShapeoko_RotarySetup",
        "FreeShapeoko_TwoSided",
        "FreeShapeoko_FlipSide",
        "FreeShapeoko_Simulate",
        "FreeShapeoko_PostGcode",
        "FreeShapeoko_ExportCarbideMotion",
        "FreeShapeoko_SetupSheet",
        "FreeShapeoko_PostSettings",
        "FreeShapeoko_TiledPost",
        "Separator",
        "FreeShapeoko_ToggleToolbars",
        "FreeShapeoko_WizardsInTaskPanel",
        "Separator",
        "FreeShapeoko_MachineControl",
        "Separator",
        "FreeShapeoko_CheckUpdates",
        "FreeShapeoko_AutoCheckUpdates",
        "FreeShapeoko_About",
    ]
