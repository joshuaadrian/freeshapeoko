"""
Machine Settings Dialog

UI for configuring machine profiles, selecting presets, or entering custom dimensions.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import os
import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtGui, QtCore

# Use absolute imports (relative imports fail with FreeCAD's exec loading)
import sys
import freeshapeoko_path
sys.path.insert(0, freeshapeoko_path.mod_path())

from machine_profiles import (
    get_profile_manager,
    MachineProfile,
    MACHINE_PRESETS,
)


class MachineSettingsDialog(QtGui.QDialog):
    """
    Dialog for creating or editing machine profiles.
    """

    def __init__(self, parent=None, profile=None):
        super(MachineSettingsDialog, self).__init__(parent)
        self.setWindowTitle("Machine Settings")
        self.profile = profile
        self.setup_ui()
        
        if profile:
            self.load_profile(profile)

    def setup_ui(self):
        """Create the UI."""
        layout = QtGui.QVBoxLayout()
        
        # Profile name
        name_layout = QtGui.QHBoxLayout()
        name_layout.addWidget(QtGui.QLabel("Profile Name:"))
        self.name_edit = QtGui.QLineEdit()
        self.name_edit.setPlaceholderText("My Shapeoko")
        name_layout.addWidget(self.name_edit)
        layout.addLayout(name_layout)
        
        # Preset or custom
        self.preset_radio = QtGui.QRadioButton("Select from preset")
        self.custom_radio = QtGui.QRadioButton("Custom dimensions")
        self.preset_radio.setChecked(True)
        self.preset_radio.toggled.connect(self.on_mode_changed)
        
        layout.addWidget(self.preset_radio)
        layout.addWidget(self.custom_radio)
        
        # Preset selection
        self.preset_group = QtGui.QGroupBox("Machine Preset")
        preset_layout = QtGui.QVBoxLayout()
        
        self.preset_combo = QtGui.QComboBox()
        self.populate_presets()
        self.preset_combo.currentIndexChanged.connect(self.on_preset_changed)
        preset_layout.addWidget(self.preset_combo)
        
        # Preset info display
        self.preset_info = QtGui.QTextEdit()
        self.preset_info.setReadOnly(True)
        self.preset_info.setMaximumHeight(120)
        preset_layout.addWidget(self.preset_info)
        
        self.preset_group.setLayout(preset_layout)
        layout.addWidget(self.preset_group)
        
        # Custom dimensions
        self.custom_group = QtGui.QGroupBox("Custom Work Area")
        custom_layout = QtGui.QFormLayout()
        
        self.x_spin = QtGui.QDoubleSpinBox()
        self.x_spin.setRange(0, 10000)
        self.x_spin.setValue(432)
        self.x_spin.setSuffix(" mm")
        custom_layout.addRow("X (Width):", self.x_spin)
        
        self.y_spin = QtGui.QDoubleSpinBox()
        self.y_spin.setRange(0, 10000)
        self.y_spin.setValue(432)
        self.y_spin.setSuffix(" mm")
        custom_layout.addRow("Y (Depth):", self.y_spin)
        
        self.z_spin = QtGui.QDoubleSpinBox()
        self.z_spin.setRange(0, 1000)
        self.z_spin.setValue(101)
        self.z_spin.setSuffix(" mm")
        custom_layout.addRow("Z (Height):", self.z_spin)
        
        self.custom_group.setLayout(custom_layout)
        layout.addWidget(self.custom_group)
        
        # Override preset dimensions checkbox
        self.override_check = QtGui.QCheckBox(
            "Override preset dimensions (use custom values)"
        )
        self.override_check.setVisible(False)
        self.override_check.toggled.connect(self.on_override_changed)
        layout.addWidget(self.override_check)

        acc_group = QtGui.QGroupBox("Accessories")
        acc_layout = QtGui.QVBoxLayout()
        self.bitsetter_check = QtGui.QCheckBox("BitSetter installed (tool length sensor)")
        self.bitrunner_check = QtGui.QCheckBox("BitRunner installed (router switched by M3/M5)")
        acc_layout.addWidget(self.bitsetter_check)
        acc_layout.addWidget(self.bitrunner_check)
        acc_group.setLayout(acc_layout)
        layout.addWidget(acc_group)
        
        # Post-processor args
        post_group = QtGui.QGroupBox("Post-Processor Settings (Optional)")
        post_layout = QtGui.QVBoxLayout()
        
        self.post_args_edit = QtGui.QLineEdit()
        self.post_args_edit.setPlaceholderText("--precision=4 --metric --safe-z=10")
        post_layout.addWidget(QtGui.QLabel("Arguments:"))
        post_layout.addWidget(self.post_args_edit)
        
        help_label = QtGui.QLabel(
            "<small>See README for available options</small>"
        )
        help_label.setOpenExternalLinks(True)
        post_layout.addWidget(help_label)
        
        post_group.setLayout(post_layout)
        layout.addWidget(post_group)
        
        # Notes
        notes_layout = QtGui.QVBoxLayout()
        notes_layout.addWidget(QtGui.QLabel("Notes:"))
        self.notes_edit = QtGui.QTextEdit()
        self.notes_edit.setMaximumHeight(60)
        self.notes_edit.setPlaceholderText("Optional notes about this machine...")
        notes_layout.addWidget(self.notes_edit)
        layout.addLayout(notes_layout)
        
        # Buttons
        button_box = QtGui.QDialogButtonBox(
            QtGui.QDialogButtonBox.Ok | QtGui.QDialogButtonBox.Cancel
        )
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)
        
        self.setLayout(layout)
        self.resize(500, 650)
        
        # Initialize visibility
        self.on_mode_changed()
        self.on_preset_changed()

    def populate_presets(self):
        """Populate the preset combo box."""
        # Group presets by model series
        groups = {
            "Shapeoko 5 Pro": [],
            "Shapeoko 4": [],
            "Shapeoko Pro": [],
            "Shapeoko 3": [],
            "Legacy": [],
        }
        
        for preset_id, preset in MACHINE_PRESETS.items():
            name = preset["name"]
            if "5 Pro" in name:
                groups["Shapeoko 5 Pro"].append((preset_id, name))
            elif "Shapeoko 4" in name:
                groups["Shapeoko 4"].append((preset_id, name))
            elif "Pro" in name and "5" not in name:
                groups["Shapeoko Pro"].append((preset_id, name))
            elif "Shapeoko 3" in name:
                groups["Shapeoko 3"].append((preset_id, name))
            else:
                groups["Legacy"].append((preset_id, name))
        
        # Add grouped items
        for group_name, items in groups.items():
            if items:
                self.preset_combo.addItem(f"── {group_name} ──", None)
                for preset_id, name in sorted(items, key=lambda x: x[1]):
                    self.preset_combo.addItem(f"  {name}", preset_id)

    def on_mode_changed(self):
        """Handle preset/custom mode change."""
        is_preset = self.preset_radio.isChecked()
        self.preset_group.setVisible(is_preset)
        self.custom_group.setVisible(not is_preset)
        self.override_check.setVisible(is_preset)

    def on_preset_changed(self):
        """Handle preset selection change."""
        preset_id = self.preset_combo.currentData()
        if preset_id and preset_id in MACHINE_PRESETS:
            preset = MACHINE_PRESETS[preset_id]
            work_area = preset["work_area"]
            
            # Update dimension spinners
            self.x_spin.setValue(work_area["x"])
            self.y_spin.setValue(work_area["y"])
            self.z_spin.setValue(work_area["z"])
            
            # Update info display
            # Note: Extract HTML to avoid backslashes in f-string (Python 3.10/3.11 compat)
            verified_html = '<span style="color:green">Yes</span>' if preset.get('verified') else '<span style="color:orange">No (approximate)</span>'
            
            info_lines = [
                f"<b>{preset['name']}</b>",
                f"<br>Manufacturer: {preset['manufacturer']}",
                f"<br>Work Area: {work_area['x']} × {work_area['y']} × {work_area['z']} mm",
                f"<br>Verified: {verified_html}",
            ]
            
            if preset.get("notes"):
                info_lines.append(f"<br><i>{preset['notes']}</i>")
            
            if preset.get("homing"):
                info_lines.append("<br>• Homing supported")
            if preset.get("bitzero_support"):
                info_lines.append("<br>• BitZero compatible")
            
            self.preset_info.setHtml("".join(info_lines))
            
            # Update profile name if empty
            if not self.name_edit.text():
                self.name_edit.setText(preset["name"])

    def on_override_changed(self):
        """Handle override checkbox change."""
        self.custom_group.setEnabled(self.override_check.isChecked())

    def load_profile(self, profile):
        """Load an existing profile into the dialog."""
        self.name_edit.setText(profile.name)
        
        if profile.preset_id:
            # Find and select the preset
            for i in range(self.preset_combo.count()):
                if self.preset_combo.itemData(i) == profile.preset_id:
                    self.preset_combo.setCurrentIndex(i)
                    break
            
            # Check if dimensions were overridden
            preset = MACHINE_PRESETS[profile.preset_id]
            work_area = preset["work_area"]
            
            if (abs(profile.work_area_x - work_area["x"]) > 0.01 or
                abs(profile.work_area_y - work_area["y"]) > 0.01 or
                abs(profile.work_area_z - work_area["z"]) > 0.01):
                self.override_check.setChecked(True)
                self.x_spin.setValue(profile.work_area_x)
                self.y_spin.setValue(profile.work_area_y)
                self.z_spin.setValue(profile.work_area_z)
        else:
            # Custom profile
            self.custom_radio.setChecked(True)
            self.x_spin.setValue(profile.work_area_x)
            self.y_spin.setValue(profile.work_area_y)
            self.z_spin.setValue(profile.work_area_z)
        
        self.post_args_edit.setText(profile.post_processor_args)
        self.notes_edit.setPlainText(profile.notes)
        self.bitsetter_check.setChecked(bool(getattr(profile, "bitsetter", False)))
        self.bitrunner_check.setChecked(bool(getattr(profile, "bitrunner", False)))

    def get_profile(self):
        """Create a MachineProfile from the current settings."""
        name = self.name_edit.text().strip()
        if not name:
            raise ValueError("Profile name is required")
        
        # Determine if using preset or custom
        if self.preset_radio.isChecked():
            preset_id = self.preset_combo.currentData()
            if not preset_id:
                raise ValueError("Please select a valid preset")
            
            # Check if dimensions were overridden
            if self.override_check.isChecked():
                x = self.x_spin.value()
                y = self.y_spin.value()
                z = self.z_spin.value()
            else:
                preset = MACHINE_PRESETS[preset_id]
                work_area = preset["work_area"]
                x = work_area["x"]
                y = work_area["y"]
                z = work_area["z"]
            
            profile = MachineProfile(
                name=name,
                work_area_x=x,
                work_area_y=y,
                work_area_z=z,
                preset_id=preset_id,
                post_processor_args=self.post_args_edit.text().strip(),
                notes=self.notes_edit.toPlainText().strip(),
                bitsetter=self.bitsetter_check.isChecked(),
                bitrunner=self.bitrunner_check.isChecked(),
            )
        else:
            # Custom dimensions
            profile = MachineProfile(
                name=name,
                work_area_x=self.x_spin.value(),
                work_area_y=self.y_spin.value(),
                work_area_z=self.z_spin.value(),
                preset_id=None,
                post_processor_args=self.post_args_edit.text().strip(),
                notes=self.notes_edit.toPlainText().strip(),
                bitsetter=self.bitsetter_check.isChecked(),
                bitrunner=self.bitrunner_check.isChecked(),
            )
        
        return profile


class MachineProfilesManagerDialog(QtGui.QDialog):
    """
    Dialog for managing all machine profiles.
    """

    def __init__(self, parent=None):
        super(MachineProfilesManagerDialog, self).__init__(parent)
        self.setWindowTitle("Manage Machine Profiles")
        self.profile_manager = get_profile_manager()
        self.setup_ui()
        self.refresh_list()

    def setup_ui(self):
        """Create the UI."""
        layout = QtGui.QVBoxLayout()
        
        # Header
        header = QtGui.QLabel("<h3>Machine Profiles</h3>")
        layout.addWidget(header)
        
        # Profile list
        list_layout = QtGui.QHBoxLayout()
        
        self.profile_list = QtGui.QListWidget()
        self.profile_list.itemSelectionChanged.connect(self.on_selection_changed)
        self.profile_list.itemDoubleClicked.connect(self.edit_profile)
        list_layout.addWidget(self.profile_list)
        
        # Buttons
        button_layout = QtGui.QVBoxLayout()
        
        self.new_btn = QtGui.QPushButton("New...")
        self.new_btn.clicked.connect(self.new_profile)
        button_layout.addWidget(self.new_btn)
        
        self.edit_btn = QtGui.QPushButton("Edit...")
        self.edit_btn.clicked.connect(self.edit_profile)
        button_layout.addWidget(self.edit_btn)
        
        self.duplicate_btn = QtGui.QPushButton("Duplicate")
        self.duplicate_btn.clicked.connect(self.duplicate_profile)
        button_layout.addWidget(self.duplicate_btn)
        
        self.delete_btn = QtGui.QPushButton("Delete")
        self.delete_btn.clicked.connect(self.delete_profile)
        button_layout.addWidget(self.delete_btn)
        
        button_layout.addSpacing(20)
        
        self.set_active_btn = QtGui.QPushButton("Set as Active")
        self.set_active_btn.clicked.connect(self.set_active)
        button_layout.addWidget(self.set_active_btn)
        
        button_layout.addStretch()
        
        list_layout.addLayout(button_layout)
        layout.addLayout(list_layout)
        
        # Info panel
        self.info_panel = QtGui.QTextEdit()
        self.info_panel.setReadOnly(True)
        self.info_panel.setMaximumHeight(100)
        layout.addWidget(self.info_panel)
        
        # Close button
        close_btn = QtGui.QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        layout.addWidget(close_btn)
        
        self.setLayout(layout)
        self.resize(600, 450)
        
        self.update_buttons()

    def refresh_list(self):
        """Refresh the profile list."""
        self.profile_list.clear()
        
        active_name = self.profile_manager.active_profile_name
        
        for name in self.profile_manager.list_profiles():
            item = QtGui.QListWidgetItem(name)
            if name == active_name:
                item.setText(f"★ {name}")
                font = item.font()
                font.setBold(True)
                item.setFont(font)
            self.profile_list.addItem(item)
        
        self.update_buttons()

    def on_selection_changed(self):
        """Handle list selection change."""
        self.update_buttons()
        
        # Update info panel
        item = self.profile_list.currentItem()
        if item:
            name = item.text().replace("★ ", "")
            profile = self.profile_manager.get_profile(name)
            if profile:
                self.info_panel.setText(profile.get_info())

    def update_buttons(self):
        """Update button enabled states."""
        has_selection = self.profile_list.currentItem() is not None
        self.edit_btn.setEnabled(has_selection)
        self.duplicate_btn.setEnabled(has_selection)
        self.delete_btn.setEnabled(has_selection and self.profile_list.count() > 1)
        self.set_active_btn.setEnabled(has_selection)

    def new_profile(self):
        """Create a new profile."""
        dialog = MachineSettingsDialog(self)
        if dialog.exec_():
            try:
                profile = dialog.get_profile()
                self.profile_manager.add_profile(profile)
                self.refresh_list()
            except Exception as e:
                QtGui.QMessageBox.critical(
                    self, "Error", f"Could not create profile:\n{str(e)}"
                )

    def edit_profile(self):
        """Edit the selected profile."""
        item = self.profile_list.currentItem()
        if not item:
            return
        
        name = item.text().replace("★ ", "")
        profile = self.profile_manager.get_profile(name)
        if not profile:
            return
        
        old_name = profile.name
        dialog = MachineSettingsDialog(self, profile)
        if dialog.exec_():
            try:
                new_profile = dialog.get_profile()
                
                # Remove old if name changed
                if new_profile.name != old_name:
                    self.profile_manager.remove_profile(old_name)
                
                self.profile_manager.add_profile(new_profile)
                self.refresh_list()
            except Exception as e:
                QtGui.QMessageBox.critical(
                    self, "Error", f"Could not update profile:\n{str(e)}"
                )

    def duplicate_profile(self):
        """Duplicate the selected profile."""
        item = self.profile_list.currentItem()
        if not item:
            return
        
        name = item.text().replace("★ ", "")
        profile = self.profile_manager.get_profile(name)
        if not profile:
            return
        
        # Create a copy with "(Copy)" suffix
        new_profile = MachineProfile(
            name=f"{profile.name} (Copy)",
            work_area_x=profile.work_area_x,
            work_area_y=profile.work_area_y,
            work_area_z=profile.work_area_z,
            preset_id=profile.preset_id,
            post_processor_args=profile.post_processor_args,
            notes=profile.notes,
            bitsetter=getattr(profile, "bitsetter", False),
            bitrunner=getattr(profile, "bitrunner", False),
        )
        
        self.profile_manager.add_profile(new_profile)
        self.refresh_list()

    def delete_profile(self):
        """Delete the selected profile."""
        item = self.profile_list.currentItem()
        if not item:
            return
        
        name = item.text().replace("★ ", "")
        
        reply = QtGui.QMessageBox.question(
            self,
            "Confirm Delete",
            f"Are you sure you want to delete the profile '{name}'?",
            QtGui.QMessageBox.Yes | QtGui.QMessageBox.No,
        )
        
        if reply == QtGui.QMessageBox.Yes:
            self.profile_manager.remove_profile(name)
            self.refresh_list()

    def set_active(self):
        """Set the selected profile as active."""
        item = self.profile_list.currentItem()
        if not item:
            return
        
        name = item.text().replace("★ ", "")
        self.profile_manager.set_active_profile(name)
        self.refresh_list()


# Command to open machine profiles manager
class ManageMachineProfilesCommand:
    """Command to open the machine profiles manager."""

    def GetResources(self):
        import freeshapeoko_path
        icon_path = freeshapeoko_path.resource_path("Resources", "icons", "ManageProfiles.svg")
        # Fallback to main icon if specific icon doesn't exist
        if not os.path.exists(icon_path):
            icon_path = freeshapeoko_path.resource_path("Resources", "icons", "FreeShapeoko.svg")
        return {
            "Pixmap": icon_path,
            "MenuText": "Manage Machine Profiles",
            "ToolTip": "Create, edit, and manage Shapeoko machine profiles",
        }

    def Activated(self):
        dialog = MachineProfilesManagerDialog()
        dialog.exec_()

    def IsActive(self):
        return True


# Register command
Gui.addCommand("FreeShapeoko_ManageProfiles", ManageMachineProfilesCommand())
