"""
New Shapeoko Job command

Creates a new Path Job configured for Shapeoko machines with the FreeShapeoko post-processor.
"""

# SPDX-License-Identifier: LGPL-2.1-or-later

import os
import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtGui, QtCore


class NewShapeokoJobCommand:
    """
    Command to create a new Shapeoko CNC job with preset configurations.
    """

    def GetResources(self):
        """
        Return command resources (icon, menu text, tooltip, etc.)
        """
        return {
            "Pixmap": os.path.join(
                os.path.dirname(os.path.dirname(__file__)),
                "Resources",
                "icons",
                "FreeShapeoko.svg",
            ),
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
            machine_preset = dialog.get_selected_machine()
            self.create_job(machine_preset)

    def IsActive(self):
        """
        Return True if the command should be active/enabled.
        """
        return App.ActiveDocument is not None

    def create_job(self, machine_preset):
        """
        Create a Path Job with the selected machine preset.
        """
        try:
            import Path
            import PathScripts.PathJob as PathJob
            import PathScripts.PathJobGui as PathJobGui

            doc = App.ActiveDocument

            # Create the job object
            job = PathJob.Create("Job", doc.Objects)

            # Load machine preset
            preset_path = os.path.join(
                os.path.dirname(os.path.dirname(__file__)),
                "Resources",
                "presets",
                f"{machine_preset}.json",
            )

            if os.path.exists(preset_path):
                import json

                with open(preset_path, "r") as f:
                    preset = json.load(f)

                # Apply preset dimensions
                job.Stock = Path.Stock.Create(doc.Objects)
                job.Stock.Length = preset.get("work_area", {}).get("x", 400)
                job.Stock.Width = preset.get("work_area", {}).get("y", 400)
                job.Stock.Height = preset.get("work_area", {}).get("z", 100)

            # Set the FreeShapeoko GRBL post-processor
            post_processor_path = os.path.join(
                os.path.dirname(os.path.dirname(__file__)),
                "post",
                "freeshapeoko_grbl_post.py",
            )

            if os.path.exists(post_processor_path):
                job.PostProcessor = "freeshapeoko_grbl"
                job.PostProcessorArgs = "--precision=4 --safe-z=10"
                job.PostProcessorOutputFile = os.path.join(
                    os.path.expanduser("~"), "shapeoko_job.nc"
                )

            doc.recompute()

            App.Console.PrintMessage(
                f"Created new Shapeoko job for {machine_preset}\n"
            )
            App.Console.PrintMessage(
                f"Post-processor: FreeShapeoko GRBL\n"
            )

        except Exception as e:
            App.Console.PrintError(f"Error creating Shapeoko job: {str(e)}\n")
            QtGui.QMessageBox.critical(
                None,
                "Error",
                f"Could not create Shapeoko job:\n{str(e)}",
            )


class MachineSelectionDialog(QtGui.QDialog):
    """
    Dialog for selecting a Shapeoko machine preset.
    """

    def __init__(self, parent=None):
        super(MachineSelectionDialog, self).__init__(parent)
        self.setWindowTitle("Select Shapeoko Machine")
        self.setup_ui()

    def setup_ui(self):
        """
        Set up the dialog UI.
        """
        layout = QtGui.QVBoxLayout()

        # Label
        label = QtGui.QLabel("Select your Shapeoko machine model:")
        layout.addWidget(label)

        # Machine selection combo box
        self.machine_combo = QtGui.QComboBox()
        self.machine_combo.addItem("Shapeoko 5 Pro (25\" x 25\" / 635mm x 635mm)", "shapeoko5pro")
        self.machine_combo.addItem("Shapeoko 4 Standard (17\" x 17\" / 432mm x 432mm)", "shapeoko4")
        self.machine_combo.addItem("Shapeoko 4 XL (33\" x 17\" / 838mm x 432mm)", "shapeoko4xl")
        self.machine_combo.addItem("Shapeoko 4 XXL (33\" x 33\" / 838mm x 838mm)", "shapeoko4xxl")
        self.machine_combo.addItem("Shapeoko 3 / XXL (Legacy)", "shapeoko3xxl")
        layout.addWidget(self.machine_combo)

        # Info label
        info_label = QtGui.QLabel(
            "\nThis will create a new Path Job with:\n"
            "• The correct work area for your machine\n"
            "• FreeShapeoko GRBL post-processor selected\n"
            "• Safe defaults for Carbide Motion"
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

    def get_selected_machine(self):
        """
        Return the selected machine preset identifier.
        """
        return self.machine_combo.itemData(self.machine_combo.currentIndex())


# Register the command
Gui.addCommand("FreeShapeoko_NewJob", NewShapeokoJobCommand())
