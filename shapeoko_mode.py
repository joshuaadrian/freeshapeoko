"""
Shapeoko Mode - Simplified FreeCAD workflow for Shapeoko users

This module provides a streamlined, task-based interface that guides users through
the complete workflow from design to G-code, similar to Carbide Create Pro's
user experience.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtGui, QtCore


class ShapeokoWorkflowManager:
    """
    Manages the state and progression through the Shapeoko workflow.
    """

    # Workflow steps
    STEP_DESIGN = "design"
    STEP_STOCK = "stock"
    STEP_OPERATIONS = "operations"
    STEP_PREVIEW = "preview"
    STEP_EXPORT = "export"

    def __init__(self):
        self.current_step = self.STEP_DESIGN
        self.job = None
        self.listeners = []

    def set_step(self, step):
        """Change the current workflow step and notify listeners."""
        self.current_step = step
        self.notify_listeners()

    def add_listener(self, callback):
        """Register a callback for workflow state changes."""
        self.listeners.append(callback)

    def notify_listeners(self):
        """Notify all registered listeners of state change."""
        for callback in self.listeners:
            try:
                callback(self.current_step)
            except Exception as e:
                App.Console.PrintError(f"Error in workflow listener: {e}\n")

    def get_step_name(self, step=None):
        """Get human-readable name for a workflow step."""
        step = step or self.current_step
        names = {
            self.STEP_DESIGN: "1. Design",
            self.STEP_STOCK: "2. Stock & Machine",
            self.STEP_OPERATIONS: "3. Toolpaths",
            self.STEP_PREVIEW: "4. Preview",
            self.STEP_EXPORT: "5. Export G-code",
        }
        return names.get(step, step)


# Global workflow manager instance
_workflow_manager = None


def get_workflow_manager():
    """Get or create the global workflow manager."""
    global _workflow_manager
    if _workflow_manager is None:
        _workflow_manager = ShapeokoWorkflowManager()
    return _workflow_manager


class ShapeokoModePanel(QtGui.QWidget):
    """
    Main task panel for Shapeoko Mode - provides a streamlined workflow interface.
    """

    def __init__(self):
        super(ShapeokoModePanel, self).__init__()
        self.workflow = get_workflow_manager()
        self.workflow.add_listener(self.on_workflow_changed)
        self.setup_ui()

    def setup_ui(self):
        """Create the simplified workflow UI."""
        layout = QtGui.QVBoxLayout()
        layout.setSpacing(10)
        layout.setContentsMargins(5, 5, 5, 5)

        # Header
        header = QtGui.QLabel("<h2>Shapeoko Workflow</h2>")
        header.setStyleSheet("QLabel { color: #2c5aa0; font-weight: bold; }")
        layout.addWidget(header)

        # Workflow steps container
        self.steps_container = QtGui.QWidget()
        self.steps_layout = QtGui.QVBoxLayout()
        self.steps_container.setLayout(self.steps_layout)
        layout.addWidget(self.steps_container)

        # Create workflow step panels
        self.create_step_panels()

        # Spacer
        layout.addStretch()

        # Footer with mode toggle
        footer_layout = QtGui.QHBoxLayout()
        footer_layout.addStretch()

        self.mode_checkbox = QtGui.QCheckBox("Simplified Mode")
        self.mode_checkbox.setChecked(True)
        self.mode_checkbox.stateChanged.connect(self.toggle_simplified_mode)
        self.mode_checkbox.setToolTip(
            "Toggle between simplified Shapeoko mode and full FreeCAD interface"
        )
        footer_layout.addWidget(self.mode_checkbox)

        layout.addLayout(footer_layout)

        self.setLayout(layout)

    def create_step_panels(self):
        """Create collapsible panels for each workflow step."""
        # Clear existing
        while self.steps_layout.count():
            child = self.steps_layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        # Step 1: Design
        design_panel = self.create_collapsible_step(
            "1. Design",
            "Create or import your 2D design",
            [
                ("New Shapeoko Project", self.new_project, "Start a new 2D/3D/V-carve project"),
                ("New Sketch", self.new_sketch, "Create a new sketch in FreeCAD"),
                (
                    "Import SVG/DXF (Coming Soon)",
                    self.import_vector,
                    "Import vector artwork (SVG, DXF)",
                ),
            ],
        )
        self.steps_layout.addWidget(design_panel)

        # Step 2: Stock & Machine
        stock_panel = self.create_collapsible_step(
            "2. Stock & Machine",
            "Set your material and machine type",
            [
                (
                    "New Shapeoko Project",
                    self.new_project,
                    "Add a job and set stock (or start a new document)",
                ),
                (
                    "Set Stock Size (Manual)",
                    self.set_stock,
                    "Manually configure stock dimensions",
                ),
            ],
        )
        self.steps_layout.addWidget(stock_panel)

        # Step 3: Toolpaths
        ops_panel = self.create_collapsible_step(
            "3. Toolpaths",
            "Choose cutting operations",
            [
                ("Profile Cut (Coming Soon)", self.op_profile, "Cut along edges"),
                ("Pocket (Coming Soon)", self.op_pocket, "Remove material from areas"),
                ("Drill Holes (Coming Soon)", self.op_drill, "Drill operations"),
                ("V-Carve (Coming Soon)", self.op_vcarve, "V-bit engraving"),
                ("3D Carving (Coming Soon)", self.op_3d, "3D surface machining"),
            ],
        )
        self.steps_layout.addWidget(ops_panel)

        # Step 4: Preview
        preview_panel = self.create_collapsible_step(
            "4. Preview",
            "Verify your toolpaths",
            [
                (
                    "Show Toolpaths",
                    self.show_toolpaths,
                    "View toolpath visualization",
                ),
                (
                    "Simulate (Coming Soon)",
                    self.simulate,
                    "Simulate material removal",
                ),
            ],
        )
        self.steps_layout.addWidget(preview_panel)

        # Step 5: Export
        export_panel = self.create_collapsible_step(
            "5. Export G-code",
            "Generate G-code for your Shapeoko",
            [
                ("Post Process", self.post_process, "Generate G-code file"),
                (
                    "Post Settings",
                    self.post_settings,
                    "Configure post-processor options",
                ),
            ],
        )
        self.steps_layout.addWidget(export_panel)

    def create_collapsible_step(self, title, description, actions):
        """
        Create a collapsible panel for a workflow step.

        Args:
            title: Step title
            description: Step description
            actions: List of (label, callback, tooltip) tuples
        """
        group = QtGui.QGroupBox(title)
        group.setCheckable(True)
        group.setChecked(True)

        layout = QtGui.QVBoxLayout()

        # Description
        desc_label = QtGui.QLabel(description)
        desc_label.setWordWrap(True)
        desc_label.setStyleSheet("QLabel { color: #666; font-size: 11px; }")
        layout.addWidget(desc_label)

        # Action buttons
        for label, callback, tooltip in actions:
            btn = QtGui.QPushButton(label)
            btn.clicked.connect(callback)
            btn.setToolTip(tooltip)

            # Style "Coming Soon" buttons differently
            if "Coming Soon" in label:
                btn.setEnabled(True)
                btn.setStyleSheet(
                    "QPushButton { background-color: #f0f0f0; color: #999; }"
                )

            layout.addWidget(btn)

        group.setLayout(layout)
        return group

    def on_workflow_changed(self, step):
        """Handle workflow step changes."""
        # Could highlight current step, expand it, etc.

    def toggle_simplified_mode(self, state):
        """Toggle simplified mode on/off."""
        enabled = state == QtCore.Qt.Checked
        toggle_simplified_mode(enabled)

    # Action handlers
    def new_project(self):
        """Create a new Shapeoko project."""
        try:
            Gui.runCommand("FreeShapeoko_NewProject")
            self.workflow.set_step(ShapeokoWorkflowManager.STEP_DESIGN)
        except Exception as e:
            QtGui.QMessageBox.warning(
                self, "Error", f"Could not create project:\n{str(e)}"
            )

    def new_sketch(self):
        """Create a new sketch."""
        try:
            if App.ActiveDocument is None:
                App.newDocument("Shapeoko_Project")

            Gui.runCommand("Sketcher_NewSketch")
            self.workflow.set_step(ShapeokoWorkflowManager.STEP_DESIGN)
        except Exception as e:
            QtGui.QMessageBox.warning(
                self, "Error", f"Could not create sketch:\n{str(e)}"
            )

    def import_vector(self):
        """Import vector file (stub)."""
        QtGui.QMessageBox.information(
            self,
            "Coming Soon",
            "<h3>Import SVG/DXF</h3>"
            "<p>This feature will allow you to import vector artwork "
            "(SVG, DXF) directly into your Shapeoko project.</p>"
            "<p><b>Planned for v0.3.0</b></p>",
        )

    def new_job(self):
        """Create new Shapeoko job."""
        try:
            Gui.runCommand("FreeShapeoko_NewProject")
            self.workflow.set_step(ShapeokoWorkflowManager.STEP_STOCK)
        except Exception as e:
            QtGui.QMessageBox.warning(
                self, "Error", f"Could not create job:\n{str(e)}"
            )

    def set_stock(self):
        """Set stock dimensions (stub)."""
        QtGui.QMessageBox.information(
            self,
            "Stock Configuration",
            "<p>To manually set stock:</p>"
            "<ol>"
            "<li>Select your Job in the tree</li>"
            "<li>Go to the Stock tab in properties</li>"
            "<li>Set Length, Width, Height</li>"
            "</ol>",
        )

    def op_profile(self):
        """Create profile operation (stub)."""
        self._show_operation_stub("Profile Cut", "Cut along edges or outlines")

    def op_pocket(self):
        """Create pocket operation (stub)."""
        self._show_operation_stub("Pocket", "Remove material from enclosed areas")

    def op_drill(self):
        """Create drill operation (stub)."""
        self._show_operation_stub("Drill Holes", "Drill holes at marked positions")

    def op_vcarve(self):
        """Create V-carve operation (stub)."""
        self._show_operation_stub(
            "V-Carve", "V-bit engraving for text and decorative cuts"
        )

    def op_3d(self):
        """Create 3D operation (stub)."""
        self._show_operation_stub("3D Carving", "3D surface machining")

    def _show_operation_stub(self, name, description):
        """Show stub message for unimplemented operations."""
        QtGui.QMessageBox.information(
            self,
            f"{name} - Coming Soon",
            f"<h3>{name}</h3>"
            f"<p>{description}</p>"
            f"<p>This simplified wizard will guide you through creating "
            f"this operation with minimal configuration.</p>"
            f"<p><b>Planned for v0.3.0</b></p>"
            f"<p><i>For now, use FreeCAD's Path workbench to create operations manually.</i></p>",
        )

    def show_toolpaths(self):
        """Show toolpath visualization."""
        try:
            # Try to show any existing path operations
            doc = App.ActiveDocument
            if doc:
                for obj in doc.Objects:
                    if hasattr(obj, "Path"):
                        obj.ViewObject.Visibility = True

                Gui.SendMsgToActiveView("ViewFit")
                self.workflow.set_step(ShapeokoWorkflowManager.STEP_PREVIEW)
        except Exception:
            QtGui.QMessageBox.information(
                self,
                "Show Toolpaths",
                "<p>No toolpaths found in current document.</p>"
                "<p>Create some operations first in Step 3.</p>",
            )

    def simulate(self):
        """Launch simulation (stub)."""
        QtGui.QMessageBox.information(
            self,
            "Simulation - Coming Soon",
            "<h3>Material Removal Simulation</h3>"
            "<p>This will show an animated simulation of your toolpaths "
            "removing material from the stock.</p>"
            "<p><b>Planned for v0.4.0</b></p>"
            "<p><i>For now, use Path → Inspect Path menu in the Path workbench.</i></p>",
        )

    def post_process(self):
        """Post-process to G-code."""
        try:
            doc = App.ActiveDocument
            if not doc:
                raise Exception("No active document")

            # Find Job object
            job = None
            for obj in doc.Objects:
                if obj.TypeId == "Path::FeaturePython" and "Job" in obj.Label:
                    job = obj
                    break

            if not job:
                raise Exception(
                    "No Path Job found. Create a job first (Step 2)."
                )

            # Try to post-process
            Gui.runCommand("Path_Post")
            self.workflow.set_step(ShapeokoWorkflowManager.STEP_EXPORT)

        except Exception as e:
            QtGui.QMessageBox.warning(
                self,
                "Post Process Error",
                f"<p>Could not post-process:</p><p>{str(e)}</p>"
                "<p>Make sure you have:</p>"
                "<ul>"
                "<li>Created a Shapeoko Job (Step 2)</li>"
                "<li>Added at least one operation (Step 3)</li>"
                "</ul>",
            )

    def post_settings(self):
        """Configure post-processor settings."""
        QtGui.QMessageBox.information(
            self,
            "Post-Processor Settings",
            "<p>To configure post-processor options:</p>"
            "<ol>"
            "<li>Select your Job in the tree</li>"
            "<li>Find the 'PostProcessorArgs' property</li>"
            "<li>Set options like:<br>"
            "<code>--precision=4 --metric --safe-z=10</code></li>"
            "</ol>"
            "<p>See README for all available options.</p>",
        )


# Simplified mode state
_simplified_mode_enabled = True
_original_toolbars = {}


def toggle_simplified_mode(enabled):
    """
    Toggle simplified mode on/off.

    When enabled:
    - Shows only FreeShapeoko toolbar
    - Hides other workbench toolbars (where possible)
    - Shows workflow panel

    When disabled:
    - Restores normal FreeCAD interface
    """
    global _simplified_mode_enabled

    _simplified_mode_enabled = enabled

    if enabled:
        App.Console.PrintMessage("Shapeoko simplified mode enabled\n")
        # Note: Actual toolbar hiding/showing would require FreeCAD GUI manipulation
        # This is a placeholder for the concept
    else:
        App.Console.PrintMessage("Shapeoko simplified mode disabled\n")
        # Restore original state


def is_simplified_mode():
    """Check if simplified mode is currently enabled."""
    return _simplified_mode_enabled


def show_workflow_panel():
    """Show the Shapeoko workflow panel."""
    try:
        panel = ShapeokoModePanel()
        # In a real implementation, this would dock the panel
        # For now, show as a dialog
        panel.setWindowTitle("Shapeoko Workflow")
        panel.setWindowFlags(QtCore.Qt.Tool | QtCore.Qt.WindowStaysOnTopHint)
        panel.show()
        return panel
    except Exception as e:
        App.Console.PrintError(f"Error showing workflow panel: {e}\n")
        return None
