"""
Pocket Wizard

Creates pocket operations with tool selection, depth, stepdown, stepover,
and optional finish pass.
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


class PocketWizardCommand:
    """
    Command to create a pocket operation with a simplified wizard.
    """

    def GetResources(self):
        """Return command resources."""
        import freeshapeoko_path
        icon_path = freeshapeoko_path.resource_path("Resources", "icons", "Pocket.svg")
        if not os.path.exists(icon_path):
            icon_path = freeshapeoko_path.resource_path("Resources", "icons", "FreeShapeoko.svg")
        return {
            "Pixmap": icon_path,
            "MenuText": "Pocket...",
            "ToolTip": "Create a pocket operation with tool selection and optional finish pass",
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
                "Please select a face or closed sketch for the pocket operation."
            )
            return

        dialog = PocketWizardDialog(job, selection)
        if task_dock.exec_dialog(dialog):
            self.create_pocket_operation(job, dialog.get_settings())

    def IsActive(self):
        """Return True if there's an active document with a job."""
        return self._find_job() is not None

    def _find_job(self):
        """Find the active Path Job in the document."""
        doc = App.ActiveDocument
        if not doc:
            return None

        # Find job in document
        try:
            # FreeCAD 1.x
            from Path.Main import Job as PathJob
        except (ImportError, AttributeError):
            # FreeCAD 0.21
            import PathScripts.PathJob as PathJob

        for obj in doc.Objects:
            if hasattr(obj, "Proxy"):
                # Check if it's a job by looking for typical job properties
                if hasattr(obj, "Stock") and hasattr(obj, "Operations"):
                    return obj
        return None

    def create_pocket_operation(self, job, settings):
        """
        Create a pocket operation with the specified settings.
        
        Args:
            job: Path Job object
            settings: dict with tool, depth, stepdown, stepover, finish_pass, feeds
        """
        try:
            doc = App.ActiveDocument
            
            # Import Path modules
            try:
                # FreeCAD 1.x - use PocketShape (2D pocket), not Pocket (3D pocket)
                from Path.Main import Job as PathJob
                from Path.Op import PocketShape as PathPocket
                from Path.Tool import ToolBit
            except (ImportError, AttributeError):
                # FreeCAD 0.21
                import PathScripts.PathJob as PathJob
                try:
                    from Path.Op import PocketShape as PathPocket
                except:
                    import PathScripts.PathPocket as PathPocket
                from Path import Tool as ToolBit
            
            import Part  # Need Part module to build faces

            # Get selected objects
            selection = Gui.Selection.getSelection()
            
            # For pockets, build faces from sketches for reliable operation
            # PocketShape works best with face geometry, not sketch edges
            base_objects = []
            helper_objects = []  # Track helper face objects to hide them
            
            for obj in selection:
                if obj.isDerivedFrom("Sketcher::SketchObject"):
                    # Build face(s) from sketch
                    # For sketches with multiple wires (e.g., letters with holes), handle all
                    try:
                        # Get all edges from sketch
                        edges = obj.Shape.Edges
                        if edges:
                            # Try to build face from wire(s)
                            # For simple closed sketches, make a single face
                            wire = Part.Wire(edges)
                            if wire.isClosed():
                                face = Part.Face(wire)
                            else:
                                # Try multiple wires if sketch has disconnected geometry
                                wires = Part.sortEdges(edges)
                                face = Part.makeFace(wires, 'Part::FaceMakerBullseye')
                            
                            import cam_ops
                            face = cam_ops.safe_face(face)      # spline outlines: avoid the OCC offset crash

                            # Create a Part::Feature to hold the face
                            face_name = f"PocketFace_{obj.Label}"
                            face_obj = doc.addObject("Part::Feature", face_name)
                            face_obj.Shape = face
                            if face_obj.ViewObject:
                                face_obj.ViewObject.Visibility = False  # Hide helper object
                            helper_objects.append(face_obj)
                            doc.recompute()
                            
                            # Add all faces from the face object
                            face_names = tuple(f"Face{i+1}" for i in range(len(face_obj.Shape.Faces)))
                            base_objects.append((face_obj, face_names))
                        else:
                            App.Console.PrintWarning(f"Sketch '{obj.Label}' has no edges\n")
                    except Exception as e:
                        App.Console.PrintError(f"Could not build face from sketch '{obj.Label}': {e}\n")
                        # Fallback: try sketch directly
                        base_objects.append((obj, tuple()))
                elif obj.isDerivedFrom("Part::Feature"):
                    # For Part objects, use faces directly
                    if hasattr(obj.Shape, "Faces") and obj.Shape.Faces:
                        face_names = tuple(f"Face{i+1}" for i in range(len(obj.Shape.Faces)))
                        base_objects.append((obj, face_names))
                    else:
                        base_objects.append((obj, tuple()))
                else:
                    base_objects.append((obj, tuple()))

            # Get/create tool controller BEFORE creating operation
            # PathUtils.findToolController crashes with 2+ TCs in headless mode
            tc = None
            if settings.get("tool_number"):
                tc = self._get_or_create_tool_controller(
                    job, settings["tool_number"], settings.get("tool_data")
                )
            
            # Workaround for PathUtils.findToolController bug in FreeCAD 1.1.3/1.1.4:
            # With 2+ TCs, headless Pocket.Create crashes because PathUtils tries to
            # pop a chooser dialog. Temporarily patch UserInput to return our TC.
            original_user_input = None
            try:
                from PathScripts import PathUtils
                if hasattr(PathUtils, "UserInput"):
                    original_user_input = PathUtils.UserInput
                    
                    # Create a mock UserInput that returns our TC
                    class MockUserInput:
                        @staticmethod
                        def selectedToolController():
                            return tc if tc else (job.Tools.Group[0] if job.Tools.Group else None)
                    
                    PathUtils.UserInput = MockUserInput
            except (ImportError, AttributeError) as e:
                App.Console.PrintWarning(f"Could not patch UserInput: {e}\n")
            
            try:
                # Create the pocket operation with parentJob
                # FreeCAD 1.1 signature: Create(name, obj=None, parentJob=None)
                pocket_op = PathPocket.Create("Pocket", obj=None, parentJob=job)
            finally:
                # Restore original UserInput
                if original_user_input is not None:
                    try:
                        PathUtils.UserInput = original_user_input
                    except:
                        pass
            
            if not pocket_op:
                raise RuntimeError("Pocket.Create returned None")
            
            # Set Base after creation
            pocket_op.Base = base_objects
            
            # Clear expressions before setting depth values
            # New operations carry expressions (StartDepth=OpStartDepth, etc.) that override manual values
            pocket_op.setExpression("StartDepth", None)
            pocket_op.setExpression("FinalDepth", None)
            pocket_op.setExpression("StepDown", None)
            
            # Set depth (now that expressions are cleared)
            pocket_op.StartDepth = 0.0  # Stock top at Z=0
            pocket_op.FinalDepth = -abs(settings["depth_mm"])  # Negative = below stock top
            
            # Set stepdown
            if settings["stepdown_mm"] > 0:
                pocket_op.StepDown = settings["stepdown_mm"]
            
            # Set stepover (as percentage of tool diameter)
            if "stepover_percent" in settings:
                pocket_op.StepOver = settings["stepover_percent"]
            
            # Set feeds and speeds
            if "feed_rate_mm_min" in settings and settings["feed_rate_mm_min"] > 0:
                if tc: tc.HorizFeed = settings["feed_rate_mm_min"]
            if "plunge_rate_mm_min" in settings and settings["plunge_rate_mm_min"] > 0:
                if tc: tc.VertFeed = settings["plunge_rate_mm_min"]
            
            # Explicitly set tool controller (already obtained before Create)
            if tc:
                pocket_op.ToolController = tc
            
            # Finish pass settings
            if settings.get("use_finish_pass", False):
                pocket_op.UseOutline = True
                if "finish_stepover_mm" in settings:
                    pocket_op.FinishDepth = settings.get("finish_stepover_mm", 0.5)
            
            # Rest machining (FreeCAD CAM): skip what earlier toolpaths in the job cleared
            if settings.get("rest_machining") and "UseRestMachining" in pocket_op.PropertiesList:
                pocket_op.UseRestMachining = True

            # Add operation to job explicitly
            # Path/Op/Base.py only adds to job under certain conditions
            # Must call job.Proxy.addOperation(op) explicitly
            if hasattr(job, "Proxy") and hasattr(job.Proxy, "addOperation"):
                job.Proxy.addOperation(pocket_op, before=None)
            else:
                # Fallback: add to Operations group directly
                if hasattr(job, "Operations"):
                    job.Operations.Group = job.Operations.Group + [pocket_op]
            
            # Recompute to generate toolpath
            doc.recompute()
            try:
                from commands.op_view import repair_document
                repair_document(doc)
            except Exception as _e:
                App.Console.PrintLog(f"view provider repair failed: {_e}\n")
            
            # DIAGNOSTIC: Print depth values after recompute
            App.Console.PrintLog(f"Pocket op '{pocket_op.Label}' after recompute:\n")
            App.Console.PrintLog(f"  StartDepth: {pocket_op.StartDepth}\n")
            App.Console.PrintLog(f"  FinalDepth: {pocket_op.FinalDepth}\n")
            App.Console.PrintLog(f"  StepDown: {pocket_op.StepDown}\n")
            App.Console.PrintLog(f"  Path commands: {len(pocket_op.Path.Commands) if hasattr(pocket_op, 'Path') else 'No Path'}\n")
            
            # Verify operation generated path
            if hasattr(pocket_op, "Path") and len(pocket_op.Path.Commands) == 0:
                App.Console.PrintWarning(
                    f"Pocket operation '{pocket_op.Label}' has no path commands. "
                    "Check geometry selection.\n"
                )
            
            Gui.Selection.clearSelection()
            Gui.Selection.addSelection(pocket_op)
            
            App.Console.PrintMessage(f"Created pocket operation: {pocket_op.Label}\n")
            App.Console.PrintMessage(f"Depth: {pocket_op.FinalDepth.Value}mm, Stepover: {pocket_op.StepOver}%\n")

        except Exception as e:
            App.Console.PrintError(f"Error creating pocket operation: {str(e)}\n")
            import traceback
            App.Console.PrintError(traceback.format_exc())
            QtGui.QMessageBox.critical(
                None,
                "Operation Error",
                f"Could not create pocket operation:\n{str(e)}",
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


class PocketWizardDialog(QtGui.QDialog):
    """
    Dialog for configuring a pocket operation.
    """

    def __init__(self, job, selection, parent=None):
        super(PocketWizardDialog, self).__init__(parent)
        self.setWindowTitle("Pocket Wizard")
        self.job = job
        self.selection = selection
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
        header = QtGui.QLabel("<h2>Pocket Operation</h2>")
        header.setStyleSheet("QLabel { color: #2c5aa0; font-weight: bold; }")
        layout.addWidget(header)

        # Selection info
        sel_count = len(self.selection)
        sel_info = QtGui.QLabel(f"<i>Selected: {sel_count} object(s)</i>")
        sel_info.setStyleSheet("QLabel { color: #666; }")
        layout.addWidget(sel_info)

        # Tool selection
        tool_group = QtGui.QGroupBox("Tool Selection")
        tool_layout = QtGui.QVBoxLayout()

        tool_select_layout = QtGui.QHBoxLayout()
        tool_select_layout.addWidget(QtGui.QLabel("Tool:"))
        
        self.tool_combo = QtGui.QComboBox()
        for tool in self.tools:
            # Only show end mills suitable for pocketing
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
        self.depth_spin.setValue(self.units_manager.mm_to_display(6.35))  # Default 1/4"
        self.depth_spin.setDecimals(decimals)
        self.depth_spin.setSuffix(unit_suffix)
        self.depth_spin.setToolTip("Total pocket depth")
        settings_layout.addRow("Depth:", self.depth_spin)

        # Stepdown
        self.stepdown_spin = QtGui.QDoubleSpinBox()
        self.stepdown_spin.setRange(0.001, 100.0)
        self.stepdown_spin.setValue(self.units_manager.mm_to_display(3.175))  # Default 1/8"
        self.stepdown_spin.setDecimals(decimals)
        self.stepdown_spin.setSuffix(unit_suffix)
        self.stepdown_spin.setToolTip("Depth per pass")
        settings_layout.addRow("Stepdown:", self.stepdown_spin)

        # Stepover (percentage)
        self.stepover_spin = QtGui.QDoubleSpinBox()
        self.stepover_spin.setRange(1.0, 100.0)
        self.stepover_spin.setValue(40.0)  # Default 40% of tool diameter
        self.stepover_spin.setDecimals(0)
        self.stepover_spin.setSuffix("%")
        self.stepover_spin.setToolTip("Stepover as percentage of tool diameter")
        settings_layout.addRow("Stepover:", self.stepover_spin)

        # Feed rate
        feed_suffix = " mm/min" if self.units_manager.get_units() == "metric" else " in/min"
        self.feed_spin = QtGui.QDoubleSpinBox()
        self.feed_spin.setRange(1.0, 10000.0)
        self.feed_spin.setValue(1500.0)  # Default for 1/4" in wood
        self.feed_spin.setDecimals(0)
        self.feed_spin.setSuffix(feed_suffix)
        self.feed_spin.setToolTip("Horizontal feed rate")
        settings_layout.addRow("Feed Rate:", self.feed_spin)

        # Plunge rate
        self.plunge_spin = QtGui.QDoubleSpinBox()
        self.plunge_spin.setRange(1.0, 5000.0)
        self.plunge_spin.setValue(500.0)  # Default for 1/4" in wood
        self.plunge_spin.setDecimals(0)
        self.plunge_spin.setSuffix(feed_suffix)
        self.plunge_spin.setToolTip("Vertical plunge rate")
        settings_layout.addRow("Plunge Rate:", self.plunge_spin)

        settings_group.setLayout(settings_layout)
        layout.addWidget(settings_group)

        # Finish pass
        finish_group = QtGui.QGroupBox("Finish Pass")
        finish_layout = QtGui.QVBoxLayout()
        
        self.finish_check = QtGui.QCheckBox("Use finish pass")
        self.finish_check.setToolTip("Add a finish pass around the pocket perimeter")
        self.finish_check.toggled.connect(self.on_finish_toggled)
        finish_layout.addWidget(self.finish_check)
        
        finish_settings_layout = QtGui.QFormLayout()
        
        self.finish_stepover_spin = QtGui.QDoubleSpinBox()
        self.finish_stepover_spin.setRange(0.001, 10.0)
        self.finish_stepover_spin.setValue(self.units_manager.mm_to_display(0.5))
        self.finish_stepover_spin.setDecimals(decimals)
        self.finish_stepover_spin.setSuffix(unit_suffix)
        self.finish_stepover_spin.setEnabled(False)
        self.finish_stepover_spin.setToolTip("Finish pass offset from final outline")
        finish_settings_layout.addRow("Finish Offset:", self.finish_stepover_spin)
        
        finish_layout.addLayout(finish_settings_layout)
        finish_group.setLayout(finish_layout)
        layout.addWidget(finish_group)

        self.rest_check = QtGui.QCheckBox("Rest machining: only cut what earlier toolpaths left")
        self.rest_check.setToolTip("Use a smaller bit after a larger one: skips everything the earlier pockets / "
                                   "clearings in this job already cut (corners and narrow gaps are left)")
        layout.addWidget(self.rest_check)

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

    def on_finish_toggled(self, checked):
        """Enable/disable finish pass settings."""
        self.finish_stepover_spin.setEnabled(checked)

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
            self.feed_spin.setValue(feeds_speeds.feed_to_display(self.units_manager, rec["feed_mm_min"]))
            self.stepdown_spin.setValue(self.units_manager.mm_to_display(rec["depth_per_pass_mm"]))
            self.stepover_spin.setValue(rec["stepover_pct"])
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
                "feed_rate_mm_min": feeds_speeds.feed_from_display(self.units_manager, self.feed_spin.value()),
                "plunge_rate_mm_min": feeds_speeds.feed_from_display(self.units_manager, self.plunge_spin.value()),
            },
            "depth_mm": self.units_manager.display_to_mm(self.depth_spin.value()),
            "stepdown_mm": self.units_manager.display_to_mm(self.stepdown_spin.value()),
            "stepover_percent": self.stepover_spin.value(),
            "feed_rate_mm_min": feeds_speeds.feed_from_display(self.units_manager, self.feed_spin.value()),
            "plunge_rate_mm_min": feeds_speeds.feed_from_display(self.units_manager, self.plunge_spin.value()),
            "use_finish_pass": self.finish_check.isChecked(),
            "rest_machining": self.rest_check.isChecked(),
            "finish_stepover_mm": self.units_manager.display_to_mm(self.finish_stepover_spin.value()),
        }
        
        return settings


# Register the command
Gui.addCommand("FreeShapeoko_Pocket", PocketWizardCommand())
