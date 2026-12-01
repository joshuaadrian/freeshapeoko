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
            "use_light_theme": True,  # Default: light theme on
            "previous_stylesheet": None,  # Store previous StyleSheet value
            "previous_theme_colors": None,  # Store previous 3D view colors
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
    
    def get_use_light_theme(self):
        """Check if light theme is enabled."""
        self.load()
        return self._preferences.get("use_light_theme", True)
    
    def set_use_light_theme(self, enabled):
        """Enable or disable light theme."""
        self.load()
        self._preferences["use_light_theme"] = enabled
        self.save()
    
    def get_previous_stylesheet(self):
        """Get the previous StyleSheet value (before FreeShapeoko)."""
        self.load()
        return self._preferences.get("previous_stylesheet")
    
    def set_previous_stylesheet(self, stylesheet):
        """Store the previous StyleSheet value."""
        self.load()
        self._preferences["previous_stylesheet"] = stylesheet
        self.save()
    
    def get_previous_theme_colors(self):
        """Get the previous 3D view colors (before FreeShapeoko)."""
        self.load()
        return self._preferences.get("previous_theme_colors")
    
    def set_previous_theme_colors(self, colors):
        """Store the previous 3D view colors."""
        self.load()
        self._preferences["previous_theme_colors"] = colors
        self.save()
    
    def setup_light_theme(self):
        """
        Set up FreeCAD to use a light theme when in FreeShapeoko.
        Only if light theme is enabled in preferences.
        
        Returns:
            str: Status message about what was applied
        """
        if not self.get_use_light_theme():
            return "Light theme disabled in preferences"
        
        try:
            import FreeCAD as App
            
            # Get FreeCAD's parameter manager
            main_window_params = App.ParamGet("User parameter:BaseApp/Preferences/MainWindow")
            view_params = App.ParamGet("User parameter:BaseApp/Preferences/View")
            
            # Get current stylesheet
            current_stylesheet = main_window_params.GetString("StyleSheet", "")
            
            # If we haven't stored the previous stylesheet yet, store it now
            if self.get_previous_stylesheet() is None:
                self.set_previous_stylesheet(current_stylesheet)
                
                # Also store 3D view colors
                colors = {
                    "BackgroundColor": view_params.GetUnsigned("BackgroundColor", 0x00000000),
                    "BackgroundColor2": view_params.GetUnsigned("BackgroundColor2", 0x00000000),
                    "BackgroundColor3": view_params.GetUnsigned("BackgroundColor3", 0x00000000),
                    "BackgroundColor4": view_params.GetUnsigned("BackgroundColor4", 0x00000000),
                    "Simple": view_params.GetBool("Simple", False),
                    "Gradient": view_params.GetBool("Gradient", False),
                }
                self.set_previous_theme_colors(colors)
            
            # Apply light theme stylesheet
            # FreeCAD 1.x supports built-in themes or custom stylesheets
            # Try to use the Light theme if available
            light_stylesheet = ""  # Empty string uses default FreeCAD light appearance
            
            if current_stylesheet != light_stylesheet:
                main_window_params.SetString("StyleSheet", light_stylesheet)
                App.Console.PrintLog("FreeShapeoko: StyleSheet set to light theme\n")
            
            # Set light 3D view colors
            # Light gray gradient background
            view_params.SetUnsigned("BackgroundColor", 0xF5F5F5FF)  # Light gray
            view_params.SetUnsigned("BackgroundColor2", 0xE0E0E0FF)  # Slightly darker gray
            view_params.SetUnsigned("BackgroundColor3", 0xF5F5F5FF)
            view_params.SetUnsigned("BackgroundColor4", 0xE0E0E0FF)
            view_params.SetBool("Simple", False)
            view_params.SetBool("Gradient", True)
            
            return "Light theme applied (some elements may require restart)"
        
        except Exception as e:
            # If this fails, it's not critical
            try:
                import FreeCAD as App
                App.Console.PrintLog(f"FreeShapeoko: Could not set light theme: {e}\n")
            except:
                pass
            return f"Could not apply light theme: {e}"
    
    def restore_theme(self):
        """
        Restore the previous theme settings.
        Called when light theme is disabled or when leaving the workbench.
        
        Returns:
            str: Status message about what was restored
        """
        try:
            import FreeCAD as App
            
            main_window_params = App.ParamGet("User parameter:BaseApp/Preferences/MainWindow")
            view_params = App.ParamGet("User parameter:BaseApp/Preferences/View")
            
            # Restore stylesheet
            previous_stylesheet = self.get_previous_stylesheet()
            if previous_stylesheet is not None:
                main_window_params.SetString("StyleSheet", previous_stylesheet)
                App.Console.PrintLog(f"FreeShapeoko: StyleSheet restored to '{previous_stylesheet}'\n")
            
            # Restore 3D view colors
            previous_colors = self.get_previous_theme_colors()
            if previous_colors:
                for key, value in previous_colors.items():
                    if isinstance(value, bool):
                        view_params.SetBool(key, value)
                    elif isinstance(value, int):
                        view_params.SetUnsigned(key, value)
                App.Console.PrintLog("FreeShapeoko: 3D view colors restored\n")
            
            return "Previous theme restored (some elements may require restart)"
        
        except Exception as e:
            # If this fails, it's not critical
            try:
                import FreeCAD as App
                App.Console.PrintLog(f"FreeShapeoko: Could not restore theme: {e}\n")
            except:
                pass
            return f"Could not restore theme: {e}"
    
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
