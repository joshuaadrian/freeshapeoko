"""
FreeShapeoko - A FreeCAD workbench for Shapeoko CNC integration

This module initializes the FreeShapeoko workbench when FreeCAD starts.
It provides enhanced workflow tools for Carbide 3D Shapeoko and Nomad machines.
"""

# SPDX-License-Identifier: LGPL-2.1-or-later

try:
    from freeshapeoko_version import __version__
except Exception:  # pragma: no cover - FreeCAD execs this file; the module is next to it on sys.path
    __version__ = "unknown"
__author__ = "FreeShapeoko Contributors"
__url__ = "https://github.com/joshuaadrian/freeshapeoko"

import FreeCAD as App

App.Console.PrintLog("Loading FreeShapeoko workbench...\n")

# Carbide Create projects open from File > Open / Import
try:
    App.addImportType("Carbide Create project (*.c2d)", "c2d_import")
except Exception as e:  # pragma: no cover
    App.Console.PrintLog("FreeShapeoko: could not register .c2d import: {}\n".format(e))

# Patch Path Job.setupStock before a document is restored (File Open, recovery).
try:
    import job_setup
    job_setup.install_restore_hooks()
    try:
        import cam_ops
        cam_ops.patch_bound_execute()
    except Exception:
        pass
except Exception as e:  # pragma: no cover
    App.Console.PrintLog("FreeShapeoko: could not install job restore hooks: {}\n".format(e))
