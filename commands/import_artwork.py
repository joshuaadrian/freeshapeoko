"""
Import Artwork Wizard

Provides a wizard for importing SVG/DXF files into the active project,
with preview, scaling, and positioning relative to stock.
"""

# SPDX-License-Identifier: LGPL-2.1-or-later

import os
import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtGui, QtCore

import sys
import freeshapeoko_path
sys.path.insert(0, freeshapeoko_path.mod_path())

from units_manager import get_units_manager


class ImportArtworkCommand:
    """
    Command to import SVG/DXF files with scaling and positioning preview.
    """

    def GetResources(self):
        """Return command resources."""
        import freeshapeoko_path
        icon_path = freeshapeoko_path.resource_path("Resources", "icons", "ImportArtwork.svg")
        return {
            "Pixmap": icon_path,
            "MenuText": "Import SVG/DXF...",
            "ToolTip": "Import SVG or DXF artwork into the current project with scaling and positioning",
        }

    def Activated(self):
        """Called when the command is executed."""
        dialog = ImportArtworkDialog()
        if dialog.exec_():
            self.import_artwork(dialog.selected_file, dialog.get_import_settings())

    def IsActive(self):
        """Return True if there's an active document."""
        return App.ActiveDocument is not None

    def import_artwork(self, filepath, settings):
        """
        Import artwork file with the specified settings.
        
        Args:
            filepath: Path to SVG or DXF file
            settings: dict with scale, x_offset, y_offset, z_placement
        """
        try:
            doc = App.ActiveDocument
            if not doc:
                QtGui.QMessageBox.warning(
                    None,
                    "No Document",
                    "Please create or open a document first."
                )
                return

            # Import the file
            ext = os.path.splitext(filepath)[1].lower()
            
            if ext == '.svg':
                import importSVG
                importSVG.insert(filepath, doc.Name)
            elif ext == '.dxf':
                import importDXF
                importDXF.insert(filepath, doc.Name)
            else:
                raise ValueError(f"Unsupported file type: {ext}")

            # Get the imported objects (last added objects)
            imported_objs = []
            for obj in doc.Objects:
                if hasattr(obj, "Shape") and obj.Shape.isNull() == False:
                    if not hasattr(obj, "_imported_processed"):
                        imported_objs.append(obj)
                        obj._imported_processed = True

            if not imported_objs:
                App.Console.PrintWarning("No geometry imported from file\n")
                return

            # Apply scaling
            scale = settings.get("scale", 1.0)
            if scale != 1.0:
                for obj in imported_objs:
                    if hasattr(obj, "Shape"):
                        # Scale by creating a scaled copy
                        scaled_shape = obj.Shape.copy()
                        scaled_shape.scale(scale)
                        obj.Shape = scaled_shape

            # Apply positioning
            x_offset = settings.get("x_offset", 0.0)
            y_offset = settings.get("y_offset", 0.0)
            z_placement = settings.get("z_placement", 0.0)
            
            for obj in imported_objs:
                if hasattr(obj, "Placement"):
                    obj.Placement.Base = App.Vector(x_offset, y_offset, z_placement)

            doc.recompute()
            Gui.SendMsgToActiveView("ViewFit")
            
            App.Console.PrintMessage(f"Imported {len(imported_objs)} objects from {os.path.basename(filepath)}\n")
            if scale != 1.0:
                App.Console.PrintMessage(f"Applied scale: {scale}x\n")
            if x_offset != 0 or y_offset != 0:
                App.Console.PrintMessage(f"Applied offset: X={x_offset} Y={y_offset}\n")

        except Exception as e:
            App.Console.PrintError(f"Error importing artwork: {str(e)}\n")
            QtGui.QMessageBox.critical(
                None,
                "Import Error",
                f"Could not import artwork:\n{str(e)}",
            )


class ImportArtworkDialog(QtGui.QDialog):
    """
    Dialog for importing SVG/DXF with preview and options.
    """

    def __init__(self, parent=None):
        super(ImportArtworkDialog, self).__init__(parent)
        self.setWindowTitle("Import SVG/DXF Artwork")
        self.units_manager = get_units_manager()
        self.selected_file = None
        self.setup_ui()

    def setup_ui(self):
        """Set up the dialog UI."""
        layout = QtGui.QVBoxLayout()
        layout.setSpacing(15)

        # Header
        header = QtGui.QLabel("<h2>Import Artwork</h2>")
        header.setStyleSheet("QLabel { color: #2c5aa0; font-weight: bold; }")
        layout.addWidget(header)

        # File selection
        file_group = QtGui.QGroupBox("File Selection")
        file_layout = QtGui.QVBoxLayout()

        file_row = QtGui.QHBoxLayout()
        self.file_label = QtGui.QLabel("No file selected")
        self.file_label.setStyleSheet("QLabel { color: #666; font-style: italic; }")
        file_row.addWidget(self.file_label, 1)
        
        browse_btn = QtGui.QPushButton("Browse...")
        browse_btn.clicked.connect(self.browse_file)
        file_row.addWidget(browse_btn)
        
        file_layout.addLayout(file_row)
        file_group.setLayout(file_layout)
        layout.addWidget(file_group)

        # Import settings
        settings_group = QtGui.QGroupBox("Import Settings")
        settings_layout = QtGui.QFormLayout()

        unit_suffix = self.units_manager.get_unit_label()
        decimals = self.units_manager.get_decimal_places()

        # Scale
        self.scale_spin = QtGui.QDoubleSpinBox()
        self.scale_spin.setRange(0.001, 1000.0)
        self.scale_spin.setValue(1.0)
        self.scale_spin.setDecimals(3)
        self.scale_spin.setSuffix("x")
        self.scale_spin.setToolTip("Scale factor for imported geometry (1.0 = no scaling)")
        settings_layout.addRow("Scale:", self.scale_spin)

        # X Offset
        self.x_offset_spin = QtGui.QDoubleSpinBox()
        self.x_offset_spin.setRange(-10000.0, 10000.0)
        self.x_offset_spin.setValue(0.0)
        self.x_offset_spin.setDecimals(decimals)
        self.x_offset_spin.setSuffix(unit_suffix)
        self.x_offset_spin.setToolTip("X position offset (stock origin)")
        settings_layout.addRow("X Offset:", self.x_offset_spin)

        # Y Offset
        self.y_offset_spin = QtGui.QDoubleSpinBox()
        self.y_offset_spin.setRange(-10000.0, 10000.0)
        self.y_offset_spin.setValue(0.0)
        self.y_offset_spin.setDecimals(decimals)
        self.y_offset_spin.setSuffix(unit_suffix)
        self.y_offset_spin.setToolTip("Y position offset (stock origin)")
        settings_layout.addRow("Y Offset:", self.y_offset_spin)

        # Z Placement
        self.z_placement_combo = QtGui.QComboBox()
        self.z_placement_combo.addItem("Top of Stock", 0.0)
        self.z_placement_combo.addItem("Bottom of Stock", "bottom")
        self.z_placement_combo.setToolTip("Where to place artwork on Z axis relative to stock")
        settings_layout.addRow("Z Placement:", self.z_placement_combo)

        settings_group.setLayout(settings_layout)
        layout.addWidget(settings_group)

        # Info
        info = QtGui.QLabel(
            "<i>Artwork will be imported as sketches or wires usable by CAM operations. "
            "Adjust scale and position to match your stock dimensions.</i>"
        )
        info.setWordWrap(True)
        info.setStyleSheet("QLabel { color: #666; font-size: 10px; }")
        layout.addWidget(info)

        # Buttons
        button_box = QtGui.QDialogButtonBox(
            QtGui.QDialogButtonBox.Ok | QtGui.QDialogButtonBox.Cancel
        )
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)
        
        # Disable OK until file is selected
        self.ok_button = button_box.button(QtGui.QDialogButtonBox.Ok)
        self.ok_button.setEnabled(False)
        
        layout.addWidget(button_box)

        self.setLayout(layout)
        self.resize(500, 400)

    def browse_file(self):
        """Open file browser for SVG/DXF selection."""
        filepath, _ = QtGui.QFileDialog.getOpenFileName(
            self,
            "Select SVG or DXF File",
            os.path.expanduser("~"),
            "Vector Files (*.svg *.dxf *.SVG *.DXF);;SVG Files (*.svg *.SVG);;DXF Files (*.dxf *.DXF);;All Files (*.*)"
        )
        
        if filepath:
            self.selected_file = filepath
            self.file_label.setText(os.path.basename(filepath))
            self.file_label.setStyleSheet("QLabel { color: #000; }")
            self.ok_button.setEnabled(True)

    def get_import_settings(self):
        """Return the import settings as a dict."""
        z_data = self.z_placement_combo.itemData(self.z_placement_combo.currentIndex())
        
        # Convert z_placement based on stock height
        z_placement_mm = 0.0  # Default to top of stock (Z=0)
        if z_data == "bottom":
            # Get stock height from active job if available
            try:
                doc = App.ActiveDocument
                if doc:
                    for obj in doc.Objects:
                        if hasattr(obj, "Proxy") and hasattr(obj.Proxy, "__class__"):
                            if "Job" in obj.Proxy.__class__.__name__:
                                if hasattr(obj, "Stock") and obj.Stock:
                                    # Place at bottom of stock
                                    z_placement_mm = -obj.Stock.Height.Value
                                break
            except Exception:
                pass
        
        return {
            "scale": self.scale_spin.value(),
            "x_offset": self.units_manager.display_to_mm(self.x_offset_spin.value()),
            "y_offset": self.units_manager.display_to_mm(self.y_offset_spin.value()),
            "z_placement": z_placement_mm,
        }


# Register the command
Gui.addCommand("FreeShapeoko_ImportArtwork", ImportArtworkCommand())
