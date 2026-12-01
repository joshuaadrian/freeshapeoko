"""
Simple test to verify InitGui.py can be exec'd without __file__
"""

import os
import sys
from unittest.mock import MagicMock

# Add parent to path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

# Mock FreeCAD
sys.modules["FreeCAD"] = MagicMock()
sys.modules["FreeCADGui"] = MagicMock()
sys.modules["PySide"] = MagicMock()
sys.modules["PySide.QtGui"] = MagicMock()
sys.modules["PySide.QtCore"] = MagicMock()
sys.modules["Path"] = MagicMock()
sys.modules["PathScripts"] = MagicMock()

addon_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

# Read and exec InitGui.py WITHOUT __file__ defined
initgui_path = os.path.join(addon_dir, "InitGui.py")
with open(initgui_path, "r") as f:
    code = f.read()

# Exec environment - note: __file__ is NOT defined
globals_dict = {
    "__name__": "InitGui",
    "__builtins__": __builtins__,
}

print("Attempting to exec InitGui.py without __file__...")
try:
    exec(compile(code, "InitGui.py", "exec"), globals_dict)
    print("✓ InitGui.py exec'd successfully!")
    print(f"✓ FreeShapeokoWorkbench class defined: {'FreeShapeokoWorkbench' in globals_dict}")
    
    # Try to instantiate the workbench
    if 'FreeShapeokoWorkbench' in globals_dict:
        wb_class = globals_dict['FreeShapeokoWorkbench']
        print(f"✓ Workbench class name: {wb_class.__name__}")
        
        # Try to create an instance
        try:
            wb = wb_class()
            print(f"✓ Workbench instance created")
            print(f"✓ Workbench has Icon: {hasattr(wb, 'Icon') or hasattr(wb.__class__, 'Icon')}")
            print(f"✓ Icon path: {wb.__class__.Icon if hasattr(wb.__class__, 'Icon') else 'Not set'}")
        except Exception as e:
            print(f"✗ Error creating workbench instance: {e}")
    
except NameError as e:
    if "__file__" in str(e):
        print(f"✗ FAILURE: InitGui.py still uses __file__: {e}")
        sys.exit(1)
    else:
        print(f"✗ NameError (not __file__): {e}")
        sys.exit(1)
except Exception as e:
    print(f"✗ Error exec'ing InitGui.py: {e}")
    import traceback
    traceback.print_exc()
    sys.exit(1)

print("\n✓ All checks passed!")
