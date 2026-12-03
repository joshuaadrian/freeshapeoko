"""New Shapeoko Job is now part of New Shapeoko Project.

The command name FreeShapeoko_NewJob is still registered (in new_project.py)
as an alias that opens New Project, so saved toolbars and macros keep working.
This module stays importable for older tests and call sites.
"""

# SPDX-License-Identifier: LGPL-2.1-or-later

from commands.new_project import NewJobAliasCommand, NewProjectCommand

# Older name, kept as a synonym of the alias.
NewShapeokoJobCommand = NewJobAliasCommand

__all__ = ["NewJobAliasCommand", "NewProjectCommand", "NewShapeokoJobCommand"]
