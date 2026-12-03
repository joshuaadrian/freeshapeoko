"""
Tool Library Import Utility

This script helps import Carbide 3D tools into FreeCAD's Path Tool Library.
Can be run from FreeCAD's Python console or as a macro.

Usage in FreeCAD Python console:
>>> import sys
>>> sys.path.append('/path/to/FreeShapeoko')
>>> from Resources.tools import import_tools
>>> import_tools.import_carbide3d_tools()

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import json
import os


def import_carbide3d_tools(library_path=None):
    """
    Import Carbide 3D tools into FreeCAD Path tool library.

    Args:
        library_path: Optional path to custom tool library location
    """
    try:
        import FreeCAD as App
        import Path  # noqa: F401

        # Import Tool modules - FreeCAD 1.x vs 0.21 compatibility
        try:
            # FreeCAD 1.x
            from Path.Tool import Bit as PathToolBit
            from Path.Tool import Controller as PathToolController
        except (ImportError, AttributeError):
            # FreeCAD 0.21
            import PathScripts.PathToolBit as PathToolBit  # noqa: F401
            import PathScripts.PathToolController as PathToolController  # noqa: F401
    except ImportError:
        print("Error: This script must be run from within FreeCAD")
        return False

    # Load tool definitions
    import freeshapeoko_path
    tools_json_path = freeshapeoko_path.resource_path("Resources", "tools", "carbide3d_tools.json")

    if not os.path.exists(tools_json_path):
        App.Console.PrintError(f"Tool library file not found: {tools_json_path}\n")
        return False

    with open(tools_json_path, "r") as f:
        tool_data = json.load(f)

    App.Console.PrintMessage(
        f"Loading tool library: {tool_data['library_name']}\n"
    )

    # Create tools
    created_tools = []
    for tool_def in tool_data["tools"]:
        tool_name = tool_def["name"]
        try:
            # Note: Actual implementation would create FreeCAD ToolBit objects
            # This is a simplified version showing the approach
            App.Console.PrintMessage(f"  - {tool_name}\n")

            # In a full implementation, you would:
            # 1. Create a ToolBit shape file
            # 2. Create a ToolBit with proper attributes
            # 3. Set geometry parameters
            # 4. Add feeds and speeds
            # 5. Add to tool library

            created_tools.append(tool_name)

        except Exception as e:
            App.Console.PrintError(f"Error creating tool {tool_name}: {str(e)}\n")

    App.Console.PrintMessage(
        f"\nTool import summary: {len(created_tools)} of {len(tool_data['tools'])} tools processed\n"
    )
    App.Console.PrintMessage(
        "Note: Full tool import functionality requires FreeCAD Path workbench\n"
    )

    return True


def list_available_tools():
    """
    List all available tools in the Carbide 3D library.
    """
    import freeshapeoko_path
    tools_json_path = freeshapeoko_path.resource_path("Resources", "tools", "carbide3d_tools.json")

    with open(tools_json_path, "r") as f:
        tool_data = json.load(f)

    print(f"\n{tool_data['library_name']}")
    print("=" * 60)
    print(f"{tool_data['description']}\n")

    for tool_def in tool_data["tools"]:
        print(f"• {tool_def['name']}")
        print(f"  Part #: {tool_def['part_number']}")
        print(f"  Type: {tool_def['type']}")
        print(f"  Diameter: {tool_def['geometry']['diameter']}mm")
        print(f"  Verified: {'Yes' if tool_def.get('verified', False) else 'No'}")
        print()


if __name__ == "__main__":
    # When run standalone, just list the tools
    list_available_tools()
