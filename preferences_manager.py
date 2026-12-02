"""
Preferences management for FreeShapeoko

Handles workbench persistence, simplified mode, and other user preferences.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import json
import os
import sys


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
            "simplified_toolbars": True,  # Default: show only FreeShapeoko toolbars
        }
        self._loaded = False
        self._previous_palette = None  # Store previous QPalette for restoration
    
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
        Applies stylesheet and palette immediately to override system theme.
        
        Returns:
            str: Status message about what was applied
        """
        if not self.get_use_light_theme():
            return "Light theme disabled in preferences"
        
        try:
            import FreeCAD as App
            import FreeCADGui as Gui
            from PySide import QtGui, QtCore
            
            # Get main window and application
            mw = Gui.getMainWindow()
            app = QtGui.QApplication.instance()
            
            if not mw or not app:
                return "Could not access main window or application"
            
            # Store previous stylesheet and palette if not already stored
            if self._previous_palette is None:
                self._previous_palette = QtGui.QPalette(app.palette())
            
            # Get FreeCAD's parameter manager
            main_window_params = App.ParamGet("User parameter:BaseApp/Preferences/MainWindow")
            view_params = App.ParamGet("User parameter:BaseApp/Preferences/View")
            
            # Get current parameter stylesheet
            current_param_stylesheet = main_window_params.GetString("StyleSheet", "")
            
            # Store previous parameter values if not already stored
            if self.get_previous_stylesheet() is None:
                self.set_previous_stylesheet(current_param_stylesheet)
                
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
            
            # Load and apply our light stylesheet
            import freeshapeoko_path
            stylesheet_path = freeshapeoko_path.resource_path("Resources", "stylesheets", "freeshapeoko_light.qss")
            
            stylesheet_content = ""
            if os.path.exists(stylesheet_path):
                with open(stylesheet_path, 'r') as f:
                    stylesheet_content = f.read()
                mw.setStyleSheet(stylesheet_content)
                App.Console.PrintLog("FreeShapeoko: Custom light stylesheet applied\n")
            else:
                App.Console.PrintLog("FreeShapeoko: Stylesheet file not found, using palette only\n")
            
            # Create and apply explicit light palette (overrides macOS Dark Mode)
            light_palette = QtGui.QPalette()
            
            # Window colors
            light_palette.setColor(QtGui.QPalette.Window, QtGui.QColor(245, 245, 245))
            light_palette.setColor(QtGui.QPalette.WindowText, QtGui.QColor(51, 51, 51))
            
            # Base (background of text entry widgets, etc.)
            light_palette.setColor(QtGui.QPalette.Base, QtGui.QColor(255, 255, 255))
            light_palette.setColor(QtGui.QPalette.AlternateBase, QtGui.QColor(248, 248, 248))
            light_palette.setColor(QtGui.QPalette.Text, QtGui.QColor(51, 51, 51))
            
            # Tooltips
            light_palette.setColor(QtGui.QPalette.ToolTipBase, QtGui.QColor(255, 255, 221))
            light_palette.setColor(QtGui.QPalette.ToolTipText, QtGui.QColor(51, 51, 51))
            
            # Buttons
            light_palette.setColor(QtGui.QPalette.Button, QtGui.QColor(255, 255, 255))
            light_palette.setColor(QtGui.QPalette.ButtonText, QtGui.QColor(51, 51, 51))
            
            # Bright text
            light_palette.setColor(QtGui.QPalette.BrightText, QtGui.QColor(255, 0, 0))
            
            # Highlights
            light_palette.setColor(QtGui.QPalette.Highlight, QtGui.QColor(74, 144, 226))
            light_palette.setColor(QtGui.QPalette.HighlightedText, QtGui.QColor(255, 255, 255))
            
            # Links
            light_palette.setColor(QtGui.QPalette.Link, QtGui.QColor(74, 144, 226))
            light_palette.setColor(QtGui.QPalette.LinkVisited, QtGui.QColor(106, 90, 205))
            
            # Apply palette to application (affects all widgets)
            app.setPalette(light_palette)
            
            # Update parameter values for new 3D views
            view_params.SetUnsigned("BackgroundColor", 0xF5F5F5FF)  # Light gray
            view_params.SetUnsigned("BackgroundColor2", 0xE0E0E0FF)  # Slightly darker
            view_params.SetUnsigned("BackgroundColor3", 0xF5F5F5FF)
            view_params.SetUnsigned("BackgroundColor4", 0xE0E0E0FF)
            view_params.SetBool("Simple", False)
            view_params.SetBool("Gradient", True)
            
            # Apply to existing 3D views
            try:
                for view in Gui.activeDocument().activeView().getViewer() if Gui.activeDocument() else []:
                    # This may not work on all FreeCAD versions
                    pass
            except:
                pass
            
            return "Light theme applied immediately"
        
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
        Restores stylesheet and palette immediately.
        
        Returns:
            str: Status message about what was restored
        """
        try:
            import FreeCAD as App
            import FreeCADGui as Gui
            from PySide import QtGui
            
            # Get main window and application
            mw = Gui.getMainWindow()
            app = QtGui.QApplication.instance()
            
            main_window_params = App.ParamGet("User parameter:BaseApp/Preferences/MainWindow")
            view_params = App.ParamGet("User parameter:BaseApp/Preferences/View")
            
            # Clear custom stylesheet from main window
            if mw:
                mw.setStyleSheet("")
            
            # Restore previous palette if we have it
            if self._previous_palette and app:
                app.setPalette(self._previous_palette)
                App.Console.PrintLog("FreeShapeoko: Previous palette restored\n")
            
            # Restore stylesheet parameter
            previous_stylesheet = self.get_previous_stylesheet()
            if previous_stylesheet is not None:
                main_window_params.SetString("StyleSheet", previous_stylesheet)
                App.Console.PrintLog(f"FreeShapeoko: StyleSheet parameter restored\n")
            
            # Restore 3D view colors
            previous_colors = self.get_previous_theme_colors()
            if previous_colors:
                for key, value in previous_colors.items():
                    if isinstance(value, bool):
                        view_params.SetBool(key, value)
                    elif isinstance(value, int):
                        view_params.SetUnsigned(key, value)
                App.Console.PrintLog("FreeShapeoko: 3D view colors restored\n")
            
            return "Previous theme restored immediately"
        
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
    
    def get_last_material(self):
        """Last material chosen in the New Project dialog (id)."""
        self.load()
        return self._preferences.get("last_material") or "softwood"

    def set_last_material(self, material_id):
        self.load()
        self._preferences["last_material"] = material_id
        self.save()

    def get_last_router(self):
        """Last router/spindle chosen in the New Project dialog (id)."""
        self.load()
        return self._preferences.get("last_router") or "carbide_compact_router"

    def set_last_router(self, router_id):
        self.load()
        self._preferences["last_router"] = router_id
        self.save()

    def get_last_font_file(self):
        """Last font file chosen in the Add Text wizard."""
        self.load()
        return self._preferences.get("last_font_file") or ""

    def set_last_font_file(self, path):
        self.load()
        self._preferences["last_font_file"] = path or ""
        self.save()

    def get_simplified_toolbars(self):
        """Check if simplified toolbar mode is enabled."""
        self.load()
        return self._preferences.get("simplified_toolbars", True)
    
    def set_simplified_toolbars(self, enabled):
        """Enable or disable simplified toolbar mode."""
        self.load()
        self._preferences["simplified_toolbars"] = enabled
        self.save()


# Global instance
_preferences_manager = None


def get_preferences_manager():
    """Get or create the global preferences manager."""
    global _preferences_manager
    if _preferences_manager is None:
        _preferences_manager = PreferencesManager()
        _preferences_manager.load()
    return _preferences_manager
