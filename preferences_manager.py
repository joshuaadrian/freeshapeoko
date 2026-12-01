"""
Preferences management for FreeShapeoko

Handles workbench persistence, simplified mode, and other user preferences.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import json
import os


class PreferencesManager:
    """
    Manages FreeShapeoko preferences including workbench persistence.
    """
    
    def __init__(self):
        self._preference_file = None
        self._preferences = {
            "autoload_enabled": True,  # Default: start FreeCAD in FreeShapeoko
            "previous_autoload_module": None,  # Store previous AutoloadModule value
            "simplified_mode": True,  # Default: simplified mode on
        }
        self._loaded = False
    
    def _get_preference_file(self):
        """Get the path to the preferences file."""
        if self._preference_file:
            return self._preference_file
        
        try:
            import FreeCAD as App
            # Use FreeCAD's user config directory
            config_dir = App.getUserConfigDir()
            freeshapeoko_dir = os.path.join(config_dir, "FreeShapeoko")
            if not os.path.exists(freeshapeoko_dir):
                os.makedirs(freeshapeoko_dir)
            self._preference_file = os.path.join(freeshapeoko_dir, "preferences.json")
        except:
            # Fallback for testing without FreeCAD
            import tempfile
            self._preference_file = os.path.join(tempfile.gettempdir(), "freeshapeoko_prefs.json")
        
        return self._preference_file
    
    def load(self):
        """Load preferences from file."""
        if self._loaded:
            return
        
        try:
            pref_file = self._get_preference_file()
            if os.path.exists(pref_file):
                with open(pref_file, 'r') as f:
                    data = json.load(f)
                    self._preferences.update(data)
        except Exception:
            # If loading fails, keep defaults
            pass
        
        self._loaded = True
    
    def save(self):
        """Save preferences to file."""
        try:
            pref_file = self._get_preference_file()
            with open(pref_file, 'w') as f:
                json.dump(self._preferences, f, indent=2)
        except Exception:
            # If saving fails, just continue
            pass
    
    def get_autoload_enabled(self):
        """Check if autoload is enabled."""
        self.load()
        return self._preferences.get("autoload_enabled", True)
    
    def set_autoload_enabled(self, enabled):
        """
        Enable or disable autoload.
        
        Args:
            enabled: True to start FreeCAD in FreeShapeoko, False to restore previous
        """
        self.load()
        self._preferences["autoload_enabled"] = enabled
        self.save()
    
    def get_previous_autoload_module(self):
        """Get the previous AutoloadModule value (before FreeShapeoko)."""
        self.load()
        return self._preferences.get("previous_autoload_module")
    
    def set_previous_autoload_module(self, module_name):
        """Store the previous AutoloadModule value."""
        self.load()
        self._preferences["previous_autoload_module"] = module_name
        self.save()
    
    def get_simplified_mode(self):
        """Check if simplified mode is enabled."""
        self.load()
        return self._preferences.get("simplified_mode", True)
    
    def set_simplified_mode(self, enabled):
        """Enable or disable simplified mode."""
        self.load()
        self._preferences["simplified_mode"] = enabled
        self.save()
    
    def setup_autoload(self):
        """
        Set up FreeCAD to autoload FreeShapeoko workbench on startup.
        Only if autoload is enabled in preferences.
        """
        if not self.get_autoload_enabled():
            return
        
        try:
            import FreeCAD as App
            
            # Get FreeCAD's parameter manager
            param_group = App.ParamGet("User parameter:BaseApp/Preferences/General")
            
            # Get current AutoloadModule value
            current_autoload = param_group.GetString("AutoloadModule", "")
            
            # If it's not already FreeShapeoko, store the current value
            if current_autoload != "FreeShapeokoWorkbench":
                if not self.get_previous_autoload_module():
                    self.set_previous_autoload_module(current_autoload)
                
                # Set FreeShapeoko as the autoload module
                param_group.SetString("AutoloadModule", "FreeShapeokoWorkbench")
                App.Console.PrintLog("FreeShapeoko: AutoloadModule set to FreeShapeokoWorkbench\n")
        
        except Exception as e:
            # If this fails, it's not critical
            try:
                import FreeCAD as App
                App.Console.PrintLog(f"FreeShapeoko: Could not set AutoloadModule: {e}\n")
            except:
                pass
    
    def restore_autoload(self):
        """
        Restore the previous AutoloadModule value.
        Called when autoload is disabled.
        """
        try:
            import FreeCAD as App
            
            param_group = App.ParamGet("User parameter:BaseApp/Preferences/General")
            
            # Get the stored previous value
            previous = self.get_previous_autoload_module()
            
            if previous is not None:
                # Restore the previous AutoloadModule
                if previous == "":
                    param_group.RemString("AutoloadModule")
                else:
                    param_group.SetString("AutoloadModule", previous)
                
                App.Console.PrintLog(f"FreeShapeoko: AutoloadModule restored to '{previous}'\n")
            else:
                # No previous value stored, just clear it
                param_group.RemString("AutoloadModule")
                App.Console.PrintLog("FreeShapeoko: AutoloadModule cleared\n")
        
        except Exception as e:
            # If this fails, it's not critical
            try:
                import FreeCAD as App
                App.Console.PrintLog(f"FreeShapeoko: Could not restore AutoloadModule: {e}\n")
            except:
                pass


# Global instance
_preferences_manager = None


def get_preferences_manager():
    """Get or create the global preferences manager."""
    global _preferences_manager
    if _preferences_manager is None:
        _preferences_manager = PreferencesManager()
        _preferences_manager.load()
    return _preferences_manager
