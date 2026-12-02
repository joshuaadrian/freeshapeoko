"""
V-Carve Wizard

Creates V-carve operations using Carbide V-bits for single-line and area carving.
"""

# SPDX-License-Identifier: LGPL-2.1-or-later

import os
import json
import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtGui, QtCore

import sys
import freeshapeoko_path
sys.path.insert(0, freeshapeoko_path.mod_path())

from units_manager import get_units_manager
import feeds_speeds


class VCarveWizardCommand:
    """
    Command to create a V-carve operation with a simplified wizard.
    """

    def GetResources(self):
        """Return command resources."""
        import freeshapeoko_path
        icon_path = freeshapeoko_path.resource_path("Resources", "icons", "FreeShapeoko.svg")
        return {
            "Pixmap": icon_path,
            "MenuText": "V-Carve...",
            "ToolTip": "Create a V-carve operation with Carbide V-bits for single-line or area carving",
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
                "Please select a sketch or face for V-carving."
            )
            return

        dialog = VCarveWizardDialog(job, selection)
        if dialog.exec_():
            self.create_vcarve_operation(job, dialog.get_settings())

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

    def create_vcarve_operation(self, job, settings):
        """
        Create a V-carve operation with the specified settings.
        
        Args:
            job: Path Job object
            settings: dict with tool, carve_type, depth, feeds
        """
        try:
            doc = App.ActiveDocument
            
            # Import Path modules
            try:
                from Path.Main import Job as PathJob
                from Path.Op import Vcarve as PathVcarve
                from Path.Tool import ToolBit
            except (ImportError, AttributeError):
                from Path.Op.Vcarve import Create as VcarveCreate
                import PathScripts.PathJob as PathJob

            import Part  # Need Part module to build faces

            # Get selected objects
            selection = Gui.Selection.getSelection()
            
            # Build base objects based on carve type
            carve_type = settings["carve_type"]  # "line" or "area"
            base_objects = []
            helper_objects = []  # Track helper face objects to hide them
            
            for obj in selection:
                if obj.isDerivedFrom("Sketcher::SketchObject"):
                    # Check if sketch is closed
                    is_closed = False
                    try:
                        edges = obj.Shape.Edges
                        if edges:
                            wire = Part.Wire(edges)
                            is_closed = wire.isClosed()
                    except:
                        pass
                    
                    if carve_type == "line":
                        # Single-line V-carve: use Engrave op for open sketches
                        # For now, use edges (TODO: consider switching to Engrave op)
                        edge_names = tuple(f"Edge{i+1}" for i in range(len(obj.Geometry)))
                        base_objects.append((obj, edge_names))
                    else:
                        # Area V-carve: REQUIRES closed sketch to build face
                        if not is_closed:
                            App.Console.PrintWarning(
                                f"Sketch '{obj.Label}' is not closed. "
                                "Area V-carving requires closed shapes.\n"
                            )
                            continue
                        
                        # Build Part::Feature face from closed sketch
                        try:
                            edges = obj.Shape.Edges
                            if edges:
                                # Build face from closed wire
                                wire = Part.Wire(edges)
                                face = Part.Face(wire)
                                
                                # Create a Part::Feature to hold the face
                                face_name = f"VCarveFace_{obj.Label}"
                                face_obj = doc.addObject("Part::Feature", face_name)
                                face_obj.Shape = face
                                if face_obj.ViewObject:
                                    face_obj.ViewObject.Visibility = False
                                helper_objects.append(face_obj)
                                doc.recompute()
                                
                                # Add all faces
                                face_names = tuple(f"Face{i+1}" for i in range(len(face_obj.Shape.Faces)))
                                base_objects.append((face_obj, face_names))
                        except Exception as e:
                            App.Console.PrintError(f"Could not build face from sketch '{obj.Label}': {e}\n")
                            
                elif obj.isDerivedFrom("Part::Feature"):
                    # For Part objects with faces (area carve)
                    if hasattr(obj.Shape, "Faces") and obj.Shape.Faces:
                        face_names = tuple(f"Face{i+1}" for i in range(len(obj.Shape.Faces)))
                        base_objects.append((obj, face_names))
                    else:
                        # Fallback to object itself
                        base_objects.append((obj, tuple()))

            if not base_objects:
                raise RuntimeError("No suitable geometry found for V-carving")

            # Get/create tool controller BEFORE creating operation
            tc = None
            if settings.get("tool_number"):
                tc = self._get_or_create_tool_controller(
                    job, settings["tool_number"], settings.get("tool_data")
                )
            
            # Workaround for PathUtils.findToolController bug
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
                # Create the V-carve operation with parentJob
                vcarve_op = PathVcarve.Create("VCarve", obj=None, parentJob=job)
            finally:
                if original_user_input is not None:
                    try:
                        from PathScripts import PathUtils
                        PathUtils.UserInput = original_user_input
                    except:
                        pass
            
            if not vcarve_op:
                raise RuntimeError("Vcarve.Create returned None")
            
            # Set Base after creation
            vcarve_op.Base = base_objects
            
            # Clear expressions before setting depth values
            vcarve_op.setExpression("StartDepth", None)
            vcarve_op.setExpression("FinalDepth", None)
            
            # Set depth (stock top at Z=0, FinalDepth is negative)
            vcarve_op.StartDepth = 0.0
            
            # For V-carving, the depth is calculated automatically based on V-bit angle
            # But we set a maximum depth limit
            if "max_depth_mm" in settings and settings["max_depth_mm"] > 0:
                vcarve_op.FinalDepth = -abs(settings["max_depth_mm"])
            else:
                # Default max depth for V-carving
                vcarve_op.FinalDepth = -abs(settings.get("depth_mm", 3.0))
            
            # Set feeds and speeds
            if "feed_rate_mm_min" in settings and settings["feed_rate_mm_min"] > 0:
                if tc: tc.HorizFeed = settings["feed_rate_mm_min"]
            if "plunge_rate_mm_min" in settings and settings["plunge_rate_mm_min"] > 0:
                if tc: tc.VertFeed = settings["plunge_rate_mm_min"]
            
            # Explicitly set tool controller
            if tc:
                vcarve_op.ToolController = tc
            
            # Add operation to job explicitly
            if hasattr(job, "Proxy") and hasattr(job.Proxy, "addOperation"):
                job.Proxy.addOperation(vcarve_op, before=None)
            else:
                if hasattr(job, "Operations"):
                    job.Operations.Group = job.Operations.Group + [vcarve_op]
            
            # Recompute to generate toolpath
            doc.recompute()
            try:
                from commands.op_view import repair_document
                repair_document(doc)
            except Exception as _e:
                App.Console.PrintLog(f"view provider repair failed: {_e}\n")
            
            # DIAGNOSTIC: Print values after recompute
            App.Console.PrintLog(f"V-carve op '{vcarve_op.Label}' after recompute:\n")
            App.Console.PrintLog(f"  ExpressionEngine: {vcarve_op.ExpressionEngine}\n")
            App.Console.PrintLog(f"  StartDepth: {vcarve_op.StartDepth}\n")
            App.Console.PrintLog(f"  FinalDepth: {vcarve_op.FinalDepth}\n")
            App.Console.PrintLog(f"  Carve type: {carve_type}\n")
            App.Console.PrintLog(f"  Base: {vcarve_op.Base}\n")
            if hasattr(vcarve_op, "ToolController") and vcarve_op.ToolController:
                tc = vcarve_op.ToolController
                if hasattr(tc, "Tool") and tc.Tool:
                    tool = tc.Tool
                    App.Console.PrintLog(f"  Tool shape: {tool.Shape if hasattr(tool, 'Shape') else 'unknown'}\n")
                    App.Console.PrintLog(f"  Tool diameter: {tool.Diameter if hasattr(tool, 'Diameter') else 'unknown'}\n")
                    if hasattr(tool, "CuttingEdgeAngle"):
                        App.Console.PrintLog(f"  Tool angle: {tool.CuttingEdgeAngle}\n")
            App.Console.PrintLog(f"  Path commands: {len(vcarve_op.Path.Commands) if hasattr(vcarve_op, 'Path') else 'No Path'}\n")
            if hasattr(vcarve_op, 'Path') and len(vcarve_op.Path.Commands) > 0:
                App.Console.PrintLog(f"  Command types: {list(set(cmd.Name for cmd in vcarve_op.Path.Commands))}\n")
                # Show Z values
                z_moves = [cmd.Parameters.get('Z') for cmd in vcarve_op.Path.Commands if 'Z' in cmd.Parameters]
                if z_moves:
                    App.Console.PrintLog(f"  Z values: min={min(z_moves):.3f}, max={max(z_moves):.3f}\n")
                # Count G1 moves
                g1_count = sum(1 for cmd in vcarve_op.Path.Commands if cmd.Name in ['G1', 'G01'])
                App.Console.PrintLog(f"  G1 moves: {g1_count}\n")
            
            # Verify operation generated path
            if hasattr(vcarve_op, "Path") and len(vcarve_op.Path.Commands) == 0:
                App.Console.PrintWarning(
                    f"V-carve operation '{vcarve_op.Label}' has no path commands. "
                    "Check geometry selection.\n"
                )
            
            Gui.Selection.clearSelection()
            Gui.Selection.addSelection(vcarve_op)
            
            carve_desc = "single-line" if carve_type == "line" else "area"
            App.Console.PrintMessage(f"Created V-carve operation: {vcarve_op.Label}\n")
            App.Console.PrintMessage(f"Type: {carve_desc}, Max depth: {vcarve_op.FinalDepth.Value}mm\n")

        except Exception as e:
            App.Console.PrintError(f"Error creating V-carve operation: {str(e)}\n")
            import traceback
            App.Console.PrintError(traceback.format_exc())
            QtGui.QMessageBox.critical(
                None,
                "Operation Error",
                f"Could not create V-carve operation:\n{str(e)}",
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
            if "feed_rate_mm_min" in tool_data:
                tc.HorizFeed = tool_data["feed_rate_mm_min"]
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


class VCarveWizardDialog(QtGui.QDialog):
    """
    Dialog for configuring a V-carve operation.
    """

    def __init__(self, job, selection, parent=None):
        super(VCarveWizardDialog, self).__init__(parent)
        self.setWindowTitle("V-Carve Wizard")
        self.job = job
        self.selection = selection
        self.units_manager = get_units_manager()
        self.tools = self._load_tools()
        self.setup_ui()

    def _load_tools(self):
        """Load Carbide 3D tool library."""
        try:
            tools_path = freeshapeoko_path.resource_path("Resources", "tools", "carbide3d_tools.json")
            with open(tools_path, "r") as f:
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
        header = QtGui.QLabel("<h2>V-Carve Operation</h2>")
        header.setStyleSheet("QLabel { color: #2c5aa0; font-weight: bold; }")
        layout.addWidget(header)

        # Selection info
        sel_count = len(self.selection)
        sel_info = QtGui.QLabel(f"<i>Selected: {sel_count} object(s)</i>")
        sel_info.setStyleSheet("QLabel { color: #666; }")
        layout.addWidget(sel_info)

        # Carve type selection
        type_group = QtGui.QGroupBox("Carve Type")
        type_layout = QtGui.QVBoxLayout()

        self.line_radio = QtGui.QRadioButton("Single-line V-carve")
        self.line_radio.setToolTip("V-carve along sketch lines for engraving text and paths")
        self.line_radio.setChecked(True)
        type_layout.addWidget(self.line_radio)

        self.area_radio = QtGui.QRadioButton("Area V-carve")
        self.area_radio.setToolTip("V-carve entire areas for pocketing with V-bit")
        type_layout.addWidget(self.area_radio)

        type_note = QtGui.QLabel(
            "<i><b>Single-line:</b> carves along sketch edges (text, paths)<br>"
            "<b>Area:</b> carves entire closed regions</i>"
        )
        type_note.setWordWrap(True)
        type_note.setStyleSheet("QLabel { color: #666; font-size: 10px; }")
        type_layout.addWidget(type_note)

        type_group.setLayout(type_layout)
        layout.addWidget(type_group)

        # Tool selection
        tool_group = QtGui.QGroupBox("V-Bit Selection")
        tool_layout = QtGui.QVBoxLayout()

        tool_select_layout = QtGui.QHBoxLayout()
        tool_select_layout.addWidget(QtGui.QLabel("V-Bit:"))
        
        self.tool_combo = QtGui.QComboBox()
        for tool in self.tools:
            # Only show V-bits
            if tool["type"] == "VBit":
                name = tool.get("name", "Unknown Tool")
                angle = tool["geometry"]["angle"]
                display = f"{name} ({angle}°)"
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

        # Max depth
        self.depth_spin = QtGui.QDoubleSpinBox()
        self.depth_spin.setRange(0.001, 100.0)
        self.depth_spin.setValue(self.units_manager.mm_to_display(3.0))  # Default ~1/8"
        self.depth_spin.setDecimals(decimals)
        self.depth_spin.setSuffix(unit_suffix)
        self.depth_spin.setToolTip("Maximum V-carve depth (actual depth depends on V-bit angle)")
        settings_layout.addRow("Max Depth:", self.depth_spin)

        # Feed rate
        feed_suffix = " mm/min" if self.units_manager.get_units() == "metric" else " in/min"
        self.feed_spin = QtGui.QDoubleSpinBox()
        self.feed_spin.setRange(1.0, 10000.0)
        self.feed_spin.setValue(1200.0)  # Default for V-carving
        self.feed_spin.setDecimals(0)
        self.feed_spin.setSuffix(feed_suffix)
        self.feed_spin.setToolTip("Horizontal feed rate")
        settings_layout.addRow("Feed Rate:", self.feed_spin)

        # Plunge rate
        self.plunge_spin = QtGui.QDoubleSpinBox()
        self.plunge_spin.setRange(1.0, 5000.0)
        self.plunge_spin.setValue(400.0)  # Default for V-carving
        self.plunge_spin.setDecimals(0)
        self.plunge_spin.setSuffix(feed_suffix)
        self.plunge_spin.setToolTip("Vertical plunge rate")
        settings_layout.addRow("Plunge Rate:", self.plunge_spin)

        settings_group.setLayout(settings_layout)
        layout.addWidget(settings_group)

        # Note
        note = QtGui.QLabel(
            "<i>V-carve depth is calculated automatically based on the V-bit angle. "
            "Max depth prevents cutting too deep on wide features.</i>"
        )
        note.setWordWrap(True)
        note.setStyleSheet("QLabel { color: #666; font-size: 10px; }")
        layout.addWidget(note)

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
        feeds_speeds.configure_feed_spins(self.units_manager, self.feed_spin, self.plunge_spin)
        self.on_tool_changed(0)

    def on_tool_changed(self, index):
        """Update tool info and prefill feeds/speeds from the job's material + router."""
        tool = self.tool_combo.itemData(index)
        if tool:
            part_num = tool.get("part_number", "")
            angle = tool["geometry"]["angle"]
            tip_diameter = tool["geometry"]["tip_diameter"]
            material = tool.get("material", "")
            rec = feeds_speeds.recommend_for_job(self.job, tool)
            self.recommendation = rec
            self.plunge_spin.setValue(feeds_speeds.feed_to_display(self.units_manager, rec["plunge_mm_min"]))
            self.feed_spin.setValue(feeds_speeds.feed_to_display(self.units_manager, rec["feed_mm_min"]))
            info_text = f"Part #{part_num} | {angle}\u00b0 angle | Tip: {tip_diameter}mm | {material}" + "\n" + feeds_speeds.describe(rec)
            self.tool_info_label.setText(info_text)

    def get_settings(self):
        """Return the operation settings as a dict."""
        tool = self.tool_combo.currentData()
        
        carve_type = "line" if self.line_radio.isChecked() else "area"
        
        settings = {
            "tool_number": self.tool_combo.currentIndex() + 1,
            "tool_data": {
                "name": tool.get("name", "Tool"),
                "type": tool.get("type", "VBit"),
                "diameter": tool["geometry"]["diameter"],
                "angle": tool["geometry"]["angle"],
                "tip_diameter": tool["geometry"]["tip_diameter"],
                "flutes": tool["geometry"]["flutes"],
                "cutting_edge_height": tool["geometry"]["cutting_edge_height"],
                "material": tool.get("material", "Carbide"),
                "speed_rpm": (getattr(self, "recommendation", None) or {}).get("rpm", 18000),
                "feed_rate_mm_min": feeds_speeds.feed_from_display(self.units_manager, self.feed_spin.value()),
                "plunge_rate_mm_min": feeds_speeds.feed_from_display(self.units_manager, self.plunge_spin.value()),
            },
            "carve_type": carve_type,
            "max_depth_mm": self.units_manager.display_to_mm(self.depth_spin.value()),
            "depth_mm": self.units_manager.display_to_mm(self.depth_spin.value()),
            "feed_rate_mm_min": feeds_speeds.feed_from_display(self.units_manager, self.feed_spin.value()),
            "plunge_rate_mm_min": feeds_speeds.feed_from_display(self.units_manager, self.plunge_spin.value()),
        }
        
        return settings


# Register the command
Gui.addCommand("FreeShapeoko_VCarveWizard", VCarveWizardCommand())
