"""
New Shapeoko Job command

Creates a new Path Job configured for Shapeoko machines with the FreeShapeoko post-processor.
"""

# SPDX-License-Identifier: LGPL-2.1-or-later

import os
import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtGui, QtCore

# Import machine profile system (use absolute imports for FreeCAD compatibility)
import sys
import freeshapeoko_path
sys.path.insert(0, freeshapeoko_path.mod_path())

from machine_profiles import get_profile_manager, MachineProfile, MACHINE_PRESETS
from commands.machine_settings import MachineSettingsDialog


class NewShapeokoJobCommand:
    """
    Command to create a new Shapeoko CNC job with preset configurations.
    """

    def GetResources(self):
        """
        Return command resources (icon, menu text, tooltip, etc.)
        """
        import freeshapeoko_path
        icon_path = freeshapeoko_path.resource_path("Resources", "icons", "NewJob.svg")
        # Fallback to main icon if specific icon doesn't exist
        if not os.path.exists(icon_path):
            icon_path = freeshapeoko_path.resource_path("Resources", "icons", "FreeShapeoko.svg")
        return {
            "Pixmap": icon_path,
            "MenuText": "New Shapeoko Job",
            "ToolTip": "Create a new Path Job configured for Shapeoko CNC machines",
        }

    def Activated(self):
        """
        Called when the command is executed.
        """
        # Show machine selection dialog
        dialog = MachineSelectionDialog()
        if dialog.exec_():
            profile = dialog.get_selected_profile()
            if profile:
                self.create_job(profile)
            else:
                # User chose to create a new profile
                new_profile_dialog = MachineSettingsDialog()
                if new_profile_dialog.exec_():
                    try:
                        profile = new_profile_dialog.get_profile()
                        profile_manager = get_profile_manager()
                        profile_manager.add_profile(profile, make_active=True)
                        self.create_job(profile)
                    except Exception as e:
                        QtGui.QMessageBox.critical(
                            None,
                            "Error",
                            f"Could not create profile:\n{str(e)}",
                        )

    def IsActive(self):
        """
        Return True if the command should be active/enabled.
        """
        return App.ActiveDocument is not None

    def create_job(self, profile):
        """
        Create a Path Job with the selected machine profile.
        
        Args:
            profile: MachineProfile instance
        """
        try:
            import Part
            import Path
            
            # Import PathJob - FreeCAD 1.x vs 0.21 compatibility
            try:
                # FreeCAD 1.x (restructured CAM module)
                from Path.Main import Job as PathJob
                # PathJobGui not needed for job creation
            except (ImportError, AttributeError):
                # FreeCAD 0.21 (old structure)
                import PathScripts.PathJob as PathJob

            doc = App.ActiveDocument
            
            # If document has no objects, create a placeholder
            # FreeCAD 1.1 requires at least one base object for job creation
            base_objects = [obj for obj in doc.Objects if hasattr(obj, "Shape")]
            
            if not base_objects:
                # Create a placeholder box
                placeholder = doc.addObject("Part::Box", "StockPlaceholder")
                placeholder.Length = profile.work_area_x
                placeholder.Width = profile.work_area_y
                placeholder.Height = profile.work_area_z
                placeholder.Placement.Base = App.Vector(0, 0, 0)
                
                # Hide the placeholder
                if hasattr(placeholder, "ViewObject") and placeholder.ViewObject:
                    placeholder.ViewObject.Visibility = False
                
                placeholder.Label = "Stock Placeholder (hidden)"
                doc.recompute()
                base_objects = [placeholder]

            # Create the job object with base objects
            # Job.Create automatically creates a default stock with 1mm extents
            job = PathJob.Create("Job", base_objects)

            # Remove the default stock and create explicit stock with correct dimensions
            # Profile dimensions are already in mm (internal FreeCAD units)
            try:
                # Try FreeCAD 1.x method: CreateBox for explicit dimensions
                from Path.Main import Stock as PathStock
                
                # Remove default stock created by Job.Create
                if job.Stock:
                    doc.removeObject(job.Stock.Name)
                
                # Create new box stock with exact dimensions from profile
                extent = App.Vector(profile.work_area_x, profile.work_area_y, profile.work_area_z)
                placement = App.Placement(App.Vector(0, 0, 0), App.Rotation())
                job.Stock = PathStock.CreateBox(job, extent, placement)
                
            except (ImportError, AttributeError):
                # Fall back to FreeCAD 0.21 method
                if job.Stock:
                    doc.removeObject(job.Stock.Name)
                
                job.Stock = Path.Stock.Create(job)
                job.Stock.Length = profile.work_area_x
                job.Stock.Width = profile.work_area_y
                job.Stock.Height = profile.work_area_z

            # Set the FreeShapeoko GRBL post-processor
            import freeshapeoko_path
            
            # Check if post-processor is available in FreeCAD's enumeration
            available_posts = []
            try:
                # Try to get available post-processors
                if hasattr(job, "getEnumerationsOfProperty"):
                    available_posts = job.getEnumerationsOfProperty("PostProcessor")
                else:
                    # Fallback: try Path.Preferences
                    try:
                        from Path.Preferences import allAvailablePostProcessors
                        available_posts = allAvailablePostProcessors()
                    except (ImportError, AttributeError):
                        pass
            except Exception:
                pass
            
            # Set post-processor if available
            post_processor_name = "freeshapeoko_grbl"
            if post_processor_name in available_posts:
                job.PostProcessor = post_processor_name
                App.Console.PrintLog(f"Set post-processor: {post_processor_name}\n")
            else:
                # Post-processor not found, log warning but continue
                App.Console.PrintWarning(
                    f"FreeShapeoko post-processor '{post_processor_name}' not found in enumeration.\n"
                    f"Available: {', '.join(available_posts[:5])}{'...' if len(available_posts) > 5 else ''}\n"
                    "Job created without custom post-processor. You can set it manually.\n"
                )
            
            # Set post-processor arguments and output file regardless
            args = profile.post_processor_args or "--precision=4 --safe-z=10"
            job.PostProcessorArgs = args
            
            job.PostProcessorOutputFile = os.path.join(
                os.path.expanduser("~"), "shapeoko_job.nc"
            )

            # Store profile info in job description
            job.Label = f"Job ({profile.name})"
            
            doc.recompute()

            App.Console.PrintMessage(
                f"Created new Shapeoko job for {profile.name}\n"
            )
            App.Console.PrintMessage(
                f"Work area: {profile.work_area_x} × {profile.work_area_y} × {profile.work_area_z} mm\n"
            )
            App.Console.PrintMessage(
                f"Post-processor: FreeShapeoko GRBL\n"
            )
            
            # Check bounds and warn if needed
            self.check_stock_bounds(job, profile)

        except Exception as e:
            App.Console.PrintError(f"Error creating Shapeoko job: {str(e)}\n")
            QtGui.QMessageBox.critical(
                None,
                "Error",
                f"Could not create Shapeoko job:\n{str(e)}",
            )
    
    def check_stock_bounds(self, job, profile):
        """
        Check if stock dimensions exceed machine capacity and warn user.
        """
        try:
            stock = job.Stock
            in_bounds, warnings = profile.check_bounds(
                stock.Length, stock.Width, stock.Height
            )
            
            if not in_bounds:
                warning_msg = (
                    f"<h3>⚠️ Stock Exceeds Machine Capacity</h3>"
                    f"<p>Your stock dimensions exceed the {profile.name} work area:</p>"
                    f"<ul>"
                )
                for warning in warnings:
                    warning_msg += f"<li>{warning}</li>"
                warning_msg += (
                    f"</ul>"
                    f"<p><b>Please adjust your stock size or verify your machine configuration.</b></p>"
                )
                
                QtGui.QMessageBox.warning(
                    None,
                    "Stock Size Warning",
                    warning_msg,
                )
        except Exception as e:
            App.Console.PrintError(f"Error checking bounds: {str(e)}\n")


class MachineSelectionDialog(QtGui.QDialog):
    """
    Dialog for selecting a machine profile or creating a new one.
    """

    def __init__(self, parent=None):
        super(MachineSelectionDialog, self).__init__(parent)
        self.setWindowTitle("Select Machine Profile")
        self.profile_manager = get_profile_manager()
        self.setup_ui()

    def setup_ui(self):
        """
        Set up the dialog UI.
        """
        layout = QtGui.QVBoxLayout()

        # Header
        header = QtGui.QLabel("<h3>Select Machine Profile</h3>")
        layout.addWidget(header)

        # Profile selection
        profile_layout = QtGui.QHBoxLayout()
        profile_layout.addWidget(QtGui.QLabel("Profile:"))
        
        self.profile_combo = QtGui.QComboBox()
        self.populate_profiles()
        self.profile_combo.currentIndexChanged.connect(self.on_profile_changed)
        profile_layout.addWidget(self.profile_combo)
        
        self.manage_btn = QtGui.QPushButton("Manage...")
        self.manage_btn.clicked.connect(self.manage_profiles)
        profile_layout.addWidget(self.manage_btn)
        
        layout.addLayout(profile_layout)

        # Profile info display
        self.info_text = QtGui.QTextEdit()
        self.info_text.setReadOnly(True)
        self.info_text.setMaximumHeight(120)
        layout.addWidget(self.info_text)

        # New profile button
        self.new_profile_btn = QtGui.QPushButton("Create New Profile...")
        self.new_profile_btn.clicked.connect(self.create_new_profile)
        layout.addWidget(self.new_profile_btn)

        # Info label
        info_label = QtGui.QLabel(
            "\nThis will create a new Path Job with:\n"
            "• The correct work area for your machine\n"
            "• FreeShapeoko GRBL post-processor configured\n"
            "• Bounds checking enabled"
        )
        info_label.setWordWrap(True)
        layout.addWidget(info_label)

        # Buttons
        button_box = QtGui.QDialogButtonBox(
            QtGui.QDialogButtonBox.Ok | QtGui.QDialogButtonBox.Cancel
        )
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)

        self.setLayout(layout)
        self.resize(500, 400)
        
        # Show initial profile info
        self.on_profile_changed()

    def populate_profiles(self):
        """Populate the profile combo box."""
        self.profile_combo.clear()
        
        active_name = self.profile_manager.active_profile_name
        
        for name in self.profile_manager.list_profiles():
            if name == active_name:
                self.profile_combo.addItem(f"★ {name}", name)
            else:
                self.profile_combo.addItem(name, name)
        
        # Select the active profile
        for i in range(self.profile_combo.count()):
            if self.profile_combo.itemData(i) == active_name:
                self.profile_combo.setCurrentIndex(i)
                break

    def on_profile_changed(self):
        """Handle profile selection change."""
        profile_name = self.profile_combo.currentData()
        if profile_name:
            profile = self.profile_manager.get_profile(profile_name)
            if profile:
                self.info_text.setText(profile.get_info())

    def manage_profiles(self):
        """Open the profile manager."""
        from .machine_settings import MachineProfilesManagerDialog
        dialog = MachineProfilesManagerDialog(self)
        dialog.exec_()
        # Refresh the list
        self.populate_profiles()

    def create_new_profile(self):
        """Signal that user wants to create a new profile."""
        self.done(2)  # Custom return code

    def get_selected_profile(self):
        """
        Return the selected profile, or None if creating new.
        """
        if self.result() == 2:
            return None  # Signal to create new profile
        
        profile_name = self.profile_combo.currentData()
        if profile_name:
            return self.profile_manager.get_profile(profile_name)
        return None


# Register the command
Gui.addCommand("FreeShapeoko_NewJob", NewShapeokoJobCommand())
