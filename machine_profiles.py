"""
Machine Profile Management for FreeShapeoko

Handles machine profiles, presets, and persistent storage of user configurations.
Supports all Shapeoko models with verified specifications.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import json
import os
import FreeCAD as App


# Machine preset database with verified Carbide 3D specifications
MACHINE_PRESETS = {
    "shapeoko1": {
        "name": "Shapeoko 1",
        "manufacturer": "Carbide 3D",
        "work_area": {"x": 200, "y": 200, "z": 65, "units": "mm"},
        "description": "Original Shapeoko kit (approximate dimensions)",
        "verified": False,
        "notes": "Legacy model - dimensions approximate from early documentation",
        "spindle_control": "manual",
        "homing": False,
        "bitzero_support": False,
    },
    "shapeoko2": {
        "name": "Shapeoko 2",
        "manufacturer": "Carbide 3D",
        "work_area": {"x": 300, "y": 300, "z": 65, "units": "mm"},
        "description": "Shapeoko 2 (approximate dimensions)",
        "verified": False,
        "notes": "Legacy model - dimensions approximate from historical specs",
        "spindle_control": "manual",
        "homing": False,
        "bitzero_support": False,
    },
    "shapeoko3_standard": {
        "name": "Shapeoko 3 Standard",
        "manufacturer": "Carbide 3D",
        "work_area": {"x": 406, "y": 406, "z": 76, "units": "mm"},
        "description": "Shapeoko 3 Standard - 16\" × 16\" cutting area",
        "verified": True,
        "notes": "16\" × 16\" × 3\" usable area",
        "spindle_control": "manual",
        "homing": True,
        "bitzero_support": True,
    },
    "shapeoko3_xl": {
        "name": "Shapeoko 3 XL",
        "manufacturer": "Carbide 3D",
        "work_area": {"x": 812, "y": 406, "z": 76, "units": "mm"},
        "description": "Shapeoko 3 XL - 32\" × 16\" cutting area",
        "verified": True,
        "notes": "32\" × 16\" × 3\" usable area",
        "spindle_control": "manual",
        "homing": True,
        "bitzero_support": True,
    },
    "shapeoko3_xxl": {
        "name": "Shapeoko 3 XXL",
        "manufacturer": "Carbide 3D",
        "work_area": {"x": 838, "y": 838, "z": 76, "units": "mm"},
        "description": "Shapeoko 3 XXL - 33\" × 33\" cutting area",
        "verified": True,
        "notes": "33\" × 33\" × 3\" usable area",
        "spindle_control": "manual",
        "homing": True,
        "bitzero_support": True,
    },
    "shapeoko_pro_standard": {
        "name": "Shapeoko Pro Standard",
        "manufacturer": "Carbide 3D",
        "work_area": {"x": 406, "y": 406, "z": 114, "units": "mm"},
        "description": "Shapeoko Pro Standard - 16\" × 16\" cutting area",
        "verified": True,
        "notes": "16\" × 16\" × 4.5\" usable area, HDZ upgrade",
        "spindle_control": "manual",
        "homing": True,
        "bitzero_support": True,
    },
    "shapeoko_pro_xl": {
        "name": "Shapeoko Pro XL",
        "manufacturer": "Carbide 3D",
        "work_area": {"x": 812, "y": 406, "z": 114, "units": "mm"},
        "description": "Shapeoko Pro XL - 32\" × 16\" cutting area",
        "verified": True,
        "notes": "32\" × 16\" × 4.5\" usable area, HDZ upgrade",
        "spindle_control": "manual",
        "homing": True,
        "bitzero_support": True,
    },
    "shapeoko_pro_xxl": {
        "name": "Shapeoko Pro XXL",
        "manufacturer": "Carbide 3D",
        "work_area": {"x": 838, "y": 838, "z": 114, "units": "mm"},
        "description": "Shapeoko Pro XXL - 33\" × 33\" cutting area",
        "verified": True,
        "notes": "33\" × 33\" × 4.5\" usable area, HDZ upgrade",
        "spindle_control": "manual",
        "homing": True,
        "bitzero_support": True,
    },
    "shapeoko4_standard": {
        "name": "Shapeoko 4 Standard",
        "manufacturer": "Carbide 3D",
        "work_area": {"x": 432, "y": 432, "z": 101, "units": "mm"},
        "description": "Shapeoko 4 Standard - 17\" × 17\" cutting area",
        "verified": True,
        "notes": "17\" × 17\" × 4\" usable area",
        "spindle_control": "manual",
        "homing": True,
        "bitzero_support": True,
    },
    "shapeoko4_xl": {
        "name": "Shapeoko 4 XL",
        "manufacturer": "Carbide 3D",
        "work_area": {"x": 838, "y": 432, "z": 101, "units": "mm"},
        "description": "Shapeoko 4 XL - 33\" × 17\" cutting area",
        "verified": True,
        "notes": "33\" × 17\" × 4\" usable area",
        "spindle_control": "manual",
        "homing": True,
        "bitzero_support": True,
    },
    "shapeoko4_xxl": {
        "name": "Shapeoko 4 XXL",
        "manufacturer": "Carbide 3D",
        "work_area": {"x": 838, "y": 838, "z": 101, "units": "mm"},
        "description": "Shapeoko 4 XXL - 33\" × 33\" cutting area",
        "verified": True,
        "notes": "33\" × 33\" × 4\" usable area",
        "spindle_control": "manual",
        "homing": True,
        "bitzero_support": True,
    },
    "shapeoko5_pro_2x2": {
        "name": "Shapeoko 5 Pro (2×2)",
        "manufacturer": "Carbide 3D",
        "work_area": {"x": 635, "y": 635, "z": 130, "units": "mm"},
        "description": "Shapeoko 5 Pro with 25\" × 25\" cutting area",
        "verified": True,
        "notes": "25\" × 25\" × 5\" usable area, improved rigidity",
        "spindle_control": "manual",
        "homing": True,
        "bitzero_support": True,
    },
    "shapeoko5_pro_4x2": {
        "name": "Shapeoko 5 Pro (4×2)",
        "manufacturer": "Carbide 3D",
        "work_area": {"x": 1270, "y": 635, "z": 130, "units": "mm"},
        "description": "Shapeoko 5 Pro with 50\" × 25\" cutting area",
        "verified": True,
        "notes": "50\" × 25\" × 5\" usable area, extended X-axis",
        "spindle_control": "manual",
        "homing": True,
        "bitzero_support": True,
    },
    "shapeoko5_pro_4x4": {
        "name": "Shapeoko 5 Pro (4×4)",
        "manufacturer": "Carbide 3D",
        "work_area": {"x": 1270, "y": 1270, "z": 130, "units": "mm"},
        "description": "Shapeoko 5 Pro with 50\" × 50\" cutting area",
        "verified": True,
        "notes": "50\" × 50\" × 5\" usable area, maximum capacity",
        "spindle_control": "manual",
        "homing": True,
        "bitzero_support": True,
    },
}


class MachineProfile:
    """
    Represents a machine profile with work area and configuration.
    """

    def __init__(
        self,
        name,
        work_area_x,
        work_area_y,
        work_area_z,
        preset_id=None,
        post_processor_args="",
        notes="",
        bitsetter=False,
        bitrunner=False,
    ):
        self.name = name
        self.work_area_x = float(work_area_x)
        self.work_area_y = float(work_area_y)
        self.work_area_z = float(work_area_z)
        self.preset_id = preset_id
        self.post_processor_args = post_processor_args
        self.notes = notes
        self.bitsetter = bool(bitsetter)   # BitSetter tool length sensor installed
        self.bitrunner = bool(bitrunner)   # BitRunner router relay installed

        # Load preset data if available
        self.preset_data = None
        if preset_id and preset_id in MACHINE_PRESETS:
            self.preset_data = MACHINE_PRESETS[preset_id]

    def to_dict(self):
        """Serialize profile to dictionary."""
        return {
            "name": self.name,
            "work_area_x": self.work_area_x,
            "work_area_y": self.work_area_y,
            "work_area_z": self.work_area_z,
            "preset_id": self.preset_id,
            "post_processor_args": self.post_processor_args,
            "notes": self.notes,
            "bitsetter": self.bitsetter,
            "bitrunner": self.bitrunner,
        }

    @classmethod
    def from_dict(cls, data):
        """Deserialize profile from dictionary."""
        return cls(
            name=data["name"],
            work_area_x=data["work_area_x"],
            work_area_y=data["work_area_y"],
            work_area_z=data["work_area_z"],
            preset_id=data.get("preset_id"),
            post_processor_args=data.get("post_processor_args", ""),
            notes=data.get("notes", ""),
            bitsetter=data.get("bitsetter", False),
            bitrunner=data.get("bitrunner", False),
        )

    @classmethod
    def from_preset(cls, preset_id, name=None):
        """Create a profile from a preset."""
        if preset_id not in MACHINE_PRESETS:
            raise ValueError(f"Unknown preset: {preset_id}")

        preset = MACHINE_PRESETS[preset_id]
        work_area = preset["work_area"]

        return cls(
            name=name or preset["name"],
            work_area_x=work_area["x"],
            work_area_y=work_area["y"],
            work_area_z=work_area["z"],
            preset_id=preset_id,
            notes=preset.get("notes", ""),
        )

    def get_info(self):
        """Get human-readable profile information."""
        info = [
            f"Machine: {self.name}",
            f"Work Area: {self.work_area_x} × {self.work_area_y} × {self.work_area_z} mm",
        ]

        if self.preset_data:
            info.append(f"Model: {self.preset_data['name']}")
            info.append(
                f"Verified: {'Yes' if self.preset_data.get('verified') else 'No (approximate)'}"
            )
            if self.preset_data.get("notes"):
                info.append(f"Notes: {self.preset_data['notes']}")

        return "\n".join(info)

    def check_bounds(self, x, y, z):
        """
        Check if coordinates are within machine bounds.

        Returns: (in_bounds, warnings)
        """
        warnings = []

        if x > self.work_area_x:
            warnings.append(
                f"X dimension ({x:.1f}mm) exceeds machine capacity ({self.work_area_x:.1f}mm)"
            )
        if y > self.work_area_y:
            warnings.append(
                f"Y dimension ({y:.1f}mm) exceeds machine capacity ({self.work_area_y:.1f}mm)"
            )
        if z > self.work_area_z:
            warnings.append(
                f"Z dimension ({z:.1f}mm) exceeds machine capacity ({self.work_area_z:.1f}mm)"
            )

        return len(warnings) == 0, warnings


class MachineProfileManager:
    """
    Manages machine profiles with persistent storage.
    """

    def __init__(self):
        self.profiles = {}
        self.active_profile_name = None
        self._last_stock_dimensions = None
        self.config_path = self._get_config_path()
        self.load()

    def _get_config_path(self):
        """Get the configuration file path."""
        # Store in FreeCAD user config directory
        config_dir = App.getUserConfigDir()
        addon_dir = os.path.join(config_dir, "FreeShapeoko")
        os.makedirs(addon_dir, exist_ok=True)
        return os.path.join(addon_dir, "machine_profiles.json")

    def load(self):
        """Load profiles from persistent storage."""
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, "r") as f:
                    data = json.load(f)

                self.profiles = {
                    name: MachineProfile.from_dict(profile_data)
                    for name, profile_data in data.get("profiles", {}).items()
                }
                self.active_profile_name = data.get("active_profile")
                self._last_stock_dimensions = data.get("last_stock_dimensions")

                App.Console.PrintLog(
                    f"Loaded {len(self.profiles)} machine profile(s)\n"
                )
            except Exception as e:
                App.Console.PrintError(f"Error loading machine profiles: {e}\n")
                self.profiles = {}
                self._last_stock_dimensions = None

        # Ensure at least one profile exists
        if not self.profiles:
            self._create_default_profile()

    def save(self):
        """Save profiles to persistent storage."""
        try:
            data = {
                "profiles": {
                    name: profile.to_dict()
                    for name, profile in self.profiles.items()
                },
                "active_profile": self.active_profile_name,
                "last_stock_dimensions": getattr(self, "_last_stock_dimensions", None),
            }

            with open(self.config_path, "w") as f:
                json.dump(data, f, indent=2)

            App.Console.PrintLog(
                f"Saved {len(self.profiles)} machine profile(s)\n"
            )
        except Exception as e:
            App.Console.PrintError(f"Error saving machine profiles: {e}\n")

    def _create_default_profile(self):
        """Create a default profile if none exist."""
        default = MachineProfile.from_preset("shapeoko4_standard")
        self.profiles[default.name] = default
        self.active_profile_name = default.name
        self.save()

    def add_profile(self, profile, make_active=False):
        """Add or update a profile."""
        self.profiles[profile.name] = profile
        if make_active or not self.active_profile_name:
            self.active_profile_name = profile.name
        self.save()

    def remove_profile(self, name):
        """Remove a profile."""
        if name in self.profiles:
            del self.profiles[name]

            # If we deleted the active profile, switch to another
            if self.active_profile_name == name:
                if self.profiles:
                    self.active_profile_name = next(iter(self.profiles.keys()))
                else:
                    self._create_default_profile()

            self.save()

    def get_profile(self, name=None):
        """Get a profile by name, or the active profile."""
        if name is None:
            name = self.active_profile_name

        return self.profiles.get(name)

    def get_active_profile(self):
        """Get the currently active profile."""
        return self.get_profile(self.active_profile_name)

    def set_active_profile(self, name):
        """Set the active profile."""
        if name in self.profiles:
            self.active_profile_name = name
            self.save()
        else:
            raise ValueError(f"Profile not found: {name}")

    def list_profiles(self):
        """Get list of all profile names."""
        return list(self.profiles.keys())

    def list_presets(self):
        """Get list of all available presets."""
        return list(MACHINE_PRESETS.keys())

    def get_preset_info(self, preset_id):
        """Get information about a preset."""
        return MACHINE_PRESETS.get(preset_id)

    def save_last_stock_dimensions(self, dimensions):
        """
        Save the last used stock dimensions.
        
        Args:
            dimensions: dict with "length", "width", "height" in mm
        """
        self._last_stock_dimensions = dimensions
        self.save()

    def get_last_stock_dimensions(self):
        """
        Get the last used stock dimensions.
        
        Returns:
            dict with "length", "width", "height" in mm, or None
        """
        return getattr(self, "_last_stock_dimensions", None)


# Global profile manager instance
_profile_manager = None


def get_profile_manager():
    """Get or create the global profile manager."""
    global _profile_manager
    if _profile_manager is None:
        _profile_manager = MachineProfileManager()
    return _profile_manager
