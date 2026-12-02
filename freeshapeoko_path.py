"""
Path utilities for FreeShapeoko

This module provides path resolution that works with FreeCAD's exec() loading pattern.
FreeCAD exec()s Init.py and InitGui.py rather than importing them, so __file__ is not
available in those contexts. This module can be imported normally and provides the
addon directory path.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import os
import sys


def get_mod_path():
    """
    Get the FreeShapeoko mod directory path.
    
    FreeCAD adds the Mod directory to sys.path, so we can find it there.
    This works whether the addon is installed directly or symlinked.
    """
    # Try to find the module's location
    for path in sys.path:
        # Look for our marker file (Init.py)
        init_file = os.path.join(path, "Init.py")
        package_xml = os.path.join(path, "package.xml")
        
        # Check if this looks like our mod directory
        if os.path.exists(init_file) and os.path.exists(package_xml):
            # Verify it's actually FreeShapeoko by checking package.xml
            try:
                with open(package_xml, 'r') as f:
                    content = f.read()
                    if 'FreeShapeoko' in content:
                        return path
            except:
                continue
    
    # Fallback: try to find via this file's location
    try:
        return os.path.dirname(os.path.abspath(__file__))
    except NameError:
        # __file__ not available (we're in exec context)
        pass
    
    # Last resort: check common installation paths
    import FreeCAD
    user_dir = FreeCAD.getUserAppDataDir()
    
    # Try version-specific paths first (FreeCAD 1.0+)
    version_paths = [
        os.path.join(user_dir, "Mod", "FreeShapeoko"),
        os.path.join(user_dir, "v1-1", "Mod", "FreeShapeoko"),
        os.path.join(user_dir, "v1-0", "Mod", "FreeShapeoko"),
    ]
    
    for path in version_paths:
        if os.path.exists(path):
            return path
    
    # Give up and return current directory
    return os.getcwd()


# Cache the mod path
_mod_path = None


def mod_path():
    """Get the cached mod path."""
    global _mod_path
    if _mod_path is None:
        _mod_path = get_mod_path()
    return _mod_path


def resource_path(*parts):
    """
    Get path to a resource file within the addon.
    
    Args:
        *parts: Path components relative to addon root
        
    Returns:
        Absolute path to the resource
    """
    return os.path.join(mod_path(), *parts)


# Truly shared activation guard (survives FreeCAD exec() contexts)
# Using function attribute to ensure single shared state
def get_activation_state():
    """Get the shared activation state."""
    if not hasattr(get_activation_state, '_is_activated'):
        get_activation_state._is_activated = False
    return get_activation_state._is_activated


def set_activation_state(state):
    """Set the shared activation state."""
    get_activation_state._is_activated = state
