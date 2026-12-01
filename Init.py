"""
FreeShapeoko - A FreeCAD workbench for Shapeoko CNC integration

This module initializes the FreeShapeoko workbench when FreeCAD starts.
It provides enhanced workflow tools for Carbide 3D Shapeoko and Nomad machines.
"""

# SPDX-License-Identifier: LGPL-2.1-or-later

__version__ = "0.1.0"
__author__ = "FreeShapeoko Contributors"
__url__ = "https://github.com/joshuaadrian/freeshapeoko"

import FreeCAD as App

App.Console.PrintLog("Loading FreeShapeoko workbench...\n")
