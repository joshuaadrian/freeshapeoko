"""
Units management for FreeShapeoko

Handles imperial/metric unit conversions and user preferences.
Internally uses mm (FreeCAD standard), displays in user's preferred units.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import json
import os

# Conversion constants
MM_PER_INCH = 25.4
INCH_PER_MM = 1.0 / MM_PER_INCH


class UnitsManager:
    """
    Manages unit preferences and conversions between imperial and metric.
    """
    
    IMPERIAL = "imperial"
    METRIC = "metric"
    
    def __init__(self):
        self._preference_file = None
        self._current_units = self.IMPERIAL  # Default to imperial
    
    def _get_preference_file(self):
        """Get the path to the units preference file."""
        if self._preference_file:
            return self._preference_file
        
        try:
            import FreeCAD as App
            # Try to use FreeCAD's user config directory
            config_dir = App.getUserConfigDir()
            freeshapeoko_dir = os.path.join(config_dir, "FreeShapeoko")
            if not os.path.exists(freeshapeoko_dir):
                os.makedirs(freeshapeoko_dir)
            self._preference_file = os.path.join(freeshapeoko_dir, "units_preference.json")
        except:
            # Fallback for testing without FreeCAD
            import tempfile
            self._preference_file = os.path.join(tempfile.gettempdir(), "freeshapeoko_units.json")
        
        return self._preference_file
    
    def get_units(self):
        """Get the current preferred units."""
        return self._current_units
    
    def set_units(self, units):
        """
        Set the preferred units and save to preferences.
        
        Args:
            units: "imperial" or "metric"
        """
        if units not in (self.IMPERIAL, self.METRIC):
            raise ValueError(f"Invalid units: {units}. Must be 'imperial' or 'metric'")
        
        self._current_units = units
        self._save_preference()
    
    def load_preference(self):
        """Load the saved units preference."""
        try:
            pref_file = self._get_preference_file()
            if os.path.exists(pref_file):
                with open(pref_file, 'r') as f:
                    data = json.load(f)
                    units = data.get('units', self.IMPERIAL)
                    if units in (self.IMPERIAL, self.METRIC):
                        self._current_units = units
        except Exception:
            # If loading fails, keep default
            pass
        
        return self._current_units
    
    def _save_preference(self):
        """Save the current units preference."""
        try:
            pref_file = self._get_preference_file()
            with open(pref_file, 'w') as f:
                json.dump({'units': self._current_units}, f)
        except Exception:
            # If saving fails, just continue
            pass
    
    def mm_to_display(self, mm_value):
        """
        Convert from mm (internal) to display units.
        
        Args:
            mm_value: Value in millimeters
            
        Returns:
            Value in current display units
        """
        if self._current_units == self.IMPERIAL:
            return mm_value * INCH_PER_MM
        return mm_value
    
    def display_to_mm(self, display_value):
        """
        Convert from display units to mm (internal).
        
        Args:
            display_value: Value in current display units
            
        Returns:
            Value in millimeters
        """
        if self._current_units == self.IMPERIAL:
            return display_value * MM_PER_INCH
        return display_value
    
    def get_unit_label(self):
        """Get the unit label for display."""
        return " in" if self._current_units == self.IMPERIAL else " mm"
    
    def get_post_processor_arg(self):
        """Get the post-processor argument for current units."""
        return "--imperial" if self._current_units == self.IMPERIAL else "--metric"
    
    def get_default_stock_dimensions(self, profile=None):
        """
        Get default stock dimensions in mm, appropriate for current units.
        
        Args:
            profile: Optional machine profile for sizing
            
        Returns:
            dict with "length", "width", "height" in mm
        """
        if self._current_units == self.IMPERIAL:
            # Imperial defaults: 12" x 8" x 3/4" (common US lumber sizes)
            return {
                "length": 12.0 * MM_PER_INCH,
                "width": 8.0 * MM_PER_INCH,
                "height": 0.75 * MM_PER_INCH,  # 3/4" plywood
            }
        else:
            # Metric defaults: 300mm x 200mm x 19mm
            return {
                "length": 300.0,
                "width": 200.0,
                "height": 19.0,
            }
    
    def get_decimal_places(self):
        """Get appropriate decimal places for current units."""
        # Imperial: 3 decimals (0.001" = ~0.025mm precision)
        # Metric: 1 decimal (0.1mm precision)
        return 3 if self._current_units == self.IMPERIAL else 1


# Global instance
_units_manager = None


def get_units_manager():
    """Get or create the global units manager."""
    global _units_manager
    if _units_manager is None:
        _units_manager = UnitsManager()
        _units_manager.load_preference()
    return _units_manager


def mm_to_inches(mm):
    """Convert millimeters to inches."""
    return mm * INCH_PER_MM


def inches_to_mm(inches):
    """Convert inches to millimeters."""
    return inches * MM_PER_INCH
