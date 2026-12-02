"""
New Project command

Creates a new Shapeoko project with common starting points:
- 2D Carving (sketch or import SVG/DXF)
- 3D Carving (import STL/STEP/model)
- V-Carve/Sign Project (text/vector engraving)

Each creates a document with stock from the active machine profile.
"""

# SPDX-License-Identifier: LGPL-2.1-or-later

import os
import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtGui, QtCore

# Use absolute imports for FreeCAD compatibility
import sys
import freeshapeoko_path
sys.path.insert(0, freeshapeoko_path.mod_path())

from machine_profiles import get_profile_manager
from units_manager import get_units_manager
import feeds_speeds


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
            "ToolTip": "Create a new Shapeoko project (2D carving, 3D carving, or V-carve)",
        }

    def Activated(self):
        """Called when the command is executed."""
        dialog = NewProjectDialog()
        if dialog.exec_():
            project_type = dialog.get_project_type()
            stock_dims = dialog.get_stock_dimensions()
            if project_type and stock_dims:
                material_id, router_id = dialog.get_material_router()
                self.create_project(project_type, stock_dims, material_id, router_id)

    def IsActive(self):
        """Return True if the command should be active."""
        return True  # Always active, creates new document if needed

    def create_project(self, project_type, stock_dims, material_id=None, router_id=None):
        """
        Create a new project with the specified type and stock dimensions.
        
        Args:
            project_type: "2d_carving", "3d_carving", or "vcarve"
            stock_dims: dict with "length", "width", "height" in mm
        """
        try:
            # Create new document
            doc_name = self._get_project_doc_name(project_type)
            doc = App.newDocument(doc_name)
            
            # Create the job with stock
            job = self._create_job_with_stock(doc, stock_dims, material_id, router_id)
            
            # Open the appropriate next step based on project type
            if project_type == "2d_carving":
                self._open_2d_workflow(doc)
            elif project_type == "3d_carving":
                self._open_3d_workflow(doc)
            elif project_type == "vcarve":
                self._open_vcarve_workflow(doc)
            
            doc.recompute()
            Gui.SendMsgToActiveView("ViewFit")
            
            App.Console.PrintMessage(f"Created new {project_type.replace('_', ' ')} project\n")
            App.Console.PrintMessage(f"Stock: {stock_dims['length']}×{stock_dims['width']}×{stock_dims['height']} mm\n")
            
        except Exception as e:
            App.Console.PrintError(f"Error creating project: {str(e)}\n")
            QtGui.QMessageBox.critical(
                None,
                "Error",
                f"Could not create project:\n{str(e)}",
            )

    def _get_project_doc_name(self, project_type):
        """Generate document name based on project type."""
        names = {
            "2d_carving": "Shapeoko_2D_Project",
            "3d_carving": "Shapeoko_3D_Project",
            "vcarve": "Shapeoko_VCarve_Project",
        }
        return names.get(project_type, "Shapeoko_Project")

    def _create_job_with_stock(self, doc, stock_dims, material_id=None, router_id=None):
        """Create a Path Job with the specified stock dimensions."""
        material_id = material_id or feeds_speeds.default_material()
        router_id = router_id or feeds_speeds.default_router()
        try:
            import Part
            import Path
            
            # Import PathJob - FreeCAD 1.x vs 0.21 compatibility
            try:
                # FreeCAD 1.x (restructured CAM module)
                from Path.Main import Job as PathJob
            except (ImportError, AttributeError):
                # FreeCAD 0.21 (old structure)
                import PathScripts.PathJob as PathJob
            
            # Get active profile
            profile_manager = get_profile_manager()
            profile = profile_manager.get_active_profile()
            
            # Create a placeholder box as the base model (required for FreeCAD 1.1 job creation)
            # FreeCAD 1.1 Path Job requires at least one model in the base list
            # Z ZERO CONVENTION: Stock top at Z=0 (like Carbide Create/Motion)
            # Stock spans from -thickness to 0, lower-left corner at (0, 0, -thickness)
            placeholder = doc.addObject("Part::Box", "StockPlaceholder")
            placeholder.Length = stock_dims["length"]
            placeholder.Width = stock_dims["width"]
            placeholder.Height = stock_dims["height"]
            # Place model so its top is at Z=0
            placeholder.Placement.Base = App.Vector(0, 0, -stock_dims["height"])
            
            # Hide the placeholder (user will create their own design)
            if hasattr(placeholder, "ViewObject") and placeholder.ViewObject:
                placeholder.ViewObject.Visibility = False
            
            placeholder.Label = "Stock Placeholder (hidden)"
            doc.recompute()
            
            # Create the job with the placeholder as base
            # FreeCAD 1.x: PathJob.Create(name, [base_objects])
            # FreeCAD 0.21: PathJob.Create(name, objects_list)
            # Job.Create automatically creates a default stock with 1mm extents
            job = PathJob.Create("Job", [placeholder])
            # Non-GUI Create leaves the Job without its CAM view provider: editing any op then fails
            try:
                from commands.op_view import attach_job_view_provider
                attach_job_view_provider(job)
            except Exception as e:
                App.Console.PrintLog(f"Could not attach job view provider: {e}\n")
            
            # Remove the default stock and create explicit stock with correct dimensions
            # Stock dimensions are already in mm (internal FreeCAD units)
            try:
                # Try FreeCAD 1.x method: CreateBox for explicit dimensions
                from Path.Main import Stock as PathStock
                
                # Remove default stock created by Job.Create
                if job.Stock:
                    doc.removeObject(job.Stock.Name)
                
                # Create new box stock with exact dimensions
                # CreateBox takes extent vector (length, width, height) and placement
                # Z ZERO CONVENTION: Stock top at Z=0, lower-left at (0, 0, -thickness)
                extent = App.Vector(stock_dims["length"], stock_dims["width"], stock_dims["height"])
                placement = App.Placement(App.Vector(0, 0, -stock_dims["height"]), App.Rotation())
                job.Stock = PathStock.CreateBox(job, extent, placement)
                
            except (ImportError, AttributeError):
                # Fall back to FreeCAD 0.21 method
                if job.Stock:
                    doc.removeObject(job.Stock.Name)
                
                job.Stock = Path.Stock.Create(job)
                job.Stock.Length = stock_dims["length"]
                job.Stock.Width = stock_dims["width"]
                job.Stock.Height = stock_dims["height"]
            
            # Remove default 5mm Endmill TC and create a 1/4" (6.35mm) TC
            # Job.Create adds a default TC, but with 2+ TCs headless op creation crashes
            # due to PathUtils.findToolController bug in FreeCAD 1.1.3 and 1.1.4
            try:
                from Path.Tool import Controller as PathToolController
                
                # Remove all default TCs
                for tc in list(job.Tools.Group):
                    job.Tools.Group = [t for t in job.Tools.Group if t != tc]
                    doc.removeObject(tc.Name)
                
                # Create a single default TC with sensible values and proper tool diameter
                # Use 1/4" (6.35mm) endmill - most common starter bit
                # FreeCAD 1.1 creates a default 5mm tool, we need to set diameter properly
                default_tc = PathToolController.Create(
                    name="TC: 1/4\" Endmill",
                    tool=None,
                    toolNumber=1
                )
                # Defaults for the 1/4" #201 from the chosen material + router
                rec = feeds_speeds.recommend(material_id, router_id, "201")
                default_tc.SpindleSpeed = rec["rpm"]
                default_tc.HorizFeed = rec["feed_mm_min"]
                default_tc.VertFeed = rec["plunge_mm_min"]
                
                # Set tool diameter properly - critical for path compensation
                if hasattr(default_tc, "Tool") and default_tc.Tool:
                    # Set diameter on the ToolBit
                    if hasattr(default_tc.Tool, "Diameter"):
                        default_tc.Tool.Diameter = 6.35  # 1/4" = 6.35mm
                    # Also try setting on Shape parameter if it exists
                    if hasattr(default_tc.Tool, "ShapeName") and default_tc.Tool.ShapeName:
                        try:
                            # Set parameters dict if available
                            if hasattr(default_tc.Tool, "Parameter"):
                                params = default_tc.Tool.Parameter
                                if hasattr(params, "__setitem__"):
                                    params["Diameter"] = 6.35
                        except:
                            pass
                
                job.Tools.Group = [default_tc]
                App.Console.PrintLog(f"Created default tool controller: {default_tc.Label}\n")
                
            except Exception as e:
                App.Console.PrintWarning(f"Could not create default tool controller: {e}\n")
            
            # Configure the FreeShapeoko post-processor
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
            
            # Get units from units manager
            units_manager = get_units_manager()
            units_arg = units_manager.get_post_processor_arg()
            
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
            # Use profile's post-processor args or defaults, plus units
            if profile:
                base_args = profile.post_processor_args or "--precision=4 --safe-z=10"
                # Remove any existing --imperial or --metric flags
                base_args = " ".join([arg for arg in base_args.split() 
                                     if arg not in ["--imperial", "--metric"]])
                job.PostProcessorArgs = f"{base_args} {units_arg}"
                job.Label = f"Job ({profile.name})"
            else:
                if units_arg == "--imperial":
                    job.PostProcessorArgs = "--precision=4 --safe-z=0.4 --imperial"
                else:
                    job.PostProcessorArgs = "--precision=4 --safe-z=10 --metric"
            
            job.PostProcessorOutputFile = os.path.join(
                os.path.expanduser("~"), f"{doc.Name}.nc"
            )
            
            # Remember material + router on the job so wizards can read them
            try:
                feeds_speeds.set_job_choice(job, material_id, router_id)
                feeds_speeds.apply_stock_color(job, material_id)
            except Exception as e:
                App.Console.PrintWarning(f"Could not store material/router on job: {e}\n")

            return job
            
        except Exception as e:
            App.Console.PrintError(f"Error creating job: {str(e)}\n")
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
            "Choose a project type to get started with the right workflow:"
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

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

        # Machine info
        if profile:
            machine_info = QtGui.QLabel(
                f"<i>Using profile: <b>{profile.name}</b> "
                f"(work area: {profile.work_area_x}×{profile.work_area_y}×{profile.work_area_z} mm)</i>"
            )
            machine_info.setWordWrap(True)
            machine_info.setStyleSheet("QLabel { color: #666; font-size: 10px; }")
            layout.addWidget(machine_info)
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
        dims = {
            "length": self.units_manager.display_to_mm(self.length_spin.value()),
            "width": self.units_manager.display_to_mm(self.width_spin.value()),
            "height": self.units_manager.display_to_mm(self.height_spin.value()),
        }
        
        # Save as last used
        self.profile_manager.save_last_stock_dimensions(dims)
        if hasattr(self, "bitsetter_check"):
            import accessories
            accessories.save(self.bitsetter_check.isChecked(), self.bitrunner_check.isChecked())
        
        return dims


# Register the command
Gui.addCommand("FreeShapeoko_NewProject", NewProjectCommand())
