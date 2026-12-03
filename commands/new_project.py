"""
New Project command

Creates a new Shapeoko project with common starting points:
- 2D Carving (sketch or import SVG/DXF)
- 3D Carving (import STL/STEP/model)
- V-Carve/Sign Project (text/vector engraving)

Each creates a document with stock from the active machine profile.
You can also add a Shapeoko job to the currently open document, using the
selected objects (or every usable shape if nothing is selected).
"""

# SPDX-License-Identifier: LGPL-2.1-or-later

import os
import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtGui

# Use absolute imports for FreeCAD compatibility
import sys
import freeshapeoko_path
sys.path.insert(0, freeshapeoko_path.mod_path())

from machine_profiles import get_profile_manager
from units_manager import get_units_manager
import feeds_speeds
import job_setup


class NewProjectCommand:
    """
    Command to create a new Shapeoko project with preset templates.
    """

    def GetResources(self):
        """Return command resources."""
        import freeshapeoko_path
        icon_path = freeshapeoko_path.resource_path("Resources", "icons", "NewProject.svg")
        # Fallback to main icon if specific icon doesn't exist
        if not os.path.exists(icon_path):
            icon_path = freeshapeoko_path.resource_path("Resources", "icons", "FreeShapeoko.svg")
        return {
            "Pixmap": icon_path,
            "MenuText": "New Shapeoko Project",
            "ToolTip": "Create a new Shapeoko project, or add a job to the current document",
        }

    def Activated(self):
        """Called when the command is executed."""
        dialog = NewProjectDialog()
        if dialog.exec_():
            project_type = dialog.get_project_type()
            stock_dims = dialog.get_stock_dimensions()
            if project_type and stock_dims:
                material_id, router_id = dialog.get_material_router()
                self.create_project(
                    project_type, stock_dims, material_id, router_id,
                    add_to_current=dialog.get_add_to_current(),
                    profile=dialog.get_selected_profile(),
                )

    def IsActive(self):
        """Return True if the command should be active."""
        return True  # Always active, creates new document if needed

    def create_project(self, project_type, stock_dims, material_id=None, router_id=None,
                       add_to_current=False, profile=None):
        """
        Create a Shapeoko project with the specified type and stock dimensions.

        Args:
            project_type: "2d_carving", "3d_carving", or "vcarve"
            stock_dims: dict with "length", "width", "height" in mm
            add_to_current: if True, add a job to the open document (selected
                objects become the models) instead of creating a new document
            profile: machine profile to make active and use for the job
        """
        try:
            if profile is not None:
                get_profile_manager().set_active_profile(profile.name)

            if add_to_current and App.ActiveDocument:
                doc = App.ActiveDocument
                models = job_setup.job_models_from_document(doc)
                self._create_job_with_stock(
                    doc, stock_dims, material_id, router_id, models=models, profile=profile,
                )
                doc.recompute()
                try:
                    Gui.SendMsgToActiveView("ViewFit")
                except Exception:
                    pass
                App.Console.PrintMessage(
                    "Added a Shapeoko job to '%s'\n" % doc.Name
                )
                return

            doc_name = self._get_project_doc_name(project_type)
            doc = App.newDocument(doc_name)

            self._create_job_with_stock(
                doc, stock_dims, material_id, router_id, profile=profile,
            )

            if project_type == "2d_carving":
                self._open_2d_workflow(doc)
            elif project_type == "3d_carving":
                self._open_3d_workflow(doc)
            elif project_type == "vcarve":
                self._open_vcarve_workflow(doc)

            doc.recompute()
            try:
                Gui.SendMsgToActiveView("ViewFit")
            except Exception:
                pass

            App.Console.PrintMessage(
                "Created new %s project\n" % project_type.replace("_", " ")
            )

        except Exception as e:
            job_setup.log_exception("Error creating project", e)
            QtGui.QMessageBox.critical(
                None,
                "Error",
                "Could not create project:\n%s" % e,
            )

    def _get_project_doc_name(self, project_type):
        """Generate document name based on project type."""
        names = {
            "2d_carving": "Shapeoko_2D_Project",
            "3d_carving": "Shapeoko_3D_Project",
            "vcarve": "Shapeoko_VCarve_Project",
        }
        return names.get(project_type, "Shapeoko_Project")

    def _create_job_with_stock(self, doc, stock_dims, material_id=None, router_id=None,
                               models=None, profile=None):
        """Create a Path Job with validated stock. See job_setup.create_shapeoko_job."""
        try:
            return job_setup.create_shapeoko_job(
                doc, stock_dims, models=models, profile=profile,
                material_id=material_id, router_id=router_id,
            )
        except Exception as e:
            job_setup.log_exception("Error creating Shapeoko job", e)
            raise

    def _open_2d_workflow(self, doc):
        """Open the 2D carving workflow (sketch or import)."""
        # Ask whether to sketch or import 2D artwork
        box = QtGui.QMessageBox()
        box.setWindowTitle("2D Carving Setup")
        box.setText("How would you like to create your 2D design?")
        sketch_btn = box.addButton("Create Sketch", QtGui.QMessageBox.AcceptRole)
        import_btn = box.addButton("Import SVG/DXF", QtGui.QMessageBox.ActionRole)
        box.addButton("Later", QtGui.QMessageBox.RejectRole)
        box.setDefaultButton(sketch_btn)
        box.exec_()
        clicked = box.clickedButton()

        try:
            if clicked == sketch_btn:
                Gui.runCommand("Sketcher_NewSketch")
            elif clicked == import_btn:
                Gui.runCommand("FreeShapeoko_ImportArtwork")
        except Exception:
            App.Console.PrintMessage("Create a sketch or import artwork to begin your 2D design\n")

    def _open_3d_workflow(self, doc):
        """Open the 3D carving workflow (import model)."""
        QtGui.QMessageBox.information(
            None,
            "3D Carving Setup",
            "<h3>Import Your 3D Model</h3>"
            "<p>To begin 3D carving:</p>"
            "<ol>"
            "<li>Use <b>File → Import</b> to load your 3D model (STL, STEP, etc.)</li>"
            "<li>Then create toolpath operations in the Path workbench</li>"
            "</ol>"
        )

    def _open_vcarve_workflow(self, doc):
        """Open the V-carve workflow (text/vector)."""
        QtGui.QMessageBox.information(
            None,
            "V-Carve Setup",
            "<h3>V-Carve Project</h3>"
            "<p>To create V-carved text or designs:</p>"
            "<ol>"
            "<li>Create a sketch with text (Draft → ShapeString) or import vectors</li>"
            "<li>Use Path → Engrave or Deburr operations with a V-bit</li>"
            "</ol>"
            "<p><i>A simplified V-carve wizard is planned for v0.3.0</i></p>"
        )


class NewProjectDialog(QtGui.QDialog):
    """
    Dialog for selecting project type and configuring stock.
    """

    def __init__(self, parent=None):
        super(NewProjectDialog, self).__init__(parent)
        self.setWindowTitle("New Shapeoko Project")
        self.profile_manager = get_profile_manager()
        self.units_manager = get_units_manager()
        self.selected_type = None
        self._updating_units = False  # Flag to prevent recursion during unit conversion
        self.setup_ui()

    def setup_ui(self):
        """Set up the dialog UI."""
        layout = QtGui.QVBoxLayout()
        layout.setSpacing(15)

        # Header
        header = QtGui.QLabel("<h2>New Shapeoko Project</h2>")
        header.setStyleSheet("QLabel { color: #2c5aa0; font-weight: bold; }")
        layout.addWidget(header)

        intro = QtGui.QLabel(
            "Choose a project type to get started with the right workflow. "
            "You can also add a job to the document you already have open."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        dest_group = QtGui.QGroupBox("Document")
        dest_layout = QtGui.QVBoxLayout()
        self.radio_new_doc = QtGui.QRadioButton("New document")
        self.radio_current = QtGui.QRadioButton(
            "Add a job to the current document (uses the selected objects)"
        )
        has_doc = App.ActiveDocument is not None
        self.radio_current.setEnabled(has_doc)
        self.radio_new_doc.setChecked(True)
        if has_doc:
            nsel = 0
            try:
                nsel = len(job_setup.selected_objects())
            except Exception:
                nsel = 0
            if nsel:
                hint = "Selection: %d object%s will be used as the job models." % (
                    nsel, "" if nsel == 1 else "s")
            else:
                hint = ("Nothing is selected: usable shapes already in the document "
                        "will be used, or a stock placeholder if the document is empty.")
            dest_hint = QtGui.QLabel(hint)
            dest_hint.setWordWrap(True)
            dest_hint.setStyleSheet("QLabel { color: #666; font-size: 11px; }")
        else:
            dest_hint = QtGui.QLabel("No document is open, so a new one will be created.")
            dest_hint.setStyleSheet("QLabel { color: #666; font-size: 11px; }")
        dest_layout.addWidget(self.radio_new_doc)
        dest_layout.addWidget(self.radio_current)
        dest_layout.addWidget(dest_hint)
        dest_group.setLayout(dest_layout)
        layout.addWidget(dest_group)

        # Project type selection
        type_group = QtGui.QGroupBox("Project Type")
        type_layout = QtGui.QVBoxLayout()

        # 2D Carving option
        self.radio_2d = QtGui.QRadioButton("2D Carving Project")
        self.radio_2d.setChecked(True)
        type_layout.addWidget(self.radio_2d)
        desc_2d = QtGui.QLabel("    Create or import 2D artwork (sketch, SVG, DXF) for profile cuts and pockets")
        desc_2d.setStyleSheet("QLabel { color: #666; font-size: 11px; }")
        desc_2d.setWordWrap(True)
        type_layout.addWidget(desc_2d)

        type_layout.addSpacing(8)

        # 3D Carving option
        self.radio_3d = QtGui.QRadioButton("3D Carving Project")
        type_layout.addWidget(self.radio_3d)
        desc_3d = QtGui.QLabel("    Import 3D models (STL, STEP) for surfacing and 3D toolpaths")
        desc_3d.setStyleSheet("QLabel { color: #666; font-size: 11px; }")
        desc_3d.setWordWrap(True)
        type_layout.addWidget(desc_3d)

        type_layout.addSpacing(8)

        # V-Carve option
        self.radio_vcarve = QtGui.QRadioButton("V-Carve / Sign Project")
        type_layout.addWidget(self.radio_vcarve)
        desc_vcarve = QtGui.QLabel("    Text engraving and decorative V-bit carving")
        desc_vcarve.setStyleSheet("QLabel { color: #666; font-size: 11px; }")
        desc_vcarve.setWordWrap(True)
        type_layout.addWidget(desc_vcarve)

        type_group.setLayout(type_layout)
        layout.addWidget(type_group)

        # Units selection
        units_layout = QtGui.QHBoxLayout()
        units_label = QtGui.QLabel("Units:")
        units_layout.addWidget(units_label)

        self.units_button_group = QtGui.QButtonGroup()
        self.imperial_radio = QtGui.QRadioButton("Imperial (in)")
        self.metric_radio = QtGui.QRadioButton("Metric (mm)")
        self.units_button_group.addButton(self.imperial_radio)
        self.units_button_group.addButton(self.metric_radio)

        # Set initial state based on saved preference
        if self.units_manager.get_units() == "imperial":
            self.imperial_radio.setChecked(True)
        else:
            self.metric_radio.setChecked(True)

        self.imperial_radio.toggled.connect(self.on_units_changed)

        units_layout.addWidget(self.imperial_radio)
        units_layout.addWidget(self.metric_radio)
        units_layout.addStretch()
        layout.addLayout(units_layout)

        # Material and router/spindle: drive default feeds and speeds in the wizards
        mr_group = QtGui.QGroupBox("Material and Router")
        mr_layout = QtGui.QFormLayout()
        last_material, last_router = feeds_speeds.get_last_choice()

        self.material_combo = QtGui.QComboBox()
        for mid, mname in feeds_speeds.list_materials():
            self.material_combo.addItem(mname, mid)
        idx = self.material_combo.findData(last_material)
        self.material_combo.setCurrentIndex(idx if idx >= 0 else 0)
        mr_layout.addRow("Material:", self.material_combo)

        self.router_combo = QtGui.QComboBox()
        for rid, rname in feeds_speeds.list_routers():
            self.router_combo.addItem(rname, rid)
        idx = self.router_combo.findData(last_router)
        self.router_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.router_combo.currentIndexChanged.connect(self.on_router_changed)
        mr_layout.addRow("Router / spindle:", self.router_combo)

        self.router_info = QtGui.QLabel()
        self.router_info.setWordWrap(True)
        self.router_info.setStyleSheet("QLabel { color: #666; font-size: 10px; }")
        mr_layout.addRow(self.router_info)
        mr_group.setLayout(mr_layout)
        layout.addWidget(mr_group)
        self.on_router_changed(0)

        # Stock configuration
        stock_group = QtGui.QGroupBox("Stock Dimensions")
        stock_layout = QtGui.QVBoxLayout()

        # Stock presets
        preset_layout = QtGui.QHBoxLayout()
        preset_label = QtGui.QLabel("Preset:")
        preset_layout.addWidget(preset_label)

        self.preset_combo = QtGui.QComboBox()
        self.preset_combo.addItem("Custom", None)
        self.preset_combo.addItem("12\" × 12\" × 3/4\" Plywood", (304.8, 304.8, 19.05))
        self.preset_combo.addItem("12\" × 12\" × 1/2\" Plywood", (304.8, 304.8, 12.7))
        self.preset_combo.addItem("24\" × 24\" × 3/4\" Plywood", (609.6, 609.6, 19.05))
        self.preset_combo.addItem("12\" × 8\" × 3/4\" Board", (304.8, 203.2, 19.05))
        self.preset_combo.addItem("12\" × 12\" × 3/4\" MDF", (304.8, 304.8, 19.05))
        self.preset_combo.addItem("12\" × 12\" × 1/2\" MDF", (304.8, 304.8, 12.7))
        self.preset_combo.addItem("24\" × 48\" × 3/4\" Sheet", (609.6, 1219.2, 19.05))
        self.preset_combo.addItem("24\" × 48\" × 1/2\" Sheet", (609.6, 1219.2, 12.7))
        self.preset_combo.addItem("6\" × 48\" × 3/4\" Board", (152.4, 1219.2, 19.05))
        self.preset_combo.addItem("Last Used", "last_used")
        self.preset_combo.currentIndexChanged.connect(self.on_preset_changed)
        preset_layout.addWidget(self.preset_combo, 1)
        stock_layout.addLayout(preset_layout)

        # Dimension inputs
        dims_layout = QtGui.QFormLayout()

        # Get default dimensions in mm (internal)
        profile = self.profile_manager.get_active_profile()

        # Try to load last used dimensions
        last_used = self.profile_manager.get_last_stock_dimensions()
        if last_used:
            defaults_mm = last_used
            # Select "Last Used" preset
            self.preset_combo.setCurrentIndex(self.preset_combo.findData("last_used"))
        else:
            defaults_mm = self.units_manager.get_default_stock_dimensions(profile)

        # Convert to display units
        default_length = self.units_manager.mm_to_display(defaults_mm["length"])
        default_width = self.units_manager.mm_to_display(defaults_mm["width"])
        default_thickness = self.units_manager.mm_to_display(defaults_mm["height"])

        decimals = self.units_manager.get_decimal_places()
        unit_suffix = self.units_manager.get_unit_label()

        self.length_spin = QtGui.QDoubleSpinBox()
        self.length_spin.setRange(0.001, 10000.0)
        self.length_spin.setValue(default_length)
        self.length_spin.setSuffix(unit_suffix)
        self.length_spin.setDecimals(decimals)
        self.length_spin.valueChanged.connect(self.on_dimension_changed)
        dims_layout.addRow("Length (X):", self.length_spin)

        self.width_spin = QtGui.QDoubleSpinBox()
        self.width_spin.setRange(0.001, 10000.0)
        self.width_spin.setValue(default_width)
        self.width_spin.setSuffix(unit_suffix)
        self.width_spin.setDecimals(decimals)
        self.width_spin.valueChanged.connect(self.on_dimension_changed)
        dims_layout.addRow("Width (Y):", self.width_spin)

        self.height_spin = QtGui.QDoubleSpinBox()
        self.height_spin.setRange(0.001, 1000.0)
        self.height_spin.setValue(default_thickness)
        self.height_spin.setSuffix(unit_suffix)
        self.height_spin.setDecimals(decimals)
        self.height_spin.valueChanged.connect(self.on_dimension_changed)
        dims_layout.addRow("Thickness (Z):", self.height_spin)

        stock_layout.addLayout(dims_layout)

        stock_group.setLayout(stock_layout)
        layout.addWidget(stock_group)

        # Machine profile (what New Shapeoko Job used to ask for)
        profile_row = QtGui.QHBoxLayout()
        profile_row.addWidget(QtGui.QLabel("Machine profile:"))
        self.profile_combo = QtGui.QComboBox()
        active_name = self.profile_manager.active_profile_name
        for name in self.profile_manager.list_profiles():
            if name == active_name:
                self.profile_combo.addItem("★ " + name, name)
            else:
                self.profile_combo.addItem(name, name)
        for i in range(self.profile_combo.count()):
            if self.profile_combo.itemData(i) == active_name:
                self.profile_combo.setCurrentIndex(i)
                break
        self.profile_combo.setToolTip(
            "Work area and post-processor for this job. Manage profiles from the FreeShapeoko menu."
        )
        profile_row.addWidget(self.profile_combo, 1)
        layout.addLayout(profile_row)
        if profile:
            import accessories
            acc = accessories.load()
            acc_row = QtGui.QHBoxLayout()
            self.bitsetter_check = QtGui.QCheckBox("BitSetter installed")
            self.bitsetter_check.setChecked(acc["bitsetter"])
            self.bitsetter_check.setToolTip("Tool changes measure each bit on the BitSetter (M6 T#)")
            self.bitrunner_check = QtGui.QCheckBox("BitRunner installed")
            self.bitrunner_check.setChecked(acc["bitrunner"])
            self.bitrunner_check.setToolTip("Router switched on/off by M3/M5; otherwise the G-code "
                                            "pauses to ask you")
            acc_row.addWidget(self.bitsetter_check)
            acc_row.addWidget(self.bitrunner_check)
            acc_row.addStretch(1)
            layout.addLayout(acc_row)

        # Buttons
        button_box = QtGui.QDialogButtonBox(
            QtGui.QDialogButtonBox.Ok | QtGui.QDialogButtonBox.Cancel
        )
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)

        self.setLayout(layout)
        self.resize(500, 640)

    def on_preset_changed(self, index):
        """Handle stock preset selection."""
        if self._updating_units:
            return
        # setup_ui selects a preset before the size fields exist; they are
        # initialised from the same values right after, so skip until then.
        if not hasattr(self, "height_spin"):
            return

        preset_data = self.preset_combo.itemData(index)

        if preset_data == "last_used":
            # Load last used dimensions
            last_used = self.profile_manager.get_last_stock_dimensions()
            if last_used:
                self._updating_units = True
                try:
                    self.length_spin.setValue(self.units_manager.mm_to_display(last_used["length"]))
                    self.width_spin.setValue(self.units_manager.mm_to_display(last_used["width"]))
                    self.height_spin.setValue(self.units_manager.mm_to_display(last_used["height"]))
                finally:
                    self._updating_units = False
        elif preset_data is not None:
            # Apply preset dimensions (already in mm)
            length_mm, width_mm, height_mm = preset_data
            self._updating_units = True
            try:
                self.length_spin.setValue(self.units_manager.mm_to_display(length_mm))
                self.width_spin.setValue(self.units_manager.mm_to_display(width_mm))
                self.height_spin.setValue(self.units_manager.mm_to_display(height_mm))
            finally:
                self._updating_units = False

    def on_dimension_changed(self):
        """Handle manual dimension change - switch to Custom preset."""
        if not self._updating_units:
            # User manually changed dimensions, switch to Custom
            self.preset_combo.blockSignals(True)
            self.preset_combo.setCurrentIndex(0)  # Custom
            self.preset_combo.blockSignals(False)

    def on_units_changed(self, checked):
        """Handle units toggle - convert existing values."""
        if not checked or self._updating_units:
            return

        self._updating_units = True
        try:
            # Get current values in mm
            old_units = self.units_manager.get_units()

            # Determine new units
            new_units = "imperial" if self.imperial_radio.isChecked() else "metric"

            if old_units != new_units:
                # Get current values in mm
                if old_units == "imperial":
                    length_mm = self.length_spin.value() * 25.4
                    width_mm = self.width_spin.value() * 25.4
                    height_mm = self.height_spin.value() * 25.4
                else:
                    length_mm = self.length_spin.value()
                    width_mm = self.width_spin.value()
                    height_mm = self.height_spin.value()

                # Update units manager
                self.units_manager.set_units(new_units)

                # Convert to new units
                new_length = self.units_manager.mm_to_display(length_mm)
                new_width = self.units_manager.mm_to_display(width_mm)
                new_height = self.units_manager.mm_to_display(height_mm)

                # Update spinbox properties
                decimals = self.units_manager.get_decimal_places()
                suffix = self.units_manager.get_unit_label()

                for spinbox in [self.length_spin, self.width_spin, self.height_spin]:
                    spinbox.setDecimals(decimals)
                    spinbox.setSuffix(suffix)

                # Set new values
                self.length_spin.setValue(new_length)
                self.width_spin.setValue(new_width)
                self.height_spin.setValue(new_height)
        finally:
            self._updating_units = False

    def on_router_changed(self, index):
        """Show the dial table / speed control note for the chosen router."""
        router = feeds_speeds.get_router(self.router_combo.currentData())
        dials = router.get("dials")
        if dials:
            table = ", ".join("{}={:,}".format(k, v) for k, v in dials.items())
            text = "Manual speed dial (RPM): " + table
        else:
            text = "Spindle speed is set by G-code ({:,}-{:,} RPM).".format(router["rpm_min"], router["rpm_max"])
        self.router_info.setText(text)

    def get_material_router(self):
        """Return (material_id, router_id) and remember them as last used."""
        material_id = self.material_combo.currentData()
        router_id = self.router_combo.currentData()
        feeds_speeds.save_last_choice(material_id, router_id)
        return material_id, router_id

    def get_add_to_current(self):
        """True when the user chose to add a job to the open document."""
        return bool(self.radio_current.isEnabled() and self.radio_current.isChecked())

    def get_selected_profile(self):
        """The machine profile chosen in the dialog, or the active one."""
        name = None
        if hasattr(self, "profile_combo"):
            name = self.profile_combo.currentData()
        if name:
            profile = self.profile_manager.get_profile(name)
            if profile:
                return profile
        return self.profile_manager.get_active_profile()

    def get_project_type(self):
        """Return the selected project type."""
        if self.radio_2d.isChecked():
            return "2d_carving"
        elif self.radio_3d.isChecked():
            return "3d_carving"
        elif self.radio_vcarve.isChecked():
            return "vcarve"
        return None

    def get_stock_dimensions(self):
        """Return the stock dimensions as a dict in mm (internal units)."""
        length, width, height = job_setup.validate_stock_dims(
            self.units_manager.display_to_mm(self.length_spin.value()),
            self.units_manager.display_to_mm(self.width_spin.value()),
            self.units_manager.display_to_mm(self.height_spin.value()),
        )
        dims = {"length": length, "width": width, "height": height}

        # Save as last used
        self.profile_manager.save_last_stock_dimensions(dims)
        if hasattr(self, "bitsetter_check"):
            import accessories
            accessories.save(self.bitsetter_check.isChecked(), self.bitrunner_check.isChecked())

        return dims


class NewJobAliasCommand:
    """Kept so saved toolbars and macros that call FreeShapeoko_NewJob still work."""

    def GetResources(self):
        resources = NewProjectCommand().GetResources()
        resources["MenuText"] = "New Shapeoko Project"
        resources["ToolTip"] = (
            "Opens New Shapeoko Project (this command is an alias for FreeShapeoko_NewProject)"
        )
        return resources

    def Activated(self):
        Gui.runCommand("FreeShapeoko_NewProject")

    def IsActive(self):
        return True


# Register the commands (FreeCADCmd has no addCommand)
if hasattr(Gui, "addCommand"):
    Gui.addCommand("FreeShapeoko_NewProject", NewProjectCommand())
    Gui.addCommand("FreeShapeoko_NewJob", NewJobAliasCommand())
