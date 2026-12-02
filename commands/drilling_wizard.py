"""
Drilling Wizard

Creates drilling operations from sketch circles with peck drilling option.
"""

# SPDX-License-Identifier: LGPL-2.1-or-later

import os
import json
import FreeCAD as App
from commands import task_dock
import FreeCADGui as Gui
from PySide import QtGui, QtCore

import sys
import freeshapeoko_path
sys.path.insert(0, freeshapeoko_path.mod_path())

from units_manager import get_units_manager
import feeds_speeds


class DrillingWizardCommand:
    """
    Command to create a drilling operation with a simplified wizard.
    """

    def GetResources(self):
        """Return command resources."""
        import freeshapeoko_path
        icon_path = freeshapeoko_path.resource_path("Resources", "icons", "FreeShapeoko.svg")
        return {
            "Pixmap": icon_path,
            "MenuText": "Drilling...",
            "ToolTip": "Create a drilling operation from sketch circles with peck option",
        }

    def Activated(self):
        """Called when the command is executed."""
        # Check for active job
        job = self._find_job()
        if not job:
            QtGui.QMessageBox.warning(
                None,
                "No Job",
                "Please create a Path Job first (New Shapeoko Project or New Shapeoko Job)."
            )
            return

        # Check for selection
        selection = Gui.Selection.getSelection()
        if not selection:
            QtGui.QMessageBox.information(
                None,
                "Selection Required",
                "Please select a sketch with circles for drilling."
            )
            return

        # Validate selection contains circles
        hole_count = self._count_circles(selection)
        if hole_count == 0:
            QtGui.QMessageBox.warning(
                None,
                "No Circles Found",
                "The selected object(s) contain no circles.\n"
                "Please select a sketch with circular geometry for drilling."
            )
            return

        dialog = DrillingWizardDialog(job, selection, hole_count)
        if task_dock.exec_dialog(dialog):
            self.create_drilling_operation(job, dialog.get_settings())

    def IsActive(self):
        """Return True if there's an active document with a job."""
        return self._find_job() is not None

    def _find_job(self):
        """Find the active Path Job in the document."""
        doc = App.ActiveDocument
        if not doc:
            return None

        for obj in doc.Objects:
            if hasattr(obj, "Proxy"):
                if hasattr(obj, "Stock") and hasattr(obj, "Operations"):
                    return obj
        return None

    def _count_circles(self, selection):
        """Count circles in the selection."""
        count = 0
        for obj in selection:
            if obj.isDerivedFrom("Sketcher::SketchObject"):
                for geo in obj.Geometry:
                    # Check if it's a circle (not arc)
                    if hasattr(geo, 'TypeId'):
                        if geo.TypeId == "Part::GeomCircle":
                            count += 1
        return count

    def create_drilling_operation(self, job, settings):
        """
        Create a drilling operation with the specified settings.
        
        Args:
            job: Path Job object
            settings: dict with tool, depth, peck settings, feeds
        """
        try:
            doc = App.ActiveDocument
            
            # Import Path modules
            try:
                from Path.Main import Job as PathJob
                from Path.Op import Drilling as PathDrilling
                from Path.Tool import ToolBit
            except (ImportError, AttributeError):
                from Path.Op.Drilling import Create as DrillingCreate
                import PathScripts.PathJob as PathJob

            # Get selected objects
            selection = Gui.Selection.getSelection()
            
            # Build base objects from sketches with circles
            # Drilling expects (object, (feature_names...)) tuples
            base_objects = []
            
            for obj in selection:
                if obj.isDerivedFrom("Sketcher::SketchObject"):
                    # Find circle edges in the sketch
                    circle_edges = []
                    for i, geo in enumerate(obj.Geometry):
                        if hasattr(geo, 'TypeId') and geo.TypeId == "Part::GeomCircle":
                            # Edge numbering is 1-indexed
                            circle_edges.append(f"Edge{i+1}")
                    
                    if circle_edges:
                        base_objects.append((obj, tuple(circle_edges)))

            if not base_objects:
                raise RuntimeError("No circles found in selection")

            # Get/create tool controller BEFORE creating operation
            tc = None
            if settings.get("tool_number"):
                tc = self._get_or_create_tool_controller(
                    job, settings["tool_number"], settings.get("tool_data")
                )
            
            # Workaround for PathUtils.findToolController bug (same as contour/pocket)
            original_user_input = None
            try:
                from PathScripts import PathUtils
                if hasattr(PathUtils, "UserInput"):
                    original_user_input = PathUtils.UserInput
                    
                    class MockUserInput:
                        @staticmethod
                        def selectedToolController():
                            return tc if tc else (job.Tools.Group[0] if job.Tools.Group else None)
                    
                    PathUtils.UserInput = MockUserInput
            except (ImportError, AttributeError) as e:
                App.Console.PrintWarning(f"Could not patch UserInput: {e}\n")
            
            try:
                # Create the drilling operation with parentJob
                drilling_op = PathDrilling.Create("Drilling", obj=None, parentJob=job)
            finally:
                if original_user_input is not None:
                    try:
                        from PathScripts import PathUtils
                        PathUtils.UserInput = original_user_input
                    except:
                        pass
            
            if not drilling_op:
                raise RuntimeError("Drilling.Create returned None")
            
            # Set Base after creation
            drilling_op.Base = base_objects
            
            # Clear expressions before setting depth values
            # Drilling ops have expressions on StartDepth, FinalDepth, and PeckDepth
            drilling_op.setExpression("StartDepth", None)
            drilling_op.setExpression("FinalDepth", None)
            drilling_op.setExpression("PeckDepth", None)
            
            # Set depth (stock top at Z=0, FinalDepth is negative)
            drilling_op.StartDepth = 0.0
            drilling_op.FinalDepth = -abs(settings["depth_mm"])
            
            # Set peck drilling
            if settings["use_peck"]:
                drilling_op.PeckEnabled = True
                if settings["peck_depth_mm"] > 0:
                    drilling_op.PeckDepth = settings["peck_depth_mm"]
            else:
                drilling_op.PeckEnabled = False
            
            # Set dwell (useful for chip clearing)
            if settings.get("dwell_enabled", False):
                drilling_op.DwellEnabled = True
                drilling_op.DwellTime = settings.get("dwell_time", 1.0)
            
            # Set feeds
            if "plunge_rate_mm_min" in settings and settings["plunge_rate_mm_min"] > 0:
                if tc: tc.VertFeed = settings["plunge_rate_mm_min"]
            
            # Explicitly set tool controller
            if tc:
                drilling_op.ToolController = tc
            
            # Add operation to job explicitly
            if hasattr(job, "Proxy") and hasattr(job.Proxy, "addOperation"):
                job.Proxy.addOperation(drilling_op, before=None)
            else:
                if hasattr(job, "Operations"):
                    job.Operations.Group = job.Operations.Group + [drilling_op]
            
            # Recompute to generate toolpath
            doc.recompute()
            try:
                from commands.op_view import repair_document
                repair_document(doc)
            except Exception as _e:
                App.Console.PrintLog(f"view provider repair failed: {_e}\n")
            
            # DIAGNOSTIC: Print values after recompute
            App.Console.PrintLog(f"Drilling op '{drilling_op.Label}' after recompute:\n")
            App.Console.PrintLog(f"  ExpressionEngine: {drilling_op.ExpressionEngine}\n")
            App.Console.PrintLog(f"  StartDepth: {drilling_op.StartDepth}\n")
            App.Console.PrintLog(f"  FinalDepth: {drilling_op.FinalDepth}\n")
            App.Console.PrintLog(f"  PeckEnabled: {drilling_op.PeckEnabled}\n")
            if drilling_op.PeckEnabled:
                App.Console.PrintLog(f"  PeckDepth: {drilling_op.PeckDepth}\n")
            App.Console.PrintLog(f"  Path commands: {len(drilling_op.Path.Commands) if hasattr(drilling_op, 'Path') else 'No Path'}\n")
            if hasattr(drilling_op, 'Path') and len(drilling_op.Path.Commands) > 0:
                App.Console.PrintLog(f"  Command types: {list(set(cmd.Name for cmd in drilling_op.Path.Commands))}\n")
                # Show Z values
                z_moves = [cmd.Parameters.get('Z') for cmd in drilling_op.Path.Commands if 'Z' in cmd.Parameters]
                if z_moves:
                    App.Console.PrintLog(f"  Z values: min={min(z_moves):.3f}, max={max(z_moves):.3f}\n")
            
            # Verify operation generated path
            if hasattr(drilling_op, "Path") and len(drilling_op.Path.Commands) == 0:
                App.Console.PrintWarning(
                    f"Drilling operation '{drilling_op.Label}' has no path commands. "
                    "Check geometry selection.\n"
                )
            
            Gui.Selection.clearSelection()
            Gui.Selection.addSelection(drilling_op)
            
            peck_info = f", Peck: {drilling_op.PeckDepth.Value}mm" if settings["use_peck"] else ""
            App.Console.PrintMessage(f"Created drilling operation: {drilling_op.Label}\n")
            App.Console.PrintMessage(f"Depth: {drilling_op.FinalDepth.Value}mm{peck_info}\n")

        except Exception as e:
            App.Console.PrintError(f"Error creating drilling operation: {str(e)}\n")
            import traceback
            App.Console.PrintError(traceback.format_exc())
            QtGui.QMessageBox.critical(
                None,
                "Operation Error",
                f"Could not create drilling operation:\n{str(e)}",
            )

    def _get_or_create_tool_controller(self, job, tool_number, tool_data):
        """Get existing tool controller or create a new one using ToolBit.from_dict."""
        # Check if tool controller already exists
        for tc in job.Tools.Group:
            if feeds_speeds.tc_matches(tc, tool_data.get("name")):
                # reuse the controller for this exact bit, but refresh its speed and feeds
                feeds_speeds.apply_tc_settings(tc, tool_data)
                return tc
        # new bit: never reuse another bit's tool number (e.g. the default 1/4" TC)
        tool_number = feeds_speeds.next_tool_number(job)

        # Create new tool controller using ToolBit.from_dict (FreeCAD 1.1 proven recipe)
        try:
            from Path.Tool.toolbit.models.base import ToolBit
            from Path.Tool import Controller as PathToolController
            
            doc = App.ActiveDocument
            tool_name = tool_data.get("name", f"Tool {tool_number}")
            
            # Map Carbide tool types to FreeCAD shape files
            tool_type = tool_data.get("type", "EndMill")
            shape_map = {
                "EndMill": "endmill.fcstd",
                "BallEnd": "ballend.fcstd",
                "VBit": "v-bit.fcstd",  # Note: hyphen, not underscore
            }
            shape_file = shape_map.get(tool_type, "endmill.fcstd")
            
            # Build parameter dict with UNIT STRINGS (required by ToolBit.from_dict)
            diameter_mm = tool_data.get("diameter", 6.35)
            params = {
                "Diameter": f"{diameter_mm} mm",
                "Flutes": tool_data.get("flutes", 2),  # Integer, no unit
            }
            
            # Add shape-specific parameters
            if tool_type == "VBit":
                params["CuttingEdgeAngle"] = f"{tool_data.get('angle', 90)} °"  # Note: degree symbol
                params["TipDiameter"] = f"{tool_data.get('tip_diameter', 0.1)} mm"
            elif tool_type == "BallEnd":
                # Ball nose specific
                pass  # Diameter is enough for ball end
            
            # Create ToolBit from dict
            tb = ToolBit.from_dict({
                "name": tool_name,
                "shape": shape_file,
                "parameter": params,
                "attribute": {}
            })
            
            # Attach to document
            tool = tb.attach_to_doc(doc=doc)
            
            # Create tool controller with the tool
            tc = PathToolController.Create(
                name=f"TC: {tool_name}",
                tool=tool,
                toolNumber=tool_number
            )
            
            if not tc:
                raise RuntimeError("ToolController.Create returned None")
            
            # Set feeds and speeds on the controller
            if "speed_rpm" in tool_data:
                tc.SpindleSpeed = tool_data["speed_rpm"]
            if "plunge_rate_mm_min" in tool_data:
                tc.VertFeed = tool_data["plunge_rate_mm_min"]
            
            # Add to job's Tools group
            if hasattr(job, "Tools") and job.Tools:
                job.Tools.Group = job.Tools.Group + [tc]
            
            return tc
            
        except Exception as e:
            App.Console.PrintError(f"Error creating tool controller: {str(e)}\n")
            import traceback
            App.Console.PrintError(traceback.format_exc())
            return None


class DrillingWizardDialog(QtGui.QDialog):
    """
    Dialog for configuring a drilling operation.
    """

    def __init__(self, job, selection, hole_count, parent=None):
        super(DrillingWizardDialog, self).__init__(parent)
        self.setWindowTitle("Drilling Wizard")
        self.job = job
        self.selection = selection
        self.hole_count = hole_count
        self.units_manager = get_units_manager()
        self.tools = self._load_tools()
        self.setup_ui()

    def _load_tools(self):
        """Load Carbide 3D tool library."""
        try:
            tools_path = freeshapeoko_path.resource_path("Resources", "tools", "carbide3d_tools.json")
            with open(tools_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data.get("tools", [])
        except Exception as e:
            App.Console.PrintError(f"Error loading tool library: {str(e)}\n")
            return []

    def setup_ui(self):
        """Set up the dialog UI."""
        layout = QtGui.QVBoxLayout()
        layout.setSpacing(15)

        # Header
        header = QtGui.QLabel("<h2>Drilling Operation</h2>")
        header.setStyleSheet("QLabel { color: #2c5aa0; font-weight: bold; }")
        layout.addWidget(header)

        # Selection info
        sel_info = QtGui.QLabel(f"<i>Found {self.hole_count} circle(s) to drill</i>")
        sel_info.setStyleSheet("QLabel { color: #666; }")
        layout.addWidget(sel_info)

        # Tool selection
        tool_group = QtGui.QGroupBox("Tool Selection")
        tool_layout = QtGui.QVBoxLayout()

        tool_select_layout = QtGui.QHBoxLayout()
        tool_select_layout.addWidget(QtGui.QLabel("Tool:"))
        
        self.tool_combo = QtGui.QComboBox()
        for tool in self.tools:
            # Show all end mills suitable for drilling
            if tool["type"] in ["EndMill"]:
                name = tool.get("name", "Unknown Tool")
                diameter_mm = tool["geometry"]["diameter"]
                diameter_in = diameter_mm / 25.4
                display = f"{name} ({diameter_in:.3f}\" / {diameter_mm:.2f}mm)"
                self.tool_combo.addItem(display, tool)
        
        self.tool_combo.currentIndexChanged.connect(self.on_tool_changed)
        tool_select_layout.addWidget(self.tool_combo, 1)
        tool_layout.addLayout(tool_select_layout)

        # Tool info display
        self.tool_info_label = QtGui.QLabel()
        self.tool_info_label.setStyleSheet("QLabel { color: #666; font-size: 10px; }")
        self.tool_info_label.setWordWrap(True)
        tool_layout.addWidget(self.tool_info_label)
        
        tool_group.setLayout(tool_layout)
        layout.addWidget(tool_group)

        # Operation settings
        settings_group = QtGui.QGroupBox("Operation Settings")
        settings_layout = QtGui.QFormLayout()

        unit_suffix = self.units_manager.get_unit_label()
        decimals = self.units_manager.get_decimal_places()

        # Depth
        self.depth_spin = QtGui.QDoubleSpinBox()
        self.depth_spin.setRange(0.001, 1000.0)
        self.depth_spin.setValue(self.units_manager.mm_to_display(12.7))  # Default 1/2"
        self.depth_spin.setDecimals(decimals)
        self.depth_spin.setSuffix(unit_suffix)
        self.depth_spin.setToolTip("Total drilling depth")
        settings_layout.addRow("Depth:", self.depth_spin)

        # Plunge rate
        feed_suffix = " mm/min" if self.units_manager.get_units() == "metric" else " in/min"
        self.plunge_spin = QtGui.QDoubleSpinBox()
        self.plunge_spin.setRange(1.0, 5000.0)
        self.plunge_spin.setValue(300.0)  # Default plunge rate
        self.plunge_spin.setDecimals(0)
        self.plunge_spin.setSuffix(feed_suffix)
        self.plunge_spin.setToolTip("Drilling plunge rate")
        settings_layout.addRow("Plunge Rate:", self.plunge_spin)

        settings_group.setLayout(settings_layout)
        layout.addWidget(settings_group)

        # Peck drilling
        peck_group = QtGui.QGroupBox("Peck Drilling")
        peck_layout = QtGui.QVBoxLayout()
        
        self.peck_check = QtGui.QCheckBox("Enable peck drilling")
        self.peck_check.setToolTip("Peck drilling retracts periodically to clear chips")
        self.peck_check.toggled.connect(self.on_peck_toggled)
        peck_layout.addWidget(self.peck_check)
        
        peck_settings_layout = QtGui.QFormLayout()
        
        self.peck_depth_spin = QtGui.QDoubleSpinBox()
        self.peck_depth_spin.setRange(0.001, 100.0)
        self.peck_depth_spin.setValue(self.units_manager.mm_to_display(3.175))  # Default 1/8"
        self.peck_depth_spin.setDecimals(decimals)
        self.peck_depth_spin.setSuffix(unit_suffix)
        self.peck_depth_spin.setEnabled(False)
        self.peck_depth_spin.setToolTip("Depth to drill before retracting")
        peck_settings_layout.addRow("Peck Depth:", self.peck_depth_spin)
        
        peck_layout.addLayout(peck_settings_layout)
        
        peck_note = QtGui.QLabel(
            "<i>Peck drilling is recommended for deep holes to prevent chip buildup and tool breakage.</i>"
        )
        peck_note.setWordWrap(True)
        peck_note.setStyleSheet("QLabel { color: #666; font-size: 10px; }")
        peck_layout.addWidget(peck_note)
        
        peck_group.setLayout(peck_layout)
        layout.addWidget(peck_group)

        # Dwell option
        dwell_group = QtGui.QGroupBox("Dwell (Optional)")
        dwell_layout = QtGui.QHBoxLayout()
        
        self.dwell_check = QtGui.QCheckBox("Dwell at bottom")
        self.dwell_check.setToolTip("Pause at hole bottom for chip clearing")
        dwell_layout.addWidget(self.dwell_check)
        
        dwell_layout.addWidget(QtGui.QLabel("Time:"))
        self.dwell_spin = QtGui.QDoubleSpinBox()
        self.dwell_spin.setRange(0.1, 10.0)
        self.dwell_spin.setValue(1.0)
        self.dwell_spin.setDecimals(1)
        self.dwell_spin.setSuffix(" s")
        self.dwell_spin.setEnabled(False)
        dwell_layout.addWidget(self.dwell_spin)
        
        self.dwell_check.toggled.connect(lambda checked: self.dwell_spin.setEnabled(checked))
        
        dwell_group.setLayout(dwell_layout)
        layout.addWidget(dwell_group)

        # Buttons
        button_box = QtGui.QDialogButtonBox(
            QtGui.QDialogButtonBox.Ok | QtGui.QDialogButtonBox.Cancel
        )
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)

        self.setLayout(layout)
        self.resize(500, 600)
        
        # Initialize tool info
        feeds_speeds.configure_feed_spins(self.units_manager, self.plunge_spin)
        self.on_tool_changed(0)

    def on_peck_toggled(self, checked):
        """Enable/disable peck depth settings."""
        self.peck_depth_spin.setEnabled(checked)

    def on_tool_changed(self, index):
        """Update tool info and prefill feeds/speeds from the job's material + router."""
        tool = self.tool_combo.itemData(index)
        if tool:
            part_num = tool.get("part_number", "")
            flutes = tool["geometry"]["flutes"]
            material = tool.get("material", "")
            rec = feeds_speeds.recommend_for_job(self.job, tool)
            self.recommendation = rec
            self.plunge_spin.setValue(feeds_speeds.feed_to_display(self.units_manager, rec["plunge_mm_min"]))
            info_text = f"Part #{part_num} | {flutes} flutes | {material}" + "\n" + feeds_speeds.describe(rec)
            self.tool_info_label.setText(info_text)

    def get_settings(self):
        """Return the operation settings as a dict."""
        tool = self.tool_combo.currentData()
        
        settings = {
            "tool_number": self.tool_combo.currentIndex() + 1,
            "tool_data": {
                "name": tool.get("name", "Tool"),
                "type": tool.get("type", "EndMill"),
                "diameter": tool["geometry"]["diameter"],
                "flutes": tool["geometry"]["flutes"],
                "cutting_edge_height": tool["geometry"]["cutting_edge_height"],
                "material": tool.get("material", "Carbide"),
                "speed_rpm": (getattr(self, "recommendation", None) or {}).get("rpm", 18000),
                "plunge_rate_mm_min": feeds_speeds.feed_from_display(self.units_manager, self.plunge_spin.value()),
            },
            "depth_mm": self.units_manager.display_to_mm(self.depth_spin.value()),
            "plunge_rate_mm_min": feeds_speeds.feed_from_display(self.units_manager, self.plunge_spin.value()),
            "use_peck": self.peck_check.isChecked(),
            "peck_depth_mm": self.units_manager.display_to_mm(self.peck_depth_spin.value()),
            "dwell_enabled": self.dwell_check.isChecked(),
            "dwell_time": self.dwell_spin.value(),
        }
        
        return settings


# Register the command
Gui.addCommand("FreeShapeoko_Drilling", DrillingWizardCommand())
